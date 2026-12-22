from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest
from playwright.sync_api import BrowserContext, Page

from conftest import (
    REPO_ROOT,
    STUB_PICKER,
    VIEW_CENTER,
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

    # Create annotations including tricky </script> text and a frame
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
                type: 'frame',
                anchorNodeId: null,
                dx: 0,
                dy: 0,
                width: 400,
                height: 300,
                data: { title: 'Saved Frame', nodeIds: ['node-01-01'], padding: 40, color: '#64748b' },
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
    assert any(i["type"] == "frame" and i["data"]["nodeIds"] == ["node-01-01"] for i in restored["items"])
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


@pytest.mark.parametrize("key", ["n", "c"])
def test_viewer_save_writes_to_chosen_file_even_while_typing(viewer_page: Page, tmp_path: Path, key: str) -> None:
    page = viewer_page
    downloads: list[object] = []
    page.on("download", lambda download: downloads.append(download))
    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press(key)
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
    accordion = enter_interact_mode(page, "node-01-01-01")
    closed_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
    assert page.evaluate("() => [window.StudyMap.state.ui.dirty, window.StudyMap.state.pageStates]") == [False, {}]

    accordion.locator("summary").nth(1).click()
    page.wait_for_timeout(300)
    open_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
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
        assert enter_interact_mode(target, "node-01-01-01").evaluate(read_accordion) == [False, True, False]
        height = target.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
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
    assert list(reopened.evaluate("() => window.StudyMap.state.pageStates")) == ["node-01-01-01"]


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
    read = """() => [document.querySelector("details").open, document.querySelector("input:checked").value,
        document.querySelector(".quiz-feedback").textContent.slice(0, 4),
        getComputedStyle(document.querySelector(".quiz-feedback")).display]"""

    frame = enter_interact_mode(page, "node-01")
    frame.locator("summary").click()
    frame.locator("#quiz-1-a").check()
    frame.locator(".btn").click()
    page.wait_for_timeout(300)
    expected = [True, "a", "\u4e0d\u6b63\u89e3\u3002", "block"]
    assert frame.evaluate(read) == expected
    # The template's quiz is counted in the study records: answered, but wrong
    assert page.evaluate("() => window.StudyMap.state.records.quizResults") == {
        "node-01": {"total": 1, "answered": 1, "correct": 0}
    }

    page.evaluate("() => { window.StudyMap.canvas.setMode('nav'); window.StudyMap.canvas.zoomAt(0.2); }")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    assert enter_interact_mode(page, "node-01").evaluate(read) == expected
    assert errors == []
