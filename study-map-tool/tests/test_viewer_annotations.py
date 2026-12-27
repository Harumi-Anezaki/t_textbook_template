from __future__ import annotations

import io

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import Page


def _world_to_screen(page: Page, wx: float, wy: float) -> tuple[float, float]:
    pt = page.evaluate("([x, y]) => window.StudyMap.canvas.worldToScreen(x, y)", [wx, wy])
    return float(pt["x"]), float(pt["y"])


def test_viewer_annotations_tools_eraser_lock_layers_and_undo_redo(viewer_page: Page) -> None:
    page = viewer_page

    # Show the area around node-01, clear of the bars at the left edge of the window
    page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const r1 = sm.layout.getNodeRect('node-01');
            const r2 = sm.layout.getNodeRect('node-01-01');
            sm.canvas.focusWorldRect({
                x: r1.x - 700,
                y: r1.y - 120,
                width: (r2.x + r2.width) - r1.x + 850,
                height: r1.height + 260,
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

    # 4. Shape (S)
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

    # 5. Connector (L) connecting node-01 to node-01-01 + tracks moved node
    page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const r1 = sm.layout.getNodeRect('node-01');
            const r2 = sm.layout.getNodeRect('node-01-01');
            const top = Math.min(r1.y, r2.y) - 120;
            sm.canvas.focusWorldRect({
                x: r1.x - 100,
                y: top,
                width: (r2.x + r2.width) - r1.x + 250,
                height: Math.max(r1.y + r1.height, r2.y + r2.height) + 140 - top,
            }, 40);
        }"""
    )
    page.wait_for_timeout(120)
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

    def on_line() -> tuple[float, float]:
        """A place away from the middle, where the line would be bent."""
        (x1, y1), (x2, y2) = handle("start"), handle("end")
        return x1 + (x2 - x1) * 0.7, y1 + (y2 - y1) * 0.7

    # Show node-01, the empty strip after its group and node-02-01 together
    page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const a = sm.layout.getNodeRect('node-01');
            const b = sm.layout.getNodeRect('node-02-01');
            const top = Math.min(a.y, b.y) - 100;
            sm.canvas.focusWorldRect({
                x: a.x - 100,
                y: top,
                width: b.x + b.width - a.x + 200,
                height: Math.max(a.y + a.height, b.y + b.height) + 100 - top,
            }, 40);
        }"""
    )

    # Screen points from the layout: inside node-01, and the empty strip between the two top-level groups
    points = page.evaluate(
        """() => {
            const sm = window.StudyMap;
            const nodes = sm.state.tree.nodes;
            const root = nodes['node-01'];
            const firstGroup = Object.values(nodes).filter(n => n.id === 'node-01' || n.id.startsWith('node-01-'));
            const gapX = (Math.max(...firstGroup.map(n => n.x + n.width)) + nodes['node-02'].x) / 2;
            const y = root.y + root.height * 0.2;
            return {
                start: sm.canvas.worldToScreen(root.x + root.width / 2, y),
                end: sm.canvas.worldToScreen(gapX, y),
            };
        }"""
    )
    start = (points["start"]["x"], points["start"]["y"])
    end = (points["end"]["x"], points["end"]["y"])
    empty = (end[0], end[1] + 150)

    # Draw from node-01 to an empty area; it is selected and editable right away
    page.keyboard.press("l")
    drag(start, end)
    created = ends()
    assert (created["start"]["id"], created["end"]["kind"]) == ("node-01", "point")
    scale = page.evaluate("() => window.StudyMap.state.viewport.scale")

    # Drag one end onto another node, then undo
    box = page.locator('.node-card[data-node-id="node-02-01"]').bounding_box()
    assert box is not None
    drag(handle("end"), (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2))
    attached = ends()
    assert attached["end"]["id"] == "node-02-01"
    assert attached["start"] == created["start"]
    page.keyboard.press("Control+z")
    assert ends() == created

    # Drag the line itself after reselecting it: both ends move together
    line_place = on_line()
    page.mouse.click(*empty)
    assert page.locator(".ann-endpoint-handle").count() == 0
    page.mouse.click(*line_place)
    x, y = on_line()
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
    x, y = on_line()
    page.evaluate("() => window.StudyMap.annotations.toggleLock(window.StudyMap.state.annotations.items[0].id)")
    assert page.locator(".ann-endpoint-handle").count() == 0
    drag((x, y), (x + 100, y + 100))
    assert ends() == moved


# A large map as a whole, the usual view and a close view
_ZOOM_LEVELS = (0.04, 1.0, 2.5)


def _show(page: Page, wx: float, wy: float, scale: float) -> tuple[float, float]:
    """Bring a point of the map to the middle of the screen."""
    page.evaluate("([x, y, s]) => window.StudyMap.canvas.focusWorldPoint(x, y, s)", [wx, wy, scale])
    return _world_to_screen(page, wx, wy)


def _colored_box(page: Page, x: float, y: float, width: int, height: int, color: str) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of what has this colour in a part of the screen."""
    clip = {"x": x, "y": y, "width": width, "height": height}
    shot = Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")
    difference = ImageChops.difference(shot, Image.new("RGB", shot.size, color)).convert("L")
    box = difference.point(lambda value: 255 if value < 40 else 0).getbbox()
    assert box is not None, f"no {color} on the screen"
    return box


@pytest.mark.parametrize(("is_block", "head_width", "line_width"), [(False, 14, 3), (True, 29, 14)])
def test_viewer_lines_look_the_same_at_every_zoom(
    viewer_page: Page, is_block: bool, head_width: int, line_width: int
) -> None:
    page = viewer_page
    # Away from the pages, so that nothing else has this colour
    page.evaluate(
        """(isBlock) => {
            const a = window.StudyMap.annotations;
            a.createItem({ type: 'connector', data: { style: 'straight', isBlock,
                start: { kind: 'point', x: -6000, y: -9000 }, end: { kind: 'point', x: -6000, y: -3000 } } });
            a.selectIds([]);
        }""",
        is_block,
    )

    looks = []
    for scale in _ZOOM_LEVELS:
        x, y = _show(page, -6000, -3000, scale)
        arrowhead = _colored_box(page, x - 40, y - 40, 80, 80, "#2563eb")
        line = _colored_box(page, x - 40, y - 60, 80, 20, "#2563eb")
        looks.append([*arrowhead, *line])
    for look in looks:
        assert all(abs(edge - usual) <= 1 for edge, usual in zip(look, looks[1])), looks

    arrowhead, line = looks[1][:4], looks[1][4:]
    assert abs(arrowhead[2] - arrowhead[0] - head_width) <= 2 and abs(arrowhead[3] - 40) <= 2  # its point is on the spot
    assert abs(line[2] - line[0] - line_width) <= 1


def test_viewer_arrowhead_follows_the_visible_line(viewer_page: Page) -> None:
    """In the full view, the bend at the end of a curve is too small to see."""
    page = viewer_page
    page.evaluate(
        """() => window.StudyMap.annotations.createItem({ type: 'connector', data: { style: 'bezier',
            start: { kind: 'point', x: 0, y: 0 }, end: { kind: 'point', x: 9000, y: 9000 } } })"""
    )
    read_angle = """() => Number(document.querySelector('.ann-connector-head').getAttribute('transform')
        .match(/rotate\\(([-.0-9]+)/)[1])"""
    _show(page, 9000, 9000, 0.04)
    assert 35 < page.evaluate(read_angle) < 46  # the whole line goes down at 45 degrees
    _show(page, 9000, 9000, 3.0)
    assert 0 < page.evaluate(read_angle) < 20  # close up, its end is almost level


def test_viewer_notes_and_lines_are_usable_in_the_full_view(viewer_page: Page) -> None:
    page = viewer_page
    _show(page, 0, 0, 0.05)
    read_items = "() => window.StudyMap.state.annotations.items"

    def drag(origin: tuple[float, float], target: tuple[float, float]) -> None:
        page.mouse.move(*origin)
        page.mouse.down()
        page.mouse.move(*target, steps=4)
        page.mouse.up()

    # A sticky note away from the pages
    page.evaluate("() => window.StudyMap.annotations.createItem({ type: 'sticky', worldX: -6800, worldY: 4000 })")
    x, y = _world_to_screen(page, -6690, 4070)
    page.keyboard.press("v")

    # A hand that shakes by two pixels, 40 on the map, moves nothing
    before = page.evaluate(read_items)
    drag((x, y), (x + 2, y))
    assert page.evaluate(read_items) == before
    drag((x, y), (x + 40, y))
    assert page.evaluate(read_items)[0]["dx"] == pytest.approx(-6000, abs=1)

    # Neither does it draw a stray line
    page.keyboard.press("l")
    drag((300, 400), (302, 400))
    assert len(page.evaluate(read_items)) == 1

    # A line dropped on the note is attached to it
    drag((300, 400), (x + 40, y))
    note, line = page.evaluate(read_items)
    assert (line["data"]["end"]["kind"], line["data"]["end"]["id"]) == ("annotation", note["id"])


# Contains every single-letter shortcut
_TYPED = "hi vn tp sl 0"


@pytest.mark.parametrize(("key", "item_type"), [("n", "sticky"), ("t", "text"), ("s", "shape")])
def test_viewer_typing_after_creation_is_not_a_shortcut(viewer_page: Page, key: str, item_type: str) -> None:
    page = viewer_page
    page.keyboard.press(key)
    page.mouse.click(460, 600)
    page.wait_for_function("() => /INPUT|TEXTAREA/.test(document.activeElement.tagName)")
    page.keyboard.type(_TYPED)
    assert page.evaluate("() => window.StudyMap.state.mode") == "annotate"

    page.mouse.click(300, 680)
    items = page.evaluate("() => window.StudyMap.state.annotations.items")
    assert [(item["type"], item["data"]["text"]) for item in items] == [(item_type, _TYPED)]
    assert page.evaluate("() => window.StudyMap.state.tool") == "select"


def test_viewer_open_text_input_survives_rerender(viewer_page: Page) -> None:
    page = viewer_page
    page.keyboard.press("n")
    page.mouse.click(460, 600)
    page.keyboard.type("before ")
    page.evaluate("() => window.StudyMap.bus.emit('layout:updated', {})")
    page.keyboard.type("hint")
    page.mouse.click(300, 680)
    assert page.evaluate("() => window.StudyMap.state.annotations.items[0].data.text") == "before hint"
