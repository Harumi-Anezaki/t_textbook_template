"""Read, back up, and rewrite the notes, page states and study records stored in study.html."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Callable

# Viewers are read as bytes. With many pasted images, a viewer read as text takes several times its size in memory
ANNOTATION_DATA_RE = re.compile(
    rb'<script\b[^>]*\bid\s*=\s*["\']annotation-data["\'][^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)
# The viewer keeps each pasted image in an element of its own, right after the notes
PASTED_IMAGE_RE = re.compile(rb'<template class="pasted-image"[^>]*><!--data:image/[^>]*--></template>')

# index.html is the public copy, built without notes; study.html is the personal copy that keeps them
PUBLIC_FILE_NAME = "index.html"
STUDY_FILE_NAME = "study.html"

BACKUP_DIR_NAME = "backups"
BACKUP_NAME_RE = re.compile(r"^(?:index|study)_\d{8}-\d{6}(?:-\d+)?\.html$")
# Kept for each of the two files
MAX_BACKUPS = 10
MAX_NOTE_TEXT = 40


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe_script_json(obj: Any) -> str:
    # "<!--" followed by "<script" would keep the closing script tag from being recognized
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "\\u003c!--")


# === Reading ===
def default_annotation_data() -> dict[str, Any]:
    return {"version": 1, "updatedAt": utc_now_iso(), "items": [], "pageStates": {}}


def parse_annotation_data(content: bytes) -> dict[str, Any]:
    """Return the stored notes, or raise ValueError when they cannot be read."""
    match = ANNOTATION_DATA_RE.search(content)
    if not match:
        raise ValueError("No #annotation-data script found")
    try:
        parsed = json.loads(match.group(1).decode("utf-8").replace("<\\/", "</"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Corrupt #annotation-data JSON ({exc})") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        raise ValueError("Invalid #annotation-data schema")

    updated_at = parsed.get("updatedAt")
    page_states = parsed.get("pageStates")
    data = {
        "version": 1,
        "updatedAt": updated_at if isinstance(updated_at, str) and updated_at.strip() else utc_now_iso(),
        "items": [item for item in parsed["items"] if isinstance(item, dict)],
        "pageStates": page_states if isinstance(page_states, dict) else {},
    }
    view = parsed.get("view")
    if isinstance(view, dict) and isinstance(view.get("nodeId"), str):
        # The place shown when the viewer saved the file, relative to a page
        data["view"] = view
    records = parsed.get("records")
    if isinstance(records, dict) and records:
        # Read marks, study time, quiz results and bookmarks, page by page
        data["records"] = records
    settings = parsed.get("settings")
    if isinstance(settings, dict) and settings:
        # Tool settings and the page being used when the viewer saved the file
        data["settings"] = settings
    images = PASTED_IMAGE_RE.findall(content)
    if isinstance(parsed.get("images"), dict):
        # Files saved while the images were still kept among the notes
        images += [
            f'<template class="pasted-image" id="{image_id}" data-preview=""><!--{data_url}--></template>'.encode()
            for image_id, data_url in parsed["images"].items()
        ]
    if images:
        # The elements as they are in the file. They are written after the notes and not among them
        data["images"] = images
    return data


def extract_existing_annotations(index_path: Path) -> dict[str, Any]:
    if not index_path.is_file():
        return default_annotation_data()
    try:
        return parse_annotation_data(index_path.read_bytes())
    except (OSError, ValueError) as exc:
        print(f"Warning: {exc} in existing {index_path}; resetting annotations.", file=sys.stderr)
        return default_annotation_data()


def has_notes(data: dict[str, Any]) -> bool:
    return bool(data["items"] or data["pageStates"] or data.get("records"))


def find_notes_file(target_dir: Path) -> Path:
    """study.html, or index.html in a textbook last built before the two copies were split."""
    study_path = target_dir / STUDY_FILE_NAME
    return study_path if study_path.is_file() else target_dir / PUBLIC_FILE_NAME


# === Backup ===
def list_backups(target_dir: Path, file_name: str | None = None) -> list[Path]:
    """Backups oldest first, of one file (index.html or study.html) or of both."""
    backup_dir = target_dir / BACKUP_DIR_NAME
    if not backup_dir.is_dir():
        return []
    prefix = f"{Path(file_name).stem}_" if file_name else ""
    found = [
        path
        for path in backup_dir.iterdir()
        if path.is_file() and BACKUP_NAME_RE.match(path.name) and path.name.startswith(prefix)
    ]
    # Both prefixes are 6 characters long, so the date and time follow at the same place
    return sorted(found, key=lambda path: (path.name[6:21], len(path.name), path.name))


def get_stored_content(index_path: Path) -> dict[str, Any] | bytes:
    """The notes, or the whole file when they cannot be read."""
    content = index_path.read_bytes()
    try:
        # The viewer and the build write the same notes with different spacing, so their texts cannot be compared
        data = parse_annotation_data(content)
    except ValueError:
        return content
    # The notes hold the ids of their images
    data.pop("images", None)
    return data


def back_up_notes(target_dir: Path, file_name: str) -> Path | None:
    """Copy index.html or study.html to backups/ unless it holds no notes or was already backed up."""
    source = target_dir / file_name
    if not source.is_file():
        return None
    stored = get_stored_content(source)
    # Unreadable notes are the ones that most need a copy
    if isinstance(stored, dict) and not has_notes(stored):
        return None

    backups = list_backups(target_dir, file_name)
    if backups and get_stored_content(backups[-1]) == stored:
        return None

    backup_dir = target_dir / BACKUP_DIR_NAME
    backup_dir.mkdir(exist_ok=True)
    stem = source.stem + datetime.now().strftime("_%Y%m%d-%H%M%S")
    backup_path = backup_dir / f"{stem}.html"
    suffix = 2
    while backup_path.exists():
        backup_path = backup_dir / f"{stem}-{suffix}.html"
        suffix += 1
    shutil.copy2(source, backup_path)
    for old in list_backups(target_dir, file_name)[:-MAX_BACKUPS]:
        old.unlink()
    return backup_path


# === Page References ===
def get_page_ids(item: dict[str, Any]) -> list[str]:
    """Node ids of every page that a note is attached to."""
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    ids = [item.get("anchorNodeId")]
    for key in ("start", "end"):
        endpoint = data.get(key)
        if isinstance(endpoint, dict) and endpoint.get("kind") == "node":
            ids.append(endpoint.get("id"))
    return list(dict.fromkeys(node_id for node_id in ids if isinstance(node_id, str) and node_id))


def get_record_page_ids(data: dict[str, Any]) -> list[str]:
    """Node ids that the study records refer to."""
    records = data.get("records") if isinstance(data.get("records"), dict) else {}
    ids: list[Any] = list(records.get("readPages") or []) if isinstance(records.get("readPages"), list) else []
    for key in ("studyTime", "quizResults"):
        if isinstance(records.get(key), dict):
            ids.extend(records[key])
    if isinstance(records.get("bookmarks"), list):
        ids.extend(mark.get("nodeId") for mark in records["bookmarks"] if isinstance(mark, dict))
    return list(dict.fromkeys(node_id for node_id in ids if isinstance(node_id, str) and node_id))


def _remap_records(records: dict[str, Any], remap: Callable[[str], str]) -> None:
    if isinstance(records.get("readPages"), list):
        records["readPages"] = sorted(remap(node_id) if isinstance(node_id, str) else node_id
                                      for node_id in records["readPages"])
    for key in ("studyTime", "quizResults"):
        if isinstance(records.get(key), dict):
            records[key] = {remap(node_id): value for node_id, value in records[key].items()}
    for mark in records.get("bookmarks") or []:
        if isinstance(mark, dict) and isinstance(mark.get("nodeId"), str):
            mark["nodeId"] = remap(mark["nodeId"])


def remap_page_ids(data: dict[str, Any], remap: Callable[[str], str]) -> dict[str, Any]:
    """Return a copy of the notes attached to the renumbered pages."""
    result = copy.deepcopy(data)
    for item in result["items"]:
        if isinstance(item.get("anchorNodeId"), str):
            item["anchorNodeId"] = remap(item["anchorNodeId"])
        item_data = item.get("data") if isinstance(item.get("data"), dict) else {}
        for key in ("start", "end"):
            endpoint = item_data.get(key)
            if isinstance(endpoint, dict) and endpoint.get("kind") == "node" and endpoint.get("id"):
                endpoint["id"] = remap(endpoint["id"])
    result["pageStates"] = {remap(node_id): state for node_id, state in result["pageStates"].items()}
    if "view" in result:
        result["view"]["nodeId"] = remap(result["view"]["nodeId"])
    if "records" in result:
        _remap_records(result["records"], remap)
    if isinstance(result.get("settings", {}).get("interactNodeId"), str):
        result["settings"]["interactNodeId"] = remap(result["settings"]["interactNodeId"])
    # Newer than any browser autosave, which still refers to the old numbers
    result["updatedAt"] = utc_now_iso()
    return result


# === Writing ===
def render_annotation_data(data: dict[str, Any]) -> list[bytes]:
    """What a viewer holds of the notes, in pieces: the script with the notes, and the pasted images."""
    notes = safe_script_json({key: value for key, value in data.items() if key != "images"})
    script = f'<script id="annotation-data" type="application/json">\n{notes}\n</script>'
    return [script.encode("utf-8"), *data.get("images", [])]


def replace_annotation_data(content: bytes, data: dict[str, Any]) -> bytes:
    """The viewer with other notes, and with the images that belong to them."""
    content = PASTED_IMAGE_RE.sub(b"", content)
    match = ANNOTATION_DATA_RE.search(content)
    return b"".join([content[:match.start()], *render_annotation_data(data), content[match.end():]])


# === Reporting ===
def describe_note(item: dict[str, Any]) -> str:
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    texts = [str(data[key]) for key in ("title", "text", "label") if data.get(key)]
    text = " / ".join(" ".join(value.split()) for value in texts)
    if len(text) > MAX_NOTE_TEXT:
        text = text[:MAX_NOTE_TEXT] + "..."
    position = ""
    if item.get("anchorNodeId"):
        position = f" at ({round(item.get('dx') or 0)}, {round(item.get('dy') or 0)})"
    return f"{item.get('type', 'note')}{position}" + (f": {text}" if text else "")


def describe_records(data: dict[str, Any]) -> dict[str, list[str]]:
    """Study records as text, page by page."""
    records = data.get("records") if isinstance(data.get("records"), dict) else {}
    by_page: dict[str, list[str]] = {}
    for node_id in records.get("readPages") or []:
        by_page.setdefault(str(node_id), []).append("read")
    for node_id, seconds in (records.get("studyTime") or {}).items():
        if isinstance(seconds, (int, float)) and seconds > 0:
            by_page.setdefault(node_id, []).append(f"study time: {round(seconds / 60)} min")
    for node_id, result in (records.get("quizResults") or {}).items():
        if isinstance(result, dict):
            by_page.setdefault(node_id, []).append(
                f"quiz: {result.get('correct', 0)} correct of {result.get('answered', 0)} answered"
            )
    for mark in records.get("bookmarks") or []:
        if isinstance(mark, dict):
            by_page.setdefault(str(mark.get("nodeId", "")), []).append(f"bookmark: {mark.get('name', '')}")
    return by_page


def describe_all_notes(data: dict[str, Any], filenames: dict[str, str]) -> list[str]:
    """List notes, saved page states and study records page by page. Positions are px from the page's top left."""
    by_page: dict[str, list[str]] = {}
    for item in data["items"]:
        for node_id in get_page_ids(item) or [""]:
            by_page.setdefault(node_id, []).append(describe_note(item))
    for node_id, state in data["pageStates"].items():
        controls = state.get("controls") if isinstance(state, dict) else None
        details = list(controls) if isinstance(controls, dict) else []
        if isinstance(state, dict) and state.get("custom"):
            details.append("custom state")
        by_page.setdefault(node_id, []).append("page state: " + ", ".join(details))
    for node_id, texts in describe_records(data).items():
        by_page.setdefault(node_id, []).extend(texts)

    lines: list[str] = []
    for node_id in sorted(by_page):
        heading = filenames.get(node_id, f"{node_id} (page not found)") if node_id else "(not on a page)"
        lines.append(heading)
        lines.extend(f"  - {text}" for text in by_page[node_id])
    return lines


def find_lost_page_ids(data: dict[str, Any], node_ids: set[str]) -> list[str]:
    used = {node_id for item in data["items"] for node_id in get_page_ids(item)} | set(data["pageStates"])
    used |= set(get_record_page_ids(data))
    return sorted(used - node_ids)
