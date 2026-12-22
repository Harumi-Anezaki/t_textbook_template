from __future__ import annotations

import pytest
from playwright.sync_api import Page


def _world_to_screen(page: Page, wx: float, wy: float) -> tuple[float, float]:
    pt = page.evaluate("([x, y]) => window.StudyMap.canvas.worldToScreen(x, y)", [wx, wy])
    return float(pt["x"]), float(pt["y"])


def test_viewer_annotations_tools_eraser_lock_layers_and_undo_redo(viewer_page: Page) -> None:
    page = viewer_page

    # Position viewport near node-01 and node-01-01 so world coords are onscreen
    page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const r1 = sm.layout.getNodeRect('node-01');
            const r2 = sm.layout.getNodeRect('node-01-01');
            sm.canvas.focusWorldRect({
                x: r1.x - 100,
                y: Math.min(r1.y, r2.y) - 120,
                width: (r2.x + r2.width) - r1.x + 250,
                height: Math.max(r1.height, r2.height) + 260,
            }, 40);
        }"""
    )
    page.wait_for_timeout(120)

    n01 = page.evaluate("() => window.StudyMap.layout.getNodeRect('node-01')")
    n0101 = page.evaluate("() => window.StudyMap.layout.getNodeRect('node-01-01')")

    # 1. Sticky (N) anchored over node-01
    page.keyboard.press("n")
    sx, sy = _world_to_screen(page, n01["x"] + 60, n01["y"] + 60)
    page.mouse.click(sx, sy)
    page.keyboard.press("Escape")
    sticky_item = page.evaluate(
        "() => window.StudyMap.state.annotations.items.find(i => i.type === 'sticky')"
    )
    assert sticky_item is not None
    assert sticky_item["anchorNodeId"] == "node-01"

    # Double-click sticky in annotate mode -> inline edit WITHOUT switching to interact mode
    page.keyboard.press("v")
    sticky_loc = page.locator(f'.ann-item[data-ann-id="{sticky_item["id"]}"]')
    sticky_box = sticky_loc.bounding_box()
    assert sticky_box is not None
    page.mouse.dblclick(sticky_box["x"] + sticky_box["width"] / 2, sticky_box["y"] + sticky_box["height"] / 2)
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"
    editor = page.locator("textarea:focus, input:focus, [contenteditable='true']:focus")
    if editor.count() > 0:
        editor.first.fill("Updated Sticky Inline")
        page.mouse.click(10, 100)  # blur to commit
    page.keyboard.press("Escape")

    # 2. Text box (T)
    page.keyboard.press("t")
    tx, ty = _world_to_screen(page, n01["x"] + 80, n01["y"] - 80)
    page.mouse.click(tx, ty)
    editor_t = page.locator("textarea:focus, input:focus, [contenteditable='true']:focus")
    if editor_t.count() > 0:
        editor_t.first.fill("Text Box Label")
        page.mouse.click(10, 100)
    page.keyboard.press("Escape")
    assert page.evaluate("() => window.StudyMap.state.annotations.items.some(i => i.type === 'text')")

    # 3. Pen (P), Highlighter, and Eraser (drag erases stroke with single Undo)
    page.keyboard.press("p")
    p1x, p1y = _world_to_screen(page, n01["x"] + 20, n01["y"] - 40)
    p2x, p2y = _world_to_screen(page, n01["x"] + 160, n01["y"] - 40)
    page.mouse.move(p1x, p1y)
    page.mouse.down()
    page.mouse.move(p2x, p2y, steps=8)
    page.mouse.up()

    page.locator('button[data-tool="highlighter"]').click()
    h1x, h1y = _world_to_screen(page, n01["x"] + 20, n01["y"] - 20)
    h2x, h2y = _world_to_screen(page, n01["x"] + 160, n01["y"] - 20)
    page.mouse.move(h1x, h1y)
    page.mouse.down()
    page.mouse.move(h2x, h2y, steps=8)
    page.mouse.up()

    freehands_before = page.evaluate(
        "() => window.StudyMap.state.annotations.items.filter(i => i.type === 'freehand')"
    )
    assert len(freehands_before) == 2
    assert any(not f["data"]["isHighlighter"] for f in freehands_before)
    assert any(f["data"]["isHighlighter"] for f in freehands_before)

    # Drag eraser across the pen stroke
    page.locator('button[data-tool="eraser"]').click()
    mid_x = (p1x + p2x) / 2
    page.mouse.move(mid_x, p1y - 12)
    page.mouse.down()
    page.mouse.move(mid_x, p1y + 12, steps=6)
    page.mouse.up()
    freehands_after_erase = page.evaluate(
        "() => window.StudyMap.state.annotations.items.filter(i => i.type === 'freehand').length"
    )
    assert freehands_after_erase < 2

    # Single Ctrl+Z restores erased stroke
    page.keyboard.press("Control+z")
    assert page.evaluate(
        "() => window.StudyMap.state.annotations.items.filter(i => i.type === 'freehand').length"
    ) == 2

    # 4. Comment (C)
    page.keyboard.press("c")
    cx, cy = _world_to_screen(page, n01["x"] + 220, n01["y"] + 40)
    page.mouse.click(cx, cy)
    page.keyboard.press("Escape")
    assert page.evaluate("() => window.StudyMap.state.annotations.items.some(i => i.type === 'comment')")

    # 5. Shape (S)
    page.keyboard.press("s")
    sh1x, sh1y = _world_to_screen(page, n01["x"] + 300, n01["y"] + 50)
    sh2x, sh2y = _world_to_screen(page, n01["x"] + 420, n01["y"] + 140)
    page.mouse.move(sh1x, sh1y)
    page.mouse.down()
    page.mouse.move(sh2x, sh2y, steps=6)
    page.mouse.up()
    page.keyboard.press("Escape")
    shape_item = page.evaluate(
        "() => window.StudyMap.state.annotations.items.find(i => i.type === 'shape')"
    )
    assert shape_item is not None

    # 6. Connector (L) connecting node-01 to node-01-01 + tracks moved node
    page.keyboard.press("l")
    c1x, c1y = _world_to_screen(page, n01["x"] + n01["width"] - 10, n01["y"] + n01["height"] / 2)
    c2x, c2y = _world_to_screen(page, n0101["x"] + 10, n0101["y"] + n0101["height"] / 2)
    page.mouse.move(c1x, c1y)
    page.mouse.down()
    page.mouse.move(c2x, c2y, steps=8)
    page.mouse.up()
    conn_item = page.evaluate(
        "() => window.StudyMap.state.annotations.items.find(i => i.type === 'connector')"
    )
    assert conn_item is not None
    assert conn_item["data"]["start"]["kind"] == "node"
    assert conn_item["data"]["end"]["kind"] == "node"

    # Double-click connector edits inline without entering interact mode
    page.keyboard.press("v")
    conn_pts_before = page.evaluate(
        "(cid) => window.StudyMap.annotations.resolveConnectorEndpoints(window.StudyMap.state.annotations.items.find(i => i.id === cid))",
        conn_item["id"],
    )
    mid_cx, mid_cy = _world_to_screen(
        page,
        (conn_pts_before["start"]["x"] + conn_pts_before["end"]["x"]) / 2,
        (conn_pts_before["start"]["y"] + conn_pts_before["end"]["y"]) / 2,
    )
    page.mouse.dblclick(mid_cx, mid_cy)
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"
    page.keyboard.press("Escape")

    # Simulate node-01-01 resize -> connector endpoint tracks new node rect
    page.evaluate(
        """() => {
            window.postMessage({ type: 'node-resize', nodeId: 'node-01-01', width: 960, height: 1400 }, '*');
        }"""
    )
    page.wait_for_timeout(120)
    conn_pts_after = page.evaluate(
        "(cid) => window.StudyMap.annotations.resolveConnectorEndpoints(window.StudyMap.state.annotations.items.find(i => i.id === cid))",
        conn_item["id"],
    )
    assert conn_pts_after["end"]["y"] != conn_pts_before["end"]["y"]

    # 7. Frame (F) enclosing node-01-01
    n0101_now = page.evaluate("() => window.StudyMap.layout.getNodeRect('node-01-01')")
    page.keyboard.press("f")
    f1x, f1y = _world_to_screen(page, n0101_now["x"] - 30, n0101_now["y"] - 30)
    f2x, f2y = _world_to_screen(page, n0101_now["x"] + n0101_now["width"] + 30, n0101_now["y"] + n0101_now["height"] + 30)
    page.mouse.move(f1x, f1y)
    page.mouse.down()
    page.mouse.move(f2x, f2y, steps=6)
    page.mouse.up()
    frame_item = page.evaluate(
        "() => window.StudyMap.state.annotations.items.find(i => i.type === 'frame')"
    )
    assert frame_item is not None
    assert "node-01-01" in frame_item["data"]["nodeIds"]

    # Layer ordering across HTML (sticky) and SVG-backed (shape)
    page.evaluate(
        """([sid, shid]) => {
            const a = window.StudyMap.annotations;
            a.bringToFront(sid);
        }""",
        [sticky_item["id"], shape_item["id"]],
    )
    z1 = page.evaluate(
        """([sid, shid]) => {
            const items = window.StudyMap.state.annotations.items;
            return [
                items.find(i => i.id === sid).zIndex,
                items.find(i => i.id === shid).zIndex,
            ];
        }""",
        [sticky_item["id"], shape_item["id"]],
    )
    assert z1[0] > z1[1]

    page.evaluate("(shid) => window.StudyMap.annotations.bringToFront(shid)", shape_item["id"])
    z2 = page.evaluate(
        """([sid, shid]) => {
            const items = window.StudyMap.state.annotations.items;
            return [
                items.find(i => i.id === sid).zIndex,
                items.find(i => i.id === shid).zIndex,
                document.querySelector(`.ann-item[data-ann-id="${shid}"]`).style.zIndex,
                document.querySelector(`.ann-item[data-ann-id="${sid}"]`).style.zIndex,
            ];
        }""",
        [sticky_item["id"], shape_item["id"]],
    )
    assert z2[1] > z2[0]
    assert int(z2[2]) > int(z2[3])

    page.evaluate("(shid) => window.StudyMap.annotations.sendToBack(shid)", shape_item["id"])
    z3 = page.evaluate(
        """([sid, shid]) => {
            const items = window.StudyMap.state.annotations.items;
            return [
                items.find(i => i.id === sid).zIndex,
                items.find(i => i.id === shid).zIndex,
            ];
        }""",
        [sticky_item["id"], shape_item["id"]],
    )
    assert z3[1] < z3[0]

    # Layer panel lists items & Lock prevents deletion/movement
    page.locator("#btn-toggle-layers").click()
    assert page.locator("#layer-list").is_visible()

    page.evaluate(
        "(sid) => { window.StudyMap.annotations.selectIds([sid]); window.StudyMap.annotations.toggleLock(sid); }",
        sticky_item["id"],
    )
    page.keyboard.press("Delete")
    assert page.evaluate(
        "(sid) => window.StudyMap.state.annotations.items.some(i => i.id === sid)",
        sticky_item["id"],
    ) is True

    # Unlock then Delete + Undo/Redo
    page.evaluate("(sid) => window.StudyMap.annotations.toggleLock(sid)", sticky_item["id"])
    page.keyboard.press("Delete")
    assert page.evaluate(
        "(sid) => window.StudyMap.state.annotations.items.some(i => i.id === sid)",
        sticky_item["id"],
    ) is False
    page.keyboard.press("Control+z")
    assert page.evaluate(
        "(sid) => window.StudyMap.state.annotations.items.some(i => i.id === sid)",
        sticky_item["id"],
    ) is True
    page.keyboard.press("Control+y")
    assert page.evaluate(
        "(sid) => window.StudyMap.state.annotations.items.some(i => i.id === sid)",
        sticky_item["id"],
    ) is False


def test_viewer_tool_options_follow_tool_and_selection(viewer_page: Page) -> None:
    page = viewer_page

    def visible_options() -> list[str]:
        return page.evaluate(
            """() => [...document.querySelectorAll('#tool-options-bar [id^="opt-"]')]
                .filter(el => el.offsetParent !== null).map(el => el.id)"""
        )

    assert visible_options() == []
    assert page.locator("#tool-rail .is-active").count() == 0
    page.locator('button[data-tool="pen"]').click()
    assert visible_options() == ["opt-pen-color", "opt-pen-width"]
    page.locator('button[data-tool="eraser"]').click()
    assert not page.locator("#tool-options-bar").is_visible()

    page.keyboard.press("v")
    assert visible_options() == []
    page.evaluate(
        """() => window.StudyMap.annotations.createItem(
            { type: 'shape', data: { shapeType: 'circle', strokeColor: '#ff0000' } })"""
    )
    assert visible_options() == ["opt-shape-type", "opt-shape-stroke", "opt-shape-fill"]
    assert page.locator("#opt-shape-type").input_value() == "circle"
    assert page.locator("#opt-shape-stroke").input_value() == "#ff0000"

    page.keyboard.press("Escape")
    assert visible_options() == []
    assert page.locator(".ann-item.is-selected").count() == 0


def test_viewer_connector_can_be_moved_and_reattached(viewer_page: Page) -> None:
    page = viewer_page

    def ends() -> dict[str, dict]:
        return page.evaluate(
            """() => {
                const { start, end } = window.StudyMap.state.annotations.items[0].data;
                return { start, end };
            }"""
        )

    def drag(origin: tuple[float, float], target: tuple[float, float], *, release: bool = True) -> None:
        page.mouse.move(*origin)
        page.mouse.down()
        page.mouse.move(*target, steps=5)
        if release:
            page.mouse.up()

    def handle(end_key: str) -> tuple[float, float]:
        box = page.locator(f'.ann-endpoint-handle[data-endpoint="{end_key}"]').bounding_box()
        assert box is not None
        assert box["width"] >= 12  # grabbable even when zoomed out
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def midpoint() -> tuple[float, float]:
        (x1, y1), (x2, y2) = handle("start"), handle("end")
        return (x1 + x2) / 2, (y1 + y2) / 2

    # Draw from node-01 to an empty area; it is selected and editable right away
    page.keyboard.press("l")
    drag((300, 250), (400, 430))
    created = ends()
    assert (created["start"]["id"], created["end"]["kind"]) == ("node-01", "point")
    scale = page.evaluate("() => window.StudyMap.state.viewport.scale")

    # Drag one end onto another node, then undo
    box = page.locator('.node-card[data-node-id="node-02-01"]').bounding_box()
    assert box is not None
    drag(handle("end"), (box["x"] + 60, box["y"] + 60))
    attached = ends()
    assert attached["end"]["id"] == "node-02-01"
    assert attached["start"] == created["start"]
    page.keyboard.press("Control+z")
    assert ends() == created

    # Drag the line itself after reselecting it: both ends move together
    page.mouse.click(300, 700)
    assert page.locator(".ann-endpoint-handle").count() == 0
    page.mouse.click(350, 340)
    x, y = midpoint()
    drag((x, y), (x, y + 60))
    moved = ends()
    assert moved["start"]["id"] == "node-01"
    assert moved["start"]["ry"] > created["start"]["ry"]
    assert abs(moved["end"]["y"] - created["end"]["y"] - 60 / scale) < 2
    assert abs(moved["end"]["x"] - created["end"]["x"]) < 2

    # Escape during a drag restores the original position
    x, y = handle("end")
    drag((x, y), (x + 80, y), release=False)
    assert ends() != moved
    page.keyboard.press("Escape")
    page.mouse.up()
    assert ends() == moved

    # A locked connector stays where it is
    page.evaluate("() => window.StudyMap.annotations.toggleLock(window.StudyMap.state.annotations.items[0].id)")
    assert page.locator(".ann-endpoint-handle").count() == 0
    drag((350, 400), (450, 500))
    assert ends() == moved


# Contains every single-letter shortcut
_TYPED = "hi vn tpc slf 0"


@pytest.mark.parametrize(
    ("key", "item_type", "field"),
    [
        ("n", "sticky", "text"),
        ("t", "text", "text"),
        ("s", "shape", "text"),
        ("c", "comment", "text"),
        ("f", "frame", "title"),
    ],
)
def test_viewer_typing_after_creation_is_not_a_shortcut(
    viewer_page: Page, key: str, item_type: str, field: str
) -> None:
    page = viewer_page
    page.keyboard.press(key)
    page.mouse.click(460, 600)
    page.wait_for_function("() => /INPUT|TEXTAREA/.test(document.activeElement.tagName)")
    page.keyboard.type(_TYPED)
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"

    page.mouse.click(300, 680)
    items = page.evaluate("() => window.StudyMap.state.annotations.items")
    assert [(item["type"], item["data"][field]) for item in items] == [(item_type, _TYPED)]
    assert page.evaluate("() => window.StudyMap.state.tool") == "select"


def test_viewer_open_text_inputs_survive_rerender_and_escape(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("n")
    page.mouse.click(460, 600)
    page.keyboard.type("before ")
    page.evaluate("() => window.StudyMap.bus.emit('layout:updated', {})")
    page.keyboard.type("hint")
    page.mouse.click(300, 680)
    assert page.evaluate("() => window.StudyMap.state.annotations.items[0].data.text") == "before hint"

    page.keyboard.press("c")
    page.mouse.click(900, 300)
    page.wait_for_function("() => document.activeElement.matches('.comment-popup-text')")
    page.keyboard.type("keep this")
    page.keyboard.press("Escape")
    assert not page.locator("#comment-popup").is_visible()
    assert page.evaluate("() => window.StudyMap.state.annotations.items[1].data.text") == "keep this"
