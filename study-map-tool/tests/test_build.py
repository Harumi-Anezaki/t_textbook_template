from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from PIL import Image
import pytest

from conftest import (
    DEFAULT_COMMON_CSS,
    REPO_ROOT,
    RESIZE_NOTIFIER_JS,
    LocalWebSite,
    copy_clean_textbook,
    pages_of,
    extract_script_json,
    remove_parent_page,
    run_build_cli,
)

SCRIPT_INJECT_RE = re.compile(
    r'<script\b[^>]*\bsrc\s*=\s*["\'](?:\./)?assets/resize_notifier\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)


# === Command Line & Page Text ===
def _write_html(path: Path, body: str, *, title: str | None = None, wrap_body: bool = True, closing_tag: str = "</body>") -> Path:
    head = f"<head><meta charset='utf-8'><title>{title}</title></head>" if title is not None else "<head><meta charset='utf-8'></head>"
    if wrap_body:
        content = f"<!DOCTYPE html><html>{head}<body>{body}{closing_tag}</html>\n"
    else:
        content = f"<!DOCTYPE html><html>{head}<div>{body}</div></html>\n"
    path.write_text(content, encoding="utf-8", newline="\n")
    return path


def test_build_cli_error_cases(tmp_path: Path, run_build: Callable) -> None:
    # 1. Non-existent target directory
    missing = tmp_path / "does_not_exist"
    proc_missing = run_build(missing)
    assert proc_missing.returncode != 0
    assert proc_missing.stderr.strip() != ""

    # 2. Directory with 0 matching files (only non-matching html + index.html)
    empty_dir = tmp_path / "no_matches"
    empty_dir.mkdir()
    _write_html(empty_dir / "index.html", "<p>viewer</p>")
    _write_html(empty_dir / "readme.html", "<p>readme</p>")
    _write_html(empty_dir / "1_single_digit.html", "<p>bad prefix</p>")
    proc_empty = run_build(empty_dir)
    assert proc_empty.returncode != 0
    assert proc_empty.stderr.strip() != ""

    # 3. Duplicate numeric prefix (01_a.html and 01_b.html)
    dup_dir = tmp_path / "dup_prefix"
    dup_dir.mkdir()
    _write_html(pages_of(dup_dir) / "01_a.html", "<p>A</p>", title="A")
    _write_html(pages_of(dup_dir) / "01_b.html", "<p>B</p>", title="B")
    proc_dup = run_build(dup_dir)
    assert proc_dup.returncode != 0
    assert proc_dup.stderr.strip() != ""


def test_build_stores_page_text_for_search(tmp_path: Path) -> None:
    body = (
        "<h1>Heading &amp; more</h1>\n  <script>var hidden = 'script text';</script>"
        "<style>.x { color: red; }</style><details><summary>Open</summary><p>Inside   closed\n part</p></details>"
        "<template>template text</template><p>last</p>"
    )
    _write_html(pages_of(tmp_path) / "01_page.html", body, title="Page Title")
    assert run_build_cli(tmp_path).returncode == 0
    tree = extract_script_json((tmp_path / "index.html").read_text(encoding="utf-8"), "tree-data")
    assert tree["nodes"]["node-01"]["text"] == "Heading & more OpenInside closed partlast"


# === Page Folder ===
def _write_old_layout(book: Path) -> dict[str, bytes]:
    """A textbook made before lessons/: pages, assets/ and images/ next to index.html."""
    book.mkdir()
    links = '<a href="./01_top.html#x">top</a><img src="./images/a.png"><a href="data/table.csv">csv</a>'
    _write_html(book / "01_top.html", links + '<a href="https://example.com/">web</a>', title="Top")
    _write_html(book / "01-01_child.html", '<link href="./assets/common.css">', title="Child")
    for name, content in [("assets/common.css", "/* mine */"), ("images/a.png", "png"), ("data/table.csv", "1,2")]:
        (book / name).parent.mkdir(exist_ok=True)
        (book / name).write_text(content, encoding="utf-8")
    note = {"id": "n", "type": "sticky", "anchorNodeId": "node-01-01", "dx": 0, "dy": 0, "data": {"text": "kept"}}
    data = json.dumps({"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [note], "pageStates": {}})
    (book / "index.html").write_text(f'<script id="annotation-data" type="application/json">{data}</script>', encoding="utf-8")
    return {path.relative_to(book).as_posix(): path.read_bytes() for path in book.rglob("*") if path.is_file()}


def test_build_moves_old_layout_into_lessons(tmp_path: Path) -> None:
    book = tmp_path / "old"
    before = _write_old_layout(book)

    # Without the flag nothing changes, and the error says what to do
    proc = run_build_cli(book)
    assert proc.returncode == 1 and "--move-pages" in proc.stderr and "2 pages" in proc.stderr
    assert {path.relative_to(book).as_posix(): path.read_bytes() for path in book.rglob("*") if path.is_file()} == before

    proc = run_build_cli(book, "--move-pages")
    assert proc.returncode == 0, proc.stderr
    assert sorted(path.name for path in book.iterdir()) == [
        ".build_cache.json", "backups", "data", "index.html", "lessons", "study.html", "thumbnails"
    ]
    assert sorted(path.name for path in pages_of(book).iterdir()) == ["01-01_child.html", "01_top.html", "assets", "images"]
    assert (pages_of(book) / "assets" / "common.css").read_text(encoding="utf-8") == "/* mine */"
    # Only the link to a file left behind is reported
    assert "01_top.html: data/table.csv" in proc.stderr and "a.png" not in proc.stderr and "example" not in proc.stderr
    # The note saved in index.html before the split moves to study.html
    assert "Moved the notes in index.html into study.html" in proc.stdout and "Carried over 1 notes" in proc.stdout
    assert extract_script_json((book / "study.html").read_text(encoding="utf-8"), "annotation-data")["items"][0]["id"] == "n"
    assert extract_script_json((book / "index.html").read_text(encoding="utf-8"), "annotation-data")["items"] == []
    tree = extract_script_json((book / "index.html").read_text(encoding="utf-8"), "tree-data")
    assert tree["nodes"]["node-01-01"]["file"] == "./lessons/01-01_child.html"

    proc = run_build_cli(book, "--move-pages")
    assert proc.returncode == 1 and "no NN_title.html pages" in proc.stderr


def test_build_move_failure_restores_every_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import page_folder

    book = tmp_path / "old"
    before = _write_old_layout(book)
    rename = Path.rename

    def fail_on_images(self: Path, target: Path) -> Path:
        if self.name == "images" and target.parent.name == "lessons":
            raise PermissionError("in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_on_images)
    with pytest.raises(PermissionError):
        page_folder.move_pages_into_folder(book)
    assert not (book / "lessons").exists()
    assert {path.relative_to(book).as_posix(): path.read_bytes() for path in book.rglob("*") if path.is_file()} == before


# === Tree & Parent Pages ===
def test_build_requires_every_parent_page(fresh_sample_book: Path, tmp_path: Path, run_build: Callable) -> None:
    # Missing at the top, in the middle, and twice in one branch
    book = tmp_path / "gaps"
    book.mkdir()
    for name in ("01_top.html", "01-01-01_deep.html", "02-01_child.html", "03-01-01_deep.html"):
        _write_html(pages_of(book) / name, "<p>page</p>", title=name)
    before = {path.name: path.read_bytes() for path in pages_of(book).iterdir()}

    proc = run_build(book)
    assert proc.returncode == 1
    listed = re.findall(r"^  (\S+)_<name>\.html \(parent of (\S+)\)$", proc.stderr, re.MULTILINE)
    assert listed == [
        ("01-01", "01-01-01_deep.html"),
        ("02", "02-01_child.html"),
        ("03", "03-01-01_deep.html"),
        ("03-01", "03-01-01_deep.html"),
    ]
    # A failed build leaves the folder untouched
    assert {path.name: path.read_bytes() for path in pages_of(book).iterdir()} == before

    # The sample is a model for real textbooks, so it must be complete
    assert run_build(fresh_sample_book).returncode == 0
    html = (fresh_sample_book / "index.html").read_text(encoding="utf-8")
    nodes = extract_script_json(html, "tree-data")["nodes"]
    assert len(nodes) == 15 and not any(node["isVirtual"] for node in nodes.values())


def test_build_tree_virtual_parent_and_numeric_sorting(
    fresh_sample_book: Path,
    tmp_path: Path,
    run_build: Callable,
) -> None:
    # Build the sample without its 02 page -> 15 nodes (synthesizing node-02)
    remove_parent_page(fresh_sample_book)
    proc = run_build(fresh_sample_book, "--allow-missing-parents")
    assert proc.returncode == 0, f"STDERR:\n{proc.stderr}"

    index_path = fresh_sample_book / "index.html"
    assert index_path.is_file()
    index_html = index_path.read_text(encoding="utf-8")

    # Verify placeholders resolved and no ES module import/export syntax exists
    for marker in (
        "<!-- STUDY_MAP_STYLE -->",
        "<!-- STUDY_MAP_TREE_DATA -->",
        "<!-- STUDY_MAP_ANNOTATION_DATA -->",
        "<!-- STUDY_MAP_SCRIPTS -->",
    ):
        assert marker not in index_html

    bundle_match = re.search(
        r'<script\b[^>]*\bid\s*=\s*["\']study-map-bundle["\'][^>]*>([\s\S]*?)</script>',
        index_html,
        re.IGNORECASE,
    )
    assert bundle_match is not None
    bundle_js = bundle_match.group(1)
    assert not re.search(r'^\s*(import|export)\s+', bundle_js, re.MULTILINE)

    tree = extract_script_json(index_html, "tree-data")
    assert tree["version"] == 1
    assert tree["rootIds"] == ["node-01", "node-02"]
    assert set(tree["nodes"].keys()) == {
        "node-01",
        "node-01-01",
        "node-01-01-01",
        "node-01-01-02",
        "node-01-01-03",
        "node-01-02",
        "node-01-03",
        "node-01-04",
        "node-02",
        "node-02-01",
        "node-02-01-01",
        "node-02-01-02",
        "node-02-01-03",
        "node-02-02",
        "node-02-03",
    }

    n01 = tree["nodes"]["node-01"]
    assert n01["isVirtual"] is False
    assert n01["depth"] == 0
    assert n01["parentId"] is None
    assert n01["childrenIds"] == ["node-01-01", "node-01-02", "node-01-03", "node-01-04"]
    assert n01["file"] == "./lessons/01_計算量とデータ構造.html"
    assert n01["thumbnail"] == "./thumbnails/node-01.webp"

    n02 = tree["nodes"]["node-02"]
    assert n02["isVirtual"] is True
    assert n02["file"] is None
    assert n02["thumbnail"] is None
    assert n02["depth"] == 0
    assert n02["parentId"] is None
    assert n02["childrenIds"] == ["node-02-01", "node-02-02", "node-02-03"]
    assert n02["width"] == 280
    assert n02["height"] == 84
    assert n02["segments"] == [2]

    n020101 = tree["nodes"]["node-02-01-01"]
    assert n020101["depth"] == 2
    assert n020101["parentId"] == "node-02-01"
    assert n020101["childrenIds"] == []

    # Numeric sorting verification: 02 before 10, and 01-05 before 01-10
    sort_dir = tmp_path / "numeric_sort_book"
    copy_clean_textbook(fresh_sample_book, sort_dir)
    _write_html(pages_of(sort_dir) / "10_extra_appendix.html", "<p>Appendix</p>", title="Appendix")
    _write_html(pages_of(sort_dir) / "01-10_branch_ten.html", "<p>Ten</p>", title="Branch Ten")
    _write_html(pages_of(sort_dir) / "01-05_branch_five.html", "<p>Five</p>")  # no <title> -> fallback

    proc_sort = run_build(sort_dir, "--allow-missing-parents")
    assert proc_sort.returncode == 0, f"STDERR:\n{proc_sort.stderr}"
    sorted_tree = extract_script_json((sort_dir / "index.html").read_text(encoding="utf-8"), "tree-data")

    assert sorted_tree["rootIds"] == ["node-01", "node-02", "node-10"]
    assert sorted_tree["nodes"]["node-01"]["childrenIds"] == [
        "node-01-01",
        "node-01-02",
        "node-01-03",
        "node-01-04",
        "node-01-05",
        "node-01-10",
    ]
    assert sorted_tree["nodes"]["node-01-05"]["title"]


# === Assets & Thumbnails ===
def test_build_assets_and_script_injection_idempotency(
    fresh_sample_book: Path,
    tmp_path: Path,
    run_build: Callable,
) -> None:
    # Pre-seed custom assets/common.css and stale assets/resize_notifier.js
    assets_dir = pages_of(fresh_sample_book) / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    custom_css = "/* user-custom-css */\nbody { background: #fafafa; }\n"
    (assets_dir / "common.css").write_text(custom_css, encoding="utf-8")
    (assets_dir / "resize_notifier.js").write_text("// stale notifier", encoding="utf-8")

    proc = run_build(fresh_sample_book)
    assert proc.returncode == 0, f"STDERR:\n{proc.stderr}"

    # Pre-existing common.css MUST be preserved; resize_notifier.js MUST be overwritten
    assert (assets_dir / "common.css").read_text(encoding="utf-8") == custom_css
    assert (assets_dir / "resize_notifier.js").read_text(encoding="utf-8") == RESIZE_NOTIFIER_JS.read_text(encoding="utf-8")

    # Missing common.css is copied from default_common.css
    fresh2 = tmp_path / "fresh_css"
    copy_clean_textbook(fresh_sample_book, fresh2)
    assert run_build(fresh2).returncode == 0
    assert (pages_of(fresh2) / "assets" / "common.css").read_text(encoding="utf-8") == DEFAULT_COMMON_CSS.read_text(encoding="utf-8")

    # Rebuild twice to verify zero script duplication
    assert run_build(fresh_sample_book).returncode == 0
    for html_file in pages_of(fresh_sample_book).glob("*.html"):
        if html_file.name == "index.html":
            continue
        content = html_file.read_text(encoding="utf-8")
        matches = SCRIPT_INJECT_RE.findall(content)
        assert len(matches) == 1, f"{html_file.name} had {len(matches)} notifier script tags"

    # Edge cases: uppercase </BODY>, missing </body>, and already-present without ./
    edge_dir = tmp_path / "inject_edges"
    edge_dir.mkdir()
    _write_html(pages_of(edge_dir) / "01_upper.html", "<p>Upper</p>", title="Upper", closing_tag="</BODY>")
    _write_html(pages_of(edge_dir) / "02_nobody.html", "<p>NoBody</p>", title="NoBody", wrap_body=False)
    (pages_of(edge_dir) / "03_preinjected.html").write_text(
        '<!DOCTYPE html><html><head><title>Pre</title></head><body><p>Pre</p><script src="assets/resize_notifier.js"></script></body></html>\n',
        encoding="utf-8",
    )

    assert run_build(edge_dir).returncode == 0
    assert run_build(edge_dir).returncode == 0

    upper_txt = (pages_of(edge_dir) / "01_upper.html").read_text(encoding="utf-8")
    assert len(SCRIPT_INJECT_RE.findall(upper_txt)) == 1
    assert upper_txt.index("resize_notifier.js") < upper_txt.index("</BODY>")

    nobody_txt = (pages_of(edge_dir) / "02_nobody.html").read_text(encoding="utf-8")
    assert len(SCRIPT_INJECT_RE.findall(nobody_txt)) == 1

    pre_txt = (pages_of(edge_dir) / "03_preinjected.html").read_text(encoding="utf-8")
    assert len(SCRIPT_INJECT_RE.findall(pre_txt)) == 1


def test_build_webp_thumbnails_tight_height_and_differential_cache(
    fresh_sample_book: Path,
    tmp_path: Path,
    run_build: Callable,
) -> None:
    # Add a deliberately short page to verify tight height measurement (< 800, no blank padding)
    _write_html(
        pages_of(fresh_sample_book) / "03_short.html",
        "<div style='height: 180px; margin: 0;'>Short content</div>",
        title="Short Page",
    )

    proc1 = run_build(fresh_sample_book)
    assert proc1.returncode == 0, f"STDERR:\n{proc1.stderr}"

    tree = extract_script_json((fresh_sample_book / "index.html").read_text(encoding="utf-8"), "tree-data")
    thumbs_dir = fresh_sample_book / "thumbnails"
    cache_path = fresh_sample_book / ".build_cache.json"
    assert cache_path.is_file()
    cache_data = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache_data["version"] == 1
    assert "commonCss" in cache_data["sharedHashes"]
    assert "resizeNotifierJs" in cache_data["sharedHashes"]

    # Validate WebP files & tight sizing on short page
    short_node = tree["nodes"]["node-03"]
    assert short_node["height"] < 500, f"Expected tight height on short page, got {short_node['height']}"

    webp_mtimes_1: dict[str, int] = {}
    for node_id, node in tree["nodes"].items():
        if node["isVirtual"]:
            continue
        webp_path = thumbs_dir / f"{node_id}.webp"
        assert webp_path.is_file() and webp_path.stat().st_size > 0
        with Image.open(webp_path) as img:
            assert img.format == "WEBP"
            assert img.size == (node["width"], node["height"])
        webp_mtimes_1[node_id] = webp_path.stat().st_mtime_ns

    # No-op rebuild MUST skip Playwright capture (all .webp mtimes unchanged)
    proc2 = run_build(fresh_sample_book)
    assert proc2.returncode == 0
    for node_id, prev_mtime in webp_mtimes_1.items():
        assert (thumbs_dir / f"{node_id}.webp").stat().st_mtime_ns == prev_mtime

    # Edit only the 01 page -> ONLY node-01.webp should be regenerated
    overview_path = next(pages_of(fresh_sample_book).glob("01_*.html"))
    overview_path.write_text(
        overview_path.read_text(encoding="utf-8").replace("</body>", "<p>Edited</p></body>"),
        encoding="utf-8",
    )
    proc3 = run_build(fresh_sample_book)
    assert proc3.returncode == 0
    assert (thumbs_dir / "node-01.webp").stat().st_mtime_ns != webp_mtimes_1["node-01"]
    for node_id, prev_mtime in webp_mtimes_1.items():
        if node_id != "node-01":
            assert (thumbs_dir / f"{node_id}.webp").stat().st_mtime_ns == prev_mtime

    # Delete thumbnails/node-01-01.webp -> ONLY node-01-01.webp should be regenerated
    mtime_before_delete = {
        nid: (thumbs_dir / f"{nid}.webp").stat().st_mtime_ns
        for nid in webp_mtimes_1
    }
    (thumbs_dir / "node-01-01.webp").unlink()
    proc4 = run_build(fresh_sample_book)
    assert proc4.returncode == 0
    assert (thumbs_dir / "node-01-01.webp").is_file()
    for nid, prev_mtime in mtime_before_delete.items():
        if nid != "node-01-01":
            assert (thumbs_dir / f"{nid}.webp").stat().st_mtime_ns == prev_mtime

    # Orphan thumbnail & stale page cleanup + --force recaps all
    orphan_webp = thumbs_dir / "node-99.webp"
    orphan_webp.write_bytes(b"stale")
    (pages_of(fresh_sample_book) / "03_short.html").unlink()
    proc5 = run_build(fresh_sample_book, "--force")
    assert proc5.returncode == 0
    assert not orphan_webp.exists()
    assert not (thumbs_dir / "node-03.webp").exists()
    cache_after = json.loads(cache_path.read_text(encoding="utf-8"))
    assert "03_short.html" not in cache_after["pages"]


# === Notes Inheritance ===
def test_build_annotation_inheritance_and_corrupt_fallback(
    fresh_sample_book: Path,
    run_build: Callable,
) -> None:
    # The first build creates index.html and study.html; notes are kept in study.html
    assert run_build(fresh_sample_book).returncode == 0
    study_path = fresh_sample_book / "study.html"
    html = study_path.read_text(encoding="utf-8")

    # Inject existing #annotation-data containing tricky '</script>' payload
    tricky_text = "Keep me safe </script><script>alert(1)</script> & $& $'"
    custom_annotations = {
        "version": 1,
        "updatedAt": "2026-12-20T12:00:00Z",
        "items": [
            {
                "id": "ann-inherit-1",
                "type": "sticky",
                "zIndex": 3,
                "locked": False,
                "visible": True,
                "anchorNodeId": "node-01",
                "dx": 25,
                "dy": 30,
                "width": 200,
                "height": 120,
                "data": {"text": tricky_text, "color": "#fef08a", "fontSize": 14},
            }
        ],
    }
    escaped_json = json.dumps(custom_annotations, ensure_ascii=False).replace("</", "<\\/")
    replaced = re.sub(
        r'<script\b[^>]*\bid\s*=\s*["\']annotation-data["\'][^>]*>[\s\S]*?</script>',
        lambda _: f'<script id="annotation-data" type="application/json">\n{escaped_json}\n</script>',
        html,
        flags=re.IGNORECASE,
    )
    study_path.write_text(replaced, encoding="utf-8", newline="\n")

    # Rebuild and verify annotations inherited verbatim and safely escaped
    proc_inherit = run_build(fresh_sample_book)
    assert proc_inherit.returncode == 0, f"STDERR:\n{proc_inherit.stderr}"
    rebuilt_html = study_path.read_text(encoding="utf-8")
    # Ensure no raw </script> appeared inside annotation-data block
    ann_block = re.search(
        r'<script\b[^>]*\bid\s*=\s*["\']annotation-data["\'][^>]*>([\s\S]*?)</script>',
        rebuilt_html,
        re.IGNORECASE,
    )
    assert ann_block is not None
    assert "</script>" not in ann_block.group(1)

    parsed_ann = extract_script_json(rebuilt_html, "annotation-data")
    assert len(parsed_ann["items"]) == 1
    assert parsed_ann["items"][0]["id"] == "ann-inherit-1"
    assert parsed_ann["items"][0]["data"]["text"] == tricky_text
    public_ann = extract_script_json((fresh_sample_book / "index.html").read_text(encoding="utf-8"), "annotation-data")
    assert public_ann["items"] == [] and public_ann["pageStates"] == {}

    # Corrupt #annotation-data falls back gracefully to empty schema
    corrupt_html = re.sub(
        r'<script\b[^>]*\bid\s*=\s*["\']annotation-data["\'][^>]*>[\s\S]*?</script>',
        '<script id="annotation-data" type="application/json">{not valid json!!!</script>',
        rebuilt_html,
        flags=re.IGNORECASE,
    )
    study_path.write_text(corrupt_html, encoding="utf-8", newline="\n")

    proc_corrupt = run_build(fresh_sample_book)
    assert proc_corrupt.returncode == 0
    assert proc_corrupt.stderr.strip() != ""
    fallback_ann = extract_script_json(study_path.read_text(encoding="utf-8"), "annotation-data")
    assert fallback_ann["version"] == 1
    assert fallback_ann["items"] == []


# === Quizzes & Guide Template ===
def test_build_counts_quiz_questions(tmp_path: Path) -> None:
    body = (
        '<section class="quiz" data-answer="b"><p>Q1</p></section>'
        '<fieldset class="quiz-card" data-answer="a"><legend>Q2</legend></fieldset>'
        '<template><section data-answer="c"></section></template>'
        "<script>var markup = '<div data-answer=\"d\"></div>';</script>"
    )
    _write_html(pages_of(tmp_path) / "01_quiz.html", body, title="Quiz")
    _write_html(pages_of(tmp_path) / "01-01_plain.html", "<p>no quiz</p>", title="Plain")
    assert run_build_cli(tmp_path).returncode == 0
    nodes = extract_script_json((tmp_path / "index.html").read_text(encoding="utf-8"), "tree-data")["nodes"]
    assert nodes["node-01"]["quizCount"] == 2
    assert nodes["node-01-01"]["quizCount"] == 0


def test_build_makes_cards_as_wide_as_the_styles_say(tmp_path: Path) -> None:
    pages = {
        "01_none.html": "<main>no width of its own</main>",
        "02_set.html": "<style>:root { --tm-page-width: calc(44rem + 64px); }</style><main>narrow</main>",
        "03_large.html": "<style>:root { font-size: 20px; --tm-page-width: calc(44rem + 64px); }</style><main>large</main>",
        "04_wide.html": "<style>:root { --tm-page-width: 768px; } body { margin: 0; }</style><div style='width: 1100px'>wide</div>",
    }
    for name, body in pages.items():
        _write_html(pages_of(tmp_path) / name, body, title=name)
    assert run_build_cli(tmp_path).returncode == 0
    nodes = extract_script_json((tmp_path / "index.html").read_text(encoding="utf-8"), "tree-data")["nodes"]
    assert [nodes[f"node-0{number}"]["width"] for number in range(1, 5)] == [960, 768, 944, 1100]
    with Image.open(tmp_path / "thumbnails" / "node-02.webp") as thumbnail:
        assert thumbnail.width == 768


def test_guide_template_has_only_the_page_title_as_heading() -> None:
    # Sections that would need a heading become child pages, so the template shows none
    guide = (REPO_ROOT / "docs" / "TEXTBOOK_GUIDE.md").read_text(encoding="utf-8")
    template = guide.split("```html\n", 1)[1].split("```", 1)[0]
    assert re.findall(r"<h[1-6]\b", template, re.IGNORECASE) == ["<h1"]


def test_page_still_loading_from_the_web_is_measured_without_stopping_the_build(
    tmp_path: Path, web_site: LocalWebSite, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import build

    # The picture never arrives in time, so the page never finishes loading
    picture = web_site.add("/slow.png", "image/png", b"", delay=5)
    page_file = pages_of(tmp_path) / "01_遅いページ.html"
    page_file.write_text(f'<!DOCTYPE html><html><body><h1>遅いページ</h1><img src="{picture}"></body></html>',
                         encoding="utf-8")
    monkeypatch.setattr(build, "PAGE_LOAD_TIMEOUT_MS", 1000)
    sizes = build.measure_and_capture_pages([{"id": "node-01", "_file_path": page_file}], tmp_path)
    assert sizes["node-01"][0] >= 960 and sizes["node-01"][1] >= 100
    assert (tmp_path / "thumbnails" / "node-01.webp").stat().st_size > 0
    assert "01_遅いページ.html was still loading after 1 s" in capsys.readouterr().err
