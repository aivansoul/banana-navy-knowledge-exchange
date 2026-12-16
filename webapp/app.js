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
  const statusIconIds = {
    inbox: "inbox",
    proposed: "pending",
    approved: "validated",
    active: "progress",
    done: "archive"
  };
  const typeLabels = {
    task: "Tâche",
    project: "Projet",
    idea: "Idée",
    event: "Événement",
    decision: "Décision"
  };
  const priorityLabels = { low: "Basse", normal: "Normale", high: "Haute" };
  const state = {
    items: loadLocalItems(),
    selectedId: null,
    voice: null,
    voiceBase: "",
    voiceError: false,
    remoteSupportsTaskFields: null,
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

  const metadataPattern = /<!--\s*banana-navy-meta:([A-Za-z0-9+/=]+)\s*-->/;

  function encodeBase64(value) {
    const bytes = new TextEncoder().encode(String(value));
    let binary = "";
    bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
    return btoa(binary);
  }

  function decodeBase64(value) {
    const binary = atob(value);
    const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
    return new TextDecoder().decode(bytes);
  }

  function advancedMetadata(item) {
    return {
      item_type: item.item_type,
      assignee: item.assignee,
      priority: item.priority,
      due_at: item.due_at,
      scheduled_at: item.scheduled_at,
      duration_minutes: item.duration_minutes,
      calendar_requested: item.calendar_requested,
      calendar_name: item.calendar_name,
      calendar_event_id: item.calendar_event_id,
      calendar_status: item.calendar_status,
      calendar_error: item.calendar_error,
      delegated_at: item.delegated_at,
      completed_at: item.completed_at,
      destination: item.destination,
      operation: item.operation,
      resource: item.resource,
      target: item.target,
      action_status: item.action_status,
      action_error: item.action_error,
      processed_at: item.processed_at
    };
  }

  function encodedInstructions(item) {
    const base = String(item.instructions || "").replace(metadataPattern, "").trim();
    const marker = `<!-- banana-navy-meta:${encodeBase64(JSON.stringify(advancedMetadata(item)))} -->`;
    return base ? `${base}\n${marker}` : marker;
  }

  function storedMetadata(value) {
    const match = String(value || "").match(metadataPattern);
    if (!match) return {};
    try { return JSON.parse(decodeBase64(match[1])); } catch (error) { return {}; }
  }

  function visibleInstructions(value) {
    return String(value || "").replace(metadataPattern, "").trim();
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"
    }[character]));
  }

  function icon(iconId, className = "mini-status-icon") {
    return `<svg class="${className}" viewBox="0 0 24 24" aria-hidden="true"><use href="./icons.svg#${iconId}"></use></svg>`;
  }

  function statusIcon(status, className = "mini-status-icon") {
    return icon(statusIconIds[status] || statusIconIds.inbox, className);
  }

  function formatDate(value) {
    if (!value) return "À l’instant";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "À l’instant";
    return new Intl.DateTimeFormat("fr-BE", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
  }

  function toDateTimeInput(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const pad = (number) => String(number).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function fromDateTimeInput(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date.toISOString();
  }

  function cleanDuration(value) {
    const number = Number.parseInt(value, 10);
    return Number.isFinite(number) && number >= 5 ? Math.min(number, 1440) : null;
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
    const stored = storedMetadata(item.instructions || item.user_instructions);
    const source = item.raw_text || item.source || item.text || item.title || "Capture sans texte";
    return {
      id: String(item.id || item.remote_id || makeId()),
      remote_id: item.remote_id ? String(item.remote_id) : "",
      raw_text: String(source),
      title: String(item.title || ""),
      summary: String(item.summary || source),
      project: String(item.project || "Banana Navy"),
      instructions: visibleInstructions(item.instructions || item.user_instructions || ""),
      item_type: String(item.item_type || item.kind || stored.item_type || "task"),
      assignee: String(item.assignee || stored.assignee || "Moi"),
      priority: String(item.priority || stored.priority || "normal"),
      due_at: item.due_at || stored.due_at || null,
      scheduled_at: item.scheduled_at || stored.scheduled_at || null,
      duration_minutes: cleanDuration(item.duration_minutes || stored.duration_minutes),
      calendar_requested: Boolean(item.calendar_requested ?? stored.calendar_requested),
      calendar_name: String(item.calendar_name || stored.calendar_name || "Banana Navy"),
      calendar_event_id: String(item.calendar_event_id || stored.calendar_event_id || ""),
      calendar_status: String(item.calendar_status || stored.calendar_status || "not_requested"),
      calendar_error: String(item.calendar_error || stored.calendar_error || ""),
      delegated_at: item.delegated_at || stored.delegated_at || null,
      completed_at: item.completed_at || stored.completed_at || null,
      destination: String(item.destination || stored.destination || ""),
      operation: String(item.operation || stored.operation || "propose"),
      resource: String(item.resource || stored.resource || ""),
      target: String(item.target || stored.target || ""),
      action_status: String(item.action_status || stored.action_status || ""),
      action_error: String(item.action_error || stored.action_error || ""),
      processed_at: item.processed_at || stored.processed_at || null,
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
    const queueHintIcon = $(".status-ring");
    const online = navigator.onLine;
    const connectionLabel = !online ? "Hors connexion" : (hasRemote() ? "File distante active" : "Mode local");
    const queueLabel = !online ? "File locale" : (hasRemote() ? "Synchronisée" : "File locale");
    const queueIcon = !online ? "waiting" : (hasRemote() ? "validated" : "inbox");
    dot.innerHTML = icon(queueIcon, "connection-icon");
    dot.setAttribute("aria-label", connectionLabel);
    dot.title = connectionLabel;
    label.classList.add("sr-only");
    label.textContent = connectionLabel;
    queuePill.innerHTML = `${icon(queueIcon, "queue-icon")}<span class="sr-only">${queueLabel}</span>`;
    queuePill.className = "queue-pill";
    queuePill.setAttribute("aria-label", queueLabel);
    queuePill.title = queueLabel;
    queueHintIcon.innerHTML = icon(queueIcon, "queue-hint-icon");
    queueHintIcon.setAttribute("aria-label", queueLabel);
    if (!online) {
      queueHint.textContent = "La capture sera gardée ici puis envoyée au retour du réseau.";
    } else if (hasRemote()) {
      queueHint.textContent = "Le Mac récupérera cette idée dès qu’il sera allumé et connecté.";
    } else {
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
    if (query.has("select")) url.searchParams.set("select", query.get("select"));
    if (query.has("limit")) url.searchParams.set("limit", query.get("limit"));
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

  async function ensureRemoteCapabilities() {
    if (!hasRemote()) return;
    if (!isSupabaseRest()) {
      state.remoteSupportsTaskFields = true;
      return;
    }
    if (state.remoteSupportsTaskFields !== null) return;
    try {
      await remoteRequest("/ideas?select=item_type,operation,resource,target,action_status,action_error,processed_at&limit=1");
      state.remoteSupportsTaskFields = true;
    } catch (error) {
      state.remoteSupportsTaskFields = false;
    }
  }

  async function pullRemote({ quiet = false } = {}) {
    if (!hasRemote() || !navigator.onLine) return;
    try {
      await ensureRemoteCapabilities();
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
    await ensureRemoteCapabilities();
    const payload = {
      workspace_id: remoteWorkspace(),
      raw_text: item.raw_text,
      source: "mobile-web",
      project: item.project,
      instructions: state.remoteSupportsTaskFields === false ? encodedInstructions(item) : item.instructions,
      status: "queued",
      client_id: item.id,
      created_at: item.created_at
    };
    if (state.remoteSupportsTaskFields !== false) Object.assign(payload, {
      item_type: item.item_type,
      assignee: item.assignee,
      priority: item.priority,
      due_at: item.due_at,
      scheduled_at: item.scheduled_at,
      duration_minutes: item.duration_minutes,
      calendar_requested: item.calendar_requested,
      calendar_name: item.calendar_name,
      calendar_status: item.calendar_requested && item.scheduled_at ? "pending" : item.calendar_status,
      destination: item.destination,
      operation: item.operation,
      resource: item.resource,
      target: item.target,
      action_status: item.action_status,
      action_error: item.action_error,
      processed_at: item.processed_at
    });
    const response = await remoteRequest("/ideas", {
      method: "POST",
      body: JSON.stringify(payload)
    });
    const remote = responseItems(response)[0] || response;
    return normalizeItem({ ...remote, remote_id: remote.id || remote.remote_id, sync_state: "remote" });
  }

  async function updateRemote(item) {
    if (!hasRemote() || !navigator.onLine) return;
    await ensureRemoteCapabilities();
    const remoteId = item.remote_id || item.id;
    const payload = {
      workspace_id: remoteWorkspace(),
      status: item.status,
      instructions: state.remoteSupportsTaskFields === false ? encodedInstructions(item) : item.instructions,
      title: item.title,
      project: item.project,
      updated_at: item.updated_at
    };
    if (state.remoteSupportsTaskFields !== false) Object.assign(payload, {
      item_type: item.item_type,
      assignee: item.assignee,
      priority: item.priority,
      due_at: item.due_at,
      scheduled_at: item.scheduled_at,
      duration_minutes: item.duration_minutes,
      calendar_requested: item.calendar_requested,
      calendar_name: item.calendar_name,
      calendar_status: item.calendar_status,
      calendar_event_id: item.calendar_event_id,
      calendar_error: item.calendar_error,
      destination: item.destination,
      delegated_at: item.delegated_at,
      completed_at: item.completed_at,
      operation: item.operation,
      resource: item.resource,
      target: item.target,
      action_status: item.action_status,
      action_error: item.action_error,
      processed_at: item.processed_at
    });
    await remoteRequest(`/ideas/${encodeURIComponent(remoteId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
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
    const calendarRequested = $("#calendarRequestedInput").checked;
    const scheduledAt = fromDateTimeInput($("#scheduledInput").value);
    if (calendarRequested && !scheduledAt) {
      $("#scheduledInput").focus();
      showToast("Pour créer un événement, choisis d’abord une date et une heure.");
      return;
    }
    const item = normalizeItem({
      id: makeId(),
      raw_text: rawText,
      project: $("#projectInput").value.trim() || "Banana Navy",
      instructions: $("#instructionInput").value.trim(),
      item_type: $("#itemTypeInput").value,
      assignee: $("#assigneeInput").value.trim() || "Moi",
      priority: $("#priorityInput").value,
      scheduled_at: scheduledAt,
      duration_minutes: cleanDuration($("#durationInput").value),
      calendar_requested: calendarRequested,
      calendar_name: "Banana Navy",
      calendar_status: calendarRequested ? "pending" : "not_requested",
      operation: $("#operationInput").value,
      resource: $("#resourceInput").value,
      target: $("#targetInput").value.trim(),
      status: "inbox",
      sync_state: hasRemote() && navigator.onLine ? "sending" : (hasRemote() ? "queued_offline" : "local"),
      created_at: nowIso(),
      updated_at: nowIso()
    });
    state.items = [item, ...state.items];
    saveLocalItems();
    renderAll();
    event.target.reset();
    $("#assigneeInput").value = "Moi";
    $("#projectInput").value = "";
    $("#operationInput").value = "create";
    $("#resourceInput").value = "project";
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
    const nextStatus = changes.status || current.status;
    const nextAssignee = String(changes.assignee ?? current.assignee ?? "Moi").trim() || "Moi";
    const nextScheduled = Object.prototype.hasOwnProperty.call(changes, "scheduled_at") ? changes.scheduled_at : current.scheduled_at;
    const nextCalendarRequested = Object.prototype.hasOwnProperty.call(changes, "calendar_requested") ? Boolean(changes.calendar_requested) : current.calendar_requested;
    if (nextCalendarRequested && !nextScheduled) {
      showToast("Pour créer un événement, choisis d’abord une date et une heure.");
      return;
    }
    const wantsCalendar = nextCalendarRequested && Boolean(nextScheduled);
    const nextCalendarStatus = changes.calendar_status
      || (wantsCalendar && !current.calendar_event_id ? "pending" : (!wantsCalendar ? "not_requested" : current.calendar_status));
    const updated = {
      ...current,
      ...changes,
      assignee: nextAssignee,
      delegated_at: nextAssignee.toLowerCase() !== "moi" ? (current.delegated_at || nowIso()) : current.delegated_at,
      completed_at: nextStatus === "done" ? (current.completed_at || nowIso()) : current.completed_at,
      calendar_status: nextCalendarStatus,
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
      const itemStatus = statusLabels[item.status] || item.status;
      return `<article class="idea-row">
        ${statusIcon(item.status, "idea-row-icon")}
        <div class="idea-row-main">
          <p class="idea-row-title">${escapeHtml(titleFor(item))}</p>
          <div class="idea-row-meta"><span>${escapeHtml(item.project)}</span><span>${escapeHtml(item.assignee)}</span>${item.scheduled_at ? `<span>${escapeHtml(formatDate(item.scheduled_at))}</span>` : `<span>${escapeHtml(formatDate(item.created_at))}</span>`}</div>
        </div>
        <div class="idea-row-right">
          <span class="idea-row-status${offline ? " offline" : ""}" title="${escapeHtml(offline ? "En attente de connexion" : itemStatus)}" aria-label="${escapeHtml(offline ? "En attente de connexion" : itemStatus)}">${offline ? icon("waiting", "status-icon") : statusIcon(item.status, "status-icon")}<span class="sr-only">${escapeHtml(offline ? "En attente de connexion" : itemStatus)}</span></span>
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
        <div class="column-heading"><div class="column-title-group">${statusIcon(column.id, "column-icon")}<span class="column-title">${column.label}</span></div><span class="column-count">${items.length}</span></div>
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
      <div class="kanban-card-footer"><span>${escapeHtml(item.assignee)}${item.scheduled_at ? ` · ${escapeHtml(formatDate(item.scheduled_at))}` : ""}</span>${next.id !== item.status ? `<button class="card-move" type="button" data-move-id="${escapeHtml(item.id)}" aria-label="Avancer la carte" title="Avancer">${icon("play", "card-move-icon")}<span class="sr-only">Avancer</span></button>` : ""}</div>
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
    $("#detailType").value = item.item_type || "task";
    $("#detailProject").value = item.project || "Banana Navy";
    $("#detailAssignee").value = item.assignee || "Moi";
    $("#detailPriority").value = item.priority || "normal";
    $("#detailDue").value = toDateTimeInput(item.due_at);
    $("#detailScheduled").value = toDateTimeInput(item.scheduled_at);
    $("#detailDuration").value = item.duration_minutes || "";
    $("#detailCalendarRequested").checked = Boolean(item.calendar_requested);
    $("#detailOperation").value = item.operation || "propose";
    $("#detailResource").value = item.resource || "";
    $("#detailTarget").value = item.target || "";
    const actionError = $("#detailActionError");
    actionError.textContent = item.action_error || "";
    actionError.hidden = !item.action_error;
    const calendarError = $("#detailCalendarError");
    calendarError.textContent = item.calendar_error || "";
    calendarError.hidden = !item.calendar_error;
  }

  function renderAgenda() {
    const list = $("#agendaList");
    const items = state.items
      .filter((item) => item.scheduled_at && item.status !== "done")
      .sort((a, b) => new Date(a.scheduled_at) - new Date(b.scheduled_at));
    if (!items.length) {
      list.innerHTML = '<div class="empty-state"><strong>Aucun créneau planifié.</strong><span>Ouvre une carte, choisis une date et demande sa création dans l’agenda Mac.</span></div>';
      return;
    }
    list.innerHTML = items.map((item) => {
      const calendarLabel = item.calendar_status === "created" ? "Créé sur le Mac" : (item.calendar_status === "error" ? "À réessayer sur le Mac" : "En attente du Mac");
      return `<article class="agenda-row" data-open-id="${escapeHtml(item.id)}">
        <div class="agenda-date"><span>${escapeHtml(new Intl.DateTimeFormat("fr-BE", { weekday: "short" }).format(new Date(item.scheduled_at)))}</span><strong>${escapeHtml(new Intl.DateTimeFormat("fr-BE", { day: "2-digit", month: "short" }).format(new Date(item.scheduled_at)))}</strong></div>
        <div class="agenda-main"><p class="agenda-title">${escapeHtml(titleFor(item))}</p><p class="agenda-meta">${escapeHtml(new Intl.DateTimeFormat("fr-BE", { hour: "2-digit", minute: "2-digit" }).format(new Date(item.scheduled_at)))} · ${escapeHtml(item.assignee)} · ${escapeHtml(item.project)}</p></div>
        <div class="agenda-status" title="${escapeHtml(calendarLabel)}">${icon(item.calendar_status === "created" ? "validated" : item.calendar_status === "error" ? "close" : "calendar", "status-icon")}<span class="sr-only">${escapeHtml(calendarLabel)}</span></div>
      </article>`;
    }).join("");
  }

  function renderTracking() {
    const stats = $("#trackingStats");
    const execution = state.items.filter((item) => ["approved", "active"].includes(item.status));
    const delegated = execution.filter((item) => String(item.assignee || "Moi").trim().toLowerCase() !== "moi");
    const done = state.items.filter((item) => item.status === "done");
    const projects = new Map();
    const projectItems = state.items.filter((item) => item.item_type === "project" || item.resource === "project");
    const itemsForProjectGrouping = projectItems.length ? projectItems : state.items;
    itemsForProjectGrouping.forEach((item) => {
      const name = projectItems.length ? titleFor(item) : (item.project || "Sans projet");
      const group = projects.get(name) || { name, total: 0, open: 0, delegated: 0 };
      group.total += 1;
      if (item.status !== "done") group.open += 1;
      if (String(item.assignee || "Moi").trim().toLowerCase() !== "moi" && item.status !== "done") group.delegated += 1;
      projects.set(name, group);
    });
    stats.innerHTML = [
      ["validated", execution.length, "À exécuter"],
      ["agent", delegated.length, "Déléguées"],
      ["calendar", state.items.filter((item) => item.scheduled_at && item.status !== "done").length, "Planifiées"],
      ["archive", done.length, "Terminées"]
    ].map(([iconId, count, label]) => `<div class="tracking-stat">${icon(iconId, "tracking-stat-icon")}<strong>${count}</strong><span>${label}</span></div>`).join("");

    $("#executionCount").textContent = `${execution.length} carte${execution.length === 1 ? "" : "s"}`;
    $("#executionList").innerHTML = execution.length ? execution.map((item) => `<article class="tracking-row" data-open-id="${escapeHtml(item.id)}">
      ${statusIcon(item.status, "tracking-row-icon")}
      <div><p class="tracking-row-title">${escapeHtml(titleFor(item))}</p><p class="tracking-row-meta">${escapeHtml(typeLabels[item.item_type] || "Tâche")} · ${escapeHtml(item.assignee)}${item.scheduled_at ? ` · ${escapeHtml(formatDate(item.scheduled_at))}` : ""}</p></div>
      ${icon(item.assignee && item.assignee.toLowerCase() !== "moi" ? "agent" : "play", "tracking-row-action")}
    </article>`).join("") : '<div class="empty-state"><strong>Rien à exécuter.</strong><span>Valide une carte ou ajoute une nouvelle capture.</span></div>';

    const projectEntries = [...projects.values()].sort((a, b) => b.open - a.open || a.name.localeCompare(b.name));
    $("#projectsCount").textContent = `${projectEntries.length} projet${projectEntries.length === 1 ? "" : "s"}`;
    $("#projectList").innerHTML = projectEntries.length ? projectEntries.map((project) => `<article class="project-row">
      ${icon("folder", "project-row-icon")}
      <div><p class="project-row-title">${escapeHtml(project.name)}</p><p class="project-row-meta">${project.open} ouverte${project.open === 1 ? "" : "s"} · ${project.total} au total${project.delegated ? ` · ${project.delegated} déléguée${project.delegated === 1 ? "" : "s"}` : ""}</p></div>
    </article>`).join("") : '<div class="empty-state"><strong>Aucun projet encore.</strong><span>Le champ Projet relie les captures entre elles.</span></div>';
  }

  function renderAll() {
    setConnection();
    renderFocus();
    renderRecent();
    renderBoard();
    renderAgenda();
    renderTracking();
    renderDetail();
  }

  function renderFocus() {
    const openItems = state.items.filter((item) => item.status !== "done");
    const toProcess = openItems.filter((item) => ["inbox", "proposed", "approved"].includes(item.status));
    const scheduled = openItems
      .filter((item) => item.scheduled_at)
      .sort((a, b) => new Date(a.scheduled_at) - new Date(b.scheduled_at));
    const delegated = openItems.filter((item) => String(item.assignee || "Moi").trim().toLowerCase() !== "moi");
    const next = scheduled[0];

    $("#focusCount").textContent = String(toProcess.length);
    $("#scheduledCount").textContent = String(scheduled.length);
    $("#delegatedCount").textContent = String(delegated.length);
    $("#focusNext").textContent = next ? titleFor(next) : "Rien planifié";
    $("#focusNext").title = next ? `${titleFor(next)} · ${formatDate(next.scheduled_at)}` : "Rien planifié";
  }

  function setupViews() {
    const switchView = (viewId) => {
      document.querySelectorAll(".view-panel").forEach((panel) => { panel.hidden = panel.id !== viewId; });
      document.querySelectorAll("[data-view]").forEach((button) => {
        if (button.classList.contains("action-tile") || button.classList.contains("bottom-nav-button") || button.classList.contains("bottom-nav-plus")) {
          button.classList.toggle("active", button.dataset.view === viewId);
        }
      });
      if (["kanbanView", "agendaView", "trackingView"].includes(viewId)) pullRemote({ quiet: true });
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
        instructions: $("#detailInstructions").value.trim(),
        item_type: $("#detailType").value,
        project: $("#detailProject").value.trim() || "Banana Navy",
        assignee: $("#detailAssignee").value.trim() || "Moi",
        priority: $("#detailPriority").value,
        due_at: fromDateTimeInput($("#detailDue").value),
        scheduled_at: fromDateTimeInput($("#detailScheduled").value),
        duration_minutes: cleanDuration($("#detailDuration").value),
        calendar_requested: $("#detailCalendarRequested").checked,
        operation: $("#detailOperation").value,
        resource: $("#detailResource").value,
        target: $("#detailTarget").value.trim()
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
