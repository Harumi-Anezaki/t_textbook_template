from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image
from playwright.sync_api import Page

# A note by its kind, its place on the screen (left, top, right, bottom) and its data
Note = tuple[str, float, float, float, float, dict[str, Any]]

_UNDO_STEPS = "() => window.StudyMap.state.history.undoStack.length"
# The ids of all notes, the one at the back first
_ORDER = "() => window.StudyMap.annotations.getItemsInOrder().map((item) => item.id).join('')"
_IS_ORDER_OFFERED = """(ids) => { window.StudyMap.annotations.selectIds(ids);
    const button = document.getElementById('btn-note-order');
    return Boolean(button.offsetParent) && !button.disabled; }"""


# === Helpers ===
def _put(page: Page, *notes: Note, scale: float = 1) -> None:
    """Put notes on a part of the map without pages. They are called a, b, c ..., and a lies at the back."""
    page.evaluate(
        """([notes, scale]) => {
            const sm = window.StudyMap, a = sm.annotations;
            a.clearAll();
            sm.canvas.focusWorldPoint(-9000, -9000, scale);
            sm.canvas.setMode('annotate');
            a.setTool('select');
            notes.forEach(([type, left, top, right, bottom, data], index) => {
                const id = 'abcdefgh'[index];
                const from = sm.canvas.screenToWorld(left, top), to = sm.canvas.screenToWorld(right, bottom);
                const ends = { start: { kind: 'point', ...from }, end: { kind: 'point', ...to } };
                a.createItem(type === 'connector'
                    ? { id, type, data: { style: 'straight', ...ends, ...data } }
                    : { id, type, worldX: from.x, worldY: from.y, width: to.x - from.x, height: to.y - from.y, data });
            });
            a.selectIds([]);
        }""",
        [notes, scale],
    )


def _sticky(left: float, top: float, right: float, bottom: float, **data: Any) -> Note:
    return "sticky", left, top, right, bottom, data


def _line(left: float, top: float, right: float, bottom: float, width: float, **data: Any) -> Note:
    return "connector", left, top, right, bottom, {"strokeWidth": width, "arrowEnd": False, **data}


def _stroke(width: float, *points: tuple[float, float]) -> Note:
    left, top = min(x for x, _ in points), min(y for _, y in points)
    right, bottom = max(x for x, _ in points), max(y for _, y in points)
    return "freehand", left, top, right, bottom, {
        "strokeWidth": width, "points": [(x - left, y - top) for x, y in points]}


def _box(page: Page, selector: str) -> dict[str, float]:
    found = page.locator(selector).first.bounding_box()
    assert found is not None, selector
    return found


def _is_clear(first: dict[str, float], second: dict[str, float]) -> bool:
    return (first["x"] + first["width"] <= second["x"] or second["x"] + second["width"] <= first["x"]
            or first["y"] + first["height"] <= second["y"] or second["y"] + second["height"] <= first["y"])


def _get_color(page: Page, x: int, y: int) -> str:
    shot = page.screenshot(clip={"x": x, "y": y, "width": 1, "height": 1})
    return "#%02x%02x%02x" % Image.open(io.BytesIO(shot)).convert("RGB").getpixel((0, 0))


# === What Overlaps ===
_NOTE = _sticky(300, 300, 460, 420)
_CIRCLE: Note = ("shape", 300, 300, 500, 500, {"shapeType": "circle"})
_TURNED: Note = ("image", 300, 300, 500, 500, {"rotation": 45})
_SMALL_TEXT = "a b c d e f g h i j k l m n o p q r s t u v w x y z"


def test_viewer_notes_overlap_where_they_are_drawn(viewer_page: Page) -> None:
    page = viewer_page
    pairs: dict[str, tuple[Note, Note, bool]] = {
        "corner on corner": (_NOTE, _sticky(440, 400, 600, 520), True),
        "side by side": (_NOTE, _sticky(460, 300, 620, 420), False),
        "inside the other": (_NOTE, _sticky(340, 330, 400, 380), True),
        "in the empty corner of a circle": (_CIRCLE, _sticky(300, 300, 326, 326), False),
        "on a circle": (_CIRCLE, _sticky(300, 300, 340, 340), True),
        "in the empty corner of a turned image": (_TURNED, _sticky(300, 300, 326, 326), False),
        "on the corner of a turned image": (_TURNED, _sticky(385, 230, 415, 275), True),
        "beside a slanting line": (_line(300, 300, 600, 600, 2), _sticky(480, 320, 580, 400), False),
        "on a slanting line": (_line(300, 300, 600, 600, 2), _sticky(400, 400, 480, 480), True),
        "beside a thin line": (_NOTE, _line(300, 424, 600, 424, 1.5), False),
        "beside a thick line": (_NOTE, _line(300, 424, 600, 424, 12), True),
        "beside the body of an arrow": (_NOTE, _line(300, 430, 600, 430, 12, arrowEnd=True), False),
        "beside the head of an arrow": (_NOTE, _line(300, 430, 450, 430, 12, arrowEnd=True), True),
        "a line that starts at the side": (
            _NOTE, _line(460, 360, 700, 360, 12, start={"kind": "annotation", "id": "a", "rx": 1, "ry": 0.5}), False),
        "a line that starts inside": (_NOTE, _line(430, 360, 700, 360, 2), True),
        "the corner of a block arrow": (_NOTE, _line(452, 438, 700, 438, 12, isBlock=True, arrowEnd=True), True),
        "a line without a label": (_sticky(480, 406, 520, 500), _line(300, 400, 700, 400, 1.5), False),
        "the label of a line": (_sticky(480, 406, 520, 500), _line(300, 400, 700, 400, 1.5, label="label"), True),
        "beside a pen stroke": (_NOTE, _stroke(3, (300, 425), (600, 425)), False),
        "beside a wide stroke": (_NOTE, _stroke(18, (300, 425), (600, 425)), True),
        "a ring drawn around the note": (
            _NOTE, _stroke(3, (280, 280), (480, 280), (480, 440), (280, 440), (280, 280)), False),
        "below a short text": (("text", 300, 300, 400, 330, {"text": "a"}), _sticky(300, 340, 400, 400), False),
        "on a long text": (("text", 300, 300, 400, 330, {"text": _SMALL_TEXT}), _sticky(300, 340, 400, 400), True),
        "below a full sticky note": (_sticky(300, 300, 400, 330, text=_SMALL_TEXT), _sticky(300, 340, 400, 400), True),
    }
    found = {}
    for name, (back, front, _) in pairs.items():
        _put(page, back, front)
        found[name] = [page.evaluate(_IS_ORDER_OFFERED, [note]) for note in "ab"]
    assert found == {name: [expected, expected] for name, (_, _, expected) in pairs.items()}


def test_viewer_zoom_decides_what_a_line_overlaps(viewer_page: Page) -> None:
    page = viewer_page
    order = page.locator("#btn-note-order")
    _put(page, _NOTE, _line(300, 434, 600, 434, 12))
    assert page.evaluate(_IS_ORDER_OFFERED, ["b"]) is False
    assert page.locator("#note-toolbar").is_visible() and order.is_disabled()
    # A line is as thick on the screen as before, so it reaches further on the map
    for scale, is_offered in ((0.25, True), (1, False)):
        page.evaluate("(scale) => window.StudyMap.canvas.focusWorldPoint(-9000, -9000, scale)", scale)
        assert order.is_enabled() == is_offered, scale


# === Changing the Order ===
_RED, _GREEN, _BLUE = "#fca5a5", "#86efac", "#93c5fd"


def test_viewer_order_changes_among_overlapping_notes(viewer_page: Page) -> None:
    page = viewer_page
    # Red, green and blue lie on each other at (450, 420). Another one lies elsewhere, between them in the order
    _put(page, _sticky(300, 300, 500, 440, color=_RED), _sticky(800, 300, 900, 400),
         _sticky(400, 360, 600, 500, color=_GREEN), _sticky(440, 400, 640, 540, color=_BLUE))
    steps = page.locator("#note-order-popup button")
    assert [button.get_attribute("aria-label") for button in steps.all()] == [
        "一つ前へ", "前面に移動", "一つ後ろへ", "背面に移動"]
    assert all(button.locator("svg").count() == 1 and not button.inner_text().strip() for button in steps.all())

    def can_be_pressed() -> list[bool]:
        return [button.is_enabled() for button in steps.all()]

    page.mouse.click(320, 420)
    assert page.locator("#note-order-popup").is_hidden()
    page.locator("#btn-note-order").click()
    place = _box(page, "#note-toolbar"), _box(page, "#note-order-popup")
    first_step = page.evaluate(_UNDO_STEPS)
    assert (page.evaluate(_ORDER), can_be_pressed()) == ("abcd", [True, True, False, False])
    assert _get_color(page, 450, 420) == _BLUE and _get_color(page, 420, 380) == _GREEN

    # One step goes past the next note that overlaps, not past the one elsewhere
    page.get_by_label("一つ前へ").click()
    assert (page.evaluate(_ORDER), can_be_pressed()) == ("bcad", [True, True, True, True])
    assert _get_color(page, 450, 420) == _BLUE and _get_color(page, 420, 380) == _RED
    page.get_by_label("一つ前へ").click()
    assert (page.evaluate(_ORDER), can_be_pressed()) == ("bcda", [False, False, True, True])
    assert _get_color(page, 450, 420) == _RED
    page.get_by_label("一つ後ろへ").click()
    assert page.evaluate(_ORDER) == "bcad"
    page.get_by_label("背面に移動").click()
    assert (page.evaluate(_ORDER), can_be_pressed()) == ("abcd", [True, True, False, False])
    page.get_by_label("前面に移動").click()
    assert (page.evaluate(_ORDER), can_be_pressed()) == ("bcda", [False, False, True, True])
    # The buttons stay under the pointer
    assert (_box(page, "#note-toolbar"), _box(page, "#note-order-popup")) == place
    assert [item["zIndex"] for item in page.evaluate("() => window.StudyMap.state.annotations.items")] == [4, 1, 2, 3]

    # Each press is one step to undo
    assert page.evaluate(_UNDO_STEPS) == first_step + 5
    for expected in ("abcd", "bcad", "bcda", "bcad", "abcd"):
        page.keyboard.press("Control+z")
        assert page.evaluate(_ORDER) == expected
    page.keyboard.press("Control+y")
    assert page.evaluate(_ORDER) == "bcad"


def test_viewer_selected_notes_change_their_order_together(viewer_page: Page) -> None:
    page = viewer_page
    # Each of them overlaps the next one, and the line runs over all of them
    _put(page, _sticky(300, 300, 420, 400), _sticky(400, 300, 520, 400), _sticky(500, 300, 620, 400),
         _sticky(600, 300, 720, 400), _line(300, 350, 700, 350, 4))
    assert page.evaluate(_IS_ORDER_OFFERED, ["a", "c"])
    page.locator("#btn-note-order").click()
    for name, expected in (("一つ前へ", "bacde"), ("一つ前へ", "bdace"), ("一つ前へ", "bdeac"),
                           ("一つ後ろへ", "bdace"), ("背面に移動", "acbde"), ("前面に移動", "bdeac")):
        page.get_by_label(name).click()
        assert page.evaluate(_ORDER) == expected, name

    # Nothing is left to pass when all are selected
    assert not page.evaluate(_IS_ORDER_OFFERED, ["a", "b", "c", "d", "e"])
    # A note and a line have no settings in common but their order
    assert page.evaluate(_IS_ORDER_OFFERED, ["b", "e"])
    buttons = page.locator("#note-toolbar button:visible")
    assert buttons.evaluate_all("(all) => all.map((button) => button.id)") == ["btn-note-order"]


# === The Toolbar ===
def test_viewer_order_is_offered_only_while_notes_overlap(viewer_page: Page) -> None:
    page = viewer_page
    toolbar = page.locator("#note-toolbar")
    _put(page, ("image", 300, 400, 500, 500, {}), _sticky(700, 400, 860, 500))
    page.mouse.click(780, 450)
    assert toolbar.is_hidden() and page.locator("#tool-panel").is_visible()

    # Out of the way while the note is moved, resized or written on
    page.mouse.down()
    page.mouse.move(560, 450, steps=4)
    assert toolbar.is_hidden()
    page.mouse.up()
    assert toolbar.is_visible()
    handle = _box(page, ".ann-resize-handle")
    page.mouse.move(handle["x"] + 6, handle["y"] + 6)
    page.mouse.down()
    page.mouse.move(700, 560, steps=4)
    assert toolbar.is_hidden()
    page.mouse.up()
    assert toolbar.is_visible()
    page.mouse.dblclick(600, 450)
    assert page.evaluate("() => window.StudyMap.state.selection.editingId") == "b" and toolbar.is_hidden()
    page.keyboard.press("Escape")
    assert toolbar.is_visible()
    page.keyboard.press("p")
    assert toolbar.is_hidden()
    page.keyboard.press("v")
    assert toolbar.is_visible()

    # Gone as soon as nothing overlaps any more
    page.mouse.move(600, 450)
    page.mouse.down()
    page.mouse.move(900, 450, steps=4)
    page.mouse.up()
    assert toolbar.is_hidden()


# The handle that turns an image stands out on the side where the buttons appear: below at the top edge, else above
@pytest.mark.parametrize(("top", "rotation"), [(30, 180), (300, 0), (640, 0)])
def test_viewer_order_buttons_leave_the_notes_in_view(viewer_page: Page, top: int, rotation: int) -> None:
    page = viewer_page
    _put(page, _sticky(360, top + 40, 560, top + 130), ("image", 300, top, 500, top + 100, {"rotation": rotation}))
    page.evaluate("() => window.StudyMap.annotations.selectIds(['b'])")
    page.locator("#btn-note-order").click()
    for part in ("#note-toolbar", "#note-order-popup"):
        box = _box(page, part)
        assert box["x"] >= 0 and box["y"] >= 0 and box["y"] + box["height"] <= 800, part
        for other in ('.ann-item[data-ann-id="b"]', ".ann-resize-handle", ".ann-rotate-handle", "#right-side"):
            assert _is_clear(box, _box(page, other)), (part, other)
