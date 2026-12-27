from __future__ import annotations

import base64
import io
import math
from pathlib import Path
import re
from typing import Any

from PIL import Image
from playwright.sync_api import Browser, BrowserContext, Page

from conftest import STUB_PICKER, copy_built_textbook, enter_interact_mode, extract_script_json

_ITEMS = "() => JSON.parse(JSON.stringify(window.StudyMap.state.annotations.items))"
_RECT = """() => { const sm = window.StudyMap;
    const r = sm.annotations.getItemWorldRect(sm.state.annotations.items[0]); return [r.x, r.y, r.width, r.height]; }"""
# Where the first note is on the screen: its middle, its size and its angle
_ON_SCREEN = """() => { const sm = window.StudyMap; const item = sm.state.annotations.items[0];
    const r = sm.annotations.getItemWorldRect(item); const v = sm.state.viewport;
    return [(r.x + r.width / 2) * v.scale + v.panX, (r.y + r.height / 2) * v.scale + v.panY,
        r.width * v.scale, r.height * v.scale, item.data.rotation]; }"""
_TOASTS = "() => [...document.querySelectorAll('.toast')].map((toast) => toast.textContent)"
# The real sizes of the images on the map: of the originals, or of their small versions
_SHOWN = "() => [...document.querySelectorAll('.ann-image img')].map((img) => [img.naturalWidth, img.naturalHeight])"
# How many images the autosave keeps for this file
_AUTOSAVED = """() => new Promise((resolve) => {
    const open = indexedDB.open('study_map_images', 1);
    open.onsuccess = () => {
        const keys = open.result.transaction('images').objectStore('images').getAllKeys();
        keys.onsuccess = () => {
            open.result.close();
            resolve(keys.result.filter((key) => key[0] === window.StudyMap.persistence.getAutosaveKey()).length);
        };
    };
})"""
# As the autosave was before there were small versions
_KEEP_ONLY_ORIGINALS = """() => new Promise((resolve) => {
    const open = indexedDB.open('study_map_images', 1);
    open.onsuccess = () => {
        const change = open.result.transaction('images', 'readwrite');
        change.objectStore('images').openCursor().onsuccess = (event) => {
            const cursor = event.target.result;
            if (!cursor) return;
            cursor.update(cursor.value.original);
            cursor.continue();
        };
        change.oncomplete = () => { open.result.close(); resolve(); };
    };
})"""


# === Helpers ===
def _picture(width: int, height: int, kind: str = "PNG", *, noisy: bool = False) -> bytes:
    """A picture with a red left half and a blue right half, or one that takes a large file."""
    if noisy:
        image = Image.effect_noise((width, height), 90).convert("RGB")
    else:
        image = Image.new("RGB", (width, height), "red")
        image.paste("blue", (width // 2, 0, width, height))
    buffer = io.BytesIO()
    image.save(buffer, kind)
    return buffer.getvalue()


def _copy(page: Page, picture: bytes | None = None, text: str = "") -> None:
    """Copy a PNG picture, a text or both, as another program does."""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.evaluate(
        """async ([picture, text]) => {
            const parts = {};
            if (picture) {
                const bytes = Uint8Array.from(atob(picture), (c) => c.charCodeAt(0));
                parts['image/png'] = new Blob([bytes], { type: 'image/png' });
            }
            if (text) parts['text/plain'] = new Blob([text], { type: 'text/plain' });
            await navigator.clipboard.write([new ClipboardItem(parts)]);
        }""",
        [base64.b64encode(picture).decode() if picture else None, text],
    )


def _paste_files(page: Page, *files: tuple[str, bytes]) -> None:
    """Paste files of any kind. A script can only put PNG pictures into the clipboard."""
    page.evaluate(
        """(files) => {
            const data = new DataTransfer();
            files.forEach(([type, content]) => {
                const bytes = Uint8Array.from(atob(content), (c) => c.charCodeAt(0));
                data.items.add(new File([bytes], 'copied', { type }));
            });
            document.body.dispatchEvent(
                new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
        }""",
        [[kind, base64.b64encode(content).decode()] for kind, content in files],
    )


def _as_data_url(kind: str, content: bytes) -> str:
    return f"data:{kind};base64,{base64.b64encode(content).decode()}"


def _find_images(html: str) -> dict[str, tuple[str, str]]:
    """The images of a saved file by their ids: the original and the small version."""
    found = re.findall(r'<template class="pasted-image" id="([^"]+)" data-preview="([^"]*)"><!--([^>]*)--></template>', html)
    return {image_id: (original, preview) for image_id, preview, original in found}


def _wait_for_images(page: Page, count: int) -> list[dict[str, Any]]:
    """The notes, as soon as this many images can be seen."""
    page.wait_for_function(
        """(count) => { const images = [...document.querySelectorAll('.ann-image img')];
            return images.length === count && images.every((img) => img.complete && img.naturalWidth); }""",
        arg=count,
    )
    return page.evaluate(_ITEMS)


def _show_page(page: Page, node_id: str, scale: float = 1) -> None:
    page.evaluate(
        """([id, scale]) => { const sm = window.StudyMap; const r = sm.layout.getNodeRect(id);
            sm.canvas.focusWorldPoint(r.x + 500, r.y + 300, scale); }""",
        [node_id, scale],
    )


def _get_place(page: Page, across: float, down: float) -> tuple[float, float]:
    """A place on the first image, from -0.5 to 0.5 of its width and height, as it is on the screen."""
    x, y, width, height, degrees = page.evaluate(_ON_SCREEN)
    angle = math.radians(degrees)
    dx, dy = across * width, down * height
    return x + dx * math.cos(angle) - dy * math.sin(angle), y + dx * math.sin(angle) + dy * math.cos(angle)


def _get_middle(page: Page, selector: str) -> tuple[float, float]:
    box = page.locator(selector).bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _get_colors(page: Page, *places: tuple[float, float]) -> list[tuple[int, ...]]:
    screen = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    return [screen.getpixel((round(x), round(y))) for x, y in places]


def _drag(page: Page, start: tuple[float, float], end: tuple[float, float]) -> None:
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=5)
    page.mouse.up()


def _save(page: Page) -> str:
    page.evaluate(STUB_PICKER, "ok")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    return page.evaluate("() => window.__saved.html")


# === Pasting ===
def test_viewer_pastes_an_image_where_the_pointer_is(viewer_page: Page) -> None:
    page = viewer_page
    _show_page(page, "node-01-01-01")
    assert page.evaluate("() => window.StudyMap.state.mode") == "nav"
    _copy(page, _picture(300, 200))
    page.mouse.move(600, 350)
    left, top = page.evaluate("() => { const p = window.StudyMap.canvas.screenToWorld(450, 250); return [p.x, p.y]; }")
    page.keyboard.press("Control+v")
    item = _wait_for_images(page, 1)[0]
    assert (item["type"], item["anchorNodeId"]) == ("image", "node-01-01-01")

    def assert_place(expected: list[float]) -> None:
        assert all(abs(a - b) < 0.1 for a, b in zip(page.evaluate(_RECT), expected)), page.evaluate(_RECT)

    assert_place([left, top, 300, 200])
    # In front of the page, as large as the picture
    screen = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    assert [screen.getpixel(place) for place in ((451, 251), (598, 448))] == [(255, 0, 0)] * 2
    assert [screen.getpixel(place) for place in ((602, 448), (748, 251))] == [(0, 0, 255)] * 2
    assert screen.getpixel((446, 246)) != (255, 0, 0) and screen.getpixel((753, 246)) != (0, 0, 255)

    # It is selected, so it can be moved and resized at once
    assert page.evaluate("() => [window.StudyMap.state.mode, window.StudyMap.state.tool]") == ["annotate", "select"]
    assert page.evaluate("() => window.StudyMap.state.selection.ids") == [item["id"]]
    _drag(page, (600, 350), (660, 380))
    assert_place([left + 60, top + 30, 300, 200])
    # The corner follows the pointer to the right or down, and the image keeps its proportions
    _drag(page, (810, 480), (960, 485))
    assert_place([left + 60, top + 30, 450, 300])
    _drag(page, (960, 580), (560, 480))
    assert_place([left + 60, top + 30, 300, 200])
    _drag(page, (810, 480), (400, 100))
    assert_place([left + 60, top + 30, 18, 12])

    for expected in ([60, 30, 300, 200], [60, 30, 450, 300], [60, 30, 300, 200], [0, 0, 300, 200]):
        page.keyboard.press("Control+z")
        assert_place([left + expected[0], top + expected[1], *expected[2:]])
    page.keyboard.press("Control+z")
    assert page.evaluate(_ITEMS) == []
    page.keyboard.press("Control+y")
    assert _wait_for_images(page, 1) == [item]


def test_viewer_pastes_several_images_and_keeps_them_as_they_are(viewer_page: Page) -> None:
    page = viewer_page
    pictures = [
        ("image/jpeg", _picture(300, 200, "JPEG")),
        ("image/bmp", _picture(300, 200, "BMP")),
        ("image/png", _picture(800, 600, noisy=True)),
        ("image/png", _picture(4000, 2000)),
        ("image/png", _picture(800, 8000)),
    ]
    assert len(pictures[2][1]) > 400_000
    others = [("text/plain", b"not a picture"), ("image/tiff", b"a kind that browsers do not know")]
    _paste_files(page, *pictures[:2], *others, *pictures[2:])
    items = _wait_for_images(page, 5)
    assert page.evaluate(_TOASTS) == ["読み込めない画像があります"]
    assert page.evaluate("() => window.StudyMap.state.selection.ids") == [item["id"] for item in items]

    images = page.evaluate("() => window.StudyMap.state.images")
    kept = [images[item["data"]["imageId"]] for item in items]
    assert [image["original"] for image in kept] == [_as_data_url(*picture) for picture in pictures]
    assert [(item["width"], item["height"]) for item in items] == [(300, 200), (300, 200), (640, 480), (640, 320), (64, 640)]

    # The map as a whole shows small versions of the large ones
    assert [bool(image["preview"]) for image in kept] == [False, False, True, True, True]
    assert page.evaluate(_SHOWN) == [[300, 200], [300, 200], [480, 360], [480, 240], [48, 480]]

    # One beside the other, so that all of them can be seen
    middles = [(item["dx"] + item["width"] / 2, item["dy"] + item["height"] / 2) for item in items]
    assert all(abs(x - middles[0][0] - 24 * i) < 0.1 and abs(y - middles[0][1] - 24 * i) < 0.1
               for i, (x, y) in enumerate(middles))


def test_viewer_shows_the_original_where_the_small_version_is_not_enough(viewer_page: Page) -> None:
    page = viewer_page

    def assert_shown(width: int) -> None:
        page.wait_for_function(
            "(width) => document.querySelector('.ann-image img').naturalWidth === width", arg=width)

    # 640 pixels wide on the map
    _show_page(page, "node-01-01-01")
    _paste_files(page, ("image/png", _picture(1600, 800)))
    _wait_for_images(page, 1)
    assert page.evaluate(_SHOWN) == [[1600, 800]]
    # The widths of the images that take its place from here on, 0 for one that is not ready to be seen
    page.evaluate("""() => { window.widths = [];
        new MutationObserver((changes) => changes.forEach((change) => change.addedNodes.forEach((node) => {
            if (node.tagName === 'IMG') window.widths.push(node.complete ? node.naturalWidth : 0);
        }))).observe(document.getElementById('annotation-items-layer'), { childList: true, subtree: true }); }""")
    _show_page(page, "node-01-01-01", 0.7)
    assert_shown(480)
    _show_page(page, "node-01-01-01", 0.8)
    assert_shown(1600)
    # Out of sight, the original is let go
    _show_page(page, "node-02-02", 0.8)
    assert_shown(480)
    _show_page(page, "node-01-01-01", 0.7)
    page.evaluate("""() => { const sm = window.StudyMap; const item = sm.state.annotations.items[0];
        sm.annotations.updateItem(item.id, { width: 800, height: 400 }); }""")
    assert_shown(1600)
    # Never blank in between
    assert page.evaluate("() => window.widths") == [480, 1600, 480, 1600]

    # Zoomed out, in and out again before the original is there: it is not wanted any more
    page.evaluate("""() => { const sm = window.StudyMap; const r = sm.layout.getNodeRect('node-01-01-01');
        [0.3, 1, 0.3].forEach((scale) => sm.canvas.focusWorldPoint(r.x + 500, r.y + 300, scale)); }""")
    page.wait_for_timeout(300)
    assert set(page.evaluate("() => window.widths.slice(4)")) == {480}
    assert page.evaluate(_SHOWN) == [[480, 240]]


def test_viewer_image_is_as_large_as_it_was_on_a_fine_screen(pw_browser: Browser, built_sample_book: Path) -> None:
    context = pw_browser.new_context(device_scale_factor=2)
    try:
        page = context.new_page()
        page.goto((built_sample_book / "index.html").as_uri())
        _copy(page, _picture(300, 200))
        page.keyboard.press("Control+v")
        item = _wait_for_images(page, 1)[0]
        assert (item["width"], item["height"]) == (150, 100)
        # More of the original fits on such a screen: this one is 280 pixels wide there, each of which is 2 x 2
        _show_page(page, "node-01-01-01", 0.7)
        _paste_files(page, ("image/png", _picture(800, 400)))
        assert _wait_for_images(page, 2)[1]["width"] == 400
        assert page.evaluate(_SHOWN)[1] == [800, 400]
    finally:
        context.close()


def test_viewer_paste_without_an_image_changes_nothing(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("p")
    _copy(page, text="only text")
    page.keyboard.press("Control+v")
    page.wait_for_selector(".toast")
    assert page.evaluate(_TOASTS) == ["貼り付けられる画像がありません"]
    assert page.evaluate("() => window.StudyMap.state.tool") == "pen"
    assert page.evaluate(_ITEMS) == []


def test_viewer_paste_while_typing(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("n")
    page.mouse.click(460, 600)
    page.keyboard.type("typed ")
    # Cells copied from a table come as text and as a picture of them
    _copy(page, _picture(300, 200), "cells")
    page.keyboard.press("Control+v")
    assert page.evaluate("() => document.activeElement.value") == "typed cells"
    assert [item["type"] for item in page.evaluate(_ITEMS)] == ["sticky"]

    _copy(page, _picture(300, 200))
    page.keyboard.press("Control+v")
    note, image = _wait_for_images(page, 1)
    assert (note["data"]["text"], image["type"]) == ("typed cells", "image")
    # The keyboard belongs to the image now
    page.keyboard.press("Delete")
    assert page.evaluate(_ITEMS) == [note]


def test_viewer_image_pasted_inside_a_page_goes_onto_the_map(viewer_page: Page) -> None:
    page = viewer_page
    # The map does not hear of the pointer while it is over a page, so its last place on the map says nothing
    page.mouse.move(300, 200)
    frame = enter_interact_mode(page, "node-01-01-01")
    frame.locator("h1").click()
    assert page.evaluate("() => document.activeElement.tagName") == "IFRAME"
    _copy(page, _picture(300, 200))
    center = page.evaluate("() => { const c = window.StudyMap.canvas; const r = c.getViewportRect();"
                           " const p = c.screenToWorld(r.left + r.width / 2, r.top + r.height / 2); return [p.x, p.y]; }")
    page.keyboard.press("Control+v")
    _wait_for_images(page, 1)
    left, top, width, height = page.evaluate(_RECT)
    assert abs(left + width / 2 - center[0]) < 0.1 and abs(top + height / 2 - center[1]) < 0.1
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"
    page.keyboard.press("Delete")
    assert page.evaluate(_ITEMS) == []

    # Text goes into the field of a page, and a page that takes images itself keeps them
    frame = enter_interact_mode(page, "node-01-01-01")
    frame.evaluate("""() => {
        document.body.insertAdjacentHTML('afterbegin', '<input id="field">');
        document.addEventListener('paste', (e) => {
            if (e.target.id === 'field') return;
            e.preventDefault();
            window.taken = e.clipboardData.files.length;
        });
    }""")
    frame.locator("#field").click()
    _copy(page, _picture(300, 200), "cells")
    page.keyboard.press("Control+v")
    assert frame.locator("#field").input_value() == "cells"
    frame.locator("h1").click()
    page.keyboard.press("Control+v")
    frame.wait_for_function("() => window.taken === 1")
    page.wait_for_timeout(200)
    assert page.evaluate(_ITEMS) == []


# === Turning and Layers ===
def test_viewer_turns_an_image_with_the_handle_above_it(viewer_page: Page) -> None:
    page = viewer_page
    red, blue = (255, 0, 0), (0, 0, 255)
    _show_page(page, "node-01-01-01")
    _copy(page, _picture(300, 200))
    page.mouse.move(600, 400)
    page.keyboard.press("Control+v")
    before = _wait_for_images(page, 1)[0]
    x, y, _, _, degrees = page.evaluate(_ON_SCREEN)
    assert degrees == 0

    def turn_to(place: tuple[float, float]) -> float:
        _drag(page, _get_middle(page, ".ann-rotate-handle"), place)
        return page.evaluate(_ON_SCREEN)[4]

    # To the right is a right angle, also when the pointer is a little off
    assert turn_to((x + 200, y + 3)) == 90
    assert _get_colors(page, (x, y - 140), (x, y - 10), (x, y + 10), (x, y + 140)) == [red, red, blue, blue]
    assert page.evaluate("() => document.querySelector('.ann-resize-handle').style.cursor") == "nesw-resize"
    assert abs(turn_to((x + 200, y + 7)) - 92) < 0.1
    page.keyboard.down("Shift")
    assert turn_to((x + 200, y + 40)) == 105
    page.keyboard.up("Shift")
    assert turn_to((x - 200, y)) == 270
    assert turn_to((x + 100, y - 100)) == 45

    # The corner follows the pointer in the direction of the image, and the opposite one stays where it is
    corner = _get_place(page, -0.5, -0.5)
    _drag(page, _get_middle(page, ".ann-resize-handle"), _get_place(page, 1, 0.5))
    assert [round(value) for value in page.evaluate(_ON_SCREEN)[2:]] == [451, 301, 45]
    assert max(abs(a - b) for a, b in zip(_get_place(page, -0.5, -0.5), corner)) < 0.1

    # One drag is one step to undo, and Escape gives up a drag
    page.mouse.move(*_get_middle(page, ".ann-rotate-handle"))
    page.mouse.down()
    page.mouse.move(x, y + 300, steps=4)
    assert page.evaluate(_ON_SCREEN)[4] != 45
    page.keyboard.press("Escape")
    page.mouse.up()
    for expected in ([451, 301, 45], [300, 200, 45], [300, 200, 270], [300, 200, 105], [300, 200, 92], [300, 200, 90]):
        assert [round(value) for value in page.evaluate(_ON_SCREEN)[2:]] == expected
        page.keyboard.press("Control+z")
    assert page.evaluate(_ITEMS) == [before]

    # As near and as large on the screen at every zoom, and so is the distance at which it stops
    _show_page(page, "node-01-01-01", 2)
    x, y, _, height, _ = page.evaluate(_ON_SCREEN)
    box = page.locator(".ann-rotate-handle").bounding_box()
    assert box is not None
    assert [round(value) for value in (box["width"], y - height / 2 - box["y"] - box["height"] / 2)] == [22, 26]
    assert abs(turn_to((x + 200, y + 7)) - 92) < 0.1

    page.keyboard.press("p")
    assert not page.locator(".ann-rotate-handle").is_visible()
    page.keyboard.press("v")
    assert page.locator(".ann-rotate-handle").is_visible()
    page.evaluate("() => window.StudyMap.annotations.toggleLock(window.StudyMap.state.annotations.items[0].id)")
    assert page.locator(".ann-rotate-handle").count() == 0


def test_viewer_whole_map_has_room_for_a_turned_image(viewer_page: Page) -> None:
    page = viewer_page
    _paste_files(page, ("image/png", _picture(400, 40)))
    _wait_for_images(page, 1)
    # Upright, it would lie above the pages. Turned, it reaches 1800 further up
    page.evaluate("""() => { const sm = window.StudyMap; const item = sm.state.annotations.items[0];
        sm.annotations.updateItem(item.id, {
            anchorNodeId: null, dx: 0, dy: -3000, width: 4000, height: 400, data: { rotation: 90 } }); }""")
    page.locator("#btn-fit-all").click()
    top, bottom, toolbar = page.evaluate("""() => {
        const box = document.querySelector('.ann-image').getBoundingClientRect();
        return [box.top, box.bottom, document.getElementById('toolbar').getBoundingClientRect().bottom]; }""")
    assert top > toolbar and bottom - top > 200


def test_viewer_turned_image_takes_its_lines_along(viewer_page: Page) -> None:
    page = viewer_page
    line_end = """() => { const sm = window.StudyMap; const line = sm.state.annotations.items.find((item) => item.type === 'connector');
        const end = sm.annotations.resolveConnectorEndpoints(line).end; const v = sm.state.viewport;
        return [end.x * v.scale + v.panX, end.y * v.scale + v.panY]; }"""

    def assert_end(place: tuple[float, float]) -> None:
        assert max(abs(a - b) for a, b in zip(page.evaluate(line_end), place)) < 0.6

    _show_page(page, "node-01-01-01")
    _copy(page, _picture(400, 100))
    page.mouse.move(500, 400)
    page.keyboard.press("Control+v")
    _wait_for_images(page, 1)
    page.evaluate("() => { const sm = window.StudyMap; const item = sm.state.annotations.items[0];"
                  " sm.annotations.updateItem(item.id, { data: { rotation: 90 } }); }")

    # Beside the turned image is nothing to fasten a line to, although the upright one would be there
    end = _get_place(page, 0.4, 0.2)
    page.keyboard.press("l")
    _drag(page, (800, 250), end)
    line = page.evaluate(_ITEMS)[1]
    assert (line["data"]["end"]["kind"], round(line["data"]["end"]["rx"], 1)) == ("annotation", 0.9)
    assert_end(end)
    page.keyboard.press("Control+z")
    page.keyboard.press("l")
    _drag(page, (800, 250), (650, 400))
    assert page.evaluate(_ITEMS)[1]["data"]["end"]["kind"] == "node"
    page.keyboard.press("Control+z")

    page.keyboard.press("l")
    _drag(page, (800, 250), end)
    # The outline that says what the dragged end will be fastened to is turned as well
    page.mouse.move(*end)
    page.mouse.down()
    page.mouse.move(*_get_place(page, 0.3, 0.1), steps=4)
    outline = page.locator(".ann-preview-box").bounding_box()
    assert outline is not None and [round(outline[key]) for key in ("x", "y", "width", "height")] == [450, 200, 100, 400]
    page.keyboard.press("Escape")
    page.mouse.up()

    page.mouse.click(*_get_place(page, -0.3, 0))
    _drag(page, _get_middle(page, ".ann-rotate-handle"), (500, 700))
    assert page.evaluate(_ON_SCREEN)[4] == 180
    assert_end(_get_place(page, 0.4, 0.2))


def test_viewer_notes_stay_between_the_pages_and_what_is_being_drawn(viewer_page: Page) -> None:
    page = viewer_page
    _show_page(page, "node-01-01-01")
    _copy(page, _picture(300, 200))
    for x in (300, 700):
        page.mouse.move(x, 400)
        page.keyboard.press("Control+v")
        _wait_for_images(page, 1 if x == 300 else 2)

    page.keyboard.press("p")
    page.mouse.move(580, 420)
    page.mouse.down()
    page.mouse.move(640, 420, steps=6)
    assert _get_colors(page, (610, 420)) != [(255, 0, 0)]
    page.mouse.up()
    assert _get_colors(page, (610, 420)) != [(255, 0, 0)]

    # Each of them becomes the last one in turn, and is still in front of the page
    page.evaluate("""() => { const sm = window.StudyMap; const ids = sm.state.annotations.items.map((item) => item.id);
        [1, 0, 1].forEach((i) => sm.annotations.sendToBack(ids[i])); }""")
    assert [item["zIndex"] for item in page.evaluate(_ITEMS)[:2]] == [-1, -2]
    assert _get_colors(page, (200, 400), (600, 400)) == [(255, 0, 0)] * 2


# === Saving ===
def test_viewer_saves_images_that_are_used_and_each_only_once(
    viewer_page: Page, viewer_context: BrowserContext, built_sample_book: Path, tmp_path: Path
) -> None:
    page = viewer_page
    _copy(page, _picture(800, 400))
    page.keyboard.press("Control+v")
    _wait_for_images(page, 1)
    # The clipboard writes a PNG picture anew
    pasted = page.evaluate("() => window.StudyMap.state.images")
    page.keyboard.press("Control+v")
    _wait_for_images(page, 2)
    _copy(page, _picture(120, 80))
    page.keyboard.press("Control+v")
    _wait_for_images(page, 3)
    page.keyboard.press("Delete")

    html = _save(page)
    data = extract_script_json(html, "annotation-data")
    images = _find_images(html)
    assert images == {image_id: (image["original"], image["preview"]) for image_id, image in pasted.items()}
    assert all(preview for _, preview in images.values())
    assert [item["data"] for item in data["items"]] == [{"imageId": next(iter(images)), "rotation": 0}] * 2
    assert "images" not in data
    # Neither a step to undo nor the small storage of the browser holds the images
    assert "data:image" not in page.evaluate(
        "() => JSON.stringify([window.StudyMap.state.history.undoStack, ...Object.values(localStorage)])")
    # The deleted image can still come back
    page.keyboard.press("Control+z")
    _wait_for_images(page, 3)
    assert page.evaluate(_SHOWN) == [[480, 240], [480, 240], [120, 80]]

    book = copy_built_textbook(built_sample_book, tmp_path / "saved")
    (book / "study.html").write_text(html, encoding="utf-8", newline="\n")
    reopened = viewer_context.new_page()
    reopened.goto((book / "study.html").as_uri())
    _wait_for_images(reopened, 2)
    assert reopened.evaluate(_SHOWN) == [[480, 240]] * 2
    assert not reopened.locator("#autosave-banner").is_visible()
    # Saving again adds nothing, and what the file holds is not stored in the browser as well
    reopened.evaluate("() => window.StudyMap.annotations.createItem({ type: 'text', data: { text: 'new' } })")
    reopened.wait_for_timeout(650)
    assert reopened.evaluate(_AUTOSAVED) == 0
    reopened.keyboard.press("Control+z")
    again = _save(reopened)
    assert _find_images(again) == images and again.count('<template class="pasted-image"') == 1

    # A note whose image is gone says so
    reopened.evaluate("() => { window.StudyMap.state.images = {}; window.StudyMap.annotations.renderAnnotations(); }")
    assert reopened.locator(".ann-image.is-missing").all_inner_texts() == ["画像がありません"] * 2


def test_viewer_autosave_brings_images_back(viewer_page: Page) -> None:
    page = viewer_page

    def reload() -> None:
        # Past the delay of the autosave
        page.wait_for_timeout(650)
        assert "data:image" not in page.evaluate("() => JSON.stringify(Object.values(localStorage))")
        page.reload()
        page.locator("#autosave-banner").wait_for(state="visible")
        assert page.evaluate(_ITEMS) == []

    _paste_files(page, ("image/png", _picture(1600, 800)))
    items = _wait_for_images(page, 1)
    images = page.evaluate("() => window.StudyMap.state.images")
    reload()
    assert page.evaluate(_AUTOSAVED) == 1
    # A note made first takes the place of the autosave, but going back to it is still possible
    page.evaluate("() => window.StudyMap.annotations.createItem({ type: 'sticky', data: { text: 'new' } })")
    page.wait_for_timeout(650)
    assert page.evaluate(_AUTOSAVED) == 0
    page.locator("#btn-restore-autosave").click()
    assert _wait_for_images(page, 1) == items
    assert page.evaluate("() => window.StudyMap.state.images") == images

    reload()
    page.evaluate(_KEEP_ONLY_ORIGINALS)
    reload()
    assert page.evaluate("() => window.StudyMap.state.images") == {
        image_id: {"original": image["original"], "preview": ""} for image_id, image in images.items()}
    page.locator("#btn-dismiss-autosave").click()
    page.wait_for_timeout(200)
    assert page.evaluate(_AUTOSAVED) == 0
