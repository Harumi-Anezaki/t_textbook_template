"""Page number rules (NN-NN_name.html) and renumbering of finished textbooks."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Callable
from urllib.parse import quote, unquote

from annotation_data import (
    PUBLIC_FILE_NAME,
    STUDY_FILE_NAME,
    parse_annotation_data,
    remap_page_ids,
    replace_annotation_data,
)

FILENAME_RE = re.compile(r"^(\d{2}(?:-\d{2})*)_(.+)\.html$")
NUMBER_RE = re.compile(r"^\d{2}(?:-\d{2})*$")
LINK_RE = re.compile(r"""(\b(?:href|src)\s*=\s*)(["'])([^"'#?]+)""", re.IGNORECASE)
# The pages sit one level below index.html and study.html
PAGES_DIR_NAME = "lessons"


# === Rules ===
def get_pages_dir(target_dir: Path) -> Path:
    return target_dir / PAGES_DIR_NAME


def list_page_files(folder: Path) -> list[tuple[str, str]]:
    """Return (number, filename) of every page file directly in the folder."""
    if not folder.is_dir():
        return []
    pages = []
    for entry in sorted(folder.iterdir(), key=lambda path: path.name):
        match = FILENAME_RE.match(entry.name)
        if entry.is_file() and match:
            pages.append((match.group(1), entry.name))
    return pages


def list_pages(target_dir: Path) -> list[tuple[str, str]]:
    """Return (number, filename) of every textbook page in lessons/."""
    return list_page_files(get_pages_dir(target_dir))


def check_duplicates(pages: list[tuple[str, str]]) -> None:
    seen: dict[str, str] = {}
    for number, filename in pages:
        if number in seen:
            raise ValueError(f"Duplicate numeric prefix '{number}' for '{seen[number]}' and '{filename}'.")
        seen[number] = filename


def check_parents(pages: list[tuple[str, str]], target_dir: Path) -> None:
    existing = {number for number, _ in pages}
    missing: dict[str, str] = {}
    for number, filename in pages:
        parts = number.split("-")
        for depth in range(1, len(parts)):
            parent = "-".join(parts[:depth])
            if parent not in existing:
                missing.setdefault(parent, filename)
    if missing:
        details = "\n".join(
            f"  {parent}_<name>.html (parent of {child})" for parent, child in sorted(missing.items())
        )
        raise ValueError(
            f"Missing parent pages. Create these files in {target_dir}:\n{details}\n"
            "To preview an unfinished textbook with placeholders, add --allow-missing-parents."
        )


# === Renumbering ===
def parse_renumber_rules(raw_rules: list[str]) -> dict[str, str]:
    rules: dict[str, str] = {}
    for raw in raw_rules:
        old, separator, new = raw.partition("=")
        if not separator or not NUMBER_RE.match(old) or not NUMBER_RE.match(new):
            raise ValueError(f"Invalid --renumber '{raw}'. Use OLD=NEW, for example 02=03 or 02-01=02-02.")
        if old in rules:
            raise ValueError(f"--renumber has more than one rule for '{old}'.")
        rules[old] = new
    return rules


def renumber(number: str, rules: dict[str, str]) -> str:
    """Apply the most specific rule. All rules act at once, so 02=03 and 03=02 swap chapters."""
    parts = number.split("-")
    for depth in range(len(parts), 0, -1):
        prefix = "-".join(parts[:depth])
        if prefix in rules:
            return "-".join([rules[prefix], *parts[depth:]])
    return number


def update_links(html_text: str, renamed: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        value = match.group(3)
        prefix = "./" if value.startswith("./") else ""
        name = value[len(prefix):]
        new_name = renamed.get(unquote(name))
        if new_name is None:
            return match.group(0)
        return match.group(1) + match.group(2) + prefix + (quote(new_name) if "%" in name else new_name)

    return LINK_RE.sub(replace, html_text)


def renumber_pages(target_dir: Path, rules: dict[str, str], allow_missing_parents: bool = False) -> dict[str, str]:
    """Rename pages and update links and notes together. Undo everything if any step fails."""
    pages_dir = get_pages_dir(target_dir)
    pages = list_pages(target_dir)
    for old in rules:
        if not any(number == old or number.startswith(f"{old}-") for number, _ in pages):
            raise ValueError(f"--renumber: no page starts with '{old}'.")
    planned = [
        (renumber(number, rules), renumber(number, rules) + filename[len(number):]) for number, filename in pages
    ]
    check_duplicates(planned)
    if not allow_missing_parents:
        check_parents(planned, pages_dir)
    renamed = {old: new for (_, old), (_, new) in zip(pages, planned) if old != new}

    # index.html holds notes only in a textbook last built before the two copies were split
    new_viewers: list[tuple[Path, bytes]] = []
    for name in (STUDY_FILE_NAME, PUBLIC_FILE_NAME):
        viewer_path = target_dir / name
        if viewer_path.is_file():
            viewer_html = viewer_path.read_bytes().decode("utf-8")
            data = remap_page_ids(
                parse_annotation_data(viewer_html),
                lambda node_id: "node-" + renumber(node_id.removeprefix("node-"), rules),
            )
            new_viewers.append((viewer_path, replace_annotation_data(viewer_html, data).encode("utf-8")))

    undo: list[Callable[[], object]] = []

    def move(source: Path, destination: Path) -> None:
        source.rename(destination)
        undo.append(lambda: destination.rename(source))

    def rewrite(path: Path, content: bytes) -> None:
        original = path.read_bytes()
        if content != original:
            undo.append(lambda: path.write_bytes(original))
            path.write_bytes(content)

    try:
        # Temporary names first, because a new name may still be taken by another page
        for old in renamed:
            move(pages_dir / old, pages_dir / f"{old}.renumbering")
        for old, new in renamed.items():
            move(pages_dir / f"{old}.renumbering", pages_dir / new)
        for _, filename in planned:
            path = pages_dir / filename
            rewrite(path, update_links(path.read_bytes().decode("utf-8"), renamed).encode("utf-8"))
        for viewer_path, content in new_viewers:
            rewrite(viewer_path, content)
    except Exception:
        for step in reversed(undo):
            step()
        raise
    return renamed
