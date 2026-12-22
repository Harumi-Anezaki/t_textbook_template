"""The lessons/ folder that holds the pages, and moving older textbooks into it."""

from __future__ import annotations

from pathlib import Path
import re
from urllib.parse import unquote

from page_numbers import get_pages_dir, list_page_files, list_pages

# Pages refer to these with ./assets/ and ./images/, so they move with the pages
MOVED_FOLDERS = ("assets", "images")
URL_RE = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"'#?]+)""", re.IGNORECASE)
NOT_RELATIVE_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|/)", re.IGNORECASE)


def check_page_folder(target_dir: Path) -> None:
    """Stop with a hint when the pages still sit next to index.html."""
    root_pages = list_page_files(target_dir)
    if root_pages and not list_pages(target_dir):
        raise ValueError(
            f"Pages must be in {get_pages_dir(target_dir)}, but {len(root_pages)} pages are directly in "
            f"{target_dir}.\nMove them with their assets/ and images/ folders by adding --move-pages."
        )


def find_broken_links(target_dir: Path, filenames: list[str]) -> list[str]:
    """Links that worked before the move: the file they point to stayed next to index.html."""
    pages_dir = get_pages_dir(target_dir)
    broken = []
    for filename in filenames:
        text = (pages_dir / filename).read_text(encoding="utf-8", errors="replace")
        for value in sorted(set(URL_RE.findall(text))):
            path = unquote(value.strip())
            if not path or NOT_RELATIVE_RE.match(path):
                continue
            if not (pages_dir / path).exists() and (target_dir / path).exists():
                broken.append(f"{filename}: {value}")
    return broken


def move_pages_into_folder(target_dir: Path) -> tuple[list[str], list[str]]:
    """Move the pages and the folders they use into lessons/. Undo everything if any move fails.

    Returns the moved names and the links that no longer reach their file.
    """
    pages = [filename for _, filename in list_page_files(target_dir)]
    if not pages:
        raise ValueError(f"--move-pages: no NN_title.html pages are directly in {target_dir}.")
    pages_dir = get_pages_dir(target_dir)
    names = pages + [name for name in MOVED_FOLDERS if (target_dir / name).exists()]
    taken = [name for name in names if (pages_dir / name).exists()]
    if taken:
        raise ValueError(f"--move-pages: {pages_dir} already has {', '.join(taken)}.")

    created = not pages_dir.exists()
    pages_dir.mkdir(exist_ok=True)
    moved: list[str] = []
    try:
        for name in names:
            (target_dir / name).rename(pages_dir / name)
            moved.append(name)
    except Exception:
        for name in reversed(moved):
            (pages_dir / name).rename(target_dir / name)
        if created:
            pages_dir.rmdir()
        raise
    return names, find_broken_links(target_dir, pages)
