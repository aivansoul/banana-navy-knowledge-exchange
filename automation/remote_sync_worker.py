#!/usr/bin/env python3
"""Synchronise the mobile Knowledge exchange with Obsidian and Calendar.

The Mac only makes outbound requests. The phone can therefore enqueue ideas
while the Mac is off, and this worker processes them when the Mac is back on.
Approved requests are dispatched into the Obsidian vault; calendar requests are
created locally in Calendar.app when a date and time have been supplied.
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

try:
    from obsidian_actions import apply_request, encode_instructions, metadata_for_item, title_for
except ModuleNotFoundError:  # Allows importing the worker from the repository root in tests.
    from automation.obsidian_actions import apply_request, encode_instructions, metadata_for_item, title_for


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
    parser.add_argument("--skip-triage", action="store_true", help="Import new captures without launching local triage")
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
        elif key in {"order", "select", "limit"}:
            output.append((key, value))
    if method == "POST":
        output.append(("on_conflict", "workspace_id,client_id"))
    query = urllib.parse.urlencode(output)
    return f"{api_root(base_url)}/{table}" + (f"?{query}" if query else "")


def api_request(
    base_url: str,
    token: str,
    path: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    api_key: str = "",
    table: str = DEFAULT_API_TABLE,
) -> Any:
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
    return re.sub(r"<!--.*?-->", "", value).strip()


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


def fetch_status_items(args: argparse.Namespace, base_url: str) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for status in ("queued", "approved", "active"):
        payload = api_request(
            base_url,
            args.token,
            f"/ideas?status={status}&workspace_id={urllib.parse.quote(args.workspace)}",
            api_key=args.api_key,
            table=args.table,
        )
        for item in response_items(payload):
            remote_id = item_id(item)
            if remote_id:
                by_id[remote_id] = item
    return list(by_id.values())


def patch_remote(args: argparse.Namespace, base_url: str, item: dict[str, Any], payload: dict[str, Any]) -> bool:
    remote_id = item_id(item)
    if not remote_id:
        return False
    try:
        api_request(
            base_url,
            args.token,
            f"/ideas/{urllib.parse.quote(remote_id)}",
            method="PATCH",
            payload={"workspace_id": args.workspace, **payload},
            api_key=args.api_key,
            table=args.table,
        )
        return True
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        print(f"WARN: could not update remote item {remote_id}: {exc}", file=sys.stderr)
        return False


def metadata_patch(item: dict[str, Any], changes: dict[str, Any]) -> str:
    metadata = metadata_for_item(item)
    metadata.update(changes)
    return encode_instructions(item.get("instructions"), metadata)


def local_datetime(value: Any) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.datetime.now().astimezone().tzinfo)
    return parsed.astimezone()


CALENDAR_SCRIPT = r'''
on run argv
    set eventTitle to item 1 of argv
    set calendarName to item 2 of argv
    set eventNotes to item 3 of argv
    set eventMarker to item 4 of argv
    set startYear to (item 5 of argv) as integer
    set startMonth to (item 6 of argv) as integer
    set startDay to (item 7 of argv) as integer
    set startHour to (item 8 of argv) as integer
    set startMinute to (item 9 of argv) as integer
    set durationSeconds to (item 10 of argv) as integer

    set startDate to current date
    set year of startDate to startYear
    set month of startDate to startMonth
    set day of startDate to startDay
    set hours of startDate to startHour
    set minutes of startDate to startMinute
    set seconds of startDate to 0
    set endDate to startDate + durationSeconds

    tell application "Calendar"
        if not (exists calendar calendarName) then
            make new calendar with properties {name:calendarName}
        end if
        tell calendar calendarName
            set matchingEvents to every event whose description contains eventMarker
            if (count of matchingEvents) > 0 then return uid of item 1 of matchingEvents
            set newEvent to make new event with properties {summary:eventTitle, start date:startDate, end date:endDate, description:eventNotes & return & return & eventMarker}
            return uid of newEvent
        end tell
    end tell
end run
'''


def create_calendar_event(item: dict[str, Any], metadata: dict[str, Any], obsidian_path: str = "") -> dict[str, Any]:
    if not bool(metadata.get("calendar_requested")):
        return {"status": "skipped", "message": "Agenda non demandée."}
    if metadata.get("calendar_event_id") and metadata.get("calendar_status") == "created":
        return {"status": "created", "event_id": str(metadata["calendar_event_id"]), "message": "Événement déjà créé."}
    start = local_datetime(metadata.get("scheduled_at"))
    if start is None:
        return {
            "status": "error",
            "message": "Créneau manquant : choisis une date et une heure dans l’application mobile.",
        }
    duration = int(metadata.get("duration_minutes") or 30)
    duration = max(5, min(duration, 1440))
    remote_id = str(item.get("id") or item.get("remote_id") or "unknown")
    notes = item_text(item)
    if obsidian_path:
        notes += f"\n\nObsidian : {obsidian_path}"
    args = [
        title_for(item),
        str(metadata.get("calendar_name") or "Banana Navy"),
        notes,
        f"banana-navy-knowledge-exchange:{remote_id}",
        str(start.year),
        str(start.month),
        str(start.day),
        str(start.hour),
        str(start.minute),
        str(duration * 60),
    ]
    try:
        completed = subprocess.run(
            ["/usr/bin/osascript", "-e", CALENDAR_SCRIPT, "--", *args],
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "error", "message": f"Calendar.app n’a pas pu être appelé : {exc}"}
    if completed.returncode != 0:
        error = (completed.stderr or completed.stdout or "Erreur AppleScript inconnue").strip()
        return {"status": "error", "message": error[:500]}
    event_id = (completed.stdout or "").strip()
    if not event_id:
        return {"status": "error", "message": "Calendar.app n’a pas renvoyé d’identifiant d’événement."}
    return {"status": "created", "event_id": event_id, "message": "Événement créé dans Calendar.app."}


def acknowledge_queue_item(args: argparse.Namespace, base_url: str, item: dict[str, Any], target: Path) -> bool:
    return patch_remote(
        args,
        base_url,
        item,
        {
            "status": "received_by_mac",
            "obsidian_path": str(target),
            "synced_at": now_iso(),
        },
    )


def import_queued(args: argparse.Namespace, base_url: str, vault: Path, item: dict[str, Any], imported: dict[str, Any]) -> bool:
    remote_id = item_id(item)
    text = item_text(item)
    if not remote_id or not text:
        return False
    target = inbox_path(vault)
    added = append_capture(target, text, remote_id)
    if added or remote_id not in imported:
        imported[remote_id] = {"imported_at": now_iso(), "obsidian_path": str(target)}
    if added:
        print(f"Imported remote idea {remote_id} into {target}.")
    if str(item.get("status")) == "queued":
        acknowledge_queue_item(args, base_url, item, target)
    return added


def process_approved_or_active(args: argparse.Namespace, base_url: str, vault: Path, item: dict[str, Any]) -> bool:
    status = str(item.get("status") or "")
    metadata = metadata_for_item(item)
    action_status = str(metadata.get("action_status") or "").lower()
    path = str(item.get("obsidian_path") or "")
    action_result: dict[str, Any] = {"status": "ok", "path": path, "message": "Action déjà traitée."}

    # Approved items without a dispatcher marker are the important case: this
    # is what the previous worker silently missed.
    if status == "approved" and action_status not in {"done", "ok", "created", "updated", "archived"}:
        action_result = apply_request(vault, item)
        result_metadata = dict(action_result.get("metadata") or metadata)
        result_metadata.update({
            "operation": action_result.get("operation"),
            "resource": action_result.get("resource"),
            "target": action_result.get("target") or result_metadata.get("target") or "",
            "action_status": "done" if action_result.get("status") == "ok" else str(action_result.get("status") or "error"),
            "action_error": "" if action_result.get("status") == "ok" else str(action_result.get("message") or "Erreur inconnue"),
            "processed_at": now_iso() if action_result.get("status") == "ok" else result_metadata.get("processed_at", ""),
        })
        if result_metadata.get("resource") in {"project", "task", "event", "decision"}:
            result_metadata["item_type"] = result_metadata["resource"]
        action_path = action_result.get("path")
        new_status = "active" if action_result.get("status") == "ok" else "approved"
        if action_result.get("operation") == "archive" and action_result.get("status") == "ok":
            new_status = "done"
        patch_remote(
            args,
            base_url,
            item,
            {
                "status": new_status,
                "instructions": encode_instructions(item.get("instructions"), result_metadata),
                "obsidian_path": str(action_path or path),
                "synced_at": now_iso(),
            },
        )
        item = {**item, "status": new_status, "instructions": encode_instructions(item.get("instructions"), result_metadata), "obsidian_path": str(action_path or path)}
        metadata = result_metadata
        print(f"Obsidian {metadata.get('action_status')}: {title_for(item)} → {action_path or 'cible à préciser'}")

    # Keep the presentation layer useful even when an older item was captured
    # as a generic task but the dispatcher has established it is a project.
    if metadata.get("resource") in {"project", "task", "event", "decision"} and metadata.get("item_type") != metadata.get("resource"):
        metadata = {**metadata, "item_type": metadata["resource"]}
        patch_remote(
            args,
            base_url,
            item,
            {
                "instructions": encode_instructions(item.get("instructions"), metadata),
                "obsidian_path": str(item.get("obsidian_path") or path),
                "synced_at": now_iso(),
            },
        )

    already_reported_missing_slot = (
        not metadata.get("scheduled_at")
        and str(metadata.get("calendar_status") or "") == "error"
        and bool(metadata.get("calendar_error"))
    )
    if bool(metadata.get("calendar_requested")) and str(metadata.get("calendar_status") or "") != "created" and not already_reported_missing_slot:
        calendar_result = create_calendar_event(item, metadata, str(item.get("obsidian_path") or ""))
        calendar_metadata = dict(metadata)
        calendar_metadata["calendar_status"] = calendar_result.get("status")
        calendar_metadata["calendar_error"] = "" if calendar_result.get("status") == "created" else str(calendar_result.get("message") or "")
        if calendar_result.get("event_id"):
            calendar_metadata["calendar_event_id"] = calendar_result["event_id"]
        if calendar_result.get("status") == "created":
            print(f"Calendar: {title_for(item)} — créé")
        else:
            print(f"Calendar: {title_for(item)} — {calendar_metadata['calendar_error']}", file=sys.stderr)
        patch_remote(
            args,
            base_url,
            item,
            {
                "instructions": encode_instructions(item.get("instructions"), calendar_metadata),
                "obsidian_path": str(item.get("obsidian_path") or path),
                "synced_at": now_iso(),
            },
        )
    return action_result.get("status") == "ok" or status == "active"


def sync_once(args: argparse.Namespace) -> int:
    base_url = api_root(args.api_url)
    if not base_url:
        print("INFO: remote sync disabled; KNOWLEDGE_EXCHANGE_API_URL is empty.")
        return 0
    vault = Path(args.vault).expanduser()
    state_file = state_path(vault)
    state = load_state(state_file)
    imported = state.setdefault("imported", {})
    try:
        remote_items = fetch_status_items(args, base_url)
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        print(f"WARN: remote queue unavailable: {exc}", file=sys.stderr)
        return 0

    new_items = 0
    handled = 0
    for item in remote_items:
        status = str(item.get("status") or "")
        try:
            if status == "queued":
                if import_queued(args, base_url, vault, item, imported):
                    new_items += 1
            elif status in {"approved", "active"}:
                if process_approved_or_active(args, base_url, vault, item):
                    handled += 1
        except (OSError, ValueError, UnicodeError) as exc:
            print(f"WARN: could not process {item_id(item)}: {exc}", file=sys.stderr)
    save_state(state_file, state)

    if new_items and not args.skip_triage:
        triage_code = run_local_triage(vault)
        if triage_code:
            return triage_code
    print(f"Remote sync complete: {new_items} new capture(s), {handled} approved/active item(s).")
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
