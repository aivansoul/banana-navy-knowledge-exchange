#!/usr/bin/env python3
"""Import remote Knowledge exchange captures into the local Obsidian Inbox.

The Mac only makes outbound requests. This means the phone can enqueue ideas
while the Mac is off, without opening a port or exposing the Obsidian vault.
The remote API is intentionally small and replaceable; see the architecture
note in docs/knowledge-exchange-architecture.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_VAULT = "/Users/svetlana/Documents/Obsidian Vault"
DEFAULT_API_URL = ""
DEFAULT_API_TABLE = "knowledge_exchange_ideas"
DEFAULT_INTERVAL = 30
START_MARKER = "<!-- TRIAGE_INPUT_START -->"
END_MARKER_RE = re.compile(r"<!--\s*TRIAGE_INPUT_END\s*-->", re.IGNORECASE)
REMOTE_MARKER_RE = re.compile(r"<!--\s*remote:([^\s>]+)\s*-->", re.IGNORECASE)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", default=os.getenv("OBSIDIAN_VAULT_PATH", DEFAULT_VAULT))
    parser.add_argument("--api-url", default=os.getenv("KNOWLEDGE_EXCHANGE_API_URL", DEFAULT_API_URL))
    parser.add_argument("--token", default=os.getenv("KNOWLEDGE_EXCHANGE_API_TOKEN", ""))
    parser.add_argument("--api-key", default=os.getenv("KNOWLEDGE_EXCHANGE_API_KEY", ""))
    parser.add_argument("--table", default=os.getenv("KNOWLEDGE_EXCHANGE_API_TABLE", DEFAULT_API_TABLE))
    parser.add_argument("--workspace", default=os.getenv("KNOWLEDGE_EXCHANGE_WORKSPACE", "banana-navy"))
    parser.add_argument("--interval", type=int, default=int(os.getenv("KNOWLEDGE_EXCHANGE_INTERVAL", DEFAULT_INTERVAL)))
    parser.add_argument("--once", action="store_true", help="Run one poll and exit")
    parser.add_argument("--skip-triage", action="store_true", help="Import into Obsidian without launching local triage")
    return parser.parse_args()


def api_root(value: str) -> str:
    return value.strip().rstrip("/")


def is_supabase_rest(base_url: str) -> bool:
    return "/rest/v1" in api_root(base_url)


def supabase_url(base_url: str, path: str, table: str, method: str) -> str:
    parsed = urllib.parse.urlsplit(path)
    route = parsed.path.lstrip("/")
    params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    output: list[tuple[str, str]] = []
    if route.startswith("ideas/"):
        output.append(("id", f"eq.{urllib.parse.unquote(route.split('/', 1)[1])}"))
    for key, value in params:
        if key in {"workspace_id", "status"}:
            output.append((key, f"eq.{value}"))
        elif key in {"order", "select"}:
            output.append((key, value))
    if method == "POST":
        output.append(("on_conflict", "workspace_id,client_id"))
    query = urllib.parse.urlencode(output)
    return f"{api_root(base_url)}/{table}" + (f"?{query}" if query else "")


def api_request(base_url: str, token: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None, api_key: str = "", table: str = DEFAULT_API_TABLE) -> Any:
    if is_supabase_rest(base_url):
        url = supabase_url(base_url, path, table, method)
    else:
        url = f"{api_root(base_url)}/{path.lstrip('/')}"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if is_supabase_rest(base_url):
        key = api_key or token
        if key:
            headers["apikey"] = key
            headers["Authorization"] = f"Bearer {key}"
        headers["Prefer"] = "return=representation" if method == "PATCH" else "return=representation,resolution=merge-duplicates"
    elif token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url,
        headers=headers,
        method=method,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        body = response.read().decode("utf-8")
        return json.loads(body) if body else None


def response_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return [item for item in payload["items"] if isinstance(item, dict)]
    if isinstance(payload, dict) and isinstance(payload.get("item"), dict):
        return [payload["item"]]
    return []


def item_id(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("remote_id") or item.get("client_id") or "").strip()


def item_text(item: dict[str, Any]) -> str:
    value = item.get("raw_text") or item.get("source") or item.get("text") or item.get("title") or ""
    value = re.sub(r"\s+", " ", str(value)).strip()
    value = re.sub(r"<!--.*?-->", "", value).strip()
    return value


def load_state(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {"imported": {}}
    except (OSError, json.JSONDecodeError):
        return {"imported": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def inbox_path(vault: Path) -> Path:
    return vault / "07 - Inbox" / "Inbox.md"


def state_path(vault: Path) -> Path:
    return vault / "07 - Inbox" / ".remote-sync-state.json"


def remote_ids_in_markdown(markdown: str) -> set[str]:
    return {match.group(1) for match in REMOTE_MARKER_RE.finditer(markdown)}


def append_capture(path: Path, text: str, remote_id: str) -> bool:
    markdown = path.read_text(encoding="utf-8") if path.exists() else "---\ntype: inbox\n---\n\n# Inbox\n\n"
    if remote_id in remote_ids_in_markdown(markdown):
        return False
    line = f"- {text} <!-- remote:{remote_id} -->"
    if START_MARKER not in markdown:
        separator = "\n" if markdown.endswith("\n") else "\n\n"
        markdown = f"{markdown}{separator}{START_MARKER}\n{line}\n<!-- TRIAGE_INPUT_END -->\n"
    else:
        end_match = END_MARKER_RE.search(markdown)
        if not end_match:
            markdown = f"{markdown.rstrip()}\n{line}\n<!-- TRIAGE_INPUT_END -->\n"
        else:
            before = markdown[:end_match.start()]
            after = markdown[end_match.start():]
            if before and not before.endswith("\n"):
                before += "\n"
            markdown = f"{before}{line}\n{after}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    return True


def pending_triage_exists(vault: Path) -> bool:
    return (vault / "07 - Inbox" / ".triage-pending.json").exists()


def run_local_triage(vault: Path) -> int:
    if pending_triage_exists(vault):
        print("INFO: a triage proposal is waiting for approval; leaving new captures in Inbox.")
        return 0
    script = Path(__file__).with_name("triage_inbox.py")
    environment = os.environ.copy()
    environment.setdefault("OBSIDIAN_VAULT_PATH", str(vault))
    result = subprocess.run([sys.executable, str(script), "--vault", str(vault)], env=environment, check=False)
    return result.returncode


def sync_once(args: argparse.Namespace) -> int:
    base_url = api_root(args.api_url)
    if not base_url:
        print("INFO: remote sync disabled; KNOWLEDGE_EXCHANGE_API_URL is empty.")
        return 0
    vault = Path(args.vault).expanduser()
    target = inbox_path(vault)
    state_file = state_path(vault)
    state = load_state(state_file)
    imported = state.setdefault("imported", {})
    try:
        payload = api_request(
            base_url,
            args.token,
            f"/ideas?status=queued&workspace_id={urllib.parse.quote(args.workspace)}",
            api_key=args.api_key,
            table=args.table,
        )
        remote_items = response_items(payload)
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        print(f"WARN: remote queue unavailable: {exc}", file=sys.stderr)
        return 0

    new_items: list[tuple[str, dict[str, Any]]] = []
    for item in remote_items:
        remote_id = item_id(item)
        text = item_text(item)
        if not remote_id or not text or remote_id in imported:
            continue
        if append_capture(target, text, remote_id):
            imported[remote_id] = {"imported_at": now_iso(), "obsidian_path": str(target)}
            new_items.append((remote_id, item))
            try:
                api_request(
                    base_url,
                    args.token,
                    f"/ideas/{urllib.parse.quote(remote_id)}",
                    method="PATCH",
                    payload={
                        "workspace_id": args.workspace,
                        "status": "received_by_mac",
                        "obsidian_path": str(target),
                        "synced_at": now_iso(),
                    },
                    api_key=args.api_key,
                    table=args.table,
                )
            except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
                print(f"WARN: imported {remote_id}, but could not acknowledge it: {exc}", file=sys.stderr)
    save_state(state_file, state)

    if new_items:
        print(f"Imported {len(new_items)} remote idea(s) into {target}.")
        if not args.skip_triage:
            return run_local_triage(vault)
    else:
        print("No new remote ideas.")
    return 0


def main() -> int:
    args = parse_args()
    if args.once:
        return sync_once(args)
    while True:
        sync_once(args)
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
