from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
import pytest
from playwright.sync_api import Browser, BrowserContext, Page

from conftest import LocalWebSite, ensure_close_lod_on_node, enter_interact_mode, pages_of, run_build_cli


def _nodes_overlap(rects: list[dict[str, float]]) -> bool:
    for i in range(len(rects)):
        a = rects[i]
        for j in range(i + 1, len(rects)):
            b = rects[j]
            if (
                a["x"] < b["x"] + b["width"]
                and a["x"] + a["width"] > b["x"]
                and a["y"] < b["y"] + b["height"]
                and a["y"] + a["height"] > b["y"]
            ):
                return True
    return False


def test_viewer_initial_load_tree_and_modes(viewer_page: Page) -> None:
    page = viewer_page

    # Default mode is nav, 6 tree nodes (including virtual node-02), zero overlaps
    state_info = page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const nodes = Object.values(sm.state.tree.nodes);
            const rects = nodes.map(n => sm.layout.getNodeRect(n.id));
            return {
                mode: sm.state.mode,
                rootIds: sm.state.tree.rootIds,
                nodeCount: nodes.length,
                rects,
            };
        }"""
    )
    assert state_info["mode"] == "nav"
    assert state_info["rootIds"] == ["node-01", "node-02"]
    assert state_info["nodeCount"] == 15
    assert not _nodes_overlap(state_info["rects"])
    assert page.locator("#tree-nodes-layer .node-card").count() == 15
    assert page.locator("#tree-edges-layer path").count() >= 4

    # Focus a real node at close LOD so iframe is mounted
    ensure_close_lod_on_node(page, "node-01-01-01", min_scale=0.6)

    # In nav mode, iframe and annotation overlay have pointer-events: none
    pe_nav = page.evaluate(
        """() => {
            const iframe = document.querySelector('.node-card[data-node-id="node-01-01-01"] iframe.node-frame');
            const annLayer = document.getElementById('annotation-items-layer');
            return {
                iframe: getComputedStyle(iframe).pointerEvents,
                ann: getComputedStyle(annLayer).pointerEvents,
            };
        }"""
    )
    assert pe_nav["iframe"] == "none"
    assert pe_nav["ann"] == "none"

    # Switch to interact mode with 'I' and exit via #btn-exit-interact
    page.keyboard.press("i")
    assert page.evaluate("() => window.StudyMap.state.mode") == "interact"
    assert page.locator("#interact-banner").is_visible()
    page.locator("#btn-exit-interact").click()
    assert page.evaluate("() => window.StudyMap.state.mode") == "nav"

    # Double-click node-01-01-01 -> enters interact mode on that node
    card = page.locator('.node-card[data-node-id="node-01-01-01"]')
    box = card.bounding_box()
    assert box is not None
    page.mouse.dblclick(box["x"] + min(80.0, box["width"] / 2), box["y"] + 20.0)
    page.wait_for_function(
        "() => window.StudyMap.state.mode === 'interact' && window.StudyMap.state.activeInteractNodeId === 'node-01-01-01'"
    )
    # The page takes clicks once a third click is no longer expected
    page.wait_for_function(
        """() => {
            const iframe = document.querySelector('.node-card[data-node-id="node-01-01-01"] iframe.node-frame');
            return getComputedStyle(iframe).pointerEvents === 'auto';
        }""",
        timeout=1500,
    )

    # Focus inside the iframe and press Escape -> resize_notifier forwards Escape to exit interact mode
    iframe_loc = page.frame_locator('.node-card[data-node-id="node-01-01-01"] iframe.node-frame')
    iframe_loc.locator("h1, h2, p, body").first.click()
    page.keyboard.press("Escape")
    page.wait_for_function("() => window.StudyMap.state.mode === 'nav'")

    # Switch to annotate mode via 'V' and back to nav via 'H'
    page.keyboard.press("v")
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"
    assert page.evaluate("() => window.StudyMap.state.tool") == "select"
    pe_ann = page.evaluate(
        """() => {
            const annLayer = document.getElementById('annotation-items-layer');
            return getComputedStyle(annLayer).pointerEvents;
        }"""
    )
    assert pe_ann != "none"

    page.keyboard.press("h")
    assert page.evaluate("() => window.StudyMap.state.mode") == "nav"


def test_viewer_places_top_level_groups_side_by_side(viewer_page: Page) -> None:
    # Two groups fit an A4-landscape frame best side by side: one column each, top-aligned
    groups = viewer_page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const nodes = sm.state.tree.nodes;
            return sm.state.tree.rootIds.map(rootId => {
                const ids = [];
                (function visit(id) { ids.push(id); nodes[id].childrenIds.forEach(visit); })(rootId);
                const rects = ids.map(id => sm.layout.getNodeRect(id));
                return {
                    left: Math.min(...rects.map(r => r.x)),
                    right: Math.max(...rects.map(r => r.x + r.width)),
                    top: Math.min(...rects.map(r => r.y)),
                    rootX: nodes[rootId].x,
                };
            });
        }"""
    )
    assert len(groups) == 2
    for group in groups:
        assert abs(group["top"] - 60) < 0.5
        assert abs(group["rootX"] - group["left"]) < 0.5
    assert abs(groups[1]["left"] - (groups[0]["right"] + 400)) < 0.5


_TALL_CHAPTER = (
    "<!DOCTYPE html><html><head><title>Chapter {0}</title></head>"
    "<body><p>Chapter {0}</p><div style='height:1400px'></div></body></html>"
)

_ROOT_BOXES = "() => window.StudyMap.state.tree.rootIds.map(id => window.StudyMap.layout.getNodeRect(id))"


@pytest.fixture(scope="module")
def eight_chapter_book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A textbook of eight top-level pages of the same height, with no child pages."""
    book = tmp_path_factory.mktemp("eight_chapters")
    for number in range(1, 9):
        (pages_of(book) / f"{number:02d}_chapter.html").write_text(_TALL_CHAPTER.format(number), encoding="utf-8")
    proc = run_build_cli(book)
    assert proc.returncode == 0, proc.stderr
    return book


def _open_root_boxes(context: BrowserContext, book: Path) -> tuple[Page, list[dict[str, float]]]:
    page = context.new_page()
    page.goto((book / "index.html").resolve().as_uri())
    page.wait_for_function(
        "() => Boolean(window.StudyMap && window.StudyMap.state && window.StudyMap.state.tree"
        " && window.StudyMap.state.tree.rootIds.length === 8)"
    )
    return page, page.evaluate(_ROOT_BOXES)


def test_viewer_flows_many_groups_into_columns(viewer_context: BrowserContext, eight_chapter_book: Path) -> None:
    _, boxes = _open_root_boxes(viewer_context, eight_chapter_book)
    width, height = boxes[0]["width"], boxes[0]["height"]
    # At these heights, four columns of two show the map largest in an A4-landscape frame
    assert width == 960 and 921 < height < 3505
    # Groups go down a column in number order and continue at the top of the next column
    for index, box in enumerate(boxes):
        column, row = divmod(index, 2)
        assert abs(box["x"] - (60 + column * (width + 400))) < 0.5, index
        assert abs(box["y"] - (60 + row * (height + 400))) < 0.5, index


def test_viewer_keeps_columns_when_a_page_grows(viewer_context: BrowserContext, eight_chapter_book: Path) -> None:
    page, before = _open_root_boxes(viewer_context, eight_chapter_book)
    # 01 grows so much that choosing the columns again would give it a column of its own
    page.evaluate(
        "(h) => window.postMessage({ type: 'node-resize', nodeId: 'node-01', height: h, width: 960 }, '*')",
        before[0]["height"] + 6000,
    )
    page.wait_for_function("() => window.StudyMap.state.tree.nodes['node-01'].height > 6000")
    after = page.evaluate(_ROOT_BOXES)
    # Only 02, below 01 in the same column, moves, and only down
    assert abs(after[1]["y"] - (before[1]["y"] + 6000)) < 0.5
    for index in range(8):
        assert after[index]["x"] == before[index]["x"], index
        if index != 1:
            assert after[index]["y"] == before[index]["y"], index

def test_viewer_accordion_resize_anchor_compensation_and_annotation_tracking(viewer_page: Page) -> None:
    page = viewer_page
    ensure_close_lod_on_node(page, "node-02-01-02", min_scale=0.6)

    # Create a sticky annotation anchored to node-02-01-02
    ann_id = page.evaluate(
        """() => {
            const item = window.StudyMap.annotations.createItem({
                type: 'sticky',
                anchorNodeId: 'node-02-01-02',
                dx: 24,
                dy: 24,
                width: 180,
                height: 100,
                data: { text: 'Anchored Note', color: '#fef08a', fontSize: 14 },
            });
            return item.id;
        }"""
    )

    # Enter interact mode on node-02-01-02
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-02-01-02')")
    page.wait_for_function("() => window.StudyMap.state.mode === 'interact'")

    card = page.locator('.node-card[data-node-id="node-02-01-02"]')
    ann_el = page.locator(f'.ann-item[data-ann-id="{ann_id}"]')
    iframe_loc = page.frame_locator('.node-card[data-node-id="node-02-01-02"] iframe.node-frame')
    accordion_toggle = iframe_loc.locator("summary, button[aria-expanded], .accordion-header, .accordion-toggle, button").first
    accordion_toggle.wait_for(state="visible")

    before_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-02-01-02'].height")
    before_card_box = card.bounding_box()
    before_ann_box = ann_el.bounding_box()
    assert before_card_box is not None and before_ann_box is not None

    # Expand accordion -> height grows, zero overlaps, node screen pos anchored, annotation moves with node
    accordion_toggle.click()
    page.wait_for_function(
        "(h0) => window.StudyMap.state.tree.nodes['node-02-01-02'].height > h0 + 50",
        arg=before_height,
    )
    page.wait_for_timeout(150)

    after_expand = page.evaluate(
        """(aid) => {
            const sm = window.StudyMap;
            const n = sm.state.tree.nodes['node-02-01-02'];
            const rects = Object.values(sm.state.tree.nodes).map(x => sm.layout.getNodeRect(x.id));
            const ann = sm.state.annotations.items.find(i => i.id === aid);
            const annRect = sm.annotations.getItemWorldRect(ann);
            return {
                nodeHeight: n.height,
                nodeX: n.x,
                nodeY: n.y,
                rects,
                annRect,
                annDx: ann.dx,
                annDy: ann.dy,
            };
        }""",
        ann_id,
    )
    assert not _nodes_overlap(after_expand["rects"])
    assert abs(after_expand["annRect"]["x"] - (after_expand["nodeX"] + after_expand["annDx"])) < 1.5
    assert abs(after_expand["annRect"]["y"] - (after_expand["nodeY"] + after_expand["annDy"])) < 1.5

    after_expand_card_box = card.bounding_box()
    after_expand_ann_box = ann_el.bounding_box()
    assert after_expand_card_box is not None and after_expand_ann_box is not None
    assert abs(after_expand_card_box["y"] - before_card_box["y"]) < 3.0
    assert abs(after_expand_card_box["x"] - before_card_box["x"]) < 3.0
    assert abs(after_expand_ann_box["y"] - before_ann_box["y"]) < 5.0

    # Collapse accordion -> height shrinks back, zero overlaps, screen pos still anchored
    accordion_toggle.click()
    page.wait_for_function(
        "(hExpanded) => window.StudyMap.state.tree.nodes['node-02-01-02'].height < hExpanded - 50",
        arg=after_expand["nodeHeight"],
    )
    page.wait_for_timeout(150)

    after_collapse_rects = page.evaluate(
        "() => Object.values(window.StudyMap.state.tree.nodes).map(x => window.StudyMap.layout.getNodeRect(x.id))"
    )
    assert not _nodes_overlap(after_collapse_rects)

    after_collapse_card_box = card.bounding_box()
    after_collapse_ann_box = ann_el.bounding_box()
    assert after_collapse_card_box is not None and after_collapse_ann_box is not None
    assert abs(after_collapse_card_box["y"] - before_card_box["y"]) < 3.0
    assert abs(after_collapse_card_box["x"] - before_card_box["x"]) < 3.0
    assert abs(after_collapse_ann_box["y"] - before_ann_box["y"]) < 5.0


@pytest.mark.parametrize(
    ("button", "panel"),
    [
        ("#btn-toggle-layers", "#layer-panel"),
        ("#btn-toggle-search", "#search-bar"),
    ],
)
def test_viewer_panel_buttons_toggle_once_per_click(viewer_page: Page, button: str, panel: str) -> None:
    has_active = "(sel) => document.querySelector(sel).classList.contains('is-active')"
    viewer_page.locator(button).click()
    assert viewer_page.locator(panel).is_visible()
    assert viewer_page.evaluate(has_active, button) is True
    viewer_page.locator(button).click()
    assert not viewer_page.locator(panel).is_visible()
    assert viewer_page.evaluate(has_active, button) is False


def test_viewer_full_screen_button_and_escape(viewer_page: Page) -> None:
    page = viewer_page
    button = page.locator("#btn-fullscreen")
    # Key presses of a test never reach the browser's own Escape handling, so the request to keep the key is recorded
    page.evaluate(
        """() => { window.__keptKeys = []; Keyboard.prototype.lock = (keys) => {
            window.__keptKeys.push(keys); return Promise.resolve(); }; }"""
    )

    def wait_for_full_screen(on: bool) -> None:
        page.wait_for_function("(on) => Boolean(document.fullscreenElement) === on", arg=on)
        page.wait_for_selector(f'#btn-fullscreen[aria-pressed="{str(on).lower()}"]')

    # The two buttons stand side by side at the right end
    assert page.locator(".zoom-controls button").all_inner_texts()[-2:] == ["全体", "全画面"]

    # The button turns full screen on and off, and leaves the view as it is
    view = page.evaluate("() => JSON.stringify(window.StudyMap.state.viewport)")
    button.click()
    wait_for_full_screen(True)
    assert page.evaluate("() => document.fullscreenElement === document.documentElement")
    assert page.evaluate("() => window.__keptKeys") == [["Escape"]]
    button.click()
    wait_for_full_screen(False)
    assert page.evaluate("() => JSON.stringify(window.StudyMap.state.viewport)") == view

    # Escape first ends what it ends in a window, and leaves full screen when nothing else is left
    page.keyboard.press("v")
    button.click()
    wait_for_full_screen(True)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert page.evaluate("() => [window.StudyMap.state.mode, Boolean(document.fullscreenElement)]") == ["nav", True]
    page.keyboard.press("Escape")
    wait_for_full_screen(False)

    # A refused request is reported
    page.evaluate("() => { document.documentElement.requestFullscreen = () => Promise.reject(new TypeError('no')); }")
    button.click()
    page.wait_for_selector(".toast >> text=全画面にできませんでした")

    # Browsers without full screen do not show the button
    page.add_init_script("Object.defineProperty(Document.prototype, 'fullscreenEnabled', { value: false });")
    page.reload()
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.canvas)")
    assert button.is_hidden()
    assert page.locator("#btn-fit-all").is_visible()


@pytest.mark.parametrize("size", [(900, 600), (1280, 800), (1920, 1080)])
def test_viewer_bars_do_not_overlap(viewer_page: Page, size: tuple[int, int]) -> None:
    viewer_page.set_viewport_size({"width": size[0], "height": size[1]})

    def box(selector: str) -> dict[str, float]:
        found = viewer_page.locator(selector).bounding_box()
        assert found is not None, selector
        return found

    def overlap(first: str, second: str) -> bool:
        return _nodes_overlap([box(first), box(second)])

    viewer_page.evaluate("() => window.StudyMap.canvas.setMode('interact')")
    viewer_page.locator("#btn-toggle-layers").click()
    viewer_page.locator("#btn-toggle-search").click()
    assert box("#toolbar")["height"] < 60
    for selector in ("#tool-rail", "#interact-banner", "#layer-panel", "#search-bar"):
        assert not overlap("#toolbar", selector), selector
    for selector in ("#interact-banner", "#layer-panel", "#minimap"):
        assert not overlap("#tool-rail", selector), selector
    assert not overlap("#interact-banner", "#layer-panel")

    # The previous / next bar takes the banner's place once a page is chosen
    viewer_page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01-01-01')")
    assert viewer_page.locator("#interact-banner").is_hidden()
    for selector in ("#toolbar", "#tool-rail", "#layer-panel", "#search-bar"):
        assert not overlap("#page-nav", selector), selector

    # The layer list moves aside for the settings of each tool
    for tool in ("connector", "text", "sticky", "pen", "shape"):
        viewer_page.locator(f'button[data-tool="{tool}"]').click()
        for selector in ("#toolbar", "#tool-rail", "#layer-panel"):
            assert not overlap(".tool-panel-bar", selector), (tool, selector)


def test_viewer_interact_mode_never_picks_a_target(viewer_page: Page) -> None:
    page = viewer_page
    status = """() => [window.StudyMap.state.mode, window.StudyMap.state.activeInteractNodeId,
        JSON.stringify(window.StudyMap.state.viewport)]"""

    def center(node_id: str) -> tuple[float, float]:
        found = page.locator(f'.node-card[data-node-id="{node_id}"]').bounding_box()
        assert found is not None
        return found["x"] + found["width"] / 2, found["y"] + found["height"] / 2

    # Hovering a node and entering the mode selects nothing and keeps the view
    page.mouse.move(*center("node-01-01"))
    view_before = page.evaluate(status)[2]
    page.keyboard.press("i")
    assert page.evaluate(status) == ["interact", None, view_before]
    assert page.locator("#interact-banner").is_visible()
    assert page.locator(".node-card.is-interacting").count() == 0

    # Dragging pans without selecting
    x, y = center("node-01-01")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 40, y + 20, steps=4)
    page.mouse.up()
    mode, target, view_after = page.evaluate(status)
    assert (mode, target) == ("interact", None)
    assert view_after != view_before

    # Only a click selects, and the virtual node is never selectable
    page.mouse.click(*center("node-02"))
    assert page.evaluate(status)[1] is None
    page.mouse.click(*center("node-01-01"))
    assert page.evaluate(status)[1] == "node-01-01"
    assert page.locator(".node-card.is-interacting").count() == 1
    assert not page.locator("#interact-banner").is_visible()
    page.evaluate("() => window.StudyMap.canvas.fitAll()")
    page.mouse.click(*center("node-02-01"))
    assert page.evaluate(status)[1] == "node-02-01"

    # Leaving and re-entering starts without a target again
    page.keyboard.press("h")
    page.keyboard.press("i")
    assert page.evaluate(status)[1] is None


def test_viewer_zoom_is_faster_when_far_and_finer_when_near(viewer_page: Page) -> None:
    page = viewer_page
    set_scale = "(s) => window.StudyMap.canvas.zoomAt(s / window.StudyMap.state.viewport.scale, 640, 400)"
    read_scale = "() => window.StudyMap.state.viewport.scale"

    def zoom_ratio(scale: float, delta: int, pinch: bool = False) -> float:
        page.evaluate(set_scale, scale)
        before = page.evaluate(read_scale)
        page.mouse.move(640, 400)
        if pinch:
            page.keyboard.down("Control")
        for _ in range(10):
            page.mouse.wheel(0, delta)
        if pinch:
            page.keyboard.up("Control")
        page.wait_for_timeout(150)
        return page.evaluate(read_scale) / before

    # At 100% a pinch zooms more than the wheel
    assert abs(zoom_ratio(1.0, -10) - 1.158) < 0.005
    assert abs(zoom_ratio(1.0, -10, pinch=True) - 1.459) < 0.005
    assert abs(zoom_ratio(1.0, 10, pinch=True) - 0.653) < 0.005

    # The same gesture zooms more when zoomed out and less when zoomed in
    assert abs(zoom_ratio(0.1, -10) - 1.332) < 0.005
    assert abs(zoom_ratio(2.5, -10) - 1.119) < 0.005

    # Zooming back by the same amount returns to the same scale
    page.evaluate(set_scale, 0.3)
    for delta in [-10] * 10 + [10] * 10:
        page.mouse.wheel(0, delta)
    page.wait_for_timeout(150)
    assert abs(page.evaluate(read_scale) - 0.3) < 1e-6


def test_viewer_pinch_inside_textbook_zooms_the_map(viewer_page: Page) -> None:
    page = viewer_page
    ensure_close_lod_on_node(page, "node-01")
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01')")
    # The zoom speed depends on the scale, so the pinch starts at 100%
    page.evaluate("() => window.StudyMap.canvas.zoomAt(1 / window.StudyMap.state.viewport.scale)")
    frame = page.frame(name="node-01")
    assert frame is not None
    # Runs after the page's own handlers; an unprevented pinch would zoom the whole browser
    frame.evaluate(
        """() => {
            window.pinches = [];
            window.addEventListener("wheel", (e) => window.pinches.push([e.ctrlKey, e.defaultPrevented]));
        }"""
    )
    box = page.locator('.node-card[data-node-id="node-01"] iframe').bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] * 0.7, box["y"] + box["height"] * 0.6
    page.mouse.move(x, y)

    def wheel(delta: int, times: int) -> float:
        before = page.evaluate("() => window.StudyMap.state.viewport.scale")
        for _ in range(times):
            page.mouse.wheel(0, delta)
        page.wait_for_timeout(200)
        return page.evaluate("() => window.StudyMap.state.viewport.scale") / before

    def world_under_cursor() -> list[float]:
        return page.evaluate(
            "([x, y]) => { const p = window.StudyMap.canvas.screenToWorld(x, y); return [p.x, p.y]; }", [x, y]
        )

    anchor = world_under_cursor()
    page.keyboard.down("Control")
    assert abs(wheel(-10, 10) - 1.459) < 0.02
    assert abs(wheel(10, 20) - 0.448) < 0.02
    after = world_under_cursor()
    assert abs(after[0] - anchor[0]) < 3 and abs(after[1] - anchor[1]) < 3
    pinches = frame.evaluate("() => window.pinches")
    assert pinches and all(pinch == [True, True] for pinch in pinches)
    assert page.evaluate("() => window.StudyMap.state.activeInteractNodeId") == "node-01"

    # A textbook that handles the pinch itself keeps it
    frame.evaluate("() => document.body.addEventListener('wheel', (e) => e.preventDefault(), { passive: false })")
    assert wheel(-10, 5) == 1
    page.keyboard.up("Control")


_LINES = "<p>line</p>" * 30


_DETAILS = "<details><summary>more</summary><div style='height:400px'>x</div></details>"


@pytest.mark.parametrize(
    ("doctype", "css"),
    [
        ("<!DOCTYPE html>", ""),
        ("", ""),
        ("<!DOCTYPE html>", "body{min-height:100vh}"),
        ("<!DOCTYPE html>", "html,body{height:100%;margin:0}"),
    ],
    ids=["default-margin", "quirks-mode", "body-100vh", "body-100pct"],
)
def test_viewer_node_height_is_stable_and_unclipped(
    viewer_context: BrowserContext, tmp_path: Path, doctype: str, css: str
) -> None:
    (pages_of(tmp_path) / "01_page.html").write_text(
        f"{doctype}<html><head><title>p</title><style>{css}</style></head>"
        f"<body>{_LINES}{_DETAILS}</body></html>",
        encoding="utf-8",
    )
    proc = run_build_cli(tmp_path)
    assert proc.returncode == 0, proc.stderr

    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01')")
    page.wait_for_selector('iframe[name="node-01"]')
    page.wait_for_timeout(600)

    def height() -> float:
        return page.evaluate("() => window.StudyMap.state.tree.nodes['node-01'].height")

    settled = height()
    page.wait_for_timeout(600)
    assert height() == settled

    frame = page.frame(name="node-01")
    assert frame is not None
    clipped = frame.evaluate(
        "() => document.querySelector('details').getBoundingClientRect().bottom - window.innerHeight"
    )
    assert clipped <= 0
    if not css:
        overflow = frame.evaluate("() => document.documentElement.scrollHeight - window.innerHeight")
        assert overflow <= 1

    frame.evaluate("() => { document.querySelector('details').open = true; }")
    page.wait_for_timeout(400)
    assert abs(height() - (settled + 400)) <= 2
    frame.evaluate("() => { document.querySelector('details').open = false; }")
    page.wait_for_timeout(400)
    assert abs(height() - settled) <= 2


@pytest.mark.parametrize("scale", [0.9, 1.25, 1.5])
def test_viewer_pages_have_no_scrollbars_at_display_scale(
    pw_browser: Browser, built_sample_book: Path, scale: float
) -> None:
    # A real scale factor rounds iframe sizes; an emulated one does not
    browser = pw_browser.browser_type.launch(
        ignore_default_args=["--hide-scrollbars"],
        args=[f"--force-device-scale-factor={scale}", "--window-size=1400,900"],
    )
    try:
        page = browser.new_context(no_viewport=True).new_page()
        page.goto((built_sample_book / "index.html").resolve().as_uri())
        assert abs(page.evaluate("() => window.devicePixelRatio") - scale) < 0.01
        for node_id in ("node-01", "node-01-01", "node-01-01-01", "node-02-01", "node-02-01-01"):
            ensure_close_lod_on_node(page, node_id)
            page.wait_for_timeout(250)
            frame = page.frame(name=node_id)
            assert frame is not None
            bar_width, clipped = frame.evaluate(
                """() => {
                    const root = document.documentElement;
                    return [window.innerWidth - root.clientWidth, root.scrollHeight - window.innerHeight];
                }"""
            )
            assert (node_id, bar_width) == (node_id, 0)
            assert clipped <= 1, node_id
    finally:
        browser.close()


def test_viewer_resized_page_centers_its_image_when_zoomed_out(viewer_page: Page) -> None:
    page = viewer_page
    node_id = "node-02-01-02"
    # Open both hints and the answer of the first question, so that the page grows well past its image
    frame = enter_interact_mode(page, node_id)
    for index in range(3):
        frame.locator("summary").nth(index).click()
    page.wait_for_timeout(300)
    page.evaluate("() => window.StudyMap.canvas.zoomAt(0.4 / window.StudyMap.state.viewport.scale)")
    image = page.locator(f'.node-card[data-node-id="{node_id}"] img.node-thumb')
    image.wait_for(state="attached")
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=image.element_handle())
    assert page.locator("iframe.node-frame").count() == 0

    # Color the empty part, then measure it; the outermost rows are blended with the card edge
    image.evaluate("(img) => { img.style.background = 'rgb(255, 0, 255)'; }")
    box = image.bounding_box()
    natural = image.evaluate("(img) => img.naturalHeight / img.naturalWidth")
    assert box is not None and box["height"] > box["width"] * natural + 40
    pixels = Image.open(io.BytesIO(page.screenshot(clip=box))).convert("RGB")
    edge = 2
    column = [
        pixels.getpixel((pixels.width // 2, y)) == (255, 0, 255) for y in range(edge, pixels.height - edge)
    ]
    top, bottom = column.index(False) + edge, column[::-1].index(False) + edge
    assert abs(top - bottom) <= 2 and top > 15
    assert abs((pixels.height - top - bottom) - box["width"] * natural) <= 3


def test_viewer_nested_vh_growth_is_bounded(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (pages_of(tmp_path) / "01_page.html").write_text(
        "<!DOCTYPE html><html><head><title>p</title></head>"
        f"<body><section style='min-height:100vh'>hero</section>{_LINES}</body></html>",
        encoding="utf-8",
    )
    proc = run_build_cli(tmp_path)
    assert proc.returncode == 0, proc.stderr

    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01')")
    page.wait_for_selector('iframe[name="node-01"]')
    page.wait_for_timeout(1200)
    settled = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01'].height")
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.StudyMap.state.tree.nodes['node-01'].height") == settled
    # Growth stopped before everything fits, so the page must stay scrollable
    frame = page.frame(name="node-01")
    assert frame is not None
    assert frame.evaluate("() => getComputedStyle(document.documentElement).overflowY") != "hidden"


def test_viewer_page_grows_with_images_from_the_web_that_arrive_one_by_one(
    viewer_context: BrowserContext, tmp_path: Path, web_site: LocalWebSite
) -> None:
    # The browser opens six connections to a site. The first six images hold them until the page
    # already sends its sizes; the rest then arrive in groups, often just as the card's resize lands.
    figure = io.BytesIO()
    Image.new("RGB", (420, 60), (40, 120, 200)).save(figure, "PNG")
    images = ""
    for index in range(54):
        url = web_site.add(f"/{index}.png", "image/png", figure.getvalue(), delay=1.8 if index < 6 else 0.016)
        images += f'<p>図 {index}</p><img src="{url}" alt="図 {index}">'
    (pages_of(tmp_path) / "01_図.html").write_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>図</title></head>"
        f"<body>{images}<p>おわり</p></body></html>",
        encoding="utf-8",
    )
    proc = run_build_cli(tmp_path)
    assert proc.returncode == 0, proc.stderr

    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    frame = enter_interact_mode(page, "node-01")
    frame.wait_for_function("() => [...document.images].every((img) => img.complete && img.naturalHeight > 0)")
    page.wait_for_timeout(800)
    root = frame.evaluate(
        """() => {
            const root = document.documentElement;
            return { content: root.scrollHeight, shown: root.clientHeight, overflow: getComputedStyle(root).overflowY };
        }"""
    )
    # The card shows the whole page, and the growth was never taken for feedback (no scrollbar)
    assert root["content"] <= root["shown"] + 1
    assert root["overflow"] == "hidden"
    assert page.evaluate("() => window.StudyMap.state.tree.nodes['node-01'].height") == root["content"]


def test_viewer_opens_pages_with_japanese_names(viewer_context: BrowserContext, tmp_path: Path) -> None:
    names = {
        "node-01": "01_はじめに.html",
        "node-01-01": "01-01_公式法変動予算（予算差異・操業度差異）.html",
        "node-01-01-01": "01-01-01_①「変動費」と「固定費」_森鷗外.html",
    }
    for node_id, name in names.items():
        html = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{node_id} 題名</title></head>"
                f"<body><p>{name}</p></body></html>")
        (pages_of(tmp_path) / name).write_text(html, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    assert sorted(path.name for path in (tmp_path / "thumbnails").iterdir()) == sorted(f"{n}.webp" for n in names)
    page = viewer_context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((tmp_path / "index.html").resolve().as_uri())
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state)")
    for node_id in names:
        frame = enter_interact_mode(page, node_id)
        assert frame.evaluate("() => document.title") == f"{node_id} 題名"
        link = page.locator(f'.node-card[data-node-id="{node_id}"] .node-open-link')
        assert page.evaluate("(href) => decodeURIComponent(href)", link.get_attribute("href")) == "./lessons/" + names[node_id]
    assert errors == []
