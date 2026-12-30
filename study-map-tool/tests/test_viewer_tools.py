from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image
from playwright.sync_api import Page

Point = tuple[float, float]

_ITEMS = "() => JSON.parse(JSON.stringify(window.StudyMap.state.annotations.items))"
_OPTIONS = "() => JSON.parse(JSON.stringify(window.StudyMap.state.toolOptions))"
_UNDO_STEPS = "() => window.StudyMap.state.history.undoStack.length"

# A large map as a whole, the usual view and a close view
_ZOOM_LEVELS = (0.04, 1.0, 2.5)

_SHAPE_KINDS = ("rect", "rounded", "circle", "diamond", "star", "triangle", "callout", "arrow")


# === Helpers ===
def _show_empty_map(page: Page, scale: float = 1.0) -> None:
    """Bring a part of the map without pages into view, ready to write on."""
    page.evaluate(
        """(scale) => {
            const sm = window.StudyMap;
            sm.canvas.focusWorldPoint(-9000, -9000, scale);
            sm.canvas.setMode('annotate');
            sm.annotations.setTool('select');
        }""",
        scale,
    )


def _drag(page: Page, start: Point, end: Point, *, release: bool = True) -> None:
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=5)
    if release:
        page.mouse.up()


def _add(page: Page, item_type: str, start: Point, end: Point, **data: Any) -> None:
    """Add a note, or a line, between two places on the screen."""
    page.evaluate(
        """([type, start, end, data]) => {
            const sm = window.StudyMap;
            const at = (p) => sm.canvas.screenToWorld(p[0], p[1]);
            const a = at(start), b = at(end);
            sm.annotations.createItem(type === 'connector'
                ? { type, data: { ...data, start: { kind: 'point', ...a }, end: { kind: 'point', ...b } } }
                : { type, worldX: a.x, worldY: a.y, width: b.x - a.x, height: b.y - a.y, data });
        }""",
        [item_type, start, end, data],
    )


def _centers(page: Page, selector: str) -> list[Point]:
    """The middle of every visible match, on the screen."""
    return page.evaluate(
        """(selector) => [...document.querySelectorAll(selector)].filter((el) => el.offsetWidth).map((el) => {
            const box = el.getBoundingClientRect();
            return [box.x + box.width / 2, box.y + box.height / 2];
        })""",
        selector,
    )


def _is_near(point: Point, target: Point, tolerance: float = 1.2) -> bool:
    return abs(point[0] - target[0]) <= tolerance and abs(point[1] - target[1]) <= tolerance


def _line_data(page: Page) -> dict[str, Any]:
    return page.evaluate(_ITEMS)[-1]["data"]


# === Tool Panel ===
def test_viewer_tool_panel_follows_tool_and_selection(viewer_page: Page) -> None:
    page = viewer_page
    rail = page.locator("#tool-rail > *")
    assert rail.evaluate_all("(all) => all.map((el) => [el.tagName, el.innerText.trim()])") == [
        ["BUTTON", name] for name in ("選択", "線", "文字", "付箋", "ペン", "蛍光ペン", "図形", "消しゴム")
    ]

    def shown() -> list[str]:
        """Everything in the panel that can be set."""
        return page.evaluate(
            """() => [...document.querySelectorAll(`#sticky-colors, #pen-presets, #opt-font-size,
                    #tool-panel [data-line-kind], #tool-panel [data-shape], #tool-panel [data-look]`)]
                .filter((el) => el.offsetParent !== null)
                .map((el) => el.id || el.dataset.lineKind || el.dataset.shape || el.dataset.look)"""
        )

    assert shown() == []
    assert page.locator("#tool-rail .is-active").count() == 0
    shape_settings = [*_SHAPE_KINDS, "shapeStroke", "shapeFill"]
    for tool, names in {
        "connector": ["line", "arrow", "elbow", "block"],
        "text": ["opt-font-size"],
        "sticky": ["sticky-colors", "opt-font-size"],
        "pen": ["pen-presets"],
        "highlighter": ["pen-presets"],
        "shape": shape_settings,
        "eraser": [],
        "select": [],
    }.items():
        page.locator(f'button[data-tool="{tool}"]').click()
        assert shown() == names, tool
        assert page.locator("#tool-panel").is_visible() == bool(names), tool

    # The select tool shows how the selected note looks. For a line, its toolbar does
    _show_empty_map(page)
    for item_type, names in {
        "sticky": ["sticky-colors", "opt-font-size"],
        "text": ["text", "opt-font-size"],
        "freehand": ["stroke"],
        "connector": [],
        "shape": shape_settings,
    }.items():
        _add(page, item_type, (500, 300), (700, 400), shapeType="circle", strokeColor="#a5261c", fontSize=33)
        assert shown() == names, item_type
        assert page.locator("#btn-line-look").is_visible() == (item_type == "connector")
        if "opt-font-size" in names:
            assert page.locator("#opt-font-size").input_value() == "33"
    assert page.locator('[data-shape="circle"]').get_attribute("aria-pressed") == "true"
    assert page.locator('[data-shape="rect"]').get_attribute("aria-pressed") == "false"
    border = page.locator('[data-look="shapeStroke"] .look-dot')
    assert border.evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(165, 38, 28)"

    page.keyboard.press("Escape")
    assert shown() == [] and page.locator(".ann-item.is-selected").count() == 0
    page.keyboard.press("n")
    page.keyboard.press("h")
    assert shown() == []

    # A size out of range gives way to the one that is used
    page.keyboard.press("t")
    page.locator("#opt-font-size").fill("5")
    page.locator("#opt-font-size").press("Enter")
    assert page.locator("#opt-font-size").input_value() == "10"


def test_viewer_font_size_is_used_for_the_next_notes(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    field = page.locator("#opt-font-size")

    def make(key: str, size: int, typed_size: int | None = None) -> None:
        page.keyboard.press(key)
        assert field.input_value() == str(size)
        if typed_size:
            field.fill(str(typed_size))
        page.mouse.click(600, 300)
        page.keyboard.type("note")
        page.mouse.click(600, 700)

    # Text and sticky notes share the size, whether it is changed for the next note or on one of those made before
    make("t", 15)
    make("n", 15, typed_size=28)
    make("t", 28)
    make("n", 28)
    page.evaluate("() => window.StudyMap.annotations.selectIds([window.StudyMap.state.annotations.items[0].id])")
    field.fill("40")
    page.mouse.click(600, 700)
    make("n", 40)
    make("t", 40)
    sizes = [(item["type"], item["data"]["fontSize"]) for item in page.evaluate(_ITEMS)]
    assert sizes == [("text", 40), ("sticky", 28), ("text", 28), ("sticky", 28), ("sticky", 40), ("text", 40)]


def test_viewer_sticky_colors(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("n")
    swatches = _centers(page, "#sticky-colors .color-swatch")
    assert (len(swatches), len({x for x, _ in swatches}), len({y for _, y in swatches})) == (24, 4, 6)

    # Black: the writing is light
    page.locator('#sticky-colors [data-color="#1d1d1d"]').click()
    page.mouse.click(600, 300)
    page.keyboard.type("white on black")
    page.mouse.click(600, 700)
    note = page.evaluate(_ITEMS)[0]
    assert (note["data"]["color"], note["data"]["text"]) == ("#1d1d1d", "white on black")
    read_color = "(el) => getComputedStyle(el).color"
    assert page.locator(".ann-sticky-body").evaluate(read_color) == "rgb(248, 250, 252)"

    # The selected note takes the next colour, in one step
    page.mouse.click(700, 360)
    steps = page.evaluate(_UNDO_STEPS)
    page.locator('#sticky-colors [data-color="#acc4f6"]').click()
    assert page.evaluate(_ITEMS)[0]["data"]["color"] == "#acc4f6"
    assert page.evaluate(_UNDO_STEPS) == steps + 1
    assert page.locator(".ann-sticky-body").evaluate(read_color) != "rgb(248, 250, 252)"

    # Taking up the tool again changes the next note, not the one still selected
    page.keyboard.press("n")
    page.locator('#sticky-colors [data-color="#93dd95"]').click()
    assert page.evaluate(_ITEMS)[0]["data"]["color"] == "#acc4f6"


@pytest.mark.parametrize("tool", ["pen", "highlighter"])
def test_viewer_pen_presets(viewer_page: Page, tool: str) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.locator(f'button[data-tool="{tool}"]').click()
    presets = page.locator("#pen-presets button")
    popup = page.locator("#tool-panel-popup")
    assert presets.count() == 5
    before = page.evaluate(_OPTIONS)[f"{tool}Presets"]

    # The first press takes up a preset, the next one opens what it can be set to
    presets.nth(2).click()
    assert presets.nth(2).get_attribute("aria-pressed") == "true" and popup.is_hidden()
    _drag(page, (600, 300), (700, 360))
    presets.nth(2).click()
    assert popup.is_visible()
    assert popup.locator(".color-swatch").count() == 23
    popup.locator('[data-color="#6239ce"]').click()
    popup.locator("#look-width").fill("12")
    popup.locator(".color-add input").fill("#12ab34")
    assert popup.locator('.custom-swatches [data-color="#12ab34"]').get_attribute("aria-pressed") == "true"
    page.keyboard.press("Escape")
    assert popup.is_hidden() and page.evaluate("() => window.StudyMap.state.tool") == tool

    _drag(page, (600, 400), (700, 460))
    first, second = [item["data"] for item in page.evaluate(_ITEMS)]
    assert [first["color"], first["strokeWidth"]] == [before[2]["color"], before[2]["width"]]
    assert [second["color"], second["strokeWidth"], second["isHighlighter"]] == ["#12ab34", 12, tool == "highlighter"]

    options = page.evaluate(_OPTIONS)
    assert options[f"{tool}Presets"] == [*before[:2], {"color": "#12ab34", "width": 12}, *before[3:]]
    assert options["customColors"] == ["#12ab34"]


def test_viewer_setting_changes_only_the_notes_it_was_made_for(viewer_page: Page) -> None:
    """The browser reports a typed number or a chosen colour only after the next press has selected something else."""
    page = viewer_page
    _show_empty_map(page)
    _add(page, "sticky", (300, 200), (460, 300), fontSize=15)
    _add(page, "sticky", (600, 200), (760, 300), fontSize=15)
    page.mouse.click(380, 250)
    steps = page.evaluate(_UNDO_STEPS)
    page.locator("#opt-font-size").click()
    page.keyboard.press("Control+a")
    page.keyboard.type("28")
    page.mouse.click(680, 250)
    sizes = "() => window.StudyMap.state.annotations.items.map((item) => item.data.fontSize)"
    assert page.evaluate(sizes) == [28, 15]
    assert page.evaluate(_UNDO_STEPS) == steps + 1
    assert page.locator("#opt-font-size").input_value() == "15"

    # The colour picker of the browser stays open until a press on another line, and then tells of its colour
    page.evaluate("() => window.StudyMap.annotations.clearAll()")
    _add(page, "connector", (600, 600), (1000, 600), color="#a5261c")
    _add(page, "connector", (600, 400), (1000, 400), color="#2563eb")
    steps = page.evaluate(_UNDO_STEPS)
    page.locator("#btn-line-color").click()
    picker = page.locator("#line-color-popup .color-add input")
    send = "(el, [type, color]) => { if (color) el.value = color; el.dispatchEvent(new Event(type, { bubbles: true })); }"
    picker.evaluate(send, ["input", "#111111"])
    picker.evaluate(send, ["input", "#222222"])
    page.mouse.click(640, 600)  # beside the popup
    assert page.evaluate("() => window.StudyMap.state.selection.ids") == [page.evaluate(_ITEMS)[0]["id"]]
    picker.evaluate(send, ["change", None])
    colors = "() => window.StudyMap.state.annotations.items.map((item) => item.data.color)"
    assert page.evaluate(colors) == ["#a5261c", "#222222"]
    assert page.evaluate(_UNDO_STEPS) == steps + 1
    page.keyboard.press("Control+z")
    assert page.evaluate(colors) == ["#a5261c", "#2563eb"]

    # Escape in the picker only sends the colour it was opened with. Later steps are undone and redone one by one
    def open_picker_and_cancel() -> None:
        page.mouse.click(640, 400)
        page.locator("#btn-line-color").click()
        picker.evaluate(send, ["input", "#111111"])
        picker.evaluate(send, ["input", "#2563eb"])

    open_picker_and_cancel()
    page.keyboard.press("Control+z")
    assert len(page.evaluate(_ITEMS)) == 1
    page.mouse.click(700, 720)
    page.keyboard.press("Control+y")
    before = page.evaluate(_ITEMS)
    assert len(before) == 2
    open_picker_and_cancel()
    _drag(page, (640, 600), (640, 660))
    moved = page.evaluate(_ITEMS)
    assert moved != before
    page.locator("#btn-line-color").click()
    page.locator('#line-color-popup [data-color="#3b7234"]').click()
    page.keyboard.press("Control+z")
    assert page.evaluate(_ITEMS) == moved


# === Shapes ===
def _get_tones(page: Page, selector: str) -> tuple[int, int]:
    """The darkest and the lightest tone of an element on the screen, out of 255. Its edges are left out."""
    shot = Image.open(io.BytesIO(page.locator(selector).screenshot())).convert("L")
    return shot.crop((4, 4, shot.width - 4, shot.height - 4)).getextrema()


def test_viewer_draws_shapes_with_writing_that_can_be_read(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page, 2.0)
    page.keyboard.press("s")
    # Four rows of shapes and one of colours, all in the same two columns
    buttons = _centers(page, "#shape-kinds button, #shape-looks button")
    assert (len(buttons), len({x for x, _ in buttons}), len({y for _, y in buttons})) == (10, 2, 5)

    get_outline = "(layer) => document.querySelector(`${layer} .ann-shape path`).getAttribute('d')"
    outlines = set()
    for kind in _SHAPE_KINDS:
        page.keyboard.press("s")
        page.locator(f'[data-shape="{kind}"]').click()
        _drag(page, (500, 200), (900, 520), release=False)
        preview = page.evaluate(get_outline, "#annotation-preview-layer")
        page.mouse.up()
        assert page.evaluate(get_outline, "#annotation-items-layer") == preview, kind
        outlines.add(preview)

        # The writing lies above the fill, while it is typed and afterwards
        page.keyboard.type("writing")
        assert _get_tones(page, ".ann-shape-text")[0] < 50, kind
        page.keyboard.press("Enter")
        assert _get_tones(page, ".ann-shape-text")[0] < 50, kind
        (shape,) = page.evaluate(_ITEMS)
        assert (shape["data"]["shapeType"], shape["data"]["text"]) == (kind, "writing")

        # On a dark fill it is light
        page.evaluate("(id) => window.StudyMap.annotations.updateItem(id, { data: { fillColor: '#1d1d1d' } })", shape["id"])
        for is_typing in (False, True):
            if is_typing:
                page.mouse.dblclick(700, 360)
                page.keyboard.press("End")  # nothing is marked any more
            darkest, lightest = _get_tones(page, ".ann-shape-text")
            assert darkest < 50 and lightest > 230, (kind, is_typing)
        page.keyboard.press("Enter")
        page.evaluate("() => window.StudyMap.annotations.clearAll()")
    assert len(outlines) == len(_SHAPE_KINDS)

    # A saved file is read with whatever the tool is set to by then
    reopened = page.evaluate(
        """(kinds) => window.StudyMap.annotations.normalizeSavedItems(
            kinds.map((shapeType) => ({ type: 'shape', data: { shapeType } }))).map((shape) => shape.data.shapeType)""",
        _SHAPE_KINDS,
    )
    assert reopened == list(_SHAPE_KINDS)


def test_viewer_place_for_the_writing_is_inside_the_shape(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    for width, height in ((60, 36), (180, 110), (110, 330), (600, 60), (400, 300)):
        for kind in _SHAPE_KINDS:
            _add(page, "shape", (400, 200), (400 + width, 200 + height), shapeType=kind)
    # Corners on the outline count as inside: they are looked at a pixel further in
    outside = page.evaluate(
        """() => [...document.querySelectorAll('.ann-shape')].filter((shape) => {
            const outline = shape.querySelector('path');
            const box = shape.querySelector('.ann-shape-text').getBoundingClientRect();
            const toOutline = outline.getScreenCTM().inverse();
            return ![box.left + 1, box.right - 1].every((x) => [box.top + 1, box.bottom - 1].every((y) =>
                outline.isPointInFill(new DOMPoint(x, y).matrixTransform(toOutline))));
        }).map((shape) => {
            const { data, width, height } = window.StudyMap.state.annotations.items.find((it) => it.id === shape.dataset.annId);
            return [data.shapeType, width, height];
        })"""
    )
    assert outside == []


def test_viewer_click_makes_a_shape_of_the_usual_size(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    sizes = {}
    for kind in _SHAPE_KINDS:
        page.keyboard.press("s")
        page.locator(f'[data-shape="{kind}"]').click()
        page.mouse.click(600, 300)
        page.keyboard.press("Enter")
        (shape,) = page.evaluate(_ITEMS)
        sizes[kind] = (shape["width"], shape["height"])
        page.evaluate("() => window.StudyMap.annotations.clearAll()")
    # A star and a triangle with sides of the same length
    for kind, share in (("star", 0.951), ("triangle", 0.866)):
        width, height = sizes.pop(kind)
        assert abs(height / width - share) < 0.01, kind
    assert set(sizes.values()) == {(180, 110)}


# === Shapes of Lines ===
@pytest.mark.parametrize(
    ("kind", "style", "has_arrowhead", "is_block"),
    [("line", "straight", False, False), ("arrow", "straight", True, False),
     ("elbow", "elbow", True, False), ("block", "straight", True, True)],
)
def test_viewer_draws_lines_of_four_kinds(
    viewer_page: Page, kind: str, style: str, has_arrowhead: bool, is_block: bool
) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("l")
    page.locator(f'[data-line-kind="{kind}"]').click()
    _drag(page, (500, 300), (800, 420), release=False)
    drawn = "(layer) => [...document.querySelectorAll(`${layer} path`)].map((path) => path.getAttribute('d'))"
    preview = page.evaluate(drawn, "#annotation-preview-layer")
    page.mouse.up()
    data = _line_data(page)
    assert (data["style"], data["arrowEnd"], data["isBlock"]) == (style, has_arrowhead, is_block)
    assert page.evaluate(drawn, "#annotation-items-layer") == preview
    assert page.locator(".ann-connector-head").count() == int(has_arrowhead)


@pytest.mark.parametrize("style", ["straight", "bezier"])
def test_viewer_line_is_bent_at_its_middle_points(viewer_page: Page, style: str) -> None:
    page = viewer_page
    for scale in _ZOOM_LEVELS:
        page.evaluate("() => window.StudyMap.annotations.clearAll()")
        _show_empty_map(page, scale)
        _add(page, "connector", (500, 300), (900, 400), style=style)
        steps = page.evaluate(_UNDO_STEPS)

        # The dot in the middle becomes a point on the line, with a new dot on either side of it
        (dot,) = _centers(page, ".ann-mid-handle")
        assert _is_near(dot, (700, 350))
        _drag(page, dot, (720, 220))
        assert _is_near(_centers(page, ".ann-bend-handle")[0], (720, 220))
        dots = _centers(page, ".ann-mid-handle")
        assert len(dots) == 2
        _drag(page, dots[1], (860, 520))
        _drag(page, _centers(page, ".ann-mid-handle")[0], (530, 180))
        points = [(530, 180), (720, 220), (860, 520)]
        bends = _centers(page, ".ann-bend-handle")
        assert len(bends) == 3 and all(map(_is_near, bends, points)), (scale, bends)
        assert len(_centers(page, ".ann-mid-handle")) == 4
        assert page.evaluate(_UNDO_STEPS) == steps + 3

        # Escape puts a point back where it was
        before = _line_data(page)
        _drag(page, bends[1], (700, 600), release=False)
        assert _line_data(page) != before
        page.keyboard.press("Escape")
        page.mouse.up()
        assert _line_data(page) == before and page.evaluate(_UNDO_STEPS) == steps + 3

        # Moving an end leaves the points alone, and moving the line takes them along
        _drag(page, _centers(page, ".ann-endpoint-handle")[1], (960, 330), release=False)
        assert all(map(_is_near, _centers(page, ".ann-bend-handle"), points))
        page.mouse.up()
        assert all(map(_is_near, _centers(page, ".ann-bend-handle"), points))
        page.evaluate("() => window.StudyMap.annotations.selectIds([])")
        _drag(page, page.evaluate(_POINT_ON_LINE, [1, 0.3]), page.evaluate(_POINT_ON_LINE, [1, 0.3, 30, 50]))
        assert all(map(_is_near, _centers(page, ".ann-bend-handle"), [(x + 30, y + 50) for x, y in points]))
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")
        assert _line_data(page) == before

        # A point put back on the line between its neighbours is taken away
        others = [before["bends"][0], before["bends"][2]]
        _drag(page, _centers(page, ".ann-bend-handle")[1], page.evaluate(_POINT_ON_LINE, [1, 0.4, 3, -2, others]))
        assert _line_data(page)["bends"] == others, scale


# Where a share of a leg lies on the screen, moved by some pixels, for the line as it is or with other middle points
_POINT_ON_LINE = """([leg, share, dx = 0, dy = 0, bends = null]) => {
    const sm = window.StudyMap;
    const line = sm.state.annotations.items[0];
    const ends = sm.annotations.resolveConnectorEndpoints(line);
    const legs = sm.lineShape.getLegs(ends.start, ends.end, { style: line.data.style, bends: bends || line.data.bends });
    const point = sm.lineShape.pointOnLeg(legs[leg], share);
    const onScreen = sm.canvas.worldToScreen(point.x, point.y);
    return [onScreen.x + dx, onScreen.y + dy];
}"""


# The corners of an elbow line on the screen
_CORNERS = """() => {
    const sm = window.StudyMap;
    const line = sm.state.annotations.items[0];
    const ends = sm.annotations.resolveConnectorEndpoints(line);
    return sm.lineShape.getElbowCorners(ends.start, ends.end, line.data.elbow).map((corner) => {
        const point = sm.canvas.worldToScreen(corner.x, corner.y);
        return [Math.round(point.x), Math.round(point.y)];
    });
}"""


def test_viewer_legs_of_an_elbow_line_are_moved(viewer_page: Page) -> None:
    page = viewer_page
    for scale in _ZOOM_LEVELS:
        page.evaluate("() => window.StudyMap.annotations.clearAll()")
        _show_empty_map(page, scale)
        _add(page, "connector", (500, 300), (900, 400), style="elbow")
        assert page.evaluate(_CORNERS) == [[500, 300], [700, 300], [700, 400], [900, 400]]

        # A leg moves across, whichever way the pointer goes. The first and the last one stay joined to their end
        _drag(page, _centers(page, ".ann-mid-handle")[1], (780, 500))
        assert page.evaluate(_CORNERS) == [[500, 300], [780, 300], [780, 400], [900, 400]]
        _drag(page, _centers(page, ".ann-mid-handle")[2], (840, 520))
        moved = [[500, 300], [780, 300], [780, 520], [900, 520], [900, 400]]
        assert page.evaluate(_CORNERS) == moved
        assert len(_centers(page, ".ann-mid-handle")) == 4 and _centers(page, ".ann-bend-handle") == []

        # Near a neighbour that runs the same way, the two become one
        _drag(page, _centers(page, ".ann-mid-handle")[2], (840, 404))
        assert page.evaluate(_CORNERS) == [[500, 300], [780, 300], [780, 400], [900, 400]]
        page.keyboard.press("Control+z")
        assert page.evaluate(_CORNERS) == moved

        # Moving an end leaves the legs between alone
        _drag(page, _centers(page, ".ann-endpoint-handle")[1], (980, 350))
        assert page.evaluate(_CORNERS) == [[500, 300], [780, 300], [780, 520], [980, 520], [980, 350]]


@pytest.mark.parametrize("style", ["straight", "bezier", "elbow"])
def test_viewer_bent_line_follows_the_pages_it_joins(viewer_page: Page, style: str) -> None:
    page = viewer_page
    page.evaluate(
        """(style) => {
            const a = window.StudyMap.annotations, shape = window.StudyMap.lineShape;
            const line = a.createItem({ type: 'connector', data: { style,
                start: { kind: 'node', id: 'node-01-01-02', rx: 1, ry: 0.5 },
                end: { kind: 'node', id: 'node-01-02', rx: 1, ry: 0.5 } } });
            const { start, end } = a.resolveConnectorEndpoints(line);
            const bend = shape.toBend({ x: start.x + 500, y: (start.y + end.y) / 2 }, start, end);
            const corners = shape.moveElbowLeg(shape.getElbowCorners(start, end, null), 0, { x: 500, y: 90 }, 0);
            a.updateItem(line.id, { data: { bends: [bend], elbow: shape.toElbow(corners, start, end) } });
        }""",
        style,
    )
    read = """() => {
        const sm = window.StudyMap, line = sm.state.annotations.items[0], shape = sm.lineShape;
        const { start, end } = sm.annotations.resolveConnectorEndpoints(line);
        return { start: [start.x, start.y], end: [end.x, end.y], bend: shape.getBendPoints(start, end, line.data.bends)[0],
            corners: shape.getElbowCorners(start, end, line.data.elbow).map((corner) => [corner.x, corner.y]) };
    }"""
    before = page.evaluate(read)
    page.evaluate(
        """() => window.postMessage({ type: 'node-resize', nodeId: 'node-01-01-01', width: 960,
            height: window.StudyMap.state.tree.nodes['node-01-01-01'].height + 700 }, '*')"""
    )
    page.wait_for_function("(y) => (%s)().start[1] > y + 600" % read, arg=before["start"][1])
    after = page.evaluate(read)
    shifts = sorted(after[key][1] - before[key][1] for key in ("start", "end"))
    assert shifts[0] - 1 <= after["bend"]["y"] - before["bend"]["y"] <= shifts[1] + 1
    if style == "elbow":
        corners = after["corners"]
        assert (corners[0], corners[-1]) == (after["start"], after["end"])
        for (x1, y1), (x2, y2) in zip(corners, corners[1:]):
            assert abs(x1 - x2) < 0.02 or abs(y1 - y2) < 0.02, corners


# === Toolbar of a Selected Line ===
def test_viewer_line_toolbar_changes_the_selected_lines(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("l")
    _drag(page, (500, 400), (900, 460))
    toolbar = page.locator("#note-toolbar")
    assert toolbar.is_visible()
    place = toolbar.bounding_box()
    steps = page.evaluate(_UNDO_STEPS)

    # A slider is a single step, and the keyboard works again right after it
    page.locator("#btn-line-look").click()
    track = page.locator("#line-width").bounding_box()
    assert track is not None
    middle = track["y"] + track["height"] / 2
    _drag(page, (track["x"] + 24, middle), (track["x"] + track["width"] - 4, middle))
    assert _line_data(page)["strokeWidth"] > 9 and page.evaluate(_UNDO_STEPS) == steps + 1
    page.keyboard.press("Control+z")
    assert _line_data(page)["strokeWidth"] == 2.5
    page.locator("#line-width").fill("4")
    page.locator('[data-line-style="bezier"]').click()
    page.locator('[data-line-dash="dashed"]').click()
    page.keyboard.press("Escape")
    assert page.locator("#line-look-popup").is_hidden() and toolbar.is_visible()
    page.locator("#btn-line-color").click()
    page.locator('#line-color-popup [data-color="#a5261c"]').click()
    look = {"style": "bezier", "dash": "dashed", "color": "#a5261c", "strokeWidth": 4}
    assert {key: _line_data(page)[key] for key in look} == look
    assert toolbar.bounding_box() == place  # it stays under the pointer
    assert page.evaluate(_UNDO_STEPS) == steps + 4

    # The writing on a line. The dot in its middle lies where the label was pressed for the first time
    page.locator("#btn-line-label").click()
    assert toolbar.is_hidden()
    page.keyboard.type("growth")
    page.keyboard.press("Enter")
    label, (dot,) = page.locator(".ann-connector-label"), _centers(page, ".ann-mid-handle")
    box = label.bounding_box()
    assert label.inner_text() == "growth" and box is not None and box["y"] > dot[1] + 6
    page.mouse.click(700, 700)
    page.mouse.dblclick(*_centers(page, ".ann-connector-label")[0])
    page.keyboard.type("change")
    page.keyboard.press("Enter")
    assert _line_data(page)["label"] == "change"

    # A copy lies beside the line and is selected. It is not joined to anything
    page.locator("#btn-line-copy").click()
    first, copy = page.evaluate(_ITEMS)
    same = [key for key in first["data"] if key not in ("start", "end")]
    assert {key: copy["data"][key] for key in same} == {key: first["data"][key] for key in same}
    gap = [copy["data"]["start"][axis] - first["data"]["start"][axis] for axis in ("x", "y")]
    assert 20 < (gap[0] ** 2 + gap[1] ** 2) ** 0.5 < 28
    assert page.evaluate("() => window.StudyMap.state.selection.ids") == [copy["id"]]

    # Several lines at once
    page.evaluate("() => window.StudyMap.annotations.selectIds(window.StudyMap.state.annotations.items.map((i) => i.id))")
    assert toolbar.is_visible() and page.locator("#btn-line-label").is_hidden()
    page.locator("#btn-line-look").click()
    page.locator('[data-line-dash="dotted"]').click()
    assert [item["data"]["dash"] for item in page.evaluate(_ITEMS)] == ["dotted", "dotted"]
    page.locator("#btn-line-delete").click()
    assert page.evaluate(_ITEMS) == [] and toolbar.is_hidden()
    page.keyboard.press("Control+z")
    assert len(page.evaluate(_ITEMS)) == 2

    # The next line looks the same, in the shape chosen in the tool panel
    page.keyboard.press("l")
    _drag(page, (500, 600), (900, 660))
    look = {"style": "straight", "dash": "dotted", "color": "#a5261c", "strokeWidth": 4, "label": ""}
    assert {key: _line_data(page)[key] for key in look} == look


def test_viewer_line_toolbar_is_out_of_the_way(viewer_page: Page) -> None:
    page = viewer_page
    toolbar = page.locator("#note-toolbar")
    _show_empty_map(page)
    _add(page, "connector", (500, 400), (900, 460))
    assert toolbar.is_visible()

    _drag(page, (560, 409), (560, 449), release=False)
    assert toolbar.is_hidden()
    page.mouse.up()
    assert toolbar.is_visible()

    page.keyboard.press("p")
    assert toolbar.is_hidden()
    page.keyboard.press("v")
    assert toolbar.is_visible()
    page.evaluate("() => window.StudyMap.canvas.focusWorldPoint(9000, 9000, 1)")
    assert toolbar.is_hidden()


@pytest.mark.parametrize("size", [(900, 420), (1280, 800)])
def test_viewer_line_toolbar_stays_in_the_free_part_of_the_window(viewer_page: Page, size: tuple[int, int]) -> None:
    page = viewer_page
    width, height = size
    page.set_viewport_size({"width": width, "height": height})

    def box(selector: str) -> dict[str, float]:
        found = page.locator(selector).bounding_box()
        assert found is not None, selector
        return found

    def is_clear(first: dict[str, float], second: dict[str, float]) -> bool:
        return (first["x"] + first["width"] <= second["x"] or second["x"] + second["width"] <= first["x"]
                or first["y"] + first["height"] <= second["y"] or second["y"] + second["height"] <= first["y"])

    def is_inside(part: dict[str, float]) -> bool:
        return (part["x"] >= 0 and part["y"] >= 0 and part["x"] + part["width"] <= width
                and part["y"] + part["height"] <= height)

    edge = box("#side-bar")["x"]
    center = edge / 2
    lines: dict[str, tuple[Point, Point]] = {
        "middle": ((center - 100, 300), (center + 100, 320)),
        "top": ((center - 100, 40), (center + 100, 50)),
        "bottom": ((center - 100, height - 20), (center + 100, height - 10)),
        "from top to bottom": ((center, 5), (center + 5, height - 5)),
        "right edge": ((edge - 40, 300), (edge + 900, 320)),
        "left edge": ((20, 300), (60, 320)),
    }
    for name, (start, end) in lines.items():
        page.evaluate("() => window.StudyMap.annotations.clearAll()")
        _show_empty_map(page)
        # On a note, so that its order can be changed as well
        _add(page, "sticky", start, end)
        _add(page, "connector", start, end, isBlock=True, strokeWidth=12)
        toolbar = box("#note-toolbar")
        assert is_inside(toolbar) and is_clear(toolbar, box("#side-bar")), name
        # The head of the widest arrow reaches 42 pixels to either side
        if name in ("middle", "bottom"):
            assert toolbar["y"] + toolbar["height"] <= start[1] - 42, name
        if name == "top":
            assert toolbar["y"] >= end[1] + 42, name
        for opener, popup in (("#btn-line-look", "#line-look-popup"), ("#btn-line-color", "#line-color-popup"),
                              ("#btn-note-order", "#note-order-popup")):
            page.locator(opener).click()
            assert is_inside(box(popup)) and is_clear(box(popup), box("#side-bar")), (name, popup)
            assert page.locator(popup).evaluate("(el) => el.scrollWidth <= el.clientWidth"), (name, popup)
            page.locator(opener).click()
            assert page.locator(popup).is_hidden(), (name, popup)

    # A line that is not seen has none
    page.evaluate("() => window.StudyMap.annotations.clearAll()")
    _show_empty_map(page)
    _add(page, "connector", (edge + 20, 300), (edge + 100, 320))
    assert page.locator("#note-toolbar").is_hidden()

    # Panels that open push it aside
    page.evaluate("() => window.StudyMap.annotations.clearAll()")
    _show_empty_map(page)
    _add(page, "connector", (center, 200), (edge - 40, 220))
    before = box("#note-toolbar")
    for button, panel in {"search": "#search-bar", "records": "#record-panel"}.items():
        page.locator(f"#btn-toggle-{button}").click()
        assert is_clear(box("#note-toolbar"), box(panel)), button
    assert not is_clear(before, box("#record-panel"))
