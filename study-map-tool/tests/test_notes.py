from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from conftest import extract_script_json, pages_of, run_build_cli
import annotation_data
import page_numbers


def _write_book(book: Path, names: list[str]) -> Path:
    book.mkdir()
    for name in names:
        links = "".join(f'<a href="./{other}#top">{other}</a>' for other in names)
        html = f"<!DOCTYPE html><html><head><title>{name}</title></head><body>{links}</body></html>\n"
        (pages_of(book) / name).write_bytes(html.encode("utf-8"))
    return book


def _read_notes(book: Path, name: str = "study.html") -> dict[str, Any]:
    return extract_script_json((book / name).read_text(encoding="utf-8"), "annotation-data")


def _save_notes(book: Path, items: list[dict[str, Any]], page_states: dict[str, Any]) -> None:
    data = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": items, "pageStates": page_states}
    # Without spaces, as the viewer writes them
    notes = json.dumps(data, separators=(",", ":"))
    script = f'<script id="annotation-data" type="application/json">{notes}</script>'
    (book / "study.html").write_text(f"<!DOCTYPE html><body>{script}</body>", encoding="utf-8")


def _sticky(node_id: str, text: str) -> dict[str, Any]:
    return {"id": text, "type": "sticky", "anchorNodeId": node_id, "dx": 12, "dy": 34, "data": {"text": text}}


def _snapshot(book: Path) -> dict[str, bytes]:
    files = [*book.iterdir(), *pages_of(book).iterdir()]
    return {path.relative_to(book).as_posix(): path.read_bytes() for path in files if path.is_file()}


def test_renumber_moves_files_links_and_notes(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html", "02-01_\u4f8b.html", "03_c.html"])
    _save_notes(
        book,
        [
            _sticky("node-02-01", "child"),
            _sticky("node-01", "stays"),
            {
                "id": "c",
                "type": "connector",
                "data": {"start": {"kind": "node", "id": "node-03"}, "end": {"kind": "annotation", "id": "node-02"}},
            },
        ],
        {"node-02-01": {"controls": {"details:x:1": True}}},
    )

    # Swapping chapters needs both rules to act at once
    proc = run_build_cli(book, "--renumber", "02=03", "--renumber", "03=02")
    assert proc.returncode == 0, proc.stderr
    pages = sorted(path.name for path in pages_of(book).glob("0*.html"))
    assert pages == ["01_a.html", "02_c.html", "03-01_\u4f8b.html", "03_b.html"]
    for page in pages:
        text = (pages_of(book) / page).read_text(encoding="utf-8")
        assert all(f'href="./{target}#top"' in text for target in pages)

    notes = _read_notes(book)
    by_id = {item["id"]: item for item in notes["items"]}
    assert by_id["child"]["anchorNodeId"] == "node-03-01"
    assert by_id["stays"]["anchorNodeId"] == "node-01"
    assert by_id["c"]["data"]["start"]["id"] == "node-02"
    # The other end is attached to a note whose id only looks like a page
    assert by_id["c"]["data"]["end"]["id"] == "node-02"
    assert list(notes["pageStates"]) == ["node-03-01"]
    # The browser must not offer an autosave that still uses the old numbers
    assert notes["updatedAt"] > "2026-01-01T00:00:00Z"
    assert len(list((book / "backups").iterdir())) >= 1


def test_saved_view_survives_rebuild_and_renumbering(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html", "02-01_c.html"])
    view = {"nodeId": "node-02-01", "dx": 12.5, "dy": 40, "scale": 0.75}
    data = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [], "pageStates": {}, "view": view}
    (book / "study.html").write_text(
        f'<script id="annotation-data" type="application/json">{json.dumps(data)}</script>', encoding="utf-8"
    )
    assert run_build_cli(book).returncode == 0
    assert _read_notes(book)["view"] == view
    assert run_build_cli(book, "--renumber", "02=03").returncode == 0
    assert _read_notes(book)["view"] == {**view, "nodeId": "node-03-01"}


def test_pasted_images_survive_rebuild_and_renumbering(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html"])
    note = {"id": "i", "type": "image", "anchorNodeId": "node-02", "dx": 12, "dy": 34, "data": {"imageId": "img-1"}}
    # One image as it is saved now, and one from a file saved while the images were kept among the notes
    new = ('<template class="pasted-image" id="img-1" data-preview="data:image/webp;base64,UklGRg==">'
           "<!--data:image/png;base64,iVBORw0KGgo=--></template>")
    old = '<template class="pasted-image" id="img-2" data-preview=""><!--data:image/gif;base64,R0lGODlh--></template>'
    data = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [note], "pageStates": {},
            "images": {"img-2": "data:image/gif;base64,R0lGODlh"}}
    (book / "study.html").write_text(
        f'<script id="annotation-data" type="application/json">{json.dumps(data)}</script>{new}', encoding="utf-8"
    )

    for arguments in (["--renumber", "02=03"], []):
        assert run_build_cli(book, *arguments).returncode == 0
        notes = _read_notes(book)
        assert (notes["items"], "images" in notes) == ([{**note, "anchorNodeId": "node-03"}], False)
        assert f"</script>{new}{old}\n" in (book / "study.html").read_text(encoding="utf-8")
        assert 'class="pasted-image"' not in (book / "index.html").read_text(encoding="utf-8")
    assert "03_b.html\n  - image at (12, 34)" in run_build_cli(book, "--show-notes").stdout


def test_renumber_rejects_bad_requests_without_changes(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html", "02-01_b.html"])
    before = _snapshot(book)
    for rule, message in [
        ("02=01", "Duplicate numeric prefix"),
        ("02-01=03-01", "Missing parent pages"),
        ("05=06", "no page starts with"),
        ("2=3", "Use OLD=NEW"),
    ]:
        proc = run_build_cli(book, "--renumber", rule)
        assert proc.returncode == 1 and message in proc.stderr
        assert _snapshot(book) == before


def test_renumber_failure_restores_every_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html", "02-01_b.html"])
    _save_notes(book, [_sticky("node-02", "note")], {})
    before = _snapshot(book)
    write_bytes = Path.write_bytes

    def fail_on_notes(path: Path, content: bytes) -> int:
        if path.name == "study.html" and b"node-03" in content:
            raise PermissionError("locked")
        return write_bytes(path, content)

    monkeypatch.setattr(Path, "write_bytes", fail_on_notes)
    with pytest.raises(PermissionError):
        page_numbers.renumber_pages(book, {"02": "03"})
    assert _snapshot(book) == before


def test_backups_keep_notes_and_show_notes_reads_them(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html"])
    backups = book / "backups"
    assert run_build_cli(book).returncode == 0
    assert run_build_cli(book).returncode == 0
    assert not backups.exists(), "Copies without notes need no backup"

    # Notes are copied once, not on every build
    _save_notes(book, [_sticky("node-01", "\u4ed8\u7b3a \U0001f4dd"), _sticky("node-07", "lost")], {})
    original = (book / "study.html").read_bytes()
    for _ in range(2):
        proc = run_build_cli(book)
        assert "Carried over 2 notes" in proc.stdout and "node-07" in proc.stderr
        assert [path.read_bytes() for path in backups.iterdir()] == [original]
    shown = run_build_cli(book, "--show-notes").stdout
    assert "01_a.html\n  - sticky at (12, 34): \u4ed8\u7b3a \U0001f4dd" in shown
    assert "node-07 (page not found)" in shown

    # Unreadable notes are reset by the build, so the copy is the only way back
    broken = '<script id="annotation-data" type="application/json">{broken</script>'
    (book / "study.html").write_text(broken, encoding="utf-8")
    for day in range(10, 25):
        (backups / f"study_202001{day}-000000.html").write_text(str(day), encoding="utf-8")
    proc = run_build_cli(book)
    assert proc.returncode == 0 and "Corrupt" in proc.stderr
    kept = annotation_data.list_backups(book, "study.html")
    assert len(kept) == len(list(backups.iterdir())) == 10
    assert kept[-1].read_text(encoding="utf-8") == broken
    assert kept[-2].read_bytes() == original


def test_study_records_survive_rebuild_and_renumbering(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html", "02_b.html", "02-01_c.html"])
    records = {
        "readPages": ["node-02-01"],
        "studyTime": {"node-02": 125},
        "quizResults": {"node-02-01": {"total": 3, "answered": 2, "correct": 1}},
        "bookmarks": [{"id": "bm-1", "name": "mark", "nodeId": "node-02", "dx": 1, "dy": 2, "scale": 0.5}],
    }
    settings = {"toolOptions": {"penColor": "#000000"}, "interactNodeId": "node-02-01"}
    data = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [], "pageStates": {},
            "records": records, "settings": settings}
    (book / "study.html").write_text(
        f'<script id="annotation-data" type="application/json">{json.dumps(data)}</script>', encoding="utf-8"
    )
    proc = run_build_cli(book)
    assert proc.returncode == 0 and "study records" in proc.stdout
    # Records alone are worth a backup
    assert len(annotation_data.list_backups(book)) == 1
    notes = _read_notes(book)
    assert notes["records"] == records and notes["settings"] == settings

    shown = run_build_cli(book, "--show-notes").stdout
    assert "02_b.html\n  - study time: 2 min\n  - bookmark: mark" in shown
    assert "02-01_c.html\n  - read\n  - quiz: 1 correct of 2 answered" in shown

    assert run_build_cli(book, "--renumber", "02=03").returncode == 0
    notes = _read_notes(book)
    assert notes["records"] == {
        "readPages": ["node-03-01"],
        "studyTime": {"node-03": 125},
        "quizResults": {"node-03-01": {"total": 3, "answered": 2, "correct": 1}},
        "bookmarks": [{**records["bookmarks"][0], "nodeId": "node-03"}],
    }
    assert notes["settings"]["interactNodeId"] == "node-03-01"


def test_japanese_page_names_are_renumbered_with_their_links(tmp_path: Path) -> None:
    names = ["01_はじめに.html", "02_原価計算.html", "02-01_公式法変動予算（予算差異・操業度差異）.html", "02-01-01_森鷗外と①の確認.html"]
    book = _write_book(tmp_path / "book", names)
    first = pages_of(book) / names[0]
    encoded_link = f'<a href="./{quote(names[2])}">encoded</a>'
    first.write_text(first.read_text(encoding="utf-8").replace("</body>", encoded_link + "</body>"), encoding="utf-8")
    assert run_build_cli(book).returncode == 0
    tree = extract_script_json((book / "index.html").read_text(encoding="utf-8"), "tree-data")
    assert tree["nodes"]["node-02-01"]["file"] == "./lessons/" + names[2]
    _save_notes(book, [_sticky("node-02-01", "メモ")], {})

    assert run_build_cli(book, "--renumber", "02=03").returncode == 0
    renamed = ["01_はじめに.html", "03_原価計算.html", "03-01_公式法変動予算（予算差異・操業度差異）.html", "03-01-01_森鷗外と①の確認.html"]
    assert sorted(path.name for path in pages_of(book).glob("*.html")) == sorted(renamed)
    links = first.read_text(encoding="utf-8")
    # Links written as they are and links written percent-encoded both follow the new number
    assert f'href="./{renamed[2]}#top"' in links and f'href="./{quote(renamed[2])}"' in links
    assert 'href="./02-' not in links
    assert _read_notes(book)["items"][0]["anchorNodeId"] == "node-03-01"
    assert f"{renamed[2]}\n  - sticky" in run_build_cli(book, "--show-notes").stdout


def test_build_keeps_notes_only_in_study_html(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html"])
    _save_notes(book, [_sticky("node-01", "mine")], {"node-01": {"controls": {"details:x:1": True}}})
    assert run_build_cli(book).returncode == 0

    public = (book / "index.html").read_text(encoding="utf-8")
    study = (book / "study.html").read_text(encoding="utf-8")
    assert (_read_notes(book, "index.html")["items"], _read_notes(book, "index.html")["pageStates"]) == ([], {})
    assert _read_notes(book)["items"][0]["id"] == "mine"
    assert extract_script_json(public, "tree-data")["nodes"] == extract_script_json(study, "tree-data")["nodes"]
    # The personal copy is marked, also in the tab title
    assert '<html lang="ja" data-edition="public">' in public and "<title>Study Map Viewer</title>" in public
    assert '<html lang="ja" data-edition="study">' in study and "<title>Study Map Viewer（自分用）</title>" in study


def test_notes_saved_in_index_html_move_to_study_html_once(tmp_path: Path) -> None:
    book = _write_book(tmp_path / "book", ["01_a.html"])
    # A textbook last built before the split keeps its notes in index.html
    notes = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [_sticky("node-01", "old")], "pageStates": {}}
    legacy = f'<script id="annotation-data" type="application/json">{json.dumps(notes)}</script>'
    (book / "index.html").write_text(legacy, encoding="utf-8")
    assert "01_a.html\n  - sticky at (12, 34): old" in run_build_cli(book, "--show-notes").stdout

    proc = run_build_cli(book)
    assert proc.returncode == 0 and "Moved the notes in index.html into study.html" in proc.stdout
    assert _read_notes(book)["items"][0]["id"] == "old"
    assert _read_notes(book, "index.html")["items"] == []
    assert [path.read_text(encoding="utf-8") for path in annotation_data.list_backups(book, "index.html")] == [legacy]

    # Notes saved in index.html by mistake later stay out of study.html, with a copy and a warning
    public = (book / "index.html").read_bytes()
    mistaken = {**notes, "items": [_sticky("node-01", "mistake")]}
    (book / "index.html").write_bytes(annotation_data.replace_annotation_data(public, mistaken))
    proc = run_build_cli(book)
    assert proc.returncode == 0 and "index.html held notes" in proc.stderr
    assert [item["id"] for item in _read_notes(book)["items"]] == ["old"]
    assert _read_notes(book, "index.html")["items"] == []
    assert len(annotation_data.list_backups(book, "index.html")) == 2
