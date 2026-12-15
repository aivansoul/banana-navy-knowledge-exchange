(() => {
  "use strict";

  const config = window.BANANA_NAVY_CONFIG || {};
  const localKey = "banana-navy-knowledge-exchange-items";
  const columns = [
    { id: "inbox", label: "Inbox" },
    { id: "proposed", label: "À valider" },
    { id: "approved", label: "Validées" },
    { id: "active", label: "En cours" },
    { id: "done", label: "Terminées" }
  ];
  const statusLabels = Object.fromEntries(columns.map((column) => [column.id, column.label]));
  const state = {
    items: loadLocalItems(),
    selectedId: null,
    voice: null,
    voiceBase: "",
    voiceError: false,
    toastTimer: null,
    remoteErrorShown: false
  };

  const $ = (selector) => document.querySelector(selector);
  const hasRemote = () => Boolean(String(config.apiBaseUrl || "").trim());
  const isSupabaseRest = () => String(config.remoteProvider || "").toLowerCase() === "supabase"
    || /\/rest\/v1(?:\/|$)/.test(String(config.apiBaseUrl || ""));
  const remoteWorkspace = () => String(config.workspaceId || "banana-navy");
  const supabaseTable = () => String(config.supabaseTable || "knowledge_exchange_ideas");

  function loadLocalItems() {
    try {
      const value = JSON.parse(localStorage.getItem(localKey) || "[]");
      return Array.isArray(value) ? value : [];
    } catch (error) {
      return [];
    }
  }

  function saveLocalItems() {
    localStorage.setItem(localKey, JSON.stringify(state.items));
  }

  function makeId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `local-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function nowIso() { return new Date().toISOString(); }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"
    }[character]));
  }

  function formatDate(value) {
    if (!value) return "À l’instant";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "À l’instant";
    return new Intl.DateTimeFormat("fr-BE", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
  }

  function titleFor(item) {
    const raw = String(item.title || item.raw_text || item.source || "Capture sans titre").trim();
    return raw.length > 92 ? `${raw.slice(0, 89).trim()}…` : raw;
  }

  function toColumn(status) {
    const value = String(status || "inbox").toLowerCase();
    if (["queued", "received_by_mac", "inbox", "waiting_sync"].includes(value)) return "inbox";
    if (["proposed", "waiting_approval", "triaged"].includes(value)) return "proposed";
    if (["approved", "validated"].includes(value)) return "approved";
    if (["active", "in_progress"].includes(value)) return "active";
    if (["done", "completed", "archived"].includes(value)) return "done";
    return columns.some((column) => column.id === value) ? value : "inbox";
  }

  function normalizeItem(item) {
    const source = item.raw_text || item.source || item.text || item.title || "Capture sans texte";
    return {
      id: String(item.id || item.remote_id || makeId()),
      remote_id: item.remote_id ? String(item.remote_id) : "",
      raw_text: String(source),
      title: String(item.title || ""),
      summary: String(item.summary || source),
      project: String(item.project || "Banana Navy"),
      instructions: String(item.instructions || item.user_instructions || ""),
      status: toColumn(item.status || item.column),
      sync_state: String(item.sync_state || (hasRemote() ? "remote" : "local")),
      created_at: item.created_at || nowIso(),
      updated_at: item.updated_at || item.created_at || nowIso(),
      obsidian_path: String(item.obsidian_path || "")
    };
  }

  function setConnection() {
    const dot = $("#connectionDot");
    const label = $("#connectionLabel");
    const queuePill = $("#queuePill");
    const queueHint = $("#queueHint");
    const online = navigator.onLine;
    dot.classList.toggle("offline", !online);
    dot.classList.toggle("remote", online && hasRemote());
    if (!online) {
      label.textContent = "Hors connexion";
      queuePill.textContent = "File locale";
      queuePill.className = "queue-pill offline";
      queueHint.textContent = "La capture sera gardée ici puis envoyée au retour du réseau.";
    } else if (hasRemote()) {
      label.textContent = "File distante active";
      queuePill.textContent = "Synchronisée";
      queuePill.className = "queue-pill remote";
      queueHint.textContent = "Le Mac récupérera cette idée dès qu’il sera allumé et connecté.";
    } else {
      label.textContent = "Mode local";
      queuePill.textContent = "File locale";
      queuePill.className = "queue-pill";
      queueHint.textContent = "La capture sera conservée sur cet appareil.";
    }
  }

  function showToast(message) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.add("visible");
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 3300);
  }

  function apiUrl(path) {
    return `${String(config.apiBaseUrl || "").replace(/\/$/, "")}/${String(path).replace(/^\//, "")}`;
  }

  function supabaseUrl(path, method = "GET") {
    const rawPath = String(path).replace(/^\//, "");
    const queryStart = rawPath.indexOf("?");
    const route = queryStart >= 0 ? rawPath.slice(0, queryStart) : rawPath;
    const query = new URLSearchParams(queryStart >= 0 ? rawPath.slice(queryStart + 1) : "");
    const url = new URL(`${String(config.apiBaseUrl || "").replace(/\/$/, "")}/${supabaseTable()}`);
    const itemMatch = route.match(/^ideas\/([^/]+)$/);

    if (itemMatch) url.searchParams.set("id", `eq.${decodeURIComponent(itemMatch[1])}`);
    if (query.has("workspace_id")) url.searchParams.set("workspace_id", `eq.${query.get("workspace_id")}`);
    if (query.has("status")) url.searchParams.set("status", `eq.${query.get("status")}`);
    if (query.has("order")) url.searchParams.set("order", query.get("order"));
    if (method === "POST") url.searchParams.set("on_conflict", "workspace_id,client_id");
    return url.toString();
  }

  async function remoteRequest(path, options = {}) {
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    const method = String(options.method || "GET").toUpperCase();
    let url = apiUrl(path);
    if (isSupabaseRest()) {
      const key = String(config.supabaseKey || config.authToken || "").trim();
      url = supabaseUrl(path, method);
      if (key) {
        headers.apikey = key;
        headers.Authorization = `Bearer ${key}`;
      }
      if (method === "POST") headers.Prefer = "return=representation,resolution=merge-duplicates";
      if (method === "PATCH") headers.Prefer = "return=representation";
    } else if (config.authToken) {
      headers.Authorization = `Bearer ${config.authToken}`;
    }
    const response = await fetch(url, { ...options, headers });
    if (!response.ok) throw new Error(`API ${response.status}`);
    if (response.status === 204) return null;
    return response.json();
  }

  function responseItems(payload) {
    if (Array.isArray(payload)) return payload;
    if (payload && Array.isArray(payload.items)) return payload.items;
    if (payload && payload.item) return [payload.item];
    return [];
  }

  async function pullRemote({ quiet = false } = {}) {
    if (!hasRemote() || !navigator.onLine) return;
    try {
      await flushPendingRemote();
      const payload = await remoteRequest(`/ideas?workspace_id=${encodeURIComponent(remoteWorkspace())}&order=updated_at.desc`);
      const remoteItems = responseItems(payload).map((item) => normalizeItem({
        ...item,
        remote_id: item.remote_id || item.id,
        sync_state: "remote"
      }));
      const byRemoteId = new Map(remoteItems.map((item) => [item.remote_id || item.id, item]));
      const localOnly = state.items.filter((item) => !item.remote_id && !byRemoteId.has(item.id));
      state.items = [...remoteItems, ...localOnly].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
      saveLocalItems();
      renderAll();
      if (!quiet) showToast("La file distante est à jour.");
    } catch (error) {
      if (!state.remoteErrorShown) {
        showToast("La file distante est indisponible ; la capture locale reste active.");
        state.remoteErrorShown = true;
      }
    }
  }

  async function createRemote(item) {
    const payload = await remoteRequest("/ideas", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: remoteWorkspace(),
        raw_text: item.raw_text,
        source: "mobile-web",
        project: item.project,
        instructions: item.instructions,
        status: "queued",
        client_id: item.id,
        created_at: item.created_at
      })
    });
    const remote = responseItems(payload)[0] || payload;
    return normalizeItem({ ...remote, remote_id: remote.id || remote.remote_id, sync_state: "remote" });
  }

  async function updateRemote(item) {
    if (!hasRemote() || !navigator.onLine) return;
    const remoteId = item.remote_id || item.id;
    await remoteRequest(`/ideas/${encodeURIComponent(remoteId)}`, {
      method: "PATCH",
      body: JSON.stringify({
        workspace_id: remoteWorkspace(),
        status: item.status,
        instructions: item.instructions,
        title: item.title,
        updated_at: item.updated_at
      })
    });
  }

  async function flushPendingRemote() {
    if (!hasRemote() || !navigator.onLine) return;
    const pending = state.items.filter((item) => item.sync_state === "queued_offline" || item.sync_state === "needs_sync");
    let changed = false;
    for (const item of pending) {
      try {
        if (item.remote_id) {
          await updateRemote(item);
          state.items = state.items.map((current) => current.id === item.id ? { ...current, sync_state: "remote" } : current);
        } else {
          const remote = await createRemote(item);
          state.items = state.items.map((current) => current.id === item.id ? { ...remote, id: item.id } : current);
        }
        changed = true;
      } catch (error) {
        // Keep the item local; the next online event or refresh retries it.
      }
    }
    if (changed) {
      saveLocalItems();
      renderAll();
    }
  }

  async function addIdea(event) {
    event.preventDefault();
    const textarea = $("#ideaInput");
    const rawText = textarea.value.trim();
    if (!rawText) {
      textarea.focus();
      showToast("Écris ou dicte une idée avant de l’ajouter.");
      return;
    }
    const item = normalizeItem({
      id: makeId(),
      raw_text: rawText,
      project: $("#projectInput").value.trim() || "Banana Navy",
      instructions: $("#instructionInput").value.trim(),
      status: "inbox",
      sync_state: hasRemote() && navigator.onLine ? "sending" : (hasRemote() ? "queued_offline" : "local"),
      created_at: nowIso(),
      updated_at: nowIso()
    });
    state.items = [item, ...state.items];
    saveLocalItems();
    renderAll();
    event.target.reset();
    $("#characterCount").textContent = "0 / 4000";
    showToast(hasRemote() ? "Idée enregistrée dans la file." : "Idée gardée dans la file locale.");

    if (hasRemote() && navigator.onLine) {
      try {
        const remote = await createRemote(item);
        state.items = state.items.map((current) => current.id === item.id ? { ...remote, id: item.id } : current);
        saveLocalItems();
        renderAll();
      } catch (error) {
        state.items = state.items.map((current) => current.id === item.id ? { ...current, sync_state: "queued_offline" } : current);
        saveLocalItems();
        renderAll();
        showToast("La file distante ne répond pas. L’idée reste en attente.");
      }
    }
  }

  async function updateItem(id, changes, message = "Carte mise à jour.") {
    const current = state.items.find((item) => item.id === id);
    if (!current) return;
    const updated = {
      ...current,
      ...changes,
      sync_state: hasRemote() && navigator.onLine ? current.sync_state : (hasRemote() ? "queued_offline" : current.sync_state),
      updated_at: nowIso()
    };
    state.items = state.items.map((item) => item.id === id ? updated : item);
    saveLocalItems();
    renderAll();
    showToast(message);
    try {
      await updateRemote(updated);
    } catch (error) {
      state.items = state.items.map((item) => item.id === id ? { ...item, sync_state: "queued_offline" } : item);
      saveLocalItems();
      renderAll();
      showToast("Changement gardé localement, en attente de synchronisation.");
    }
  }

  function renderRecent() {
    const list = $("#recentList");
    const items = [...state.items].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)).slice(0, 8);
    $("#queueCount").textContent = `${state.items.length} idée${state.items.length === 1 ? "" : "s"}`;
    if (!items.length) {
      list.innerHTML = '<div class="empty-state"><strong>La file est vide.</strong><span>La prochaine idée peut arriver ici en quelques secondes.</span></div>';
      return;
    }
    list.innerHTML = items.map((item) => {
      const offline = item.sync_state === "queued_offline";
      return `<article class="idea-row">
        <span class="idea-row-check" aria-hidden="true"></span>
        <div class="idea-row-main">
          <p class="idea-row-title">${escapeHtml(titleFor(item))}</p>
          <div class="idea-row-meta"><span>${escapeHtml(item.project)}</span><span>${escapeHtml(formatDate(item.created_at))}</span><span>${escapeHtml(statusLabels[item.status] || item.status)}</span></div>
        </div>
        <div class="idea-row-right">
          <span class="idea-row-status${offline ? " offline" : ""}">${offline ? "En attente" : escapeHtml(statusLabels[item.status] || "Inbox")}</span>
          <button class="idea-row-button" type="button" data-open-id="${escapeHtml(item.id)}">Ouvrir</button>
        </div>
      </article>`;
    }).join("");
  }

  function renderBoard() {
    const board = $("#board");
    const boardCount = $("#boardCount");
    if (boardCount) boardCount.textContent = String(state.items.length);
    board.innerHTML = columns.map((column) => {
      const items = state.items.filter((item) => item.status === column.id);
      return `<section class="board-column" data-column="${column.id}">
        <div class="column-heading"><span class="column-title">${column.label}</span><span class="column-count">${items.length}</span></div>
        <div class="column-list">${items.map(renderCard).join("") || '<div class="empty-column">Aucune carte</div>'}</div>
      </section>`;
    }).join("");

    board.querySelectorAll(".board-column").forEach((column) => {
      column.addEventListener("dragover", (event) => { event.preventDefault(); column.classList.add("drag-over"); });
      column.addEventListener("dragleave", () => column.classList.remove("drag-over"));
      column.addEventListener("drop", (event) => {
        event.preventDefault();
        column.classList.remove("drag-over");
        const id = event.dataTransfer.getData("text/plain");
        if (id) updateItem(id, { status: column.dataset.column }, "Carte déplacée.");
      });
    });
    board.querySelectorAll(".kanban-card").forEach((card) => {
      card.addEventListener("dragstart", (event) => event.dataTransfer.setData("text/plain", card.dataset.id));
      card.addEventListener("click", () => openDetail(card.dataset.id));
    });
    board.querySelectorAll("[data-move-id]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        const item = state.items.find((current) => current.id === button.dataset.moveId);
        if (!item) return;
        const index = columns.findIndex((column) => column.id === item.status);
        const next = columns[Math.min(index + 1, columns.length - 1)];
        if (next.id !== item.status) updateItem(item.id, { status: next.id }, "Carte avancée.");
      });
    });
  }

  function renderCard(item) {
    const index = columns.findIndex((column) => column.id === item.status);
    const next = columns[Math.min(index + 1, columns.length - 1)];
    return `<article class="kanban-card" draggable="true" data-id="${escapeHtml(item.id)}">
      <p class="kanban-card-title">${escapeHtml(titleFor(item))}</p>
      <p class="kanban-card-summary">${escapeHtml(item.summary || item.raw_text)}</p>
      <div class="kanban-card-footer"><span>${escapeHtml(formatDate(item.updated_at))}</span>${next.id !== item.status ? `<button class="card-move" type="button" data-move-id="${escapeHtml(item.id)}">Avancer</button>` : ""}</div>
    </article>`;
  }

  function openDetail(id) {
    state.selectedId = id;
    const panel = $("#detailPanel");
    panel.hidden = false;
    renderDetail();
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderDetail() {
    const item = state.items.find((current) => current.id === state.selectedId);
    const panel = $("#detailPanel");
    if (!item) { panel.hidden = true; return; }
    $("#detailTitle").textContent = titleFor(item);
    $("#detailSource").textContent = item.raw_text;
    $("#detailInstructions").value = item.instructions || "";
    $("#detailStatus").innerHTML = columns.map((column) => `<option value="${column.id}"${column.id === item.status ? " selected" : ""}>${column.label}</option>`).join("");
  }

  function renderAll() {
    setConnection();
    renderRecent();
    renderBoard();
    renderDetail();
  }

  function setupViews() {
    const switchView = (viewId) => {
      document.querySelectorAll(".view-panel").forEach((panel) => { panel.hidden = panel.id !== viewId; });
      document.querySelectorAll("[data-view]").forEach((button) => {
        if (button.classList.contains("action-tile") || button.classList.contains("bottom-nav-button") || button.classList.contains("bottom-nav-plus")) {
          button.classList.toggle("active", button.dataset.view === viewId);
        }
      });
      if (viewId === "kanbanView") pullRemote({ quiet: true });
    };
    document.querySelectorAll("[data-view]").forEach((tab) => tab.addEventListener("click", () => switchView(tab.dataset.view)));
  }

  function setupVoice() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const button = $("#dictateButton");
    const label = $("#dictateLabel");
    const status = $("#dictationStatus");
    const input = $("#ideaInput");

    const focusKeyboardDictation = () => {
      input.focus({ preventScroll: false });
      input.click();
      button.classList.add("fallback");
      status.classList.remove("error");
      status.classList.add("fallback");
      status.textContent = "Champ prêt. Touche le micro du clavier de ton téléphone pour dicter.";
      label.textContent = "Clavier";
      showToast("Le champ est prêt pour la dictée du clavier.");
    };

    if (!SpeechRecognition) {
      button.classList.add("fallback");
      status.classList.add("fallback");
      status.textContent = "Dictée navigateur indisponible ici. Touche le champ puis le micro du clavier.";
      button.addEventListener("click", focusKeyboardDictation);
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.lang = "fr-FR";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;
    state.voice = recognition;
    recognition.onstart = () => {
      state.voiceError = false;
      button.classList.add("active");
      button.classList.remove("fallback");
      button.setAttribute("aria-pressed", "true");
      label.textContent = "Écoute…";
      status.classList.remove("fallback", "error");
      status.textContent = "Parle naturellement, puis arrête la dictée.";
    };
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results).map((result) => result[0].transcript).join(" ").trim();
      input.value = `${state.voiceBase}${state.voiceBase ? " " : ""}${transcript}`.trim();
      updateCharacterCount();
    };
    recognition.onerror = (event) => {
      state.voiceError = true;
      button.classList.remove("active");
      button.setAttribute("aria-pressed", "false");
      status.classList.add("error");
      const error = event?.error || "unknown";
      const messages = {
        "not-allowed": "Autorisation micro refusée. Touche le champ puis le micro du clavier.",
        "service-not-allowed": "Service vocal indisponible. Utilise le micro du clavier.",
        "audio-capture": "Aucun micro détecté. Utilise le micro du clavier.",
        "network": "Le service vocal ne répond pas. La dictée du clavier reste disponible.",
        "no-speech": "Aucune parole détectée. Tu peux relancer ou utiliser le micro du clavier."
      };
      if (["not-allowed", "service-not-allowed", "audio-capture"].includes(error)) {
        button.classList.add("fallback");
        label.textContent = "Clavier";
      }
      status.textContent = messages[error] || "La dictée n’a pas démarré. La dictée du clavier reste disponible.";
      showToast(status.textContent);
    };
    recognition.onend = () => {
      button.classList.remove("active");
      button.setAttribute("aria-pressed", "false");
      label.textContent = button.classList.contains("fallback") ? "Clavier" : "Dicter";
      if (!state.voiceError) status.textContent = "Dictée terminée. Tu peux compléter ou envoyer l’idée.";
    };
    button.addEventListener("click", () => {
      if (button.classList.contains("fallback")) {
        focusKeyboardDictation();
        return;
      }
      if (button.classList.contains("active")) { recognition.stop(); return; }
      state.voiceBase = input.value.trim();
      try {
        recognition.start();
      } catch (error) {
        focusKeyboardDictation();
      }
    });
  }

  function updateCharacterCount() {
    $("#characterCount").textContent = `${$("#ideaInput").value.length} / 4000`;
  }

  function updateClock() {
    const now = new Date();
    const date = new Intl.DateTimeFormat("fr-BE", { weekday: "short", day: "numeric", month: "short" }).format(now);
    const time = new Intl.DateTimeFormat("fr-BE", { hour: "2-digit", minute: "2-digit", hour12: false }).format(now);
    $("#dateLabel").textContent = date.charAt(0).toUpperCase() + date.slice(1);
    $("#timeLabel").textContent = time;
    const minutes = now.getHours() * 60 + now.getMinutes();
    const progress = Math.max(8, Math.min(92, (minutes / 1440) * 100));
    document.documentElement.style.setProperty("--day-progress", `${progress}%`);
  }

  function setupEvents() {
    $("#ideaForm").addEventListener("submit", addIdea);
    $("#ideaInput").addEventListener("input", updateCharacterCount);
    $("#refreshButton").addEventListener("click", () => pullRemote());
    $("#closeDetailButton").addEventListener("click", () => { state.selectedId = null; renderDetail(); });
    $("#saveDetailButton").addEventListener("click", () => {
      if (!state.selectedId) return;
      updateItem(state.selectedId, {
        status: $("#detailStatus").value,
        instructions: $("#detailInstructions").value.trim()
      }, "Détail enregistré.");
    });
    document.querySelectorAll("[data-demo-action]").forEach((button) => button.addEventListener("click", () => {
      const messages = {
        search: "La recherche globale arrive dans une prochaine version.",
        profile: "Les réglages du knowledge exchange arriveront ici.",
        attachment: "Les pièces jointes seront ajoutées à la capture distante.",
        automation: "Les automatisations Kestra sont pilotées depuis le Mac.",
        projects: "Les projets et sphères seront disponibles ici.",
        calendar: "L’agenda des revues sera connecté à cette vue.",
        analytics: "Le suivi des idées sera connecté à cette vue."
      };
      showToast(messages[button.dataset.demoAction] || "Cette vue arrive bientôt.");
    }));
    window.addEventListener("online", () => { state.remoteErrorShown = false; setConnection(); pullRemote({ quiet: true }); });
    window.addEventListener("offline", setConnection);
    document.addEventListener("click", (event) => {
      const button = event.target.closest("[data-open-id]");
      if (!button) return;
      document.querySelector('[data-view="kanbanView"]').click();
      window.setTimeout(() => openDetail(button.dataset.openId), 0);
    });
  }

  function registerServiceWorker() {
    if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }
  }

  function seedDemoIfRequested() {
    if (!new URLSearchParams(location.search).has("demo") || state.items.length) return;
    state.items = [
      normalizeItem({ id: "demo-1", raw_text: "Développer un outil de meshing pour des entreprises", title: "Étudier un outil de meshing B2B", summary: "Comprendre le besoin et définir un premier périmètre de meshing.", project: "Banana Navy", status: "proposed", created_at: nowIso() }),
      normalizeItem({ id: "demo-2", raw_text: "Créer un rituel de revue des idées chaque soir", title: "Rituel de revue des idées", summary: "Mettre en place une revue courte et régulière de l’Inbox.", project: "Knowledge exchange", status: "inbox", created_at: new Date(Date.now() - 86400000).toISOString() }),
      normalizeItem({ id: "demo-3", raw_text: "Tester un premier bento pour la page publique", title: "Tester un bento public", summary: "Valider un composant visuel avant publication.", project: "Banana Navy", status: "active", created_at: new Date(Date.now() - 172800000).toISOString() })
    ];
    saveLocalItems();
  }

  seedDemoIfRequested();
  setupViews();
  setupEvents();
  setupVoice();
  renderAll();
  updateClock();
  window.setInterval(updateClock, 30000);
  registerServiceWorker();
  pullRemote({ quiet: true });
})();
