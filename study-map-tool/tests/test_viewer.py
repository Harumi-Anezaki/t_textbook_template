from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest
from playwright.sync_api import Browser, BrowserContext, Frame, Page

from conftest import REPO_ROOT, copy_built_textbook, extract_script_json, run_build_cli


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


def _world_to_screen(page: Page, wx: float, wy: float) -> tuple[float, float]:
    pt = page.evaluate("([x, y]) => window.StudyMap.canvas.worldToScreen(x, y)", [wx, wy])
    return float(pt["x"]), float(pt["y"])


def _ensure_close_lod_on_node(page: Page, node_id: str, min_scale: float = 0.6) -> None:
    page.evaluate(
        """([nid, minScale]) => {
            const sm = window.StudyMap;
            sm.canvas.focusNode(nid);
            if (sm.state.viewport.scale < minScale) {
                const r = sm.layout.getNodeRect(nid);
                const center = sm.canvas.worldToScreen(r.x + r.width / 2, r.y + r.height / 2);
                const factor = minScale / sm.state.viewport.scale;
                sm.canvas.zoomAt(factor, center.x, center.y);
            }
        }""",
        [node_id, min_scale],
    )
    page.wait_for_selector(f'.node-card[data-node-id="{node_id}"] iframe.node-frame', state="attached")
    page.wait_for_timeout(150)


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
    assert state_info["nodeCount"] == 6
    assert not _nodes_overlap(state_info["rects"])
    assert page.locator("#tree-nodes-layer .node-card").count() == 6
    assert page.locator("#tree-edges-layer path").count() >= 4

    # Focus a real node at close LOD so iframe is mounted
    _ensure_close_lod_on_node(page, "node-01-01-01", min_scale=0.6)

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


def test_viewer_accordion_resize_anchor_compensation_and_annotation_tracking(viewer_page: Page) -> None:
    page = viewer_page
    _ensure_close_lod_on_node(page, "node-01-01-01", min_scale=0.6)

    # Create a sticky annotation anchored to node-01-01-01
    ann_id = page.evaluate(
        """() => {
            const item = window.StudyMap.annotations.createItem({
                type: 'sticky',
                anchorNodeId: 'node-01-01-01',
                dx: 24,
                dy: 24,
                width: 180,
                height: 100,
                data: { text: 'Anchored Note', color: '#fef08a', fontSize: 14 },
            });
            return item.id;
        }"""
    )

    # Enter interact mode on node-01-01-01
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01-01-01')")
    page.wait_for_function("() => window.StudyMap.state.mode === 'interact'")

    card = page.locator('.node-card[data-node-id="node-01-01-01"]')
    ann_el = page.locator(f'.ann-item[data-ann-id="{ann_id}"]')
    iframe_loc = page.frame_locator('.node-card[data-node-id="node-01-01-01"] iframe.node-frame')
    accordion_toggle = iframe_loc.locator("summary, button[aria-expanded], .accordion-header, .accordion-toggle, button").first
    accordion_toggle.wait_for(state="visible")

    before_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
    before_card_box = card.bounding_box()
    before_ann_box = ann_el.bounding_box()
    assert before_card_box is not None and before_ann_box is not None

    # Expand accordion -> height grows, zero overlaps, node screen pos anchored, annotation moves with node
    accordion_toggle.click()
    page.wait_for_function(
        "(h0) => window.StudyMap.state.tree.nodes['node-01-01-01'].height > h0 + 50",
        arg=before_height,
    )
    page.wait_for_timeout(150)

    after_expand = page.evaluate(
        """(aid) => {
            const sm = window.StudyMap;
            const n = sm.state.tree.nodes['node-01-01-01'];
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
        "(hExpanded) => window.StudyMap.state.tree.nodes['node-01-01-01'].height < hExpanded - 50",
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


def test_viewer_search_minimap_and_lod_switching(viewer_page: Page) -> None:
    page = viewer_page

    # Search: Ctrl+F opens and focuses; pressing Ctrl+F again keeps it open (never toggles closed)
    page.keyboard.press("Control+f")
    assert page.locator("#search-bar").is_visible()
    assert page.evaluate("() => document.activeElement === document.getElementById('search-input')") is True

    page.keyboard.press("Control+f")
    assert page.locator("#search-bar").is_visible()
    assert page.evaluate("() => document.activeElement === document.getElementById('search-input')") is True

    page.locator("#search-input").fill("Accordion")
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
    _ensure_close_lod_on_node(page, "node-01", min_scale=0.6)
    assert page.locator('.node-card[data-node-id="node-01"] iframe.node-frame').count() == 1
    assert page.locator('.node-card[data-node-id="node-01"] img.node-thumb').count() == 0


def test_viewer_self_replicating_save_and_localstorage_autosave(
    viewer_page: Page,
    viewer_context: BrowserContext,
    built_sample_book: Path,
    tmp_path: Path,
    attach_error_listeners: Callable[[Page], dict[str, list[str]]],
) -> None:
    page = viewer_page
    tricky_text = "Saved </script><script>alert(1)</script> Note"

    # Create annotations including tricky </script> text and a frame
    page.evaluate(
        """(txt) => {
            const a = window.StudyMap.annotations;
            a.createItem({
                type: 'sticky',
                anchorNodeId: 'node-01',
                dx: 40,
                dy: 40,
                width: 220,
                height: 120,
                data: { text: txt, color: '#fef08a', fontSize: 14 },
            });
            a.createItem({
                type: 'frame',
                anchorNodeId: null,
                dx: 0,
                dy: 0,
                width: 400,
                height: 300,
                data: { title: 'Saved Frame', nodeIds: ['node-01-01'], padding: 40, color: '#64748b' },
            });
        }""",
        tricky_text,
    )

    # Without a save dialog (Firefox, Safari) #btn-save falls back to a download
    page.evaluate("() => { window.showSaveFilePicker = undefined; }")
    with page.expect_download() as dl_info:
        page.locator("#btn-save").click()
    download = dl_info.value

    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved_book")
    download.save_as(str(saved_book / "index.html"))

    # Open downloaded index.html in a fresh page/context -> verify restore & zero duplicate DOM
    saved_page = viewer_context.new_page()
    errors = attach_error_listeners(saved_page)
    saved_page.goto((saved_book / "index.html").resolve().as_uri(), wait_until="load")
    saved_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state)")
    saved_page.wait_for_timeout(150)

    assert errors["pageerror"] == []
    assert errors["console_error"] == []

    restored = saved_page.evaluate(
        """() => ({
            items: window.StudyMap.state.annotations.items,
            toolbarCount: document.querySelectorAll('#toolbar').length,
            treeLayerCount: document.querySelectorAll('#tree-nodes-layer').length,
            nodeCardCount: document.querySelectorAll('#tree-nodes-layer .node-card').length,
            bundleCount: document.querySelectorAll('#study-map-bundle').length,
            annDomCount: document.querySelectorAll('.ann-item').length,
        })"""
    )
    assert restored["toolbarCount"] == 1
    assert restored["treeLayerCount"] == 1
    assert restored["nodeCardCount"] == 6
    assert restored["bundleCount"] == 1
    assert len(restored["items"]) == 2
    assert restored["annDomCount"] == 2
    assert any(i["type"] == "sticky" and i["data"]["text"] == tricky_text for i in restored["items"])
    assert any(i["type"] == "frame" and i["data"]["nodeIds"] == ["node-01-01"] for i in restored["items"])

    # localStorage autosave & #autosave-banner restore flow on fresh book copy
    autosave_book = copy_built_textbook(built_sample_book, tmp_path / "autosave_book")
    auto_page = viewer_context.new_page()
    auto_errors = attach_error_listeners(auto_page)
    auto_page.goto((autosave_book / "index.html").resolve().as_uri(), wait_until="load")
    auto_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.persistence)")

    auto_page.evaluate(
        """() => {
            window.StudyMap.annotations.createItem({
                type: 'sticky',
                anchorNodeId: 'node-01',
                dx: 10,
                dy: 10,
                width: 180,
                height: 100,
                data: { text: 'Autosaved Draft', color: '#bfdbfe', fontSize: 14 },
            });
        }"""
    )
    # Wait past 400ms autosave debounce
    auto_page.wait_for_timeout(650)
    has_ls = auto_page.evaluate(
        "() => Boolean(localStorage.getItem(window.StudyMap.persistence.getAutosaveKey()))"
    )
    assert has_ls is True

    # Reload without saving -> #autosave-banner becomes visible -> click restore
    auto_page.reload(wait_until="load")
    auto_page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.persistence)")
    auto_page.locator("#autosave-banner").wait_for(state="visible")
    auto_page.locator("#btn-restore-autosave").click()
    auto_page.wait_for_timeout(100)

    assert auto_page.evaluate(
        "() => window.StudyMap.state.annotations.items.some(i => i.data && i.data.text === 'Autosaved Draft')"
    ) is True
    assert not auto_page.locator("#autosave-banner").is_visible()
    assert auto_errors["pageerror"] == []
    assert auto_errors["console_error"] == []


@pytest.mark.parametrize(
    ("button", "panel"),
    [
        ("#btn-toggle-layers", "#layer-panel"),
        ("#btn-toggle-frames", "#frame-panel"),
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

    viewer_page.locator('button[data-tool="shape"]').click()
    assert not overlap("#toolbar", "#tool-options-bar")
    assert not overlap("#tool-rail", "#tool-options-bar")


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
    assert opened.value.url.endswith("/01-01_core_concepts.html")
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
    assert opened.value.url.endswith("/01-01_core_concepts.html")
    opened.value.close()
    assert page.locator(".node-card.is-virtual a.node-open-link").count() == 0


def test_viewer_quick_click_elsewhere_reaches_selected_page(viewer_page: Page) -> None:
    page = viewer_page
    _ensure_close_lod_on_node(page, "node-01-01-01")
    page.evaluate("() => window.StudyMap.canvas.setMode('interact')")
    box = page.locator('.node-card[data-node-id="node-01-01-01"]').bounding_box()
    assert box is not None
    button = page.frame_locator('iframe[name="node-01-01-01"]').locator(".accordion-btn").first
    target = button.bounding_box()
    assert target is not None
    page.mouse.click(box["x"] + 20, box["y"] + 20)
    page.mouse.move(target["x"] + 60, target["y"] + 10, steps=3)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(100)
    assert button.get_attribute("aria-expanded") == "true"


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


_STUB_PICKER = """(outcome) => {
    window.__saved = { calls: 0, options: null, html: null };
    window.showSaveFilePicker = async (options) => {
        window.__saved.calls += 1;
        window.__saved.options = options;
        if (outcome === 'cancel') throw new DOMException('cancelled', 'AbortError');
        return {
            name: 'index.html',
            createWritable: async () => {
                let pending = null;
                return {
                    write: async (blob) => {
                        if (outcome === 'fail') throw new DOMException('denied', 'NotAllowedError');
                        pending = await blob.text();
                    },
                    close: async () => { window.__saved.html = pending; },
                };
            },
        };
    };
}"""


@pytest.mark.parametrize("key", ["n", "c"])
def test_viewer_save_writes_to_chosen_file_even_while_typing(viewer_page: Page, tmp_path: Path, key: str) -> None:
    page = viewer_page
    downloads: list[object] = []
    page.on("download", lambda download: downloads.append(download))
    page.evaluate(_STUB_PICKER, "ok")
    page.keyboard.press(key)
    page.mouse.click(460, 600)
    page.wait_for_function("() => document.activeElement.tagName === 'TEXTAREA'")
    page.keyboard.type("typed then saved")
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")

    saved = page.evaluate("() => window.__saved")
    assert saved["calls"] == 1
    assert saved["options"]["suggestedName"] == "index.html"
    items = extract_script_json(saved["html"], "annotation-data")["items"]
    assert [item["data"]["text"] for item in items] == ["typed then saved"]
    page.wait_for_function("() => window.StudyMap.state.ui.dirty === false")
    assert downloads == []


@pytest.mark.parametrize(("outcome", "toasts"), [("cancel", 0), ("fail", 1)])
def test_viewer_unfinished_save_keeps_changes_unsaved(viewer_page: Page, outcome: str, toasts: int) -> None:
    page = viewer_page
    downloads: list[object] = []
    page.on("download", lambda download: downloads.append(download))
    page.evaluate(_STUB_PICKER, outcome)
    page.evaluate("() => window.StudyMap.annotations.createItem({ type: 'sticky', data: { text: 'x' } })")
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True

    page.locator("#btn-save").click()
    page.wait_for_timeout(200)
    assert page.evaluate("() => [window.__saved.calls, window.__saved.html]") == [1, None]
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True
    assert page.locator("#toast-container .toast").count() == toasts
    assert downloads == []

    # A second attempt is still possible
    page.locator("#btn-save").click()
    page.wait_for_function("() => window.__saved.calls === 2")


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


def test_viewer_pinch_zooms_more_than_wheel(viewer_page: Page) -> None:
    page = viewer_page

    def zoom_ratio(delta: int, pinch: bool) -> float:
        page.evaluate("() => window.StudyMap.canvas.fitAll()")
        before = page.evaluate("() => window.StudyMap.state.viewport.scale")
        page.mouse.move(640, 400)
        if pinch:
            page.keyboard.down("Control")
        for _ in range(10):
            page.mouse.wheel(0, delta)
        if pinch:
            page.keyboard.up("Control")
        page.wait_for_timeout(150)
        return page.evaluate("() => window.StudyMap.state.viewport.scale") / before

    assert abs(zoom_ratio(-10, pinch=False) - 1.162) < 0.02
    assert abs(zoom_ratio(-10, pinch=True) - 1.492) < 0.02
    assert abs(zoom_ratio(10, pinch=True) - 0.670) < 0.02


def test_viewer_pinch_inside_textbook_zooms_the_map(viewer_page: Page) -> None:
    page = viewer_page
    _ensure_close_lod_on_node(page, "node-01")
    page.evaluate("() => window.StudyMap.canvas.setMode('interact', 'node-01')")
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
    assert abs(wheel(-10, 10) - 1.492) < 0.02
    assert abs(wheel(10, 20) - 0.449) < 0.02
    after = world_under_cursor()
    assert abs(after[0] - anchor[0]) < 3 and abs(after[1] - anchor[1]) < 3
    pinches = frame.evaluate("() => window.pinches")
    assert pinches and all(pinch == [True, True] for pinch in pinches)
    assert page.evaluate("() => window.StudyMap.state.activeInteractNodeId") == "node-01"

    # A textbook that handles the pinch itself keeps it
    frame.evaluate("() => document.body.addEventListener('wheel', (e) => e.preventDefault(), { passive: false })")
    assert wheel(-10, 5) == 1
    page.keyboard.up("Control")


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
    (tmp_path / "01_page.html").write_text(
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
            _ensure_close_lod_on_node(page, node_id)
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


_STATEFUL_PAGE = """<!DOCTYPE html><html><head><title>state</title></head><body>
<details><summary>More</summary><p>inside</p></details>
<label><input type="checkbox" name="done" value="1">done</label>
<select name="level"><option>a</option><option>b</option></select>
<textarea name="memo"></textarea><input type="password" name="pw">
<button id="count" type="button">0</button>
<script>
  const button = document.getElementById("count");
  button.addEventListener("click", () => { button.textContent = Number(button.textContent) + 1; });
  document.addEventListener("study-map:save-state", (e) => { e.detail.count = button.textContent; });
  document.addEventListener("study-map:restore-state", (e) => { button.textContent = e.detail.count; });
</script></body></html>"""
_READ_STATEFUL_PAGE = """() => [document.querySelector("details").open, document.querySelector("[name=done]").checked,
    document.querySelector("select").value, document.querySelector("textarea").value,
    document.querySelector("[name=pw]").value, document.getElementById("count").textContent]"""


def _interact(page: Page, node_id: str) -> Frame:
    """Zoom in on a page, make it the interact target and wait until its state is restored."""
    _ensure_close_lod_on_node(page, node_id)
    page.evaluate("(id) => window.StudyMap.canvas.setMode('interact', id)", node_id)
    page.wait_for_timeout(400)
    frame = page.frame(name=node_id)
    assert frame is not None
    return frame


def test_viewer_page_state_survives_lod_save_and_rebuild(
    viewer_page: Page, viewer_context: BrowserContext, built_sample_book: Path, tmp_path: Path
) -> None:
    page = viewer_page
    read_accordion = "() => Array.from(document.querySelectorAll('.accordion-btn'), (b) => b.ariaExpanded)"
    read_quiz = """() => [document.querySelector('[name=q1]:checked')?.value,
        Array.from(document.querySelectorAll('.quiz-feedback'), (f) => f.textContent.slice(0, 5)),
        Array.from(document.querySelectorAll('.quiz-hint'), (h) => h.hidden),
        document.getElementById('score-summary').textContent]"""

    # Looking at pages changes nothing
    accordion = _interact(page, "node-01-01-01")
    closed_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
    assert page.evaluate("() => [window.StudyMap.state.ui.dirty, window.StudyMap.state.pageStates]") == [False, {}]

    accordion.locator(".accordion-btn").nth(1).click()
    page.wait_for_timeout(300)
    open_height = page.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
    assert open_height > closed_height + 50
    assert page.evaluate("() => window.StudyMap.state.ui.dirty") is True

    quiz = _interact(page, "node-02-01-01")
    quiz.locator("[name=q1][value=a]").check()
    quiz.locator(".check-btn").nth(1).click()
    quiz.locator(".hint-toggle").nth(2).click()
    page.wait_for_timeout(300)
    quiz_before = quiz.evaluate(read_quiz)
    assert quiz_before[0] == "a" and quiz_before[1][1] != "" and quiz_before[2] == [True, True, False]

    def assert_restored(target: Page) -> None:
        assert _interact(target, "node-01-01-01").evaluate(read_accordion) == ["false", "true", "false"]
        height = target.evaluate("() => window.StudyMap.state.tree.nodes['node-01-01-01'].height")
        assert abs(height - open_height) <= 1
        assert _interact(target, "node-02-01-01").evaluate(read_quiz) == quiz_before

    # Zooming far out unmounts every page
    page.evaluate("() => { window.StudyMap.canvas.fitAll(); window.StudyMap.canvas.zoomAt(0.2); }")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    assert_restored(page)

    page.evaluate(_STUB_PICKER, "ok")
    page.locator("#btn-save").click()
    page.wait_for_function("() => window.__saved.html !== null")
    saved_book = copy_built_textbook(built_sample_book, tmp_path / "saved")
    saved_index = saved_book / "index.html"
    saved_index.write_text(page.evaluate("() => window.__saved.html"), encoding="utf-8", newline="\n")
    assert run_build_cli(saved_book, "--allow-missing-parents").returncode == 0

    reopened = viewer_context.new_page()
    reopened.goto(saved_index.resolve().as_uri())
    assert_restored(reopened)
    assert reopened.evaluate("() => window.StudyMap.state.ui.dirty") is False

    # Returning the page to its first state leaves nothing to save
    reopened.frame(name="node-02-01-01").locator("#btn-reset-quiz").click()
    reopened.wait_for_timeout(300)
    assert list(reopened.evaluate("() => window.StudyMap.state.pageStates")) == ["node-01-01-01"]


def test_viewer_resized_page_looks_right_when_zoomed_out(viewer_page: Page) -> None:
    page = viewer_page
    node_id = "node-01-01-01"
    card = page.locator(f'.node-card[data-node-id="{node_id}"]')
    zoom_to = """(scale) => {
        const c = window.StudyMap.canvas;
        c.zoomAt(scale / window.StudyMap.state.viewport.scale);
    }"""
    _interact(page, node_id).locator(".accordion-btn").nth(1).click()
    page.wait_for_timeout(300)

    # The build-time image shows the closed page, so the resized page itself stays visible
    page.evaluate(zoom_to, 0.3)
    page.wait_for_timeout(200)
    assert card.locator("iframe.node-frame").count() == 1
    assert page.locator("iframe.node-frame").count() == 1

    # Far away an image is enough, but it must not be stretched over the taller card
    page.evaluate(zoom_to, 0.1)
    image = card.locator("img.node-thumb")
    image.wait_for(state="attached")
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=image.element_handle())
    assert page.locator("iframe.node-frame").count() == 0
    fit, top_gap, stretch = image.evaluate(
        """(img) => {
            const box = img.getBoundingClientRect();
            const top = img.parentElement.getBoundingClientRect().top;
            return [getComputedStyle(img).objectFit, box.top - top,
                (box.height / box.width) / (img.naturalHeight / img.naturalWidth)];
        }"""
    )
    assert abs(top_gap) < 1 and abs(stretch - 1) < 0.02, (fit, top_gap, stretch)

    # Back at its original size, the image is right again
    _interact(page, node_id).locator(".accordion-btn").nth(1).click()
    page.wait_for_timeout(300)
    page.evaluate(zoom_to, 0.3)
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")


def test_viewer_page_state_covers_forms_and_custom_state(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (tmp_path / "01_page.html").write_text(_STATEFUL_PAGE, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    index = tmp_path / "index.html"
    page = viewer_context.new_page()
    page.goto(index.resolve().as_uri())
    page.evaluate(_STUB_PICKER, "ok")
    frame = _interact(page, "node-01")
    memo = "<!--<script> </script> memo"
    frame.locator("summary").click()
    frame.locator("[name=done]").check()
    frame.locator("select").select_option("b")
    frame.locator("#count").click(click_count=3)
    frame.locator("[name=pw]").fill("not-saved")
    frame.locator("textarea").click()
    page.keyboard.type(memo)
    # Saving straight from the text field includes the last characters
    page.keyboard.press("Control+s")
    page.wait_for_function("() => window.__saved.html !== null")
    saved_html = page.evaluate("() => window.__saved.html")
    assert "not-saved" not in saved_html
    expected = [True, True, "b", memo, "", "3"]

    # Not written to disk yet: the browser's autosave offers the state after a reload
    page.evaluate("() => window.StudyMap.persistence.autosaveLocal()")
    page.reload()
    page.locator("#autosave-banner").wait_for(state="visible")
    assert _interact(page, "node-01").evaluate(_READ_STATEFUL_PAGE) == [False, False, "a", "", "", "0"]
    page.locator("#btn-restore-autosave").click()
    page.wait_for_timeout(400)
    assert page.frame(name="node-01").evaluate(_READ_STATEFUL_PAGE) == expected

    # The saved file and a rebuild of it both keep the state
    index.write_text(saved_html, encoding="utf-8", newline="\n")
    for _ in range(2):
        page = viewer_context.new_page()
        page.goto(index.resolve().as_uri())
        assert _interact(page, "node-01").evaluate(_READ_STATEFUL_PAGE) == expected
        page.close()
        assert run_build_cli(tmp_path).returncode == 0


def test_viewer_page_state_works_with_guide_template(viewer_context: BrowserContext, tmp_path: Path) -> None:
    guide = (REPO_ROOT / "docs" / "TEXTBOOK_GUIDE.md").read_text(encoding="utf-8")
    template = guide.split("```html\n", 1)[1].split("```", 1)[0]
    (tmp_path / "01_example.html").write_text(template, encoding="utf-8")
    assert run_build_cli(tmp_path).returncode == 0
    page = viewer_context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((tmp_path / "index.html").resolve().as_uri())
    read = """() => [document.querySelector("details").open, document.querySelector("input:checked").value,
        document.querySelector(".quiz-feedback").textContent.slice(0, 4),
        getComputedStyle(document.querySelector(".quiz-feedback")).display]"""

    frame = _interact(page, "node-01")
    frame.locator("summary").click()
    frame.locator("#quiz-1-a").check()
    frame.locator(".btn").click()
    page.wait_for_timeout(300)
    expected = [True, "a", "\u4e0d\u6b63\u89e3\u3002", "block"]
    assert frame.evaluate(read) == expected

    page.evaluate("() => { window.StudyMap.canvas.setMode('nav'); window.StudyMap.canvas.zoomAt(0.1); }")
    page.wait_for_function("() => document.querySelectorAll('iframe.node-frame').length === 0")
    assert _interact(page, "node-01").evaluate(read) == expected
    assert errors == []


def test_viewer_nested_vh_growth_is_bounded(viewer_context: BrowserContext, tmp_path: Path) -> None:
    (tmp_path / "01_page.html").write_text(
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
