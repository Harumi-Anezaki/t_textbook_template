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
        ("#btn-toggle-search", "#search-bar"),
        ("#btn-toggle-records", "#record-panel"),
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


# What lies over the map, looked up every few pixels
_OVER_THE_MAP = """() => {
    const map = document.querySelector('#canvas-viewport').getBoundingClientRect();
    const found = new Set();
    for (let x = 2; x < map.right; x += 20) {
        for (let y = 2; y < map.bottom; y += 10) {
            const element = document.elementFromPoint(x, y);
            if (!element.closest('#canvas-viewport')) found.add(element.id || element.className);
        }
    }
    return [...found]; }"""


# The lowest windows of each way in which the bar shows its buttons, and a large one
@pytest.mark.parametrize("size", [(768, 400), (900, 451), (768, 586), (1280, 726), (1920, 1080)])
def test_viewer_side_bar_leaves_the_rest_of_the_window_to_the_pages(viewer_page: Page, size: tuple[int, int]) -> None:
    page = viewer_page
    width, height = size
    page.set_viewport_size({"width": width, "height": height})

    def box(selector: str) -> dict[str, float]:
        found = page.locator(selector).bounding_box()
        assert found is not None, selector
        return found

    bar = box("#side-bar")
    groups = ("#toolbar", "#mode-switch", "#tool-rail", "#history-bar")
    fixed = ("#btn-save", *groups, ".zoom-controls")
    places = [box(part) for part in fixed]
    assert bar["width"] < 200 and (bar["x"] + bar["width"], bar["y"], bar["height"]) == (width, 0, height)
    assert box("#canvas-viewport") == {"x": 0, "y": 0, "width": bar["x"], "height": height}

    def check(*opened: str) -> None:
        # One below the other in the bar. What appears moves none of the buttons away from the pointer
        parts = [box(part) for part in (*groups, "#minimap")]
        assert all(part["x"] > bar["x"] and part["x"] + part["width"] < width for part in parts), (opened, parts)
        assert all(part["y"] + part["height"] < below["y"] for part, below in zip(parts, parts[1:])), (opened, parts)
        assert parts[0]["y"] > 0 and parts[-1]["y"] + parts[-1]["height"] < height, (opened, parts)
        assert [box(part) for part in fixed] == places, opened
        # What opens stands beside the bar
        shown = [bar, *(box(part) for part in opened)]
        assert not _nodes_overlap(shown), (opened, shown)
        assert all(part["x"] >= 0 and part["y"] >= 0 and part["y"] + part["height"] <= height for part in shown), (
            opened, shown)

    check()
    assert page.evaluate(_OVER_THE_MAP) == []
    cards = page.evaluate("""() => { window.StudyMap.canvas.fitAll();
        return [...document.querySelectorAll('.node-card')].map((card) => card.getBoundingClientRect().toJSON()); }""")
    assert min(card["left"] for card in cards) > 39 and max(card["right"] for card in cards) < bar["x"] - 39
    assert min(card["top"] for card in cards) > 39 and max(card["bottom"] for card in cards) < height - 39

    # The hint, and the buttons for the pages that take its place, stand above the overview
    page.locator('button[data-mode="interact"]').click()
    assert page.locator("#interact-banner").is_visible() and page.locator("#page-nav").is_hidden()
    check()
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01-01-01')")
    assert page.locator("#interact-banner").is_hidden() and page.locator("#page-nav").is_visible()
    check()
    assert page.evaluate(_OVER_THE_MAP) == []

    # However deep a page lies, its whole number can be read, and nothing below it moves
    number = page.locator("#page-nav-number")
    below = ("#page-nav-position", ".page-nav-read", "#btn-page-prev", "#btn-page-next")
    rest = [box(part) for part in below]
    for levels, lines in ((1, 1), (4, 1), (7, 1), (8, 2), (14, 2)):
        path = "-".join(["02"] * levels)
        page.evaluate(
            """(path) => { window.StudyMap.state.tree.nodes['node-01-01-01'].path = path;
                window.StudyMap.bus.emit('records:changed'); }""",
            path,
        )
        assert number.text_content() == path
        assert number.evaluate("(element) => element.scrollWidth <= element.clientWidth"), levels
        assert box("#page-nav-number")["height"] == 16 * lines, levels
        assert [box(part) for part in below] == rest, levels
        check()

    # One panel is open at a time, however much it holds
    panels = {"#btn-toggle-search": "#search-bar", "#btn-toggle-records": "#record-panel"}
    for button, panel in [*panels.items(), *panels.items()]:
        page.locator(button).click()
        if panel == "#search-bar":
            page.locator("#search-input").fill("の")
            page.wait_for_selector("#search-results .search-result-row")
        assert [other for other in panels.values() if page.locator(other).is_visible()] == [panel]
        check(panel)

    # The settings of a tool begin beside the first tools, also when a panel is open
    for tool in ("connector", "text", "sticky", "pen", "shape"):
        page.locator(f'button[data-tool="{tool}"]').click()
        check("#record-panel", ".tool-panel-bar")
        assert 0 < box('button[data-tool="select"]')["y"] - box(".tool-panel-bar")["y"] < 10, tool
    page.locator('[data-look="shapeFill"]').click()
    check("#record-panel", ".tool-panel-bar", "#tool-panel-popup")
    page.locator("#btn-toggle-records").click()
    assert page.locator("#record-panel").is_hidden()


@pytest.mark.parametrize("height", [400, 585, 586, 725, 726])
def test_viewer_side_bar_has_two_columns_of_buttons(viewer_page: Page, height: int) -> None:
    page = viewer_page
    page.set_viewport_size({"width": 1000, "height": height})
    buttons = page.evaluate("""() => [...document.querySelectorAll('.side-group button')].map((button) => {
        const box = button.getBoundingClientRect();
        const name = button.querySelector('span');
        const inside = [...button.children].map((part) => part.getBoundingClientRect()).filter((part) => part.width);
        const { color, backgroundColor } = getComputedStyle(button);
        return { id: button.id, mode: button.dataset.mode, look: [color, backgroundColor],
            left: box.left, right: box.right, top: box.top, bottom: box.bottom,
            room: [Math.min(...inside.map((part) => part.left)) - box.left, box.right - Math.max(...inside.map((part) => part.right))],
            named: Boolean(name) && name.getClientRects().length > 0,
            cut: button.scrollWidth > button.clientWidth || button.scrollHeight > button.clientHeight };
    })""")
    assert len(buttons) == 15
    for button in buttons:
        assert min(button["right"] - button["left"], button["bottom"] - button["top"]) >= 24 and not button["cut"], button
        assert button["top"] >= 0 and button["bottom"] <= height, button

    # Only a window too low for the names has more columns
    is_low = height <= 585
    assert len({button["left"] for button in buttons[1:]}) == (4 if is_low else 2)
    assert sum(button["named"] for button in buttons) == (0 if is_low else 15)
    assert {button["bottom"] - button["top"] > 40 for button in buttons} == {height > 725}

    # Saving has the whole first row, and in a low window what the other two buttons at the top leave of it
    save, search, records = buttons[:3]
    assert [button["id"] for button in buttons[:3]] == ["btn-save", "btn-toggle-search", "btn-toggle-records"]
    assert save["top"] == min(button["top"] for button in buttons)
    assert save["right"] == max(button["right"] for button in buttons)
    assert search["top"] == records["top"] and search["right"] < records["left"]
    beside = [button["id"] for button in buttons[1:] if button["top"] < save["bottom"]]
    if is_low:
        assert beside == ["btn-toggle-search", "btn-toggle-records"] and 0 < save["left"] - records["right"] < 12
    else:
        assert beside == [] and save["left"] == search["left"]
    # What it shows is in the middle of it
    assert abs(save["room"][0] - save["room"][1]) < 1, save

    # Only the mode that is on has another colour, not saving
    assert [button["mode"] for button in buttons if button["look"] != search["look"]] == ["nav"]


@pytest.mark.parametrize("height", [500, 700, 800])
def test_viewer_side_bar_has_lines_between_its_groups(viewer_page: Page, height: int) -> None:
    page = viewer_page
    page.set_viewport_size({"width": 1280, "height": height})
    # The room of the buttons of each group. The overview is the last group
    groups = page.evaluate("""() => ['#save-bar', '#toolbar', '#mode-switch', '#tool-rail', '#history-bar', '#minimap'].map((group) => {
        const boxes = [...document.querySelectorAll(`${group} button, ${group} canvas`)]
            .filter((part) => part.offsetParent).map((part) => part.getBoundingClientRect());
        return { left: Math.min(...boxes.map((box) => box.left)), right: Math.max(...boxes.map((box) => box.right)),
            top: Math.min(...boxes.map((box) => box.top)), bottom: Math.max(...boxes.map((box) => box.bottom)) }; })""")
    bar = page.locator("#toolbar").bounding_box()
    assert bar is not None
    shot = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    left, right = round(bar["x"]), round(bar["x"] + bar["width"])

    def is_line(*part: int) -> bool:
        colors = shot.crop(part).getcolors()
        return len(colors) == 1 and colors[0][1] != (255, 255, 255)

    # Saving is a group of its own. In a low window it stands in the first row, behind an upright line
    save, search = groups[:2]
    is_low = height == 500
    rows = groups[1:] if is_low else groups
    lines = [y for y in range(int(rows[-1]["top"])) if is_line(left, y, right, y + 1)]
    assert len(lines) == len(rows) - 1, (lines, rows)
    for line, above, below in zip(lines, rows, rows[1:]):
        assert above["bottom"] < line < below["top"], (lines, rows)
    upright = [x for x in range(left, int(save["left"])) if is_line(x, int(save["top"]), x + 1, int(save["bottom"]))]
    assert len(upright) == (1 if is_low else 0) and all(search["right"] < x for x in upright), (upright, groups)


def test_viewer_tools_turn_on_the_annotate_mode(viewer_page: Page) -> None:
    page = viewer_page
    # Which mode is on, and which buttons of the modes and tools show it
    status = """() => [window.StudyMap.state.mode, ...[...document.querySelectorAll('#mode-switch .is-active, #tool-rail .is-active')]
        .map((button) => button.dataset.mode || button.dataset.tool)]"""
    # This mode has no button of its own
    modes = page.locator("#mode-switch button").evaluate_all("(all) => all.map((button) => button.dataset.mode)")
    assert modes == ["nav", "interact"]
    for tool in page.locator("#tool-rail button").evaluate_all("(all) => all.map((button) => button.dataset.tool)"):
        for mode in modes:
            page.locator(f'button[data-mode="{mode}"]').click()
            assert page.evaluate(status) == [mode, mode]
            page.locator(f'button[data-tool="{tool}"]').click()
            assert page.evaluate(status) == ["annotate", tool]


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


def test_viewer_tree_lines_look_the_same_at_every_zoom(viewer_context: BrowserContext, tmp_path: Path) -> None:
    # The line to an only child of the same height is level, so one column of the screen shows how thick it is
    for name in ("01_parent", "01-01_child"):
        html = f"<!DOCTYPE html><html><head><title>{name}</title></head><body><p>page</p></body></html>"
        (pages_of(tmp_path) / f"{name}.html").write_text(html, encoding="utf-8")
    proc = run_build_cli(tmp_path)
    assert proc.returncode == 0, proc.stderr
    page = viewer_context.new_page()
    page.goto((tmp_path / "index.html").resolve().as_uri())
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.canvas)")
    # Leaves nothing but the line between the two pages
    page.add_style_tag(content="#canvas-viewport { background-image: none; }")

    thickness = []
    # A large map as a whole, the usual view and a close view
    for scale in (0.04, 1.0, 2.5):
        x, y = page.evaluate(
            """(scale) => {
                const { canvas, layout } = window.StudyMap;
                const parent = layout.getNodeRect('node-01'), child = layout.getNodeRect('node-01-01');
                const x = (parent.x + parent.width + child.x) / 2, y = child.y + child.height / 2;
                canvas.focusWorldPoint(x, y, scale);
                const middle = canvas.worldToScreen(x, y);
                return [Math.round(middle.x), Math.round(middle.y)];
            }""",
            scale,
        )
        clip = {"x": x, "y": y - 10, "width": 1, "height": 20}
        reds = Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB").getchannel("R").tobytes()
        # The edges of the line are blended with the map, so a pixel counts for the part of it that is covered
        map_red, line_red = 0xF1, 0x94
        assert reds[0] == reds[-1] == map_red, scale
        thickness.append(sum(map_red - red for red in reds) / (map_red - line_red))
    assert thickness == pytest.approx([2.5] * 3, abs=0.2)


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


def test_sample_elements_keep_their_proportions(pw_browser: Browser, built_sample_book: Path) -> None:
    page = pw_browser.new_page(viewport={"width": 768, "height": 3000})
    sizes: dict[str, set[float]] = {}
    for path in sorted((built_sample_book / "lessons").glob("*.html")):
        page.goto(path.resolve().as_uri())
        assert page.evaluate("() => document.documentElement.scrollWidth") <= 768, path.name
        found = page.evaluate(
            """() => {
                const size = (e) => parseFloat(getComputedStyle(e).fontSize), text = size(document.body);
                return ['h1', 'main > p', 'th', 'td', 'pre code', 'input[type=text]'].map((selector) =>
                    [selector, [...document.querySelectorAll(selector)].map((e) => +(size(e) / text).toFixed(3))]);
            }"""
        )
        for selector, ratios in found:
            sizes.setdefault(selector, set()).update(ratios)
    assert sizes == {
        "h1": {2.5}, "main > p": {1}, "th": {0.875}, "td": {0.875}, "pre code": {0.85}, "input[type=text]": {1},
    }

    # The text is 704px wide and holds 44 full-width characters a line. A table is only as wide as what is in it
    page.goto(next((built_sample_book / "lessons").glob("02-02_*.html")).resolve().as_uri())
    in_first_line, text_width, table_width, column_widths = page.evaluate(
        """() => {
            const text = document.createTextNode('あ'.repeat(100)), range = document.createRange();
            const paragraph = document.querySelector('main > p');
            paragraph.replaceChildren(text);
            const tops = [...text.data].map((_, i) => {
                range.setStart(text, i);
                range.setEnd(text, i + 1);
                return range.getBoundingClientRect().top;
            });
            const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
            const width = (e) => e.getBoundingClientRect().width;
            const table = document.querySelector('main > table');
            return [tops.filter((top) => top === tops[0]).length, width(paragraph), width(table),
                [...table.rows[0].cells].map((cell) => width(cell) / rem)];
        }"""
    )
    page.close()
    assert (in_first_line, text_width) == (44, 704)
    assert table_width < text_width * 0.7 and min(column_widths) >= 7.5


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
