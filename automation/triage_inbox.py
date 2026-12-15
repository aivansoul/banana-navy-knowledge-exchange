#!/usr/bin/env python3
"""Nightly, local-first triage of the Banana Navy Obsidian Inbox.

The script deliberately creates a review note instead of moving or deleting
Inbox content. It can therefore be scheduled safely while the classification
prompt is still being tuned.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_VAULT = "/workspace/obsidian-vault"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3.6:latest"


def env_bool(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in {"1", "true", "yes", "on"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", default=os.getenv("OBSIDIAN_VAULT_PATH", DEFAULT_VAULT))
    parser.add_argument("--date", default=os.getenv("TRIAGE_DATE"))
    parser.add_argument("--model", default=os.getenv("OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--dry-run", action="store_true", default=env_bool("TRIAGE_DRY_RUN"))
    return parser.parse_args()


def today(value: str | None) -> str:
    if value:
        return value
    return dt.datetime.now().astimezone().date().isoformat()


def extract_captures(markdown: str) -> list[str]:
    """Extract only the explicit capture zone, never the template/example text."""
    match = re.search(
        r"<!--\s*TRIAGE_INPUT_START\s*-->(.*?)<!--\s*TRIAGE_INPUT_END\s*-->",
        markdown,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return []

    lines = match.group(1).splitlines()
    captures: list[str] = []
    current: list[str] = []

    def flush() -> None:
        value = " ".join(current).strip()
        if value:
            captures.append(value)
        current.clear()

    for raw_line in lines:
        line = raw_line.strip()
        line = re.sub(r"<!--.*?-->", "", line).strip()
        if line.startswith(">"):
            line = line[1:].strip()
        if line.startswith("[!"):
            continue
        if re.match(r"^(?:[-*]\s*)?\[[xX]\]\s*", line):
            flush()
            continue
        if line.startswith(("- ", "* ")):
            flush()
            line = line[2:].strip()
        if not line:
            flush()
        else:
            current.append(line)
    flush()
    return captures


def normalize_source(source: str) -> str:
    return re.sub(r"\s+", " ", source).strip()


def source_id(source: str) -> str:
    return hashlib.sha256(normalize_source(source).encode("utf-8")).hexdigest()[:16]


def call_ollama(
    ollama_url: str,
    model: str,
    captures: list[str],
    run_date: str,
) -> tuple[list[dict[str, Any]], str]:
    route_map = {
        "topic": "01 - Spheres/ ou une nouvelle note sujet",
        "question": "04 - Exchange/Questions, bets & gaps.md",
        "experiment": "06 - Experiments/Experiment registry.md",
        "decision": "05 - Decisions/Decision log.md",
        "pattern": "04 - Exchange/Patterns library.md",
        "tool": "02 - Tools/Tool index.md",
        "project": "03 - Projects/Project index.md",
        "task": "03 - Projects/ ou action de projet",
    }
    prompt = f"""
Tu es « Navy Librarian », l'agent de tri du brain de travail Banana Navy.
Nous sommes le {run_date}. Tu reçois des captures brutes de l'Inbox Obsidian.
Ta mission est de les transformer en propositions de classement claires, sans
inventer de décision et sans supprimer la formulation originale.

Types autorisés : topic, question, experiment, decision, pattern, tool, project, task.
Destinations habituelles : {json.dumps(route_map, ensure_ascii=False)}

Règles :
- retourne un objet JSON valide, sans markdown et sans commentaire ;
- produis exactement un item par capture, dans le même ordre ;
- source doit reprendre la capture presque mot pour mot ;
- title est court et actionnable en français ou dans la langue de la capture ;
- summary reformule en une phrase durable ;
- next_action est le plus petit prochain pas, ou « À clarifier » si inconnu ;
- confidence est un nombre entre 0 et 1 ;
- si l'information est ambiguë, choisis topic ou question et baisse confidence ;
- ne présente jamais une hypothèse comme une décision prise.

Format exact :
{{
  "items": [
    {{
      "source": "...",
      "title": "...",
      "kind": "topic|question|experiment|decision|pattern|tool|project|task",
      "summary": "...",
      "sphere": "...",
      "project": "...",
      "tool": "...",
      "destination": "...",
      "next_action": "...",
      "confidence": 0.0,
      "tags": ["..."]
    }}
  ]
}}

Captures :
{json.dumps(captures, ensure_ascii=False, indent=2)}
""".strip()

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
        "messages": [
            {
                "role": "system",
                "content": "Tu es un conservateur de connaissances prudent et factuel.",
            },
            {"role": "user", "content": prompt},
        ],
    }
    request = urllib.request.Request(
        ollama_url.rstrip("/") + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            response_body = json.loads(response.read().decode("utf-8"))
        content = response_body.get("message", {}).get("content", "")
        parsed = parse_json_content(content)
        items = parsed.get("items", [])
        if not isinstance(items, list) or len(items) != len(captures):
            raise ValueError("Ollama returned an unexpected number of items")
        return [sanitize_item(item, source) for item, source in zip(items, captures)], "ollama"
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"WARN: Ollama unavailable or invalid response: {exc}", file=sys.stderr)
        return [fallback_item(source) for source in captures], "fallback"


def parse_json_content(content: str) -> dict[str, Any]:
    value = content.strip()
    fence = "\x60\x60\x60"
    value = re.sub(r"^" + fence + r"(?:json)?\s*|\s*" + fence + r"$", "", value, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", value, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def fallback_item(source: str) -> dict[str, Any]:
    title = source.rstrip(".!?").strip()
    if len(title) > 80:
        title = title[:77].rstrip() + "..."
    return {
        "source": source,
        "title": title or "Capture à clarifier",
        "kind": "topic",
        "summary": source,
        "sphere": "À clarifier",
        "project": "Banana Navy",
        "tool": "",
        "destination": "07 - Inbox/à valider",
        "next_action": "Clarifier l'objectif et le prochain petit pas",
        "confidence": 0.2,
        "tags": ["à-clarifier"],
    }


def sanitize_item(item: Any, source: str) -> dict[str, Any]:
    raw = item if isinstance(item, dict) else {}
    allowed_kinds = {"topic", "question", "experiment", "decision", "pattern", "tool", "project", "task"}
    kind = str(raw.get("kind", "topic")).strip().lower()
    if kind not in allowed_kinds:
        kind = "topic"
    confidence_raw = raw.get("confidence", 0.5)
    try:
        confidence = min(1.0, max(0.0, float(confidence_raw)))
    except (TypeError, ValueError):
        confidence = 0.5
    tags = raw.get("tags", [])
    if not isinstance(tags, list):
        tags = []
    return {
        "source": source,
        "title": str(raw.get("title") or source[:80]).strip(),
        "kind": kind,
        "summary": str(raw.get("summary") or source).strip(),
        "sphere": str(raw.get("sphere") or "À clarifier").strip(),
        "project": str(raw.get("project") or "Banana Navy").strip(),
        "tool": str(raw.get("tool") or "").strip(),
        "destination": str(raw.get("destination") or "07 - Inbox/à valider").strip(),
        "next_action": str(raw.get("next_action") or "À clarifier").strip(),
        "confidence": confidence,
        "tags": [str(tag).strip() for tag in tags if str(tag).strip()][:8],
    }


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {"processed": {}}
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {"processed": {}}
    except (OSError, json.JSONDecodeError):
        return {"processed": {}}


def render_report(
    run_date: str,
    source_path: Path,
    items: list[dict[str, Any]],
    agent: str,
    skipped: int,
) -> str:
    lines = [
        "---",
        "type: inbox-triage",
        "area: Banana Navy",
        "status: review",
        f"date: {run_date}",
        f"agent: {agent}",
        "---",
        "",
        f"# 🧭 Inbox triage — {run_date}",
        "",
        f"> Source : {source_path.name} · {len(items)} nouvelle(s) capture(s) · {skipped} déjà traitée(s)",
        "",
        "> [!warning] Validation humaine",
        "> Ces classements sont des propositions. L’Inbox originale reste intacte. Valide ou corrige chaque destination avant de créer une note permanente.",
        "",
    ]
    if not items:
        lines += ["## ✅ Rien de nouveau", "", "L’agent n’a trouvé aucune nouvelle capture depuis la dernière revue.", ""]
        return "\n".join(lines)

    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(item["kind"], []).append(item)
    kind_labels = {
        "topic": "🧠 Sujets",
        "question": "❓ Questions",
        "experiment": "🧪 Expériences",
        "decision": "⚖️ Décisions proposées",
        "pattern": "🧩 Patterns",
        "tool": "🛠️ Outils",
        "project": "🚀 Projets",
        "task": "✅ Actions",
    }
    for kind in ("topic", "question", "experiment", "decision", "pattern", "tool", "project", "task"):
        for item in groups.get(kind, []):
            lines += [
                f"## {kind_labels[kind]}",
                "",
                f"### {item['title']}",
                "",
                "- [ ] Valider le classement",
                f"- Capture originale : {item['source']}",
                f"- Résumé structuré : {item['summary']}",
                f"- Destination suggérée : {item['destination']}",
                f"- Sphère : {item['sphere']}",
                f"- Projet : {item['project']}",
                f"- Outil : {item['tool'] or '—'}",
                f"- Prochaine action : {item['next_action']}",
                f"- Confiance : {item['confidence']:.0%}",
                f"- Tags : {' '.join('#' + tag.replace(' ', '-') for tag in item['tags']) or '—'}",
                "",
            ]
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    run_date = today(args.date)
    vault = Path(args.vault).expanduser().resolve()
    inbox_path = vault / "07 - Inbox" / "Inbox.md"
    state_path = vault / "07 - Inbox" / ".triage-state.json"
    pending_path = vault / "07 - Inbox" / ".triage-pending.json"
    reports_dir = vault / "04 - Exchange" / "Session notes"
    report_path = reports_dir / f"{run_date} - Agent triage.md"

    if not inbox_path.exists():
        print(f"ERROR: Inbox not found: {inbox_path}", file=sys.stderr)
        return 2
    markdown = inbox_path.read_text(encoding="utf-8")
    captures = extract_captures(markdown)
    if pending_path.exists() and not args.dry_run:
        print(f"ERROR: approval pending; leave it for the macOS approval worker: {pending_path}", file=sys.stderr)
        return 3
    state = load_state(state_path)
    processed = state.setdefault("processed", {})
    fresh = [capture for capture in captures if source_id(capture) not in processed]
    skipped = len(captures) - len(fresh)
    print(f"Inbox captures={len(captures)} fresh={len(fresh)} skipped={skipped}")

    items: list[dict[str, Any]] = []
    agent = "none"
    if fresh:
        items, agent = call_ollama(args.ollama_url, args.model, fresh, run_date)

    report = render_report(run_date, inbox_path, items, agent, skipped)
    if args.dry_run:
        print("--- DRY RUN ---")
        print(report)
        return 0

    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    if fresh:
        pending_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "run_date": run_date,
                    "report_path": str(report_path),
                    "inbox_path": str(inbox_path),
                    "state_path": str(state_path),
                    "items": items,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"Approval pending: {pending_path}")
    print(f"Report written: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
