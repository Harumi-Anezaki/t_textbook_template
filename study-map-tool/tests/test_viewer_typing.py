from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image
from playwright.sync_api import Page

from conftest import STUB_PICKER, extract_script_json

Point = tuple[float, float]

_ITEMS = "() => JSON.parse(JSON.stringify(window.StudyMap.state.annotations.items))"
_UNDO_STEPS = "() => window.StudyMap.state.history.undoStack.length"
_IS_TYPING = "() => Boolean(window.StudyMap.state.selection.editingId)"
_CARET = "() => [document.activeElement.selectionStart, document.activeElement.selectionEnd]"
# The place and the size of the first note as they are kept, on the screen
_KEPT_BOX = """() => { const sm = window.StudyMap;
    const r = sm.annotations.getItemWorldRect(sm.state.annotations.items[0]);
    const a = sm.canvas.worldToScreen(r.x, r.y), b = sm.canvas.worldToScreen(r.x + r.width, r.y + r.height);
    return [a.x, a.y, b.x, b.y]; }"""
_PLACE_OF_THE_MAP = "() => [window.StudyMap.state.viewport.panX, window.StudyMap.state.viewport.panY]"

_EDITOR = ".ann-inline-textarea"
_HANDLES = ".ann-resize-handle"
# Clockwise, as the handles are numbered: the lower right corner comes first
_CORNERS = ((1, 1), (-1, 1), (-1, -1), (1, -1))
_LONG = "計算量は、入力の大きさ n が増えた時の処理回数の増え方を表す。" * 5


# === Helpers ===
def _show_empty_map(page: Page, scale: float = 1.0, place: int = -9000) -> None:
    """Bring a part of the map without pages into view, ready to write on, and take all notes away."""
    page.evaluate(
        """([scale, place]) => {
            const sm = window.StudyMap;
            sm.annotations.clearAll();
            sm.canvas.focusWorldPoint(place, place, scale);
            sm.canvas.setMode('annotate');
            sm.annotations.setTool('select');
        }""",
        [scale, place],
    )


def _add(page: Page, kind: str, start: Point, end: Point, **data: Any) -> None:
    """Add a note between two places on the screen. It is selected."""
    page.evaluate(
        """([type, start, end, data]) => {
            const sm = window.StudyMap;
            const [a, b] = [start, end].map((place) => sm.canvas.screenToWorld(...place));
            sm.annotations.createItem({ type, worldX: a.x, worldY: a.y, width: b.x - a.x, height: b.y - a.y, data });
        }""",
        [kind, start, end, data],
    )


def _box(page: Page, selector: str) -> list[float]:
    """Left, top, right and bottom on the screen."""
    box = page.locator(selector).bounding_box()
    assert box is not None, selector
    return [box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]]


def _centers(page: Page, selector: str) -> list[Point]:
    return page.evaluate(
        """(selector) => [...document.querySelectorAll(selector)].map((element) => {
            const box = element.getBoundingClientRect();
            return [box.x + box.width / 2, box.y + box.height / 2];
        })""",
        selector,
    )


def _drag(page: Page, start: Point, way: Point) -> None:
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + way[0], start[1] + way[1], steps=5)
    page.mouse.up()


def _is_near(point: Point, target: Point, tolerance: float = 0.6) -> bool:
    return abs(point[0] - target[0]) <= tolerance and abs(point[1] - target[1]) <= tolerance


def _shoot(page: Page, left: int, top: int, right: int, bottom: int) -> Image.Image:
    """A part of the screen, without the blinking caret."""
    clip = {"x": left, "y": top, "width": right - left, "height": bottom - top}
    return Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")


# === How It Looks ===
@pytest.mark.parametrize(
    ("kind", "data"),
    [
        ("sticky", {"color": "#fef08a"}),
        ("sticky", {"color": "#1f2937"}),
        ("text", {"isAutoWidth": True}),
        ("text", {}),
        ("shape", {"shapeType": "circle"}),
    ],
)
def test_viewer_text_looks_the_same_while_it_is_typed(viewer_page: Page, kind: str, data: dict[str, Any]) -> None:
    page = viewer_page
    # Without the frame, which is there all the time, and the toolbar, which is not there while text is typed
    page.add_style_tag(content=".ann-frame, #note-toolbar { visibility: hidden !important; }")
    pictures = {}
    for text in ("二分探索", "O(log n) は\n半分ずつ調べる", "O(log n) は\n半分ずつ調べる\n", _LONG):
        _show_empty_map(page)
        # A ground that is seen through a text note
        _add(page, "sticky", (250, 150), (950, 550), color="#86efac")
        _add(page, kind, (300, 250), (520, 390), text=text, **data)
        before = _shoot(page, 260, 160, 940, 540)
        page.mouse.dblclick(330, 268 if kind == "text" else 320)
        page.wait_for_selector(_EDITOR + ":focus")
        meanwhile = _shoot(page, 260, 160, 940, 540)
        page.keyboard.press("Control+Enter")
        assert not page.evaluate(_IS_TYPING)
        afterwards = _shoot(page, 260, 160, 940, 540)
        assert before.tobytes() == meanwhile.tobytes() == afterwards.tobytes(), text
        pictures[text] = meanwhile.tobytes()
        ground = {"sticky": data.get("color"), "text": "#86efac"}.get(kind)
        if ground:
            assert "#%02x%02x%02x" % meanwhile.getpixel((43, 93)) == ground, text
    # Only in the middle of a shape, the writing goes up when an empty line follows it
    assert len(set(pictures.values())) == (4 if kind == "shape" else 3), "the writing cannot be seen"


def test_viewer_text_of_a_sticky_note_begins_at_its_upper_left(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("n")
    page.mouse.click(300, 250)
    left, top, right, bottom = _box(page, ".ann-sticky")
    assert [right - left, bottom - top] == [220, 140]
    # A press anywhere in the note goes on with the typing
    page.mouse.click(right - 4, bottom - 4)
    page.keyboard.type("O(n)")
    assert page.evaluate(_IS_TYPING)
    page.keyboard.press("Control+Enter")
    writing = page.evaluate(
        """() => { const range = document.createRange();
            range.selectNodeContents(document.querySelector('.ann-sticky-body'));
            const box = range.getBoundingClientRect(); return [box.x, box.y]; }"""
    )
    assert _is_near(writing, (left + 13, top + 13), 2)

    # Writing that is too long goes on below the note
    page.evaluate("(text) => window.StudyMap.annotations.updateItem("
                  "window.StudyMap.state.annotations.items[0].id, { data: { text } })", _LONG)
    body = _box(page, ".ann-sticky-body")
    assert body[1] == top + 13 and body[3] > bottom


def test_viewer_label_of_a_line_is_typed_in_its_place(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page, 2.5)
    page.keyboard.press("l")
    _drag(page, (300, 300), (500, 60))
    page.locator("#btn-line-label").click()
    label = page.locator(".ann-inline-input")
    assert label.get_attribute("placeholder") == "入力してください"
    assert label.evaluate("(editor) => editor.scrollWidth <= editor.clientWidth")
    widths = [0.0]
    for word in ("O(n)", " は", "大きさに比例"):
        page.keyboard.type(word)
        left, top, right, bottom = _box(page, ".ann-inline-input")
        assert _is_near(((left + right) / 2, (top + bottom) / 2), (550, 330))
        widths.append(right - left)
    assert widths == sorted(set(widths)), "not wider with every word"

    # Within its round corners
    inside = (int(left) + 10, int(top) + 10, int(right) - 10, int(bottom) - 10)
    meanwhile = _shoot(page, *inside).tobytes()
    page.mouse.click(700, 700)
    assert _box(page, ".ann-connector-label") == [left, top, right, bottom]
    assert _shoot(page, *inside).tobytes() == meanwhile
    # Opened again, it is marked as a whole
    page.mouse.dblclick(550, 330)
    assert page.evaluate(_CARET) == [0, 12]
    assert _box(page, ".ann-inline-input") == [left, top, right, bottom]


# === Size of a Text Note ===
def test_viewer_text_note_grows_with_its_text(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    # The caret is where the map was pressed
    left, top, right, bottom = _box(page, ".ann-text")
    assert left == 293 and abs((top + bottom) / 2 - 300) <= 0.5
    rights = [0.0]
    for word in ("計算量は", "入力の大きさ", " n で", "考える。"):
        page.keyboard.type(word)
        rights.append(_box(page, ".ann-text")[2])
        assert _box(page, ".ann-text")[:2] == [left, top] and _box(page, ".ann-text")[3] == bottom
    assert rights == sorted(set(rights)), "not wider with every word"
    # From 40 characters on, it is wrapped
    page.keyboard.type(_LONG)
    box = _box(page, ".ann-text")
    assert box[2] - box[0] == 600 and box[3] - box[1] > 4 * (bottom - top - 10)

    page.mouse.click(700, 700)
    assert _box(page, ".ann-text") == box
    assert page.evaluate(_ITEMS)[0]["data"]["isAutoWidth"] and page.evaluate(_KEPT_BOX) == box

    # A larger font makes it larger, too
    page.evaluate("() => { const sm = window.StudyMap; sm.annotations.selectIds([sm.state.annotations.items[0].id]); }")
    page.locator("#opt-font-size").fill("30")
    page.locator("#opt-font-size").press("Enter")
    larger = _box(page, ".ann-text")
    assert larger[2] - larger[0] == 1200 and larger[3] - larger[1] - 10 == 2 * (box[3] - box[1] - 10)
    assert page.evaluate(_KEPT_BOX) == larger


def test_viewer_text_note_keeps_a_width_that_was_set_by_hand(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    page.keyboard.type(_LONG[:36])
    # Also while the text is typed. The typing goes on
    _drag(page, _centers(page, _HANDLES)[0], (-200, 0))
    narrow = _box(page, ".ann-text")
    page.keyboard.type("まだ続く。" * 12)
    grown = _box(page, ".ann-text")
    assert grown[:3] == narrow[:3] and grown[3] > narrow[3] + 20
    page.keyboard.press("Control+Enter")
    assert page.evaluate(_UNDO_STEPS) == 1
    item = page.evaluate(_ITEMS)[0]
    assert item["data"]["text"] == _LONG[:36] + "まだ続く。" * 12 and not item["data"]["isAutoWidth"]
    # Lines and the minimap go by the box that is kept
    assert page.evaluate(_KEPT_BOX) == _box(page, ".ann-text") == grown

    # It is as high as its text, whatever is dragged. At an upper corner, the lower edge stays where it is
    _drag(page, _centers(page, _HANDLES)[0], (0, 90))
    assert _box(page, ".ann-text") == grown
    _drag(page, _centers(page, _HANDLES)[2], (60, -90))
    narrower = _box(page, ".ann-text")
    assert [narrower[0], *narrower[2:]] == [grown[0] + 60, *grown[2:]] and narrower[1] < grown[1] - 20
    assert page.evaluate(_KEPT_BOX) == narrower

    # Dragged open with the tool, it has the width of that place from the beginning
    page.keyboard.press("t")
    _drag(page, (300, 600), (250, 90))
    page.keyboard.type(_LONG[:36])
    page.keyboard.press("Control+Enter")
    left, top, right, bottom = _box(page, ".ann-text.is-selected")
    assert [left, top, right] == [300, 600, 550] and 40 < bottom - top < 90


def test_viewer_older_text_note_keeps_its_size_until_it_is_changed(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    _add(page, "text", (300, 300), (500, 390), text="O(n)")
    note = page.evaluate(_ITEMS)
    assert _box(page, ".ann-text") == [300, 300, 500, 390]
    # Neither looking into it nor another colour is a reason to change its size
    page.mouse.dblclick(310, 316)
    page.keyboard.press("Control+Enter")
    assert page.evaluate(_ITEMS) == note and page.evaluate(_UNDO_STEPS) == 1
    page.locator('#tool-panel [data-look="text"]').click()
    page.locator("#tool-panel-popup .color-swatch").first.click()
    assert _box(page, ".ann-text") == page.evaluate(_KEPT_BOX) == [300, 300, 500, 390]
    page.mouse.dblclick(310, 316)
    page.keyboard.type("!")
    page.keyboard.press("Control+Enter")
    box = _box(page, ".ann-text")
    assert box[:3] == [300, 300, 500] and box[3] < 340 and page.evaluate(_KEPT_BOX) == box


def test_viewer_text_note_without_text_goes_away(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.evaluate("() => { window.changes = 0;"
                  " window.StudyMap.bus.on('annotations:changed', () => { window.changes += 1; }); }")
    for leave in ("Escape", "Control+Enter", "a press on the map"):
        page.keyboard.press("t")
        page.mouse.click(500, 300)
        assert page.locator(_EDITOR).get_attribute("placeholder") == "入力してください"
        # There is room for the whole hint
        assert page.locator(_EDITOR).evaluate("(editor) => editor.scrollWidth <= editor.clientWidth")
        page.keyboard.type(" ")
        if leave == "a press on the map":
            page.mouse.click(700, 600)
        else:
            page.keyboard.press(leave)
        assert page.evaluate(_ITEMS) == [] and page.locator(".ann-item").count() == 0, leave
    assert page.evaluate(_UNDO_STEPS) == 0 and page.evaluate("() => window.changes") == 0

    # So does one that is emptied. This can be undone
    page.keyboard.press("t")
    page.mouse.click(500, 300)
    page.keyboard.type("O(n)")
    page.keyboard.press("Control+Enter")
    note = page.evaluate(_ITEMS)
    page.mouse.dblclick(510, 300)
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    page.mouse.click(700, 600)
    assert page.evaluate(_ITEMS) == [] and page.evaluate(_UNDO_STEPS) == 2
    page.keyboard.press("Control+z")
    assert page.evaluate(_ITEMS) == note

    # Sticky notes and shapes can be seen without text
    for key in "ns":
        page.keyboard.press(key)
        page.mouse.click(300, 450)
        page.mouse.click(800, 600)
    assert [item["type"] for item in page.evaluate(_ITEMS)] == ["text", "sticky", "shape"]


# === Typing ===
def test_viewer_typing_is_one_step_to_undo(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    _add(page, "sticky", (600, 450), (700, 530))
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    page.keyboard.type("O(")
    # The settings change the text while it is typed, and the keyboard comes back to it
    size = page.locator("#opt-font-size")
    size.click()
    size.fill("28")
    size.press("Enter")
    page.keyboard.type("log ")
    page.locator('#tool-panel [data-look="text"]').click()
    page.locator("#tool-panel-popup .color-swatch").first.click()
    page.keyboard.type("n)")
    assert page.evaluate(_IS_TYPING) and page.evaluate(_UNDO_STEPS) == 1

    # The press that ends the typing moves another note at once. The typing comes first in the history
    states = [[], page.evaluate(_ITEMS)[:1]]
    _drag(page, (650, 490), (60, 0))
    moved, note = page.evaluate(_ITEMS)
    assert (note["data"]["text"], note["data"]["fontSize"]) == ("O(log n)", 28)
    assert note["data"]["color"] != "#0f172a"
    states += [[states[1][0], note], [moved, note]]
    assert page.evaluate(_UNDO_STEPS) == 3 and moved["dx"] == states[1][0]["dx"] + 60
    for expected in reversed(states[:3]):
        page.keyboard.press("Control+z")
        assert page.evaluate(_ITEMS) == expected
    for expected in states[1:]:
        page.keyboard.press("Control+y")
        assert page.evaluate(_ITEMS) == expected


def test_viewer_escape_gives_up_what_was_typed(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    _add(page, "text", (300, 250), (520, 390), text="before")
    page.mouse.dblclick(310, 266)
    page.keyboard.press("Control+a")
    page.keyboard.type("after")
    # From the settings back to the text first
    page.locator("#opt-font-size").click()
    page.keyboard.press("Escape")
    page.locator('#tool-panel [data-look="text"]').click()
    assert page.locator("#tool-panel-popup").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#tool-panel-popup").is_visible()
    page.keyboard.type("wards")
    assert page.locator(_EDITOR).input_value() == "afterwards"

    page.keyboard.press("Escape")
    assert not page.evaluate(_IS_TYPING)
    assert page.evaluate(_ITEMS)[0]["data"]["text"] == "before" and page.evaluate(_UNDO_STEPS) == 1
    assert page.locator(".ann-text.is-selected").count() == 1


def test_viewer_typing_ends_when_the_keyboard_goes_elsewhere(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("n")
    page.mouse.click(300, 250)
    page.keyboard.type("O(")
    # Not when another window comes to the front for a while: the editor is still the active element then
    page.evaluate("""() => { const editor = document.activeElement;
        editor.dispatchEvent(new FocusEvent('blur'));
        editor.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
        window.dispatchEvent(new Event('blur')); }""")
    # Nor when the map is moved
    page.mouse.move(800, 500)
    page.mouse.wheel(0, 40)
    page.mouse.down(button="middle")
    page.mouse.move(780, 480, steps=3)
    page.mouse.up(button="middle")
    page.keyboard.type("n)")
    assert page.evaluate(_IS_TYPING) and page.locator(_EDITOR).input_value() == "O(n)"

    page.keyboard.press("Tab")
    assert not page.evaluate(_IS_TYPING) and page.evaluate(_ITEMS)[0]["data"]["text"] == "O(n)"


def test_viewer_text_that_is_not_converted_yet_is_kept(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    page.keyboard.type("O(n) ")
    keyboard = page.context.new_cdp_session(page)
    keyboard.send("Input.imeSetComposition", {"text": "けいさん", "selectionStart": 4, "selectionEnd": 4})
    # These keys belong to the conversion
    for key in ("Escape", "Enter"):
        page.evaluate("""(key) => document.activeElement.dispatchEvent(new KeyboardEvent('keydown',
            { key, isComposing: true, ctrlKey: key === 'Enter', bubbles: true, cancelable: true }))""", key)
    assert page.evaluate(_IS_TYPING)
    page.mouse.click(700, 600)
    assert not page.evaluate(_IS_TYPING) and page.evaluate(_ITEMS)[0]["data"]["text"] == "O(n) けいさん"


def test_viewer_saving_ends_the_typing(viewer_page: Page) -> None:
    page = viewer_page
    _show_empty_map(page)

    def save() -> list[dict[str, Any]]:
        page.evaluate(STUB_PICKER, "ok")
        page.keyboard.press("Control+s")
        page.wait_for_function("() => window.__saved.html !== null")
        assert not page.evaluate(_IS_TYPING)
        return extract_script_json(page.evaluate("() => window.__saved.html"), "annotation-data")["items"]

    # A text note without text is not worth keeping
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    assert save() == []
    page.keyboard.press("t")
    page.mouse.click(300, 300)
    page.keyboard.type("O(n)")
    page.locator("#opt-font-size").click()
    page.keyboard.type("0")
    assert save() == page.evaluate(_ITEMS)
    assert page.evaluate(_ITEMS)[0]["data"]["text"] == "O(n)"


# The left edge of a letter on the screen
_LETTER = """(index) => { const note = document.querySelector('.ann-item');
    const words = document.createTreeWalker(note, NodeFilter.SHOW_TEXT).nextNode();
    const range = document.createRange();
    range.setStart(words, index);
    range.setEnd(words, index + 1);
    const box = range.getBoundingClientRect();
    return [box.x + 1, box.y + box.height / 2]; }"""


@pytest.mark.parametrize("scale", [0.5, 1])
@pytest.mark.parametrize("kind", ["sticky", "text", "shape"])
def test_viewer_double_click_puts_the_caret_into_the_text(viewer_page: Page, kind: str, scale: float) -> None:
    page = viewer_page
    _show_empty_map(page, scale)
    _add(page, kind, (300, 250), (700, 450), text="0123456789 word")
    # In the small view, a handle lies over the first letter of a text note
    for index in (0, 4, 10):
        page.mouse.dblclick(*page.evaluate(_LETTER, index))
        assert page.evaluate(_CARET) == [index, index]
        page.keyboard.press("Control+Enter")
    # Once the text is open, it marks a word, as everywhere
    first, word = page.evaluate(_LETTER, 1), page.evaluate(_LETTER, 13)
    page.mouse.dblclick(*first)
    page.mouse.dblclick(*word)
    assert page.evaluate(_CARET) == [11, 15]
    page.keyboard.type("n")
    page.mouse.click(300, 650)
    assert page.evaluate(_ITEMS)[0]["data"]["text"] == "0123456789 n"


@pytest.mark.parametrize("panel", [None, "#btn-toggle-records"])
def test_viewer_map_moves_along_with_the_typed_text(viewer_page: Page, panel: str | None) -> None:
    page = viewer_page
    _show_empty_map(page)
    if panel:
        page.locator(panel).click()
    before = page.evaluate(_PLACE_OF_THE_MAP)
    page.keyboard.press("t")
    page.mouse.click(_box(page, "#tool-panel .tool-panel-bar")[0] - 30, 300)
    # Opening the editor moves nothing
    page.wait_for_timeout(60)
    assert page.evaluate(_PLACE_OF_THE_MAP) == before
    for word in ("計算量は", "入力の大きさ", " n で考える。"):
        page.keyboard.type(word)
        page.wait_for_timeout(60)
        frame, tool_panel = _box(page, ".ann-frame"), _box(page, "#tool-panel .tool-panel-bar")
        assert tool_panel[0] - 40 < frame[2] < tool_panel[0] - 5
    after = page.evaluate(_PLACE_OF_THE_MAP)
    assert after[0] < before[0] - 150 and after[1] == before[1]
    # What is made next is where the map is pressed
    page.keyboard.press("Control+Enter")
    page.keyboard.press("n")
    page.mouse.click(300, 450)
    assert _box(page, ".ann-sticky")[:2] == [300, 450]


def test_viewer_map_moves_to_every_side_while_typing(viewer_page: Page) -> None:
    page = viewer_page
    # Beyond all pages, where nothing else makes room for scrolling
    _show_empty_map(page, 2.5, 90000)
    page.keyboard.press("t")
    # The upper half of the line is above the window until the first letter
    page.mouse.click(500, 4)
    assert abs(_box(page, ".ann-frame")[0] - 482.5) < 0.1 and _box(page, ".ann-frame")[1] < -20
    page.keyboard.type("O")
    page.wait_for_timeout(60)
    assert 5 < _box(page, ".ann-frame")[1] < 24
    # One line is wider than the window. At its end, its beginning is out of sight
    page.keyboard.type(_LONG[:39])
    page.wait_for_timeout(60)
    assert _box(page, ".ann-frame")[0] < -200
    page.keyboard.press("Home")
    page.wait_for_timeout(60)
    assert 0 < _box(page, ".ann-frame")[0] < 24
    # What the map was moved by stays when the typing ends
    place = _box(page, ".ann-text")
    page.keyboard.press("Control+Enter")
    assert _box(page, ".ann-text") == place
    assert page.evaluate("() => { const viewport = document.getElementById('canvas-viewport');"
                         " return [viewport.scrollLeft, viewport.scrollTop]; }") == [0, 0]


# === Frame and Handles ===
@pytest.mark.parametrize(
    ("kind", "data"),
    [
        ("sticky", {}),
        ("shape", {}),
        ("text", {"text": "O(n)", "isAutoWidth": True}),
        ("image", {}),
        ("image", {"rotation": 30}),
    ],
)
def test_viewer_note_is_resized_at_every_corner(viewer_page: Page, kind: str, data: dict[str, Any]) -> None:
    page = viewer_page
    _show_empty_map(page)
    _add(page, kind, (400, 250), (700, 450), **data)
    before = page.evaluate(_ITEMS)
    cursors = page.evaluate("() => [...document.querySelectorAll('.ann-resize-handle')].map((el) => el.style.cursor)")
    assert cursors[:2] == cursors[2:] and (data.get("rotation") or cursors[:2] == ["nwse-resize", "nesw-resize"])
    for number, (x, y) in enumerate(_CORNERS):
        places = _centers(page, _HANDLES)
        size = page.evaluate(_ITEMS)[0]
        _drag(page, places[number], (40 * x, 30 * y))
        after = _centers(page, _HANDLES)
        assert _is_near(after[number - 2], places[number - 2]), "the opposite corner has moved"
        item = page.evaluate(_ITEMS)[0]
        if kind == "image":
            assert item["width"] > size["width"] and item["width"] / item["height"] == pytest.approx(1.5, abs=0.01)
        else:
            # The height of a text note goes by its text
            down = 0 if kind == "text" else 30 * y
            assert _is_near(after[number], (places[number][0] + 40 * x, places[number][1] + down))
    assert page.evaluate(_UNDO_STEPS) == 5
    # A mere click on a handle changes nothing
    item = page.evaluate(_ITEMS)
    page.mouse.click(*_centers(page, _HANDLES)[2])
    assert page.evaluate(_ITEMS) == item and page.evaluate(_UNDO_STEPS) == 5
    for _ in _CORNERS:
        page.keyboard.press("Control+z")
    assert page.evaluate(_ITEMS) == before


def test_viewer_frame_is_as_thin_at_every_zoom(viewer_page: Page) -> None:
    page = viewer_page
    page.add_style_tag(content="#canvas-viewport { background-image: none !important; }")
    looks = []
    for scale in (0.1, 1, 2.5):
        _show_empty_map(page, scale)
        # Nothing but the frame can be seen of it
        _add(page, "text", (400, 300), (700, 500))
        # Across its upper and its left line
        across = (_shoot(page, 550, 290, 551, 310), _shoot(page, 390, 400, 410, 401))
        looks.append([sorted(line.getcolors()) for line in across])
        assert page.locator(_HANDLES).evaluate_all(
            "(all) => all.map((handle) => Math.round(handle.getBoundingClientRect().width))") == [10] * 4
    assert looks[0] == looks[1] == looks[2]
    # One pixel, and a faint one beside it
    assert [len(line) for line in looks[1]] == [3, 3] and all((1, (37, 99, 235)) in line for line in looks[1])

    # A note that is small on the screen can still be seen between its handles
    _show_empty_map(page, 0.1)
    _add(page, "sticky", (400, 300), (430, 318))
    left, _, right, _ = _box(page, _HANDLES + '[data-corner="0"]')
    assert 5 < right - left < 7

    # A stroke has the frame only. With another tool there is nothing to take hold of
    _add(page, "freehand", (400, 500), (500, 560), points=[[0, 0], [1000, 600]], strokeWidth=30)
    assert page.locator(".ann-frame").count() == 1 and page.locator(_HANDLES).count() == 0
    _add(page, "sticky", (600, 300), (700, 400))
    assert page.locator(_HANDLES).first.is_visible()
    page.keyboard.press("p")
    assert not page.locator(_HANDLES).first.is_visible()
