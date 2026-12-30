#!/usr/bin/env python3
"""Study Map Tool build script.

Scans the lessons/ folder of a textbook for hierarchical HTML files, deploys shared assets,
injects resize_notifier.js, measures and captures WebP thumbnails with
Playwright (incrementally cached via .build_cache.json), and bundles the self-contained
viewer twice: index.html, the public copy without notes, and study.html, which keeps the
notes (#annotation-data) of the previous study.html.
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import io
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

from annotation_data import (
    BACKUP_DIR_NAME,
    PUBLIC_FILE_NAME,
    STUDY_FILE_NAME,
    back_up_notes,
    default_annotation_data,
    describe_all_notes,
    extract_existing_annotations,
    find_lost_page_ids,
    find_notes_file,
    has_notes,
    render_annotation_data,
    safe_script_json,
    utc_now_iso,
)
from page_folder import check_page_folder, move_pages_into_folder
from page_text import count_quizzes, extract_page_text
from page_numbers import (
    FILENAME_RE,
    PAGES_DIR_NAME,
    check_duplicates,
    check_parents,
    get_pages_dir,
    list_pages,
    parse_renumber_rules,
    renumber_pages,
)

TITLE_RE = re.compile(r"<title\b[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
NOTIFIER_SCRIPT_RE = re.compile(
    r'<script\b[^>]*\bsrc\s*=\s*["\'](?:\./)?assets/resize_notifier\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
BODY_CLOSE_RE = re.compile(r"</body>", re.IGNORECASE)
# The template marks the public copy; study.html is the same viewer marked as one person's copy
PUBLIC_EDITION_ATTR = 'data-edition="public"'
STUDY_EDITION_ATTR = 'data-edition="study"'
STUDY_TITLE_MARK = "（自分用）"

# Width of the card of a page whose styles do not set --tm-page-width
PROBE_WIDTH = 960
PROBE_HEIGHT = 100
# Pages may load files from the web; one still loading after this long is measured as it is
PAGE_LOAD_TIMEOUT_MS = 30000
VIRTUAL_WIDTH = 280
VIRTUAL_HEIGHT = 84
CACHE_VERSION = 1

TOOL_DIR = Path(__file__).resolve().parent
VIEWER_SRC_DIR = TOOL_DIR / "viewer_src"
DEFAULT_COMMON_CSS = TOOL_DIR / "default_common.css"
RESIZE_NOTIFIER_JS = TOOL_DIR / "resize_notifier.js"


# === Page Helpers ===
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def extract_title(html_text: str, slug: str) -> str:
    fallback = slug.replace("_", " ").strip() or slug
    match = TITLE_RE.search(html_text)
    if not match:
        return fallback
    raw = html_lib.unescape(match.group(1))
    cleaned = re.sub(r"\s+", " ", raw).strip()
    return cleaned if cleaned else fallback


def inject_resize_notifier(html_text: str) -> tuple[str, bool]:
    if NOTIFIER_SCRIPT_RE.search(html_text):
        return html_text, False

    tag = '<script src="./assets/resize_notifier.js"></script>'
    matches = list(BODY_CLOSE_RE.finditer(html_text))
    if matches:
        last = matches[-1]
        prefix = html_text[: last.start()]
        suffix = html_text[last.start() :]
        if prefix and not prefix.endswith("\n"):
            insertion = f"\n{tag}\n"
        else:
            insertion = f"{tag}\n"
        return prefix + insertion + suffix, True

    separator = "" if (not html_text or html_text.endswith("\n")) else "\n"
    return f"{html_text}{separator}{tag}\n", True


# === Tree Scanning ===
def scan_and_build_tree(
    target_dir: Path, allow_missing_parents: bool = False
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    check_page_folder(target_dir)
    pages_dir = get_pages_dir(target_dir)
    pages = list_pages(target_dir)
    if not pages:
        raise ValueError(f"No matching textbook HTML files (NN_title.html) found in: {pages_dir}")
    check_duplicates(pages)
    if not allow_missing_parents:
        check_parents(pages, pages_dir)

    real_records: list[dict[str, Any]] = []
    for path_str, filename in pages:
        parts = path_str.split("-")
        real_records.append(
            {
                "id": f"node-{path_str}",
                "path": path_str,
                "parts": parts,
                "segments": [int(part) for part in parts],
                "slug": FILENAME_RE.match(filename).group(2),
                "filename": filename,
                "file_path": pages_dir / filename,
            }
        )

    nodes_by_id: dict[str, dict[str, Any]] = {}
    for rec in real_records:
        nodes_by_id[rec["id"]] = {
            "id": rec["id"],
            "path": rec["path"],
            "segments": rec["segments"],
            "title": rec["slug"].replace("_", " ").strip() or rec["slug"],
            "file": f"./{PAGES_DIR_NAME}/{rec['filename']}",
            "thumbnail": f"./thumbnails/{rec['id']}.webp",
            "isVirtual": False,
            "depth": len(rec["segments"]) - 1,
            "parentId": f"node-{'-'.join(rec['parts'][:-1])}" if len(rec["parts"]) > 1 else None,
            "childrenIds": [],
            "width": PROBE_WIDTH,
            "height": PROBE_HEIGHT,
            "_filename": rec["filename"],
            "_file_path": rec["file_path"],
            "_slug": rec["slug"],
            "_parts": rec["parts"],
        }

    # Synthesize missing ancestor virtual nodes (only reached with --allow-missing-parents)
    for rec in real_records:
        parts = rec["parts"]
        for k in range(1, len(parts)):
            prefix_parts = parts[:k]
            prefix_str = "-".join(prefix_parts)
            virtual_id = f"node-{prefix_str}"
            if virtual_id not in nodes_by_id:
                nodes_by_id[virtual_id] = {
                    "id": virtual_id,
                    "path": prefix_str,
                    "segments": [int(p) for p in prefix_parts],
                    "title": f"Section {prefix_str}",
                    "file": None,
                    "thumbnail": None,
                    "isVirtual": True,
                    "depth": len(prefix_parts) - 1,
                    "parentId": f"node-{'-'.join(prefix_parts[:-1])}" if k > 1 else None,
                    "childrenIds": [],
                    "width": VIRTUAL_WIDTH,
                    "height": VIRTUAL_HEIGHT,
                }

    sorted_ids = sorted(
        nodes_by_id.keys(),
        key=lambda nid: tuple(nodes_by_id[nid]["segments"]),
    )
    sorted_nodes: dict[str, dict[str, Any]] = {}
    root_ids: list[str] = []

    for nid in sorted_ids:
        node = nodes_by_id[nid]
        sorted_nodes[nid] = node
        parent_id = node["parentId"]
        if parent_id is None:
            root_ids.append(nid)
        else:
            nodes_by_id[parent_id]["childrenIds"].append(nid)

    return sorted_nodes, root_ids


# === Shared Assets ===
def deploy_shared_assets(target_dir: Path) -> tuple[str, str]:
    assets_dir = get_pages_dir(target_dir) / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    common_css_dest = assets_dir / "common.css"
    if not common_css_dest.exists():
        shutil.copyfile(DEFAULT_COMMON_CSS, common_css_dest)

    notifier_dest = assets_dir / "resize_notifier.js"
    shutil.copyfile(RESIZE_NOTIFIER_JS, notifier_dest)

    return sha256_file(common_css_dest), sha256_file(notifier_dest)


# === Build Cache ===
def load_cache(cache_path: Path) -> dict[str, Any]:
    if not cache_path.exists():
        return {"version": CACHE_VERSION, "sharedHashes": {}, "pages": {}}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"version": CACHE_VERSION, "sharedHashes": {}, "pages": {}}
        pages = data.get("pages")
        shared = data.get("sharedHashes")
        return {
            "version": CACHE_VERSION,
            "sharedHashes": shared if isinstance(shared, dict) else {},
            "pages": pages if isinstance(pages, dict) else {},
        }
    except (OSError, json.JSONDecodeError):
        return {"version": CACHE_VERSION, "sharedHashes": {}, "pages": {}}


def is_cache_hit(
    filename: str,
    node_id: str,
    html_hash: str,
    target_dir: Path,
    cache: dict[str, Any],
    shared_hashes: dict[str, str],
    force: bool,
) -> dict[str, Any] | None:
    if force:
        return None
    if cache.get("sharedHashes") != shared_hashes:
        return None
    entry = cache.get("pages", {}).get(filename)
    if not isinstance(entry, dict):
        return None
    if entry.get("nodeId") != node_id or entry.get("htmlHash") != html_hash:
        return None
    width = entry.get("width")
    height = entry.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return None
    thumb_path = target_dir / "thumbnails" / f"{node_id}.webp"
    if not thumb_path.is_file() or thumb_path.stat().st_size == 0:
        return None
    return entry


# === Measuring & Thumbnails ===
def measure_and_capture_pages(
    miss_nodes: list[dict[str, Any]],
    target_dir: Path,
) -> dict[str, tuple[int, int]]:
    from PIL import Image
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright

    thumbs_dir = target_dir / "thumbnails"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, tuple[int, int]] = {}

    page_width_js = """
    () => {
      const probe = document.createElement("div");
      probe.style.cssText = "position: absolute; visibility: hidden; width: var(--tm-page-width, 0px)";
      document.documentElement.append(probe);
      const width = Math.ceil(probe.getBoundingClientRect().width);
      probe.remove();
      return width;
    }
    """

    measure_js = """
    () => {
      const body = document.body;
      const rect = body ? body.getBoundingClientRect() : { width: window.innerWidth, height: 100 };
      const style = body ? window.getComputedStyle(body) : null;
      const marginX = style ? (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0) : 0;
      const marginY = style ? (parseFloat(style.marginTop) || 0) + (parseFloat(style.marginBottom) || 0) : 0;
      return {
        width: Math.max(
          window.innerWidth,
          Math.ceil(rect.width + marginX),
          body ? body.scrollWidth : 0,
          document.documentElement.scrollWidth
        ),
        height: Math.max(
          100,
          Math.ceil(rect.height + marginY),
          body && document.compatMode === "CSS1Compat" ? body.scrollHeight + Math.ceil(marginY) : 0,
          Math.ceil(document.documentElement.getBoundingClientRect().height)
        )
      };
    }
    """

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            context = browser.new_context(
                viewport={"width": PROBE_WIDTH, "height": PROBE_HEIGHT},
                device_scale_factor=1,
            )
            try:
                page = context.new_page()
                for node in miss_nodes:
                    file_path: Path = node["_file_path"]
                    page.set_viewport_size({"width": PROBE_WIDTH, "height": PROBE_HEIGHT})
                    try:
                        page.goto(file_path.resolve().as_uri(), wait_until="networkidle", timeout=PAGE_LOAD_TIMEOUT_MS)
                    except PlaywrightTimeoutError:
                        # A file from the web that never finishes must not stop the whole build
                        print(
                            f"Warning: {file_path.name} was still loading after {PAGE_LOAD_TIMEOUT_MS // 1000} s; "
                            "measured it as it was",
                            file=sys.stderr,
                        )
                    page.wait_for_timeout(500)

                    page_width = int(page.evaluate(page_width_js)) or PROBE_WIDTH
                    if page_width != PROBE_WIDTH:
                        page.set_viewport_size({"width": page_width, "height": PROBE_HEIGHT})
                        page.wait_for_timeout(50)

                    measured = page.evaluate(measure_js)
                    width = max(page_width, int(measured["width"]))
                    height = max(PROBE_HEIGHT, int(measured["height"]))

                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(50)

                    png_bytes = page.screenshot(full_page=True, type="png")
                    thumb_path = thumbs_dir / f"{node['id']}.webp"
                    with Image.open(io.BytesIO(png_bytes)) as img:
                        img.convert("RGB").save(thumb_path, format="WEBP", quality=82, method=4)

                    results[node["id"]] = (width, height)
            finally:
                context.close()
        finally:
            browser.close()

    return results


def prune_orphan_thumbnails(target_dir: Path, valid_node_ids: set[str]) -> None:
    thumbs_dir = target_dir / "thumbnails"
    if not thumbs_dir.is_dir():
        return
    valid_names = {f"{nid}.webp" for nid in valid_node_ids}
    for entry in thumbs_dir.iterdir():
        if entry.is_file() and entry.name.startswith("node-") and entry.suffix.lower() == ".webp":
            if entry.name not in valid_names:
                entry.unlink()


# === Viewer Bundling ===
def render_viewer_html(tree_data: dict[str, Any]) -> str:
    """The public viewer, with the notes still to be filled in by write_viewer_html."""
    required_files = [
        "template.html",
        "style.css",
        "core_canvas.js",
        "layout_engine.js",
        "connector_geometry.js",
        "shape_outline.js",
        "rotation.js",
        "image_store.js",
        "image_view.js",
        "annotation_engine.js",
        "color_palette.js",
        "tool_panel.js",
        "note_order.js",
        "note_toolbar.js",
        "image_paste.js",
        "search_panel.js",
        "page_nav.js",
        "page_state.js",
        "study_record.js",
        "record_panel.js",
        "persistence.js",
    ]
    contents: dict[str, str] = {}
    for name in required_files:
        path = VIEWER_SRC_DIR / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing viewer source file: {path}")
        contents[name] = path.read_text(encoding="utf-8")

    style_block = f'<style id="study-map-style">\n{contents["style.css"]}\n</style>'
    tree_block = (
        '<script id="tree-data" type="application/json">\n'
        f"{safe_script_json(tree_data)}\n"
        "</script>"
    )
    js_joined = "\n".join(
        [
            contents["core_canvas.js"],
            contents["layout_engine.js"],
            contents["connector_geometry.js"],
            contents["shape_outline.js"],
            contents["rotation.js"],
            contents["image_store.js"],
            contents["image_view.js"],
            contents["annotation_engine.js"],
            contents["color_palette.js"],
            contents["tool_panel.js"],
            contents["note_order.js"],
            contents["note_toolbar.js"],
            contents["image_paste.js"],
            contents["search_panel.js"],
            contents["page_nav.js"],
            contents["page_state.js"],
            contents["study_record.js"],
            contents["record_panel.js"],
            contents["persistence.js"],
        ]
    )
    scripts_block = f'<script id="study-map-bundle">\n{js_joined}\n</script>'

    html_out = contents["template.html"]
    html_out = html_out.replace("<!-- STUDY_MAP_STYLE -->", style_block)
    html_out = html_out.replace("<!-- STUDY_MAP_TREE_DATA -->", tree_block)
    return html_out.replace("<!-- STUDY_MAP_SCRIPTS -->", scripts_block)


def to_study_edition(html_out: str) -> str:
    """Mark the viewer as one person's copy, also in the tab title."""
    html_out = html_out.replace(PUBLIC_EDITION_ATTR, STUDY_EDITION_ATTR, 1)
    return html_out.replace("</title>", STUDY_TITLE_MARK + "</title>", 1)


def write_viewer_html(out_path: Path, html_out: str, annotation_data: dict[str, Any]) -> None:
    before, after = html_out.encode("utf-8").split(b"<!-- STUDY_MAP_ANNOTATION_DATA -->", 1)
    with out_path.open("wb") as fh:
        fh.writelines([before, *render_annotation_data(annotation_data), after])


# === Notes ===
def back_up_viewers(target_dir: Path) -> None:
    for name in (STUDY_FILE_NAME, PUBLIC_FILE_NAME):
        backup_path = back_up_notes(target_dir, name)
        if backup_path is not None:
            print(f"Backed up the previous {name}: {backup_path}")


def collect_study_notes(target_dir: Path) -> dict[str, Any]:
    """The notes for study.html. Notes in index.html move there once, while there is no study.html yet."""
    study_path = target_dir / STUDY_FILE_NAME
    public_notes = extract_existing_annotations(target_dir / PUBLIC_FILE_NAME)
    if not study_path.is_file():
        if has_notes(public_notes):
            print(f"Moved the notes in {PUBLIC_FILE_NAME} into {STUDY_FILE_NAME}")
        return public_notes
    if has_notes(public_notes):
        print(
            f"Warning: {PUBLIC_FILE_NAME} held notes. It is the public copy and is built without them, "
            f"so they were not added to {STUDY_FILE_NAME}. A copy is in {BACKUP_DIR_NAME}/.",
            file=sys.stderr,
        )
    return extract_existing_annotations(study_path)


# === Build ===
def build_study_map(target_dir: Path, force: bool = False, allow_missing_parents: bool = False) -> Path:
    if not target_dir.exists() or not target_dir.is_dir():
        raise ValueError(f"Target directory does not exist or is not a directory: {target_dir}")

    nodes_by_id, root_ids = scan_and_build_tree(target_dir, allow_missing_parents)
    common_css_hash, notifier_js_hash = deploy_shared_assets(target_dir)
    shared_hashes = {
        "commonCss": common_css_hash,
        "resizeNotifierJs": notifier_js_hash,
    }

    cache_path = target_dir / ".build_cache.json"
    cache = load_cache(cache_path)
    new_pages_cache: dict[str, Any] = {}
    miss_nodes: list[dict[str, Any]] = []

    for nid, node in nodes_by_id.items():
        if node["isVirtual"]:
            continue

        file_path: Path = node["_file_path"]
        html_text = file_path.read_text(encoding="utf-8")
        updated_html, changed = inject_resize_notifier(html_text)
        if changed:
            with file_path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(updated_html)
            html_text = updated_html

        node["title"] = extract_title(html_text, node["_slug"])
        node["text"] = extract_page_text(html_text)
        node["quizCount"] = count_quizzes(html_text)
        html_hash = sha256_bytes(html_text.encode("utf-8"))
        node["_html_hash"] = html_hash

        hit = is_cache_hit(
            filename=node["_filename"],
            node_id=nid,
            html_hash=html_hash,
            target_dir=target_dir,
            cache=cache,
            shared_hashes=shared_hashes,
            force=force,
        )
        if hit is not None:
            node["width"] = hit["width"]
            node["height"] = hit["height"]
            new_pages_cache[node["_filename"]] = {
                "nodeId": nid,
                "htmlHash": html_hash,
                "width": hit["width"],
                "height": hit["height"],
                "title": node["title"],
                "thumbnail": node["thumbnail"],
            }
        else:
            miss_nodes.append(node)

    if miss_nodes:
        measured = measure_and_capture_pages(miss_nodes, target_dir)
        for node in miss_nodes:
            nid = node["id"]
            width, height = measured[nid]
            node["width"] = width
            node["height"] = height
            new_pages_cache[node["_filename"]] = {
                "nodeId": nid,
                "htmlHash": node["_html_hash"],
                "width": width,
                "height": height,
                "title": node["title"],
                "thumbnail": node["thumbnail"],
            }

    real_node_ids = {nid for nid, n in nodes_by_id.items() if not n["isVirtual"]}
    prune_orphan_thumbnails(target_dir, real_node_ids)

    updated_cache = {
        "version": CACHE_VERSION,
        "sharedHashes": shared_hashes,
        "pages": new_pages_cache,
    }
    with cache_path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(updated_cache, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    public_nodes: dict[str, dict[str, Any]] = {}
    for nid, node in nodes_by_id.items():
        public_nodes[nid] = {
            k: v for k, v in node.items() if not k.startswith("_")
        }

    tree_data = {
        "version": 1,
        "generatedAt": utc_now_iso(),
        "rootIds": root_ids,
        "nodes": public_nodes,
    }

    back_up_viewers(target_dir)
    annotation_data = collect_study_notes(target_dir)
    viewer_html = render_viewer_html(tree_data)
    out_path = target_dir / PUBLIC_FILE_NAME
    write_viewer_html(out_path, viewer_html, default_annotation_data())
    write_viewer_html(target_dir / STUDY_FILE_NAME, to_study_edition(viewer_html), annotation_data)
    print(
        f"Carried over {len(annotation_data['items'])} notes and "
        f"the state of {len(annotation_data['pageStates'])} pages"
        + (" and the study records" if annotation_data.get("records") else "")
        + f" into {STUDY_FILE_NAME}"
    )
    lost_ids = find_lost_page_ids(annotation_data, set(public_nodes))
    if lost_ids:
        print(f"Warning: Notes refer to pages that no longer exist: {', '.join(lost_ids)}", file=sys.stderr)
    return out_path


# === Command Line ===
def show_notes(target_dir: Path) -> None:
    check_page_folder(target_dir)
    filenames = {f"node-{number}": filename for number, filename in list_pages(target_dir)}
    lines = describe_all_notes(extract_existing_annotations(find_notes_file(target_dir)), filenames)
    print("\n".join(lines) if lines else "No notes, page states or study records are saved.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the single-file Study Map viewers index.html (public) and study.html (your notes)"
        " from a textbook folder."
    )
    parser.add_argument("target_dir", help="Path to the textbook directory")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore .build_cache.json and re-capture all thumbnails",
    )
    parser.add_argument(
        "--allow-missing-parents",
        action="store_true",
        help="Fill missing parent pages with placeholders instead of failing",
    )
    parser.add_argument(
        "--renumber",
        action="append",
        default=[],
        metavar="OLD=NEW",
        help="Before building, change a page number with its child pages, links, and notes (repeatable)",
    )
    parser.add_argument(
        "--move-pages",
        action="store_true",
        help=f"Before building, move pages kept next to index.html into {PAGES_DIR_NAME}/ with assets/ and images/",
    )
    parser.add_argument(
        "--show-notes",
        action="store_true",
        help=f"List the notes, page states and study records saved in {STUDY_FILE_NAME} by page, without building",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    target_dir = Path(args.target_dir)
    # Redirected output would otherwise use the system code page and garble note text
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        if args.show_notes:
            show_notes(target_dir)
            return 0
        if args.move_pages:
            moved, broken = move_pages_into_folder(target_dir)
            print(f"Moved into {PAGES_DIR_NAME}/: {', '.join(moved)}")
            if broken:
                print(
                    "Warning: These links point to files that stayed next to index.html:\n  " + "\n  ".join(broken),
                    file=sys.stderr,
                )
        if args.renumber:
            rules = parse_renumber_rules(args.renumber)
            back_up_viewers(target_dir)
            for old, new in renumber_pages(target_dir, rules, args.allow_missing_parents).items():
                print(f"Renamed: {old} -> {new}")
        out_path = build_study_map(target_dir, args.force, args.allow_missing_parents)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Built Study Map viewer: {out_path}")
    print(f"Your copy with notes and study records: {out_path.with_name(STUDY_FILE_NAME)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
