#!/usr/bin/env python3
"""Apply approved Knowledge exchange requests to an Obsidian vault.

The dispatcher deliberately keeps file operations conservative:

* create requests create a structured note without overwriting an existing note;
* update and append requests add a dated section, preserving the note history;
* delete/remove requests archive the exact note in ``99 - Archive`` instead of
  deleting it permanently;
* every path is resolved below the configured vault before it is touched.

The mobile app stores richer fields in a small base64 metadata marker when the
hosted table has not received the optional migration yet.  This module shares
that marker format with the web app and the remote sync worker.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import re
import shutil
from pathlib import Path
from typing import Any


METADATA_PATTERN = re.compile(r"<!--\s*banana-navy-meta:([A-Za-z0-9+/=]+)\s*-->")
OPERATIONS = {"propose", "create", "update", "append", "archive"}
RESOURCES = {"project", "note", "info", "task", "event", "decision", "topic", "tool"}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def decode_metadata(value: str | None) -> dict[str, Any]:
    match = METADATA_PATTERN.search(str(value or ""))
    if not match:
        return {}
    try:
        decoded = base64.b64decode(match.group(1), validate=True).decode("utf-8")
        data = json.loads(decoded)
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def visible_instructions(value: str | None) -> str:
    return METADATA_PATTERN.sub("", str(value or "")).strip()


def metadata_for_item(item: dict[str, Any]) -> dict[str, Any]:
    stored = decode_metadata(item.get("instructions") or item.get("user_instructions"))
    fields = (
        "item_type",
        "assignee",
        "priority",
        "due_at",
        "scheduled_at",
        "duration_minutes",
        "calendar_requested",
        "calendar_name",
        "calendar_event_id",
        "calendar_status",
        "calendar_error",
        "delegated_at",
        "completed_at",
        "destination",
        "operation",
        "resource",
        "target",
        "action_status",
        "action_error",
        "processed_at",
    )
    result = dict(stored)
    for field in fields:
        if field in item and item[field] not in (None, ""):
            result[field] = item[field]
    result.setdefault("item_type", item.get("kind") or "task")
    result.setdefault("assignee", "Moi")
    result.setdefault("priority", "normal")
    result.setdefault("calendar_name", "Banana Navy")
    result.setdefault("calendar_status", "not_requested")
    result.setdefault("calendar_error", "")
    result.setdefault("action_status", "")
    result.setdefault("action_error", "")
    return result


def encode_instructions(instructions: str | None, metadata: dict[str, Any]) -> str:
    clean = visible_instructions(instructions)
    marker_data = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))
    marker = base64.b64encode(marker_data.encode("utf-8")).decode("ascii")
    encoded = f"<!-- banana-navy-meta:{marker} -->"
    return f"{clean}\n{encoded}" if clean else encoded


def item_text(item: dict[str, Any]) -> str:
    value = item.get("raw_text") or item.get("source") or item.get("text") or item.get("title") or ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _clean_title(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip(" \t\r\n.,;:!?—-\"'")
    if not value:
        return "Demande sans titre"
    return value[0].upper() + value[1:]


def title_for(item: dict[str, Any]) -> str:
    explicit = str(item.get("title") or "").strip()
    if explicit:
        return _clean_title(explicit)
    text = item_text(item)
    # Keep the meaningful object of common spoken capture phrases.
    patterns = (
        r"(?:j['’]aimerais bien|je voudrais|je veux)\s+(?:créer|creer|développer|developper|concevoir|mettre en place)\s+(?:un|une|le|la|les|des)?\s*(.+)",
        r"(?:créer|creer|développer|developper|concevoir|mettre en place|ajouter)\s+(?:un|une|le|la|les|des)?\s*(.+)",
    )
    candidate = text
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            candidate = match.group(1)
            break
    candidate = re.sub(r"^(?:donc|alors)\s+", "", candidate, flags=re.IGNORECASE)
    return _clean_title(candidate[:150])


def _slug(value: str) -> str:
    normalized = value.lower().replace("œ", "oe").replace("æ", "ae")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized)
    normalized = re.sub(r"-+", "-", normalized).strip("-")
    return normalized[:90] or "demande-sans-titre"


def infer_operation(item: dict[str, Any], metadata: dict[str, Any]) -> str:
    explicit = str(metadata.get("operation") or item.get("operation") or "").strip().lower()
    if explicit in OPERATIONS and explicit != "propose":
        return explicit
    text = f"{item_text(item)} {visible_instructions(item.get('instructions'))}".lower()
    if re.search(r"\b(supprimer|supprime|effacer|efface|enlever|retirer|delete|remove)\b", text):
        return "archive"
    if re.search(r"(mettre\s+[àa]\s+jour|mise\s+[àa]\s+jour|modifier|modifie|update|changer|corriger)", text):
        return "update"
    if re.search(r"(ajouter\s+dans|ajoute\s+dans|compléter|completer|append)", text):
        return "append"
    # An approved request must land somewhere. Creating a structured note is
    # the safest default when the user has not selected a specific operation.
    return "create"


def infer_resource(item: dict[str, Any], metadata: dict[str, Any], operation: str) -> str:
    explicit = str(metadata.get("resource") or item.get("resource") or "").strip().lower()
    if explicit in RESOURCES:
        return explicit
    item_type = str(item.get("item_type") or metadata.get("item_type") or "").lower()
    text = f"{item_text(item)} {visible_instructions(item.get('instructions'))}".lower()
    if re.search(r"(outil|projet|gestion des stagiaires|application|plateforme|système|systeme)", text):
        return "project"
    if item_type in RESOURCES:
        return item_type
    if operation in {"update", "append", "archive"}:
        return "note"
    if item_type == "event":
        return "event"
    return "task"


def folder_for(resource: str) -> str:
    return {
        "project": "03 - Projects",
        "task": "03 - Projects",
        "event": "03 - Projects",
        "tool": "02 - Tools",
        "topic": "01 - Spheres",
        "decision": "05 - Decisions",
        "info": "04 - Exchange",
        "note": "04 - Exchange",
    }.get(resource, "04 - Exchange")


def _safe_path(vault: Path, candidate: str | Path) -> Path | None:
    raw = str(candidate or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw).expanduser()
        if path.is_absolute():
            resolved = path.resolve()
        else:
            resolved = (vault / path).resolve()
        root = vault.resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    if resolved.suffix.lower() != ".md":
        resolved = resolved.with_suffix(".md")
    return resolved


def _explicit_target(item: dict[str, Any], metadata: dict[str, Any]) -> str:
    return str(metadata.get("target") or item.get("target") or item.get("destination") or "").strip()


def find_exact_note(vault: Path, title: str) -> Path | None:
    wanted = _slug(Path(title).stem)
    matches: list[Path] = []
    for path in vault.rglob("*.md"):
        if any(part.startswith(".") for part in path.relative_to(vault).parts):
            continue
        if _slug(path.stem) == wanted:
            matches.append(path)
    return matches[0] if len(matches) == 1 else None


def resolve_target(vault: Path, item: dict[str, Any], metadata: dict[str, Any], resource: str, operation: str, title: str) -> Path | None:
    explicit = _explicit_target(item, metadata)
    if explicit:
        return _safe_path(vault, explicit)
    if operation in {"update", "append", "archive"}:
        existing = _safe_path(vault, str(item.get("obsidian_path") or ""))
        if existing and existing.exists():
            return existing
        return find_exact_note(vault, title)
    return _safe_path(vault, Path(folder_for(resource)) / f"{title}.md")


def _frontmatter(item: dict[str, Any], metadata: dict[str, Any], resource: str, title: str) -> str:
    remote_id = str(item.get("id") or item.get("remote_id") or "")
    project = str(item.get("project") or "Banana Navy")
    assignee = str(metadata.get("assignee") or "Moi")
    priority = str(metadata.get("priority") or "normal")
    created = str(item.get("created_at") or now_iso())
    return (
        "---\n"
        f"type: {resource}\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"project: {json.dumps(project, ensure_ascii=False)}\n"
        f"status: active\n"
        f"assignee: {json.dumps(assignee, ensure_ascii=False)}\n"
        f"priority: {priority}\n"
        "source: knowledge-exchange\n"
        f"remote_id: {remote_id}\n"
        f"created: {created}\n"
        "---\n\n"
    )


def _request_body(item: dict[str, Any]) -> str:
    text = item_text(item)
    instructions = visible_instructions(item.get("instructions"))
    body = f"## Demande reçue\n\n{text}\n"
    if instructions:
        body += f"\n## Consignes\n\n{instructions}\n"
    return body


def create_note(vault: Path, item: dict[str, Any], metadata: dict[str, Any], resource: str, title: str, target: Path) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    remote_id = str(item.get("id") or item.get("remote_id") or "")
    if target.exists():
        existing = target.read_text(encoding="utf-8")
        if remote_id and remote_id in existing:
            return {"status": "ok", "message": "La note existe déjà pour cette demande.", "path": target}
        section = f"\n\n## Nouvelle demande — {dt.date.today().isoformat()}\n\n{_request_body(item)}"
        target.write_text(existing.rstrip() + section + "\n", encoding="utf-8")
        return {"status": "ok", "message": "La note existante a reçu une nouvelle section.", "path": target}
    content = _frontmatter(item, metadata, resource, title) + f"# {title}\n\n" + _request_body(item)
    content += "\n## Prochaine étape\n\nÀ préciser lors de la prochaine revue.\n"
    target.write_text(content, encoding="utf-8")
    return {"status": "ok", "message": "Note structurée créée.", "path": target}


def append_to_note(item: dict[str, Any], target: Path) -> dict[str, Any]:
    if not target.exists():
        return {"status": "needs_target", "message": "La note cible n’existe pas.", "path": target}
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    section = f"\n\n## Ajout Knowledge exchange — {stamp}\n\n{_request_body(item)}"
    target.write_text(target.read_text(encoding="utf-8").rstrip() + section + "\n", encoding="utf-8")
    return {"status": "ok", "message": "Information ajoutée à la note cible.", "path": target}


def update_note(item: dict[str, Any], target: Path) -> dict[str, Any]:
    if not target.exists():
        return {"status": "needs_target", "message": "Indique la note Obsidian à mettre à jour.", "path": target}
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    section = f"\n\n## Mise à jour Knowledge exchange — {stamp}\n\n{_request_body(item)}"
    target.write_text(target.read_text(encoding="utf-8").rstrip() + section + "\n", encoding="utf-8")
    return {"status": "ok", "message": "Mise à jour ajoutée à la note cible.", "path": target}


def archive_note(vault: Path, target: Path) -> dict[str, Any]:
    if not target.exists():
        return {"status": "needs_target", "message": "Indique la note Obsidian à archiver.", "path": target}
    archive = vault / "99 - Archive"
    archive.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = archive / f"{stamp} - {target.stem}.md"
    counter = 2
    while destination.exists():
        destination = archive / f"{stamp} - {target.stem} ({counter}).md"
        counter += 1
    shutil.move(str(target), str(destination))
    audit = archive / "Knowledge exchange archive log.md"
    line = f"- {dt.datetime.now().isoformat(timespec='minutes')} — `{target}` → `{destination}`\n"
    with audit.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return {"status": "ok", "message": "Note archivée dans 99 - Archive.", "path": destination}


def apply_request(vault: Path, item: dict[str, Any]) -> dict[str, Any]:
    """Apply one approved item and return an auditable result."""

    vault = vault.expanduser().resolve()
    vault.mkdir(parents=True, exist_ok=True)
    metadata = metadata_for_item(item)
    operation = infer_operation(item, metadata)
    resource = infer_resource(item, metadata, operation)
    title = title_for(item)
    target = resolve_target(vault, item, metadata, resource, operation, title)
    if target is None:
        return {
            "status": "error",
            "message": "La cible demandée est invalide ou en dehors du vault Obsidian.",
            "operation": operation,
            "resource": resource,
            "target": _explicit_target(item, metadata),
            "metadata": metadata,
        }

    if operation == "create":
        result = create_note(vault, item, metadata, resource, title, target)
    elif operation == "append":
        result = append_to_note(item, target)
    elif operation == "update":
        result = update_note(item, target)
    elif operation == "archive":
        result = archive_note(vault, target)
    else:
        result = {"status": "error", "message": f"Opération non supportée: {operation}.", "path": target}

    result.update({
        "operation": operation,
        "resource": resource,
        "target": str(target),
        "metadata": metadata,
    })
    return result
