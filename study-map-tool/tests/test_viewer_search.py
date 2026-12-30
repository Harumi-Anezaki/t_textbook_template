from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

import pytest
from playwright.sync_api import BrowserContext, Page

from conftest import enter_interact_mode, ensure_close_lod_on_node, pages_of, run_build_cli, wait_view_still


def test_viewer_search_minimap_and_lod_switching(viewer_page: Page) -> None:
    page = viewer_page

    # Search: Ctrl+F opens and focuses; pressing Ctrl+F again keeps it open (never toggles closed)
    page.keyboard.press("Control+f")
    assert page.locator("#search-bar").is_visible()
    assert page.evaluate("() => document.activeElement === document.getElementById('search-input')") is True

    page.keyboard.press("Control+f")
    assert page.locator("#search-bar").is_visible()
    assert page.evaluate("() => document.activeElement === document.getElementById('search-input')") is True

    page.locator("#search-input").fill("ハッシュ表")
    page.wait_for_timeout(100)
    assert page.evaluate("() => window.StudyMap.state.search.results.length") >= 1
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")

    # Minimap click/drag moves viewport pan
    pan_before = page.evaluate("() => ({ panX: window.StudyMap.state.viewport.panX, panY: window.StudyMap.state.viewport.panY })")
    mm_box = page.locator("#minimap-canvas").bounding_box()
    assert mm_box is not None
    page.mouse.click(mm_box["x"] + mm_box["width"] * 0.8, mm_box["y"] + mm_box["height"] * 0.8)
    page.wait_for_timeout(80)
    pan_after = page.evaluate("() => ({ panX: window.StudyMap.state.viewport.panX, panY: window.StudyMap.state.viewport.panY })")
    assert pan_after != pan_before

    # LOD switching: scale < 0.45 -> .node-thumb <img>, zero <iframe>
    page.evaluate(
        """() => {
            const sm = window.StudyMap;
            sm.canvas.fitAll();
            while (sm.state.viewport.scale >= 0.45) {
                sm.canvas.zoomAt(0.7, 640, 400);
            }
        }"""
    )
    page.wait_for_timeout(120)
    assert page.evaluate("() => window.StudyMap.state.viewport.scale < 0.45") is True
    assert page.locator(".node-card img.node-thumb").count() >= 1
    assert page.locator(".node-card iframe.node-frame").count() == 0

    # LOD switching: scale >= 0.45 -> mounts <iframe> on visible node
    ensure_close_lod_on_node(page, "node-01", min_scale=0.6)
    assert page.locator('.node-card[data-node-id="node-01"] iframe.node-frame').count() == 1
    assert page.locator('.node-card[data-node-id="node-01"] img.node-thumb').count() == 0


_VIEW = "() => { const v = window.StudyMap.state.viewport; return [v.scale, v.panX, v.panY]; }"


# The world point shown at the center, which does not depend on the scale
_CENTER_Y = "() => { const v = window.StudyMap.state.viewport; return ((window.innerHeight + 40) / 2 - v.panY) / v.scale; }"


def test_viewer_search_moves_between_matches_with_animation(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("Control+f")
    page.locator("#search-input").fill("二分")
    hits = page.evaluate("() => window.StudyMap.state.search.results.map(r => [r.kind, r.nodeId, r.index])")
    first = hits.index(["page-text", "node-02-01", 0])
    assert hits[first + 1] == ["page-text", "node-02-01", 1]
    row = '#search-results [data-result-index="{}"]'

    page.locator(row.format(first)).click()
    page.wait_for_function("() => document.querySelector('iframe[name=\"node-02-01\"]')")
    wait_view_still(page)
    frame = page.frame(name="node-02-01")
    frame.evaluate("() => { window.__sameFrame = true; }")

    # A second match in the same page is reached by one smooth move, without reloading the page
    start = page.evaluate(_VIEW)
    page.locator(row.format(first + 1)).click()
    page.wait_for_timeout(90)
    middle = page.evaluate(_VIEW)
    assert page.evaluate("() => window.StudyMap.state.viewport.isAnimating") is True
    wait_view_still(page)
    end = page.evaluate(_VIEW)
    end_center = page.evaluate(_CENTER_Y)
    assert middle != start and middle != end and abs(end[2] - start[2]) > 20
    assert frame.evaluate("() => window.__sameFrame") is True

    # Zooming during the move stops it there
    page.locator(row.format(first)).click()
    page.wait_for_timeout(40)
    page.evaluate("() => window.StudyMap.canvas.zoomAt(1.05)")
    page.wait_for_timeout(60)
    assert page.evaluate("() => window.StudyMap.state.viewport.isAnimating") is False

    # With reduced motion the view jumps
    page.emulate_media(reduced_motion="reduce")
    page.locator(row.format(first + 1)).click()
    for _ in range(6):
        assert page.evaluate("() => window.StudyMap.state.viewport.isAnimating") is False
        page.wait_for_timeout(50)
    assert abs(page.evaluate(_CENTER_Y) - end_center) < 30


def test_viewer_search_finds_page_text_and_highlights_it(viewer_page: Page) -> None:
    page = viewer_page
    page.evaluate("() => window.StudyMap.canvas.fitAll()")
    page.evaluate(
        """() => window.StudyMap.annotations.createItem({
            type: 'sticky', anchorNodeId: 'node-01', dx: 10, dy: 10, width: 160, height: 90,
            data: { text: '空になる時を復習する', color: '#fef08a', fontSize: 14 },
        })"""
    )
    page.keyboard.press("Control+f")
    assert "検索します" in page.locator("#search-results").text_content()

    # The text of a closed section is found although no page is loaded at this scale
    page.locator("#search-input").fill("  空になる ")
    assert page.locator("iframe.node-frame").count() == 0
    results = page.evaluate("() => window.StudyMap.state.search.results.map(r => [r.kind, r.nodeId || r.type])")
    assert results == [["page-text", "node-02-01-02"], ["annotation", "sticky"]]
    assert page.locator(".search-group-title").all_text_contents() == ["教材1", "書き込み1"]
    assert page.locator("#search-results mark").all_text_contents() == ["空になる", "空になる"]
    assert page.locator("#search-count").text_content() == "1 / 2"

    # Choosing it shows the page live, highlights the match and says it is in a closed part
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('.toast')")
    wait_view_still(page)
    frame = page.frame(name="node-02-01-02")
    assert frame is not None
    assert "閉じている部分" in page.locator(".toast").first.text_content()
    assert page.evaluate("() => window.StudyMap.state.viewport.scale") >= 0.45
    highlights = "() => [...CSS.highlights.keys()].sort().map(k => k + ':' + CSS.highlights.get(k).size)"
    assert frame.evaluate(highlights) == ["study-map-search:1", "study-map-search-active:1"]
    assert page.evaluate("() => window.StudyMap.state.pageStates") == {}

    # A shown match is centered left of the search panel
    frame.evaluate("() => { document.getElementById('exercise-2-solution').open = true; }")
    for width, height in ((900, 600), (1280, 800)):
        page.set_viewport_size({"width": width, "height": height})
        page.locator("#search-input").fill("空になる")
        page.keyboard.press("Enter")
        wait_view_still(page)
        box = frame.evaluate(
            """() => { const r = CSS.highlights.get('study-map-search-active').values().next().value.getBoundingClientRect();
                return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; }"""
        )
        frame_box = page.locator('iframe[name="node-02-01-02"]').bounding_box()
        panel_left = page.locator("#search-bar").bounding_box()["x"]
        scale = page.evaluate("() => window.StudyMap.state.viewport.scale")
        assert abs(frame_box["x"] + box["x"] * scale - panel_left / 2) < 40, width

    # Closing the search removes the highlights
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert frame.evaluate(highlights) == []

    page.keyboard.press("Control+f")
    page.keyboard.press("Enter")
    assert page.evaluate("() => window.StudyMap.state.selection.ids.length") == 1


# Each word sits in a different kind of part
_CLOSED_PARTS_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>closed parts</title></head><body>
<h1>閉じた部分</h1>
<p>見えている本文</p>
<details id="outer"><summary>外側の要約</summary><p>外側の中身</p>
<details><summary>内側の要約</summary><p>内側の中身</p></details></details>
<div hidden><p>隠した中身</p></div>
</body></html>"""

# Asks the page for each word in turn, as the viewer does, and collects whether the match is hidden
_LOCATE_WORDS = """async (words) => {
    const target = document.querySelector('iframe[name="node-01"]').contentWindow;
    const located = [];
    for (const [i, word] of words.entries()) {
        const requestId = 'closed-parts-' + i;
        located.push(await new Promise((resolve) => {
            const onMessage = (event) => {
                const data = event.data || {};
                if (event.source !== target || data.type !== 'search-located' || data.requestId !== requestId) return;
                window.removeEventListener('message', onMessage);
                resolve([data.hidden, data.rect.y]);
            };
            window.addEventListener('message', onMessage);
            target.postMessage({ type: 'search-highlight', query: word, activeIndex: 0, requestId }, '*');
        }));
    }
    return located;
}"""


def test_viewer_search_tells_which_matches_are_in_closed_parts(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (pages_of(tmp_path) / "01_page.html").write_text(_CLOSED_PARTS_PAGE, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    frame = enter_interact_mode(page, "node-01")

    words = ["見えている本文", "外側の要約", "外側の中身", "内側の要約", "内側の中身", "隠した中身"]
    located = page.evaluate(_LOCATE_WORDS, words)
    assert [hidden for hidden, _ in located] == [False, False, True, True, True, True]

    # Text in a closed <details> inside another one is placed at the outer summary, the part that can be seen
    outer_top = frame.evaluate("() => document.getElementById('outer').getBoundingClientRect().top + window.scrollY")
    assert [y for _, y in located[2:5]] == [outer_top] * 3


def test_viewer_page_nav_steps_through_pages_in_number_order(viewer_page: Page) -> None:
    page = viewer_page
    nav = page.locator("#page-nav")
    page.evaluate("() => window.StudyMap.canvas.setMode('interact')")
    assert nav.is_hidden() and page.locator("#interact-banner").is_visible()

    # node-02 is only a placeholder in this book, so it is skipped
    order = [
        "node-01", "node-01-01", "node-01-01-01", "node-01-01-02", "node-01-01-03", "node-01-02", "node-01-03",
        "node-01-04", "node-02-01", "node-02-01-01", "node-02-01-02", "node-02-01-03", "node-02-02", "node-02-03",
    ]
    assert page.evaluate("() => window.StudyMap.pageNav.getPageOrder()") == order
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01')")
    assert nav.is_visible()
    assert page.locator("#btn-page-prev").is_disabled()
    assert page.locator("#page-nav-position").text_content() == f"1 / {len(order)}"
    assert page.locator("#btn-page-next").get_attribute("title").startswith("次の教材：01-01 ")

    for index, node_id in enumerate(order[1:], start=2):
        page.locator("#btn-page-next").click()
        assert page.evaluate("() => window.StudyMap.state.activeInteractNodeId") == node_id
        assert page.locator("#page-nav-number").text_content() == node_id.removeprefix("node-")
        assert page.locator("#page-nav-position").text_content() == f"{index} / {len(order)}"
        wait_view_still(page)
        # The page is shown live and can be used right away
        card = page.locator(f'.node-card[data-node-id="{node_id}"]').bounding_box()
        assert 0 < card["y"] < 800 and card["x"] < 1280 and card["x"] + card["width"] > 0
        page.wait_for_function(f"() => document.querySelector('iframe[name=\"{node_id}\"]')")
    assert page.locator("#btn-page-next").is_disabled()

    page.locator("#btn-page-prev").click()
    assert page.evaluate("() => window.StudyMap.state.activeInteractNodeId") == "node-02-02"
    page.keyboard.press("Escape")
    assert page.evaluate("() => window.StudyMap.state.mode") == "nav" and nav.is_hidden()


def test_viewer_page_starts_at_the_top_of_the_window(viewer_page: Page) -> None:
    page = viewer_page
    side_bar = page.locator("#side-bar").bounding_box()
    assert side_bar is not None
    for scale in (0.6, 1, 2):
        for node_id, is_tall in (("node-02-01", False), ("node-02-01-03", True)):
            page.evaluate("(s) => window.StudyMap.canvas.zoomAt(s / window.StudyMap.state.viewport.scale, 640, 400)", scale)
            page.evaluate("(id) => window.StudyMap.pageNav.goTo(id)", node_id)
            wait_view_still(page)
            card = page.locator(f'.node-card[data-node-id="{node_id}"]')
            box, link = card.bounding_box(), card.locator(".node-open-link").bounding_box()
            assert box is not None and link is not None
            # The number and the link above a tall page are in view, at the same small distance at every zoom.
            # A page that fits has as much room above them as below it, up to the width of its border
            above, below = link["y"], 800 - box["y"] - box["height"]
            if is_tall:
                assert abs(above - 12) < 1.5 and below < 0, (scale, node_id, above, below)
            else:
                assert above > 12 and abs(above - below) < 2 * scale + 1, (scale, node_id, above, below)
            # It stands in the middle beside the side bar. The inside of a page too wide for that starts at the left
            left, right = box["x"], side_bar["x"] - box["x"] - box["width"]
            if scale == 2:
                assert abs(left + 2 * scale - 12) < 1.5 and right < 0, (scale, node_id, left, right)
            else:
                assert left > 12 and abs(left - right) < 1, (scale, node_id, left, right)


@pytest.mark.parametrize("scale", [0.3, 0.6])
def test_viewer_repeated_clicks_and_link_open_pages(viewer_page: Page, scale: float) -> None:
    page = viewer_page
    page.evaluate(
        """(scale) => {
            const c = window.StudyMap.canvas;
            c.focusNode('node-01-01');
            c.zoomAt(scale / window.StudyMap.state.viewport.scale);
        }""",
        scale,
    )
    page.wait_for_timeout(500)
    status = "() => [window.StudyMap.state.mode, window.StudyMap.state.activeInteractNodeId]"
    view = "() => JSON.stringify(window.StudyMap.state.viewport)"
    card = page.locator('.node-card[data-node-id="node-01-01"]')

    def point() -> tuple[float, float]:
        box = card.bounding_box()
        assert box is not None
        return box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.3

    def click_times(count: int) -> None:
        x, y = point()
        page.mouse.move(x, y)
        for i in range(count):
            page.mouse.down(click_count=i + 1)
            page.mouse.up(click_count=i + 1)
            page.wait_for_timeout(80)

    def reset() -> None:
        page.wait_for_timeout(600)
        page.keyboard.press("Escape")
        page.evaluate("(v) => { Object.assign(window.StudyMap.state.viewport, JSON.parse(v)); }", view_before)
        page.evaluate("() => window.StudyMap.canvas.setMode('nav')")

    view_before = page.evaluate(view)

    # Two clicks enter interact mode without opening a tab
    click_times(2)
    assert page.evaluate(status) == ["interact", "node-01-01"]
    page.wait_for_timeout(600)
    assert len(page.context.pages) == 1
    reset()

    # Three clicks open the page in a new tab and leave the map as it was
    with page.context.expect_page() as opened:
        click_times(3)
    opened.value.wait_for_load_state()
    assert unquote(opened.value.url).endswith("/lessons/01-01_O記法.html")
    assert page.evaluate(status) == ["nav", None]
    assert page.evaluate(view) == view_before
    opened.value.close()

    # In interact mode the first click already selects the page
    page.wait_for_timeout(600)
    page.evaluate("() => window.StudyMap.canvas.setMode('interact')")
    with page.context.expect_page() as opened:
        click_times(3)
    opened.value.close()
    assert page.evaluate(status) == ["interact", "node-01-01"]
    reset()

    # The link opens the page, but a drag that starts on it only pans
    link = card.locator("a.node-open-link")
    link_box, card_box = link.bounding_box(), card.bounding_box()
    assert link_box is not None and card_box is not None
    assert link_box["y"] + link_box["height"] <= card_box["y"]
    assert abs(link_box["x"] + link_box["width"] - card_box["x"] - card_box["width"]) < 4
    x, y = link_box["x"] + link_box["width"] / 2, link_box["y"] + link_box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y + 30, steps=4)
    page.mouse.up()
    page.wait_for_timeout(300)
    assert len(page.context.pages) == 1
    assert page.evaluate(view) != view_before
    with page.context.expect_page() as opened:
        link.click()
    assert unquote(opened.value.url).endswith("/lessons/01-01_O記法.html")
    opened.value.close()
    assert page.locator(".node-card.is-virtual a.node-open-link").count() == 0


def test_viewer_quick_click_elsewhere_reaches_selected_page(viewer_page: Page) -> None:
    page = viewer_page
    ensure_close_lod_on_node(page, "node-02-01-02")
    page.evaluate("() => window.StudyMap.canvas.setMode('interact')")
    box = page.locator('.node-card[data-node-id="node-02-01-02"]').bounding_box()
    assert box is not None
    summary = page.frame_locator('iframe[name="node-02-01-02"]').locator("summary").first
    target = summary.bounding_box()
    assert target is not None
    # Click a little above the summary: the top of a tall page may be off the screen
    page.mouse.click(box["x"] + 20, target["y"] - 30)
    page.mouse.move(target["x"] + 60, target["y"] + 10, steps=3)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(100)
    assert summary.evaluate("(el) => el.parentElement.open") is True


# Links to a page of the book written raw and encoded, to a page the book does not have, and to a spot in this page
_LINKING_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>links</title></head><body>
<h1>リンク</h1>
<p><a id="raw" href="./01-01_子ページ.html" target="_blank" rel="noopener">子ページ</a></p>
<p><a id="encoded" href="./01-01_%E5%AD%90%E3%83%9A%E3%83%BC%E3%82%B8.html" target="_blank" rel="noopener">子ページ</a></p>
<p><a id="missing" href="./02_missing.html" target="_blank" rel="noopener">ないページ</a></p>
<p id="spot"><a id="here" href="#spot">このページの中</a></p>
</body></html>"""

_LINKED_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>linked</title></head><body>
<h1>子ページ</h1><p>リンク先</p>
</body></html>"""


def test_viewer_link_to_another_page_moves_the_map_there(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (pages_of(tmp_path) / "01_リンク.html").write_text(_LINKING_PAGE, encoding="utf-8")
    (pages_of(tmp_path) / "01-01_子ページ.html").write_text(_LINKED_PAGE, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    active = "() => window.StudyMap.state.activeInteractNodeId"
    view = "() => { const v = window.StudyMap.state.viewport; return [v.x, v.y, v.scale]; }"

    # A plain click moves the map to the linked page, in the same tab, however the link is written
    for link in ["#raw", "#encoded"]:
        frame = enter_interact_mode(page, "node-01")
        frame.locator(link).click()
        page.wait_for_function(f"() => ({active})() === 'node-01-01'")
        wait_view_still(page)
        card = page.locator('.node-card[data-node-id="node-01-01"]').bounding_box()
        assert card is not None
        assert card["y"] >= 0 and card["y"] + card["height"] <= 800
        assert len(viewer_context.pages) == 1

    # With Ctrl the browser opens the page in a new tab, and the map stays as it was
    frame = enter_interact_mode(page, "node-01")
    with viewer_context.expect_page() as opened:
        frame.locator("#raw").click(modifiers=["Control"])
    opened.value.wait_for_url(lambda url: unquote(url).endswith("/lessons/01-01_子ページ.html"))
    opened.value.close()
    assert page.evaluate(active) == "node-01"

    # A page the map does not have is only reported; a link to a spot in the same page is left to the page
    wait_view_still(page)
    view_before = page.evaluate(view)
    frame.locator("#missing").click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('#toast-container .toast')].some((t) => t.textContent.endsWith('02_missing.html'))"
    )
    frame.locator("#here").click()
    page.wait_for_timeout(300)
    assert page.evaluate(active) == "node-01" and page.evaluate(view) == view_before
    assert len(viewer_context.pages) == 1

    # A page opened on its own keeps its links as they are
    alone = viewer_context.new_page()
    alone.goto((pages_of(tmp_path) / "01_リンク.html").resolve().as_uri())
    with viewer_context.expect_page() as opened:
        alone.locator("#raw").click()
    opened.value.wait_for_url(lambda url: unquote(url).endswith("/lessons/01-01_子ページ.html"))
