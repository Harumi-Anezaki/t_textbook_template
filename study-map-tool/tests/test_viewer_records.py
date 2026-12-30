from __future__ import annotations

from pathlib import Path

from playwright.sync_api import BrowserContext, Page

from conftest import (
    STUB_PICKER,
    VIEW_CENTER,
    copy_built_textbook,
    enter_interact_mode,
    extract_script_json,
    wait_view_still,
)


_RECORDS = "() => JSON.parse(JSON.stringify(window.StudyMap.state.records))"


# Green pixels, which the minimap uses only for pages marked as done (the view box tints them blue)
_MINIMAP_DONE_PIXELS = """() => { const c = document.getElementById('minimap-canvas');
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0;
    for (let i = 0; i < d.length; i += 4) if (d[i + 1] - d[i] > 40 && d[i + 1] - d[i + 2] > 15) n += 1;
    return n; }"""


def _open_study_copy(context: BrowserContext, book: Path) -> Page:
    page = context.new_page()
    page.goto((book / "study.html").resolve().as_uri())
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state && window.StudyMap.records)")
    page.wait_for_timeout(300)
    return page


def test_viewer_study_records_and_settings_are_saved_and_restored(
    viewer_page: Page, viewer_context: BrowserContext, built_sample_book: Path, tmp_path: Path
) -> None:
    page = viewer_page
    # The read mark on a card is a checkbox; clicking it does not start using the page
    page.evaluate("() => window.StudyMap.canvas.focusNode('node-01')")
    page.locator('.node-card[data-node-id="node-01"] .node-read-toggle').click()
    assert page.evaluate(_RECORDS)["readPages"] == ["node-01"]
    assert page.evaluate("() => [window.StudyMap.state.mode, window.StudyMap.state.ui.dirty]") == ["nav", True]
    assert page.locator('.node-card[data-node-id="node-02"] .node-read-toggle').count() == 0

    page.keyboard.press("p")
    page.locator("#pen-presets button").nth(1).click()
    page.locator("#pen-presets button").nth(1).click()
    page.locator("#tool-panel-popup .color-add input").fill("#123456")
    read_pen = "() => { const o = window.StudyMap.state.toolOptions; return [o.penPreset, o.penPresets[1], o.customColors]; }"
    pen = [1, {"color": "#123456", "width": 3}, ["#123456"]]
    assert page.evaluate(read_pen) == pen

    # Quiz results come from the page once the user answers
    quiz = enter_interact_mode(page, "node-02-01-03")
    quiz.locator("[name=quiz-1][value=b]").check()
    quiz.locator(".quiz .btn").nth(0).click()
    quiz.locator("[name=quiz-2][value=c]").check()
    quiz.locator(".quiz .btn").nth(1).click()
    page.wait_for_function("() => (window.StudyMap.state.records.quizResults['node-02-01-03'] || {}).answered === 2")
    assert page.evaluate(_RECORDS)["quizResults"] == {"node-02-01-03": {"total": 3, "answered": 2, "correct": 1}}
    assert page.locator(".page-nav-read").inner_text().strip() == "済"
    # The page shows its own title, so the header and the part above the minimap show only the number
    nav_text = page.locator("#page-nav").inner_text()
    assert "02-01-03" in nav_text and "確認クイズ" not in nav_text
    header = page.locator('.node-card[data-node-id="node-02-01-03"] .node-card-header')
    assert header.inner_text().strip() == "02-01-03" and "確認クイズ" in header.get_attribute("title")
    page.locator("#page-nav-read").check()
    assert page.evaluate(_RECORDS)["readPages"] == ["node-01", "node-02-01-03"]
    page.wait_for_function("() => (window.StudyMap.state.records.studyTime['node-02-01-03'] || 0) >= 1.5")

    page.locator("#btn-toggle-records").click()
    assert "2 / 14" in page.locator("#record-summary").inner_text()
    assert "正解 1 / 解答 2（全 5 問）" in page.locator("#record-summary").inner_text()
    page.locator("#btn-add-bookmark").click()
    page.locator(".bookmark-name").fill("復習するところ")
    page.locator(".bookmark-name").press("Enter")
    mark = page.evaluate(_RECORDS)["bookmarks"][0]
    assert mark["name"] == "復習するところ" and mark["nodeId"] == "node-02-01-03"
    rows = page.locator(".record-page-row")
    assert rows.count() == 14 and rows.nth(11).locator(".record-read-toggle").is_checked()
    # The cross that closes the panel can be seen
    close = page.locator("#record-close")
    assert close.locator("svg").evaluate("(el) => getComputedStyle(el).stroke") != "none"
    close.click()
    assert page.locator("#record-panel").is_hidden()

    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    saved = extract_script_json(page.evaluate("() => window.__saved.html"), "annotation-data")
    assert saved["records"]["readPages"] == ["node-01", "node-02-01-03"]
    assert saved["records"]["studyTime"]["node-02-01-03"] >= 1
    assert saved["settings"]["interactNodeId"] == "node-02-01-03"
    assert saved["settings"]["toolOptions"]["penPresets"][1]["color"] == "#123456"

    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved")
    (saved_book / "study.html").write_text(page.evaluate("() => window.__saved.html"), encoding="utf-8", newline="\n")
    reopened = _open_study_copy(viewer_context, saved_book)
    records = reopened.evaluate(_RECORDS)
    assert records["readPages"] == saved["records"]["readPages"]
    assert records["quizResults"] == saved["records"]["quizResults"]
    assert records["bookmarks"] == saved["records"]["bookmarks"]
    state = reopened.evaluate(
        "() => [window.StudyMap.state.mode, window.StudyMap.state.activeInteractNodeId, window.StudyMap.state.ui.dirty]"
    )
    assert state == ["interact", "node-02-01-03", False]
    assert reopened.evaluate(read_pen) == pen
    assert reopened.locator("#page-nav-read").is_checked()
    assert reopened.locator('.node-card[data-node-id="node-02-01-03"]').get_attribute("class").count("is-read") == 1

    # A bookmark brings back the place where it was added
    rect = reopened.evaluate("() => window.StudyMap.layout.getNodeRect('node-02-01-03')")
    expected = {"x": rect["x"] + mark["dx"], "y": rect["y"] + mark["dy"]}
    reopened.evaluate("() => window.StudyMap.canvas.focusNode('node-01')")
    reopened.locator("#btn-toggle-records").click()
    reopened.locator(".bookmark-row button", has_text="移動").click()
    wait_view_still(reopened)
    center = reopened.evaluate(VIEW_CENTER)
    assert abs(center["x"] - expected["x"]) < 2 and abs(center["y"] - expected["y"]) < 2
    assert reopened.evaluate("() => window.StudyMap.state.viewport.scale") == mark["scale"]


def test_viewer_reset_returns_everything_to_plain(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("n")
    page.mouse.click(460, 600)
    page.keyboard.type("note")
    page.keyboard.press("Escape")
    page.locator('#sticky-colors [data-color="#1d1d1d"]').click()
    assert page.evaluate("() => window.StudyMap.state.toolOptions.stickyColor") == "#1d1d1d"
    page.evaluate("""() => {
        window.StudyMap.records.setRead('node-01', true);
        window.StudyMap.state.pageStates['node-01-01-01'] = { controls: { 'details:0': true } };
        window.StudyMap.persistence.readView() && window.StudyMap.records.addBookmark(
            window.StudyMap.persistence.readView(), 'mark');
    }""")
    assert page.evaluate(_MINIMAP_DONE_PIXELS) > 0
    before = page.evaluate("() => [window.StudyMap.state.annotations.items.length, window.StudyMap.state.records]")
    assert before[0] == 1 and before[1]["readPages"] == ["node-01"] and len(before[1]["bookmarks"]) == 1

    # Cancelling, by button or by Esc, changes nothing
    page.locator("#btn-toggle-records").click()
    for close in ("button", "Escape"):
        page.locator("#btn-reset-all").click()
        assert page.locator("#reset-dialog").is_visible()
        if close == "button":
            page.locator("#btn-reset-cancel").click()
        else:
            page.keyboard.press("Escape")
        assert page.locator("#reset-dialog").is_hidden()
        assert page.evaluate("() => window.StudyMap.state.annotations.items.length") == 1
    assert page.locator("#record-panel").is_visible()

    page.locator("#btn-reset-all").click()
    page.locator("#btn-reset-confirm").click()
    state = page.evaluate("""() => { const s = window.StudyMap.state; return {
        items: s.annotations.items.length, pageStates: s.pageStates, read: s.records.readPages,
        bookmarks: s.records.bookmarks, quiz: s.records.quizResults, undo: s.history.undoStack.length,
        sticky: s.toolOptions.stickyColor, mode: s.mode, dirty: s.ui.dirty }; }""")
    assert state == {
        "items": 0, "pageStates": {}, "read": [], "bookmarks": [], "quiz": {}, "undo": 0,
        "sticky": "#fef08a", "mode": "nav", "dirty": True,
    }
    assert page.locator(".node-read-toggle:checked").count() == 0
    assert page.evaluate(_MINIMAP_DONE_PIXELS) == 0
    assert "0 / 14" in page.locator("#record-summary").inner_text()
    # The reset reaches the browser autosave, so a reload does not bring the notes back silently
    page.wait_for_function("""() => {
        const raw = localStorage.getItem(window.StudyMap.persistence.getAutosaveKey());
        return raw !== null && JSON.parse(raw).data.items.length === 0;
    }""")
