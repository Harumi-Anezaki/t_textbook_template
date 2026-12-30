from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import pytest
from playwright.sync_api import BrowserContext, Page

from conftest import (
    REPO_ROOT,
    STUB_PICKER,
    VIEW_CENTER,
    LocalWebSite,
    copy_built_textbook,
    enter_interact_mode,
    extract_script_json,
    pages_of,
    run_build_cli,
)


def test_viewer_self_replicating_save_and_localstorage_autosave(
    viewer_page: Page,
    viewer_context: BrowserContext,
    built_sample_book: Path,
    tmp_path: Path,
    attach_error_listeners: Callable[[Page], dict[str, list[str]]],
) -> None:
    page = viewer_page
    tricky_text = "Saved </script><script>alert(1)</script> Note"

    # Create annotations including tricky </script> text and a line between pages
    page.evaluate(
        """(txt) => {
            const a = window.StudyMap.annotations;
            a.createItem({
                type: 'sticky',
                anchorNodeId: 'node-01',
                dx: 40,
                dy: 40,
                width: 220,
                height: 120,
                data: { text: txt, color: '#fef08a', fontSize: 14 },
            });
            a.createItem({
                type: 'connector',
                data: { start: { kind: 'node', id: 'node-01' }, end: { kind: 'node', id: 'node-01-01' } },
            });
        }""",
        tricky_text,
    )

    # Without a save dialog (Firefox, Safari) #btn-save falls back to a download
    page.evaluate("() => { window.showSaveFilePicker = undefined; }")
    with page.expect_download() as dl_info:
        page.locator("#btn-save").click()
    download = dl_info.value

    # Notes are saved as the personal copy, although the public copy was open
    assert download.suggested_filename == "study.html"
    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved_book")
    download.save_as(str(saved_book / "study.html"))

    # Open the downloaded study.html in a fresh page/context -> verify restore & zero duplicate DOM
    saved_page = viewer_context.new_page()
    errors = attach_error_listeners(saved_page)
    saved_page.goto((saved_book / "study.html").resolve().as_uri(), wait_until="load")
    saved_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state)")
    saved_page.wait_for_timeout(150)

    assert errors["pageerror"] == []
    assert errors["console_error"] == []

    restored = saved_page.evaluate(
        """() => ({
            items: window.StudyMap.state.annotations.items,
            toolbarCount: document.querySelectorAll('#toolbar').length,
            treeLayerCount: document.querySelectorAll('#tree-nodes-layer').length,
            nodeCardCount: document.querySelectorAll('#tree-nodes-layer .node-card').length,
            bundleCount: document.querySelectorAll('#study-map-bundle').length,
            annDomCount: document.querySelectorAll('.ann-item').length,
        })"""
    )
    assert restored["toolbarCount"] == 1
    assert restored["treeLayerCount"] == 1
    assert restored["nodeCardCount"] == 15
    assert restored["bundleCount"] == 1
    assert len(restored["items"]) == 2
    assert restored["annDomCount"] == 2
    assert any(i["type"] == "sticky" and i["data"]["text"] == tricky_text for i in restored["items"])
    assert any(i["type"] == "connector" and i["data"]["end"]["id"] == "node-01-01" for i in restored["items"])
    assert saved_page.title() == "Study Map Viewer（自分用）"
    assert "public_" not in saved_page.evaluate("() => window.StudyMap.persistence.getAutosaveKey()")

    # localStorage autosave & #autosave-banner restore flow on fresh book copy
    autosave_book = copy_built_textbook(built_sample_book, tmp_path / "autosave_book")
    auto_page = viewer_context.new_page()
    auto_errors = attach_error_listeners(auto_page)
    auto_page.goto((autosave_book / "index.html").resolve().as_uri(), wait_until="load")
    auto_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.persistence)")

    auto_page.evaluate(
        """() => {
            window.StudyMap.annotations.createItem({
                type: 'sticky',
                anchorNodeId: 'node-01',
                dx: 10,
                dy: 10,
                width: 180,
                height: 100,
                data: { text: 'Autosaved Draft', color: '#bfdbfe', fontSize: 14 },
            });
        }"""
    )
    # Wait past 400ms autosave debounce
    auto_page.wait_for_timeout(650)
    has_ls = auto_page.evaluate(
        "() => Boolean(localStorage.getItem(window.StudyMap.persistence.getAutosaveKey()))"
    )
    assert has_ls is True
    # The public copy keeps its own autosave, apart from notes kept in index.html before the split
    assert "_public_" in auto_page.evaluate("() => window.StudyMap.persistence.getAutosaveKey()")

    # Reload without saving -> #autosave-banner becomes visible -> click restore
    auto_page.reload(wait_until="load")
    auto_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.persistence)")
    auto_page.locator("#autosave-banner").wait_for(state="visible")
    auto_page.locator("#btn-restore-autosave").click()
    auto_page.wait_for_timeout(100)

    assert auto_page.evaluate(
        "() => window.StudyMap.state.annotations.items.some(i => i.data && i.data.text === 'Autosaved Draft')"
    ) is True
    assert not auto_page.locator("#autosave-banner").is_visible()
    assert auto_errors["pageerror"] == []
    assert auto_errors["console_error"] == []


def test_viewer_saved_file_opens_where_it_was_saved(
    viewer_page: Page, viewer_context: BrowserContext, built_sample_book: Path, tmp_path: Path
) -> None:
    page = viewer_page
    rect = page.evaluate("() => window.StudyMap.layout.getNodeRect('node-02-01-01')")
    page.evaluate(
        "([x, y]) => window.StudyMap.canvas.focusWorldPoint(x, y, 0.8)",
        [rect["x"] + 300, rect["y"] + 120],
    )
    # Moving the map is not an unsaved change
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is False
    center = page.evaluate(VIEW_CENTER)
    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    view = extract_script_json(page.evaluate("() => window.__saved.html"), "annotation-data")["view"]
    assert view["nodeId"] == "node-02-01-01" and view["scale"] == 0.8
    assert abs(view["dx"] - 300) < 1 and abs(view["dy"] - 120) < 1

    # Opened on a smaller screen, the same place is in the center; a rebuild keeps it
    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved")
    (saved_book / "study.html").write_text(page.evaluate("() => window.__saved.html"), encoding="utf-8", newline="\n")
    assert run_build_cli(saved_book, "--allow-missing-parents").returncode == 0
    reopened = viewer_context.new_page()
    reopened.set_viewport_size({"width": 1000, "height": 700})
    reopened.goto((saved_book / "study.html").resolve().as_uri())
    reopened.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state)")
    reopened.wait_for_timeout(300)
    assert reopened.evaluate("() => window.StudyMap.state.viewport.scale") == 0.8
    moved = reopened.evaluate(VIEW_CENTER)
    assert abs(moved["x"] - center["x"]) < 2 and abs(moved["y"] - center["y"]) < 2
    assert reopened.evaluate("() => window.StudyMap.state.ui.dirty") is False


def test_viewer_save_writes_to_chosen_file_even_while_typing(viewer_page: Page) -> None:
    page = viewer_page
    downloads: list[object] = []
    page.on("download", lambda download: downloads.append(download))
    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press("n")
    page.mouse.click(460, 600)
    page.wait_for_function("() => document.activeElement.tagName === 'TEXTAREA'")
    page.keyboard.type("typed then saved")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")

    saved = page.evaluate("() => window.__saved")
    assert saved["calls"] == 1
    assert saved["options"]["suggestedName"] == "study.html"
    assert 'data-edition="study"' in saved["html"] and "（自分用）</title>" in saved["html"]
    items = extract_script_json(saved["html"], "annotation-data")["items"]
    assert [item["data"]["text"] for item in items] == ["typed then saved"]
    page.wait_for_function("() => window.StudyMap.state.ui.dirty === false")
    assert downloads == []


@pytest.mark.parametrize(("outcome", "toasts"), [("cancel", 0), ("fail", 1)])
def test_viewer_unfinished_save_keeps_changes_unsaved(viewer_page: Page, outcome: str, toasts: int) -> None:
    page = viewer_page
    downloads: list[object] = []
    page.on("download", lambda download: downloads.append(download))
    page.evaluate(STUB_PICKER, outcome)
    page.evaluate("() => window.StudyMap.annotations.createItem({ type: 'sticky', data: { text: 'x' } })")
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True

    page.locator("#btn-save").click()
    page.wait_for_timeout(200)
    assert page.evaluate("() => [window.__saved.calls, window.__saved.html]") == [1, None]
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True
    assert page.locator("#toast-container .toast").count() == toasts
    assert downloads == []

    # A second attempt is still possible
    page.locator("#btn-save").click()
    page.wait_for_function("() => window.__saved.calls === 2")


def test_viewer_updates_removed_notes_from_older_files(
    viewer_context: BrowserContext,
    built_sample_book: Path,
    tmp_path: Path,
    attach_error_listeners: Callable[[Page], dict[str, list[str]]],
) -> None:
    """Frames and comments were removed. A frame is left out, and a comment becomes a sticky note with its writing.

    A hidden note is shown again and a locked one can be changed, as nothing is left to switch that with.
    Lines had no middle points, and the pen had a single colour."""
    frame = {"id": "f", "type": "frame", "width": 400, "height": 300, "data": {"title": "Old", "nodeIds": ["node-01"]}}
    comment = {"id": "c", "type": "comment", "anchorNodeId": "node-01", "dx": 30, "dy": 40, "width": 32, "height": 32,
               "data": {"title": "Question", "text": "Why?", "resolved": True, "color": "#f59e0b"}}
    sticky = {"id": "s", "type": "sticky", "anchorNodeId": "node-01", "locked": True, "visible": False,
              "data": {"text": "kept"}}
    line = {"id": "l", "type": "connector", "data": {
        "style": "bezier", "color": "#dc2626", "strokeWidth": 4, "arrowEnd": True, "label": "old",
        "start": {"kind": "point", "x": 0, "y": -500}, "end": {"kind": "point", "x": 400, "y": -400}}}
    settings = {"toolOptions": {"stickyColor": "#bbf7d0", "penColor": "#ef4444", "connectorStyle": "straight"}}
    book = copy_built_textbook(built_sample_book, tmp_path / "book")
    old = {"version": 1, "updatedAt": "2026-01-01T00:00:00Z", "items": [frame, comment, sticky, line], "settings": settings}
    (book / "study.html").write_text(
        f'<script id="annotation-data" type="application/json">{json.dumps(old)}</script>', encoding="utf-8"
    )
    assert run_build_cli(book, "--allow-missing-parents").returncode == 0

    page = viewer_context.new_page()
    errors = attach_error_listeners(page)
    page.goto((book / "study.html").resolve().as_uri())
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.persistence)")
    read_items = "() => window.StudyMap.state.annotations.items"
    converted, kept, old_line = page.evaluate(read_items)
    assert (converted["type"], converted["data"]["text"]) == ("sticky", "Question\nWhy?")
    assert [converted[key] for key in ("anchorNodeId", "dx", "dy", "width", "height")] == ["node-01", 30, 40, 220, 140]
    assert (kept["type"], kept["data"]["text"]) == ("sticky", "kept")
    assert "locked" not in kept and "visible" not in kept
    assert page.locator(".ann-sticky").all_inner_texts() == ["Question\nWhy?", "kept"]
    added = {"dash": "solid", "isBlock": False, "bends": [], "elbow": None}
    assert {key: old_line["data"][key] for key in [*line["data"], *added] if key not in ("start", "end")} == {
        **{key: value for key, value in line["data"].items() if key not in ("start", "end")}, **added}
    options = page.evaluate("() => window.StudyMap.state.toolOptions")
    assert options["stickyColor"] == "#bbf7d0" and len(options["penPresets"]) == 5
    assert "penColor" not in options and "connectorStyle" not in options
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is False

    # The same for an autosave
    page.evaluate(
        """(data) => localStorage.setItem(window.StudyMap.persistence.getAutosaveKey(),
            JSON.stringify({ updatedAt: new Date().toISOString(), data }))""",
        {**old, "items": [frame, {**comment, "data": {"text": "Why?"}}]},
    )
    page.reload()
    page.locator("#btn-restore-autosave").click()
    assert [(item["type"], item["data"]["text"]) for item in page.evaluate(read_items)] == [("sticky", "Why?")]
    assert errors == {"pageerror": [], "console_error": []}


_STATEFUL_PAGE = """<!DOCTYPE html><html><head><title>state</title></head><body>
<details><summary>More</summary><p>inside</p></details>
<label><input type="checkbox" name="done" value="1">done</label>
<select name="level"><option>a</option><option>b</option></select>
<textarea name="memo"></textarea><input type="password" name="pw">
<button id="count" type="button">0</button>
<button id="more" type="button" aria-expanded="false" aria-controls="more-panel">More</button><p id="more-panel" hidden>more</p>
<script>
  const more = document.getElementById("more");
  more.addEventListener("click", () => {
    const open = more.getAttribute("aria-expanded") !== "true";
    more.setAttribute("aria-expanded", String(open));
    document.getElementById("more-panel").hidden = !open;
  });
  const button = document.getElementById("count");
  button.addEventListener("click", () => { button.textContent = Number(button.textContent) + 1; });
  document.addEventListener("study-map:save-state", (e) => { e.detail.count = button.textContent; });
  document.addEventListener("study-map:restore-state", (e) => { button.textContent = e.detail.count; });
</script></body></html>"""


_READ_STATEFUL_PAGE = """() => [document.querySelector("details").open, document.querySelector("[name=done]").checked,
    document.querySelector("select").value, document.querySelector("textarea").value,
    document.querySelector("[name=pw]").value, document.getElementById("count").textContent,
    document.getElementById("more").getAttribute("aria-expanded")]"""


def test_viewer_page_state_survives_lod_save_and_rebuild(
    viewer_page: Page, viewer_context: BrowserContext, built_sample_book: Path, tmp_path: Path
) -> None:
    page = viewer_page
    read_accordion = "() => Array.from(document.querySelectorAll('details'), (d) => d.open)"
    read_quiz = """() => [document.querySelector('[name=quiz-1]:checked')?.value,
        Array.from(document.querySelectorAll('.quiz-feedback'), (f) => f.textContent.slice(0, 5)),
        Array.from(document.querySelectorAll('.quiz-hint'), (h) => h.open)]"""

    # Looking at pages changes nothing
    accordion = enter_interact_mode(page, "node-02-01-02")
    closed_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-02-01-02'].height")
    assert page.evaluate("() => [window.StudyMap.state.ui.dirty, window.StudyMap.state.pageStates]") == [False, {}]

    accordion.locator("summary").nth(1).click()
    page.wait_for_timeout(300)
    open_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-02-01-02'].height")
    assert open_height > closed_height + 50
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True

    quiz = enter_interact_mode(page, "node-02-01-03")
    quiz.locator("[name=quiz-1][value=a]").check()
    quiz.locator(".quiz .btn").nth(1).click()
    quiz.locator(".quiz-hint summary").nth(2).click()
    page.wait_for_timeout(300)
    quiz_before = quiz.evaluate(read_quiz)
    assert quiz_before[0] == "a" and quiz_before[1][1] != "" and quiz_before[2] == [False, False, True]

    def assert_restored(target: Page) -> None:
        assert enter_interact_mode(target, "node-02-01-02").evaluate(read_accordion) == [False, True, False, False, False, False]
        height = target.evaluate("() => window.StudyMap.state.tree.nodes['node-02-01-02'].height")
        assert abs(height - open_height) <= 1
        assert enter_interact_mode(target, "node-02-01-03").evaluate(read_quiz) == quiz_before

    # Zooming out below the LOD threshold unmounts every page
    page.evaluate("() => { window.StudyMap.canvas.fitAll(); window.StudyMap.canvas.zoomAt(0.5); }")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    assert_restored(page)

    page.evaluate(STUB_PICKER, "ok")
    page.locator("#btn-save").click()
    page.wait_for_function("() => window.__saved.html !== null")
    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved")
    saved_index = saved_book / "study.html"
    saved_index.write_text(page.evaluate("() => window.__saved.html"), encoding="utf-8", newline="\n")
    assert run_build_cli(saved_book, "--allow-missing-parents").returncode == 0

    reopened = viewer_context.new_page()
    reopened.goto(saved_index.resolve().as_uri())
    assert_restored(reopened)
    assert reopened.evaluate("() => window.StudyMap.state.ui.dirty") is False

    # Returning the page to its first state leaves nothing to save
    reopened.frame(name="node-02-01-03").locator("#quiz-reset").click()
    reopened.wait_for_timeout(300)
    assert list(reopened.evaluate("() => window.StudyMap.state.pageStates")) == ["node-02-01-02"]


def test_viewer_page_state_covers_forms_and_custom_state(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (pages_of(tmp_path) / "01_page.html").write_text(_STATEFUL_PAGE, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    index = tmp_path / "index.html"
    page = viewer_context.new_page()
    page.goto(index.resolve().as_uri())
    page.evaluate(STUB_PICKER, "ok")
    frame = enter_interact_mode(page, "node-01")
    memo = "<!--<script> </script> memo"
    frame.locator("summary").click()
    frame.locator("[name=done]").check()
    frame.locator("select").select_option("b")
    frame.locator("#count").click(click_count=3)
    frame.locator("#more").click()
    frame.locator("[name=pw]").fill("not-saved")
    frame.locator("textarea").click()
    page.keyboard.type(memo)
    # Saving straight from the text field includes the last characters
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    saved_html = page.evaluate("() => window.__saved.html")
    assert "not-saved" not in saved_html
    expected = [True, True, "b", memo, "", "3", "true"]

    # Not written to disk yet: the browser's autosave offers the state after a reload
    page.evaluate("() => window.StudyMap.persistence.autosaveLocal()")
    page.reload()
    page.locator("#autosave-banner").wait_for(state="visible")
    assert enter_interact_mode(page, "node-01").evaluate(_READ_STATEFUL_PAGE) == [False, False, "a", "", "", "0", "false"]
    page.locator("#btn-restore-autosave").click()
    page.wait_for_timeout(400)
    assert page.frame(name="node-01").evaluate(_READ_STATEFUL_PAGE) == expected

    # The saved file and a rebuild of it both keep the state
    study = tmp_path / "study.html"
    study.write_text(saved_html, encoding="utf-8", newline="\n")
    for _ in range(2):
        page = viewer_context.new_page()
        page.goto(study.resolve().as_uri())
        assert enter_interact_mode(page, "node-01").evaluate(_READ_STATEFUL_PAGE) == expected
        page.close()
        assert run_build_cli(tmp_path).returncode == 0


def test_viewer_page_state_works_with_guide_template(viewer_context: BrowserContext, tmp_path: Path) -> None:
    guide = (REPO_ROOT / "docs" / "TEXTBOOK_GUIDE.md").read_text(encoding="utf-8")
    template = guide.split("```html\n", 1)[1].split("```", 1)[0]
    (pages_of(tmp_path) / "01_example.html").write_text(template, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    page = viewer_context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((tmp_path / "index.html").resolve().as_uri())
    read = """() => [document.querySelector("input:checked").value,
        document.querySelector(".quiz-feedback").textContent.slice(0, 4),
        getComputedStyle(document.querySelector(".quiz-feedback")).display]"""

    frame = enter_interact_mode(page, "node-01")
    frame.locator("#quiz-1-a").check()
    frame.locator(".btn").click()
    page.wait_for_timeout(300)
    expected = ["a", "\u4e0d\u6b63\u89e3\u3002", "block"]
    assert frame.evaluate(read) == expected
    # The template's quiz is counted in the study records: answered, but wrong
    assert page.evaluate("() => window.StudyMap.state.records.quizResults") == {
        "node-01": {"total": 1, "answered": 1, "correct": 0}
    }

    page.evaluate("() => { window.StudyMap.canvas.setMode('nav'); window.StudyMap.canvas.zoomAt(0.2); }")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    assert enter_interact_mode(page, "node-01").evaluate(read) == expected
    assert errors == []


def test_viewer_page_loads_files_from_the_web_also_in_the_saved_file(
    viewer_context: BrowserContext, tmp_path: Path, web_site: LocalWebSite
) -> None:
    script = web_site.add("/lib.js", "text/javascript", b'document.getElementById("script").textContent = "ok";')
    style = web_site.add("/style.css", "text/css", b"#style { color: rgb(0, 128, 0); }")
    (pages_of(tmp_path) / "01_外部.html").write_text(
        f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>web</title>
<link rel="stylesheet" href="{style}"></head><body>
<h1>外から読み込む</h1>
<p id="script"></p><p id="style">色</p>
<script src="{script}"></script>
</body></html>""",
        encoding="utf-8",
    )
    assert run_build_cli(tmp_path).returncode == 0
    loaded = "() => document.getElementById('script').textContent === 'ok'"
    color = "() => getComputedStyle(document.getElementById('style')).color"

    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    frame = enter_interact_mode(page, "node-01")
    frame.wait_for_function(loaded)
    assert frame.evaluate(color) == "rgb(0, 128, 0)"

    # The copy that the save button writes shows the page the same way
    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    (tmp_path / "study.html").write_text(page.evaluate("() => window.__saved.html"), encoding="utf-8", newline="\n")
    saved = viewer_context.new_page()
    saved.goto((tmp_path / "study.html").resolve().as_uri())
    saved.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.canvas)")
    frame = enter_interact_mode(saved, "node-01")
    frame.wait_for_function(loaded)
    assert frame.evaluate(color) == "rgb(0, 128, 0)"


_SIMULATION_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>sim</title></head><body>
<button id="start" type="button">start</button>
<canvas id="figure" width="300" height="200"></canvas>
<script>
  // Drawing on a canvas changes nothing that the page's DOM observer could see
  let t = 0;
  let zoom = 1;
  const draw = () => {
    const ctx = document.getElementById("figure").getContext("2d");
    ctx.clearRect(0, 0, 300, 200);
    ctx.fillRect(10 + t * 20, 100, 10 * zoom, 10 * zoom);
  };
  document.getElementById("start").addEventListener("click", () => {
    const timer = setInterval(() => {
      t += 1;
      draw();
      if (t % 5 === 0) document.dispatchEvent(new Event("study-map:state-changed"));
      if (t === 10) clearInterval(timer);
    }, 40);
  });
  document.getElementById("figure").addEventListener("wheel", (e) => {
    e.preventDefault();
    zoom *= 2;
    draw();
  }, { passive: false });
  document.addEventListener("study-map:save-state", (e) => { e.detail.t = t; e.detail.zoom = zoom; });
  document.addEventListener("study-map:restore-state", (e) => { t = e.detail.t; zoom = e.detail.zoom; draw(); });
</script></body></html>"""


def test_viewer_keeps_the_state_of_a_figure_and_a_simulation_drawn_on_a_canvas(
    viewer_context: BrowserContext, tmp_path: Path
) -> None:
    (pages_of(tmp_path) / "01_sim.html").write_text(_SIMULATION_PAGE, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    custom = "(window.StudyMap.state.pageStates['node-01'] || {}).custom || {}"

    # Zooming the figure with the wheel is the first action, and no click follows
    frame = enter_interact_mode(page, "node-01")
    figure = frame.locator("#figure").bounding_box()
    assert figure is not None
    page.mouse.move(figure["x"] + 20, figure["y"] + 20)
    page.mouse.wheel(0, 100)
    page.wait_for_function(f"() => ({custom}).zoom === 2")

    # The steps after the click are kept because the page tells when its state changed
    frame.click("#start")
    frame.wait_for_function("() => t === 10")
    page.wait_for_function(f"() => ({custom}).t === 10")

    # Unmounting the page (a far view shows its picture) and showing it again restores both
    page.evaluate("() => window.StudyMap.canvas.zoomAt(0.2 / window.StudyMap.state.viewport.scale)")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    frame = enter_interact_mode(page, "node-01")
    frame.wait_for_function("() => t === 10 && zoom === 2")
