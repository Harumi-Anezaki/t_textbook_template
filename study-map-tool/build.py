#!/usr/bin/env python3
"""Study Map Tool build script.

Scans a textbook directory for hierarchical HTML files, deploys shared assets,
injects resize_notifier.js, measures and captures WebP thumbnails with
Playwright (incrementally cached via .build_cache.json), inherits existing
#annotation-data if present, and bundles a single self-contained index.html.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html as html_lib
import io
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

FILENAME_RE = re.compile(r"^(\d{2}(?:-\d{2})*)_(.+)\.html$")
TITLE_RE = re.compile(r"<title\b[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
NOTIFIER_SCRIPT_RE = re.compile(
    r'<script\b[^>]*\bsrc\s*=\s*["\'](?:\./)?assets/resize_notifier\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
BODY_CLOSE_RE = re.compile(r"</body>", re.IGNORECASE)
ANNOTATION_DATA_RE = re.compile(
    r'<script\b[^>]*\bid\s*=\s*["\']annotation-data["\'][^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)

PROBE_WIDTH = 960
PROBE_HEIGHT = 100
VIRTUAL_WIDTH = 280
VIRTUAL_HEIGHT = 84
CACHE_VERSION = 1

TOOL_DIR = Path(__file__).resolve().parent
VIEWER_SRC_DIR = TOOL_DIR / "viewer_src"
DEFAULT_COMMON_CSS = TOOL_DIR / "default_common.css"
RESIZE_NOTIFIER_JS = TOOL_DIR / "resize_notifier.js"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def safe_script_json(obj: Any) -> str:
    # "<!--" followed by "<script" would keep the closing script tag from being recognized
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "\\u003c!--")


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


def scan_and_build_tree(target_dir: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    real_records: list[dict[str, Any]] = []
    seen_ids: dict[str, str] = {}

    for entry in sorted(target_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file():
            continue
        if entry.name.lower() == "index.html":
            continue
        match = FILENAME_RE.match(entry.name)
        if not match:
            continue

        path_str = match.group(1)
        slug = match.group(2)
        node_id = f"node-{path_str}"
        if node_id in seen_ids:
            raise ValueError(
                f"Duplicate numeric prefix '{path_str}' for '{seen_ids[node_id]}' and '{entry.name}'."
            )
        seen_ids[node_id] = entry.name

        parts = path_str.split("-")
        segments = [int(part) for part in parts]
        real_records.append(
            {
                "id": node_id,
                "path": path_str,
                "parts": parts,
                "segments": segments,
                "slug": slug,
                "filename": entry.name,
                "file_path": entry,
            }
        )

    if not real_records:
        raise ValueError(
            f"No matching textbook HTML files (NN_title.html) found in: {target_dir}"
        )

    nodes_by_id: dict[str, dict[str, Any]] = {}
    for rec in real_records:
        nodes_by_id[rec["id"]] = {
            "id": rec["id"],
            "path": rec["path"],
            "segments": rec["segments"],
            "title": rec["slug"].replace("_", " ").strip() or rec["slug"],
            "file": f"./{rec['filename']}",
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

    # Synthesize missing ancestor virtual nodes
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


def deploy_shared_assets(target_dir: Path) -> tuple[str, str]:
    assets_dir = target_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    common_css_dest = assets_dir / "common.css"
    if not common_css_dest.exists():
        shutil.copyfile(DEFAULT_COMMON_CSS, common_css_dest)

    notifier_dest = assets_dir / "resize_notifier.js"
    shutil.copyfile(RESIZE_NOTIFIER_JS, notifier_dest)

    return sha256_file(common_css_dest), sha256_file(notifier_dest)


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


def measure_and_capture_pages(
    miss_nodes: list[dict[str, Any]],
    target_dir: Path,
) -> dict[str, tuple[int, int]]:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    thumbs_dir = target_dir / "thumbnails"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, tuple[int, int]] = {}

    measure_js = """
    () => {
      const body = document.body;
      const rect = body ? body.getBoundingClientRect() : { width: 960, height: 100 };
      const style = body ? window.getComputedStyle(body) : null;
      const marginX = style ? (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0) : 0;
      const marginY = style ? (parseFloat(style.marginTop) || 0) + (parseFloat(style.marginBottom) || 0) : 0;
      return {
        width: Math.max(
          960,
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
                    page.goto(file_path.resolve().as_uri(), wait_until="networkidle")
                    page.wait_for_timeout(500)

                    measured = page.evaluate(measure_js)
                    width = max(PROBE_WIDTH, int(measured["width"]))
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


def default_annotation_data() -> dict[str, Any]:
    return {
        "version": 1,
        "updatedAt": utc_now_iso(),
        "items": [],
        "pageStates": {},
    }


def extract_existing_annotations(index_path: Path) -> dict[str, Any]:
    if not index_path.is_file():
        return default_annotation_data()

    try:
        html_text = index_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Warning: Could not read existing {index_path}: {exc}", file=sys.stderr)
        return default_annotation_data()

    match = ANNOTATION_DATA_RE.search(html_text)
    if not match:
        print(
            f"Warning: No #annotation-data script found in existing {index_path}; resetting annotations.",
            file=sys.stderr,
        )
        return default_annotation_data()

    raw_json = match.group(1).strip().replace("<\\/", "</")
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        print(
            f"Warning: Corrupt #annotation-data JSON in {index_path} ({exc}); resetting annotations.",
            file=sys.stderr,
        )
        return default_annotation_data()

    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        print(
            f"Warning: Invalid #annotation-data schema in {index_path}; resetting annotations.",
            file=sys.stderr,
        )
        return default_annotation_data()

    updated_at = parsed.get("updatedAt")
    if not isinstance(updated_at, str) or not updated_at.strip():
        updated_at = utc_now_iso()

    page_states = parsed.get("pageStates")
    return {
        "version": 1,
        "updatedAt": updated_at,
        "items": parsed["items"],
        "pageStates": page_states if isinstance(page_states, dict) else {},
    }


def bundle_viewer_html(
    target_dir: Path,
    tree_data: dict[str, Any],
    annotation_data: dict[str, Any],
) -> Path:
    required_files = [
        "template.html",
        "style.css",
        "core_canvas.js",
        "layout_engine.js",
        "annotation_engine.js",
        "page_state.js",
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
    annotation_block = (
        '<script id="annotation-data" type="application/json">\n'
        f"{safe_script_json(annotation_data)}\n"
        "</script>"
    )
    js_joined = "\n".join(
        [
            contents["core_canvas.js"],
            contents["layout_engine.js"],
            contents["annotation_engine.js"],
            contents["page_state.js"],
            contents["persistence.js"],
        ]
    )
    scripts_block = f'<script id="study-map-bundle">\n{js_joined}\n</script>'

    html_out = contents["template.html"]
    html_out = html_out.replace("<!-- STUDY_MAP_STYLE -->", style_block)
    html_out = html_out.replace("<!-- STUDY_MAP_TREE_DATA -->", tree_block)
    html_out = html_out.replace("<!-- STUDY_MAP_ANNOTATION_DATA -->", annotation_block)
    html_out = html_out.replace("<!-- STUDY_MAP_SCRIPTS -->", scripts_block)

    out_path = target_dir / "index.html"
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(html_out)
    return out_path


def build_study_map(target_dir: Path, force: bool = False) -> Path:
    if not target_dir.exists() or not target_dir.is_dir():
        raise ValueError(f"Target directory does not exist or is not a directory: {target_dir}")

    nodes_by_id, root_ids = scan_and_build_tree(target_dir)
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

    annotation_data = extract_existing_annotations(target_dir / "index.html")
    return bundle_viewer_html(target_dir, tree_data, annotation_data)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a single-file Study Map viewer index.html from a textbook folder."
    )
    parser.add_argument("target_dir", help="Path to the textbook directory")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore .build_cache.json and re-capture all thumbnails",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    target_dir = Path(args.target_dir)
    try:
        out_path = build_study_map(target_dir, force=args.force)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Built Study Map viewer: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
