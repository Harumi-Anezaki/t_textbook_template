(function (global) {
  "use strict";

  // === Namespace & Constants ===
  var StudyMap = global.StudyMap = global.StudyMap || {};
  var SVG_NS = "http://www.w3.org/2000/svg";
  var FRAME_HEADER_HEIGHT = 44;
  var VALID_TOOLS = [
    "select", "sticky", "text", "pen", "highlighter",
    "eraser", "comment", "shape", "connector", "frame"
  ];
  var VALID_TYPES = [
    "sticky", "text", "freehand", "comment", "shape", "connector", "frame"
  ];

  var initialized = false;
  var interaction = null;
  var inlineEditOriginal = null;
  var searchHasJumped = false;
  var optionBeforeJson = null;
  var spacePressed = false;

  // === State Initialization & Normalization ===
  function ensureState() {
    var state = StudyMap.state = StudyMap.state || {};
    state.mode = state.mode || "nav";
    state.tool = state.tool || "select";
    state.toolOptions = Object.assign({
      stickyColor: "#fef08a",
      fontSize: 15,
      penColor: "#ef4444",
      penWidth: 3,
      highlighterColor: "#facc15",
      highlighterWidth: 18,
      shapeType: "rect",
      shapeStroke: "#2563eb",
      shapeFill: "#eff6ff",
      connectorStyle: "bezier",
      frameColor: "#64748b"
    }, state.toolOptions || {});
    state.tree = state.tree || { rootIds: [], nodes: {} };
    state.annotations = state.annotations || {
      version: 1,
      updatedAt: new Date().toISOString(),
      items: []
    };
    if (!Array.isArray(state.annotations.items)) {
      state.annotations.items = [];
    }
    state.selection = state.selection || { ids: [], editingId: null };
    if (!Array.isArray(state.selection.ids)) {
      state.selection.ids = [];
    }
    state.history = state.history || { undoStack: [], redoStack: [], maxDepth: 100 };
    if (!Array.isArray(state.history.undoStack)) state.history.undoStack = [];
    if (!Array.isArray(state.history.redoStack)) state.history.redoStack = [];
    if (!Number.isFinite(state.history.maxDepth)) state.history.maxDepth = 100;
    state.search = state.search || { query: "", results: [], activeIndex: -1 };
    state.ui = Object.assign({
      layerPanelOpen: false,
      framePanelOpen: false,
      searchOpen: false,
      activeCommentId: null,
      dirty: false
    }, state.ui || {});
    return state;
  }

  function emitBus(eventName, payload) {
    if (StudyMap.bus && typeof StudyMap.bus.emit === "function") {
      StudyMap.bus.emit(eventName, payload);
    }
  }

  function generateId() {
    return "ann-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 7);
  }

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function numOr(val, fallback) {
    var n = Number(val);
    return Number.isFinite(n) ? n : fallback;
  }

  function cloneJson(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function normalizeEndpoint(ep) {
    var src = ep && typeof ep === "object" ? ep : {};
    var kind = (src.kind === "node" || src.kind === "annotation" || src.kind === "point")
      ? src.kind
      : "point";
    return {
      kind: kind,
      id: typeof src.id === "string" ? src.id : null,
      rx: clamp(numOr(src.rx, 0.5), 0, 1),
      ry: clamp(numOr(src.ry, 0.5), 0, 1),
      x: numOr(src.x, 0),
      y: numOr(src.y, 0)
    };
  }

  function normalizeItem(raw, fallbackZ) {
    var state = ensureState();
    var opts = state.toolOptions;
    var src = raw && typeof raw === "object" ? raw : {};
    var type = VALID_TYPES.indexOf(src.type) !== -1 ? src.type : "sticky";
    var data = src.data && typeof src.data === "object" ? cloneJson(src.data) : {};
    var defaultW = type === "sticky" ? 220 :
      type === "text" ? 200 :
      type === "comment" ? 32 :
      type === "shape" ? 180 :
      type === "frame" ? 360 : 120;
    var defaultH = type === "sticky" ? 140 :
      type === "text" ? 48 :
      type === "comment" ? 32 :
      type === "shape" ? 110 :
      type === "frame" ? 240 : 60;

    var normalized = {
      id: (typeof src.id === "string" && src.id) ? src.id : generateId(),
      type: type,
      zIndex: numOr(src.zIndex, numOr(fallbackZ, 1)),
      locked: Boolean(src.locked),
      visible: src.visible === undefined ? true : Boolean(src.visible),
      anchorNodeId: (type === "connector" || type === "frame")
        ? null
        : (typeof src.anchorNodeId === "string" && src.anchorNodeId ? src.anchorNodeId : null),
      dx: numOr(src.dx, 0),
      dy: numOr(src.dy, 0),
      width: Math.max(type === "connector" ? 0 : 12, numOr(src.width, defaultW)),
      height: Math.max(type === "connector" ? 0 : 12, numOr(src.height, defaultH)),
      data: {}
    };

    if (type === "sticky") {
      normalized.data = {
        text: typeof data.text === "string" ? data.text : "",
        color: typeof data.color === "string" ? data.color : opts.stickyColor,
        fontSize: clamp(numOr(data.fontSize, opts.fontSize), 10, 72)
      };
    } else if (type === "text") {
      normalized.data = {
        text: typeof data.text === "string" ? data.text : "",
        color: typeof data.color === "string" ? data.color : "#0f172a",
        fontSize: clamp(numOr(data.fontSize, opts.fontSize), 10, 72)
      };
    } else if (type === "freehand") {
      var rawPts = Array.isArray(data.points) ? data.points : [];
      var pts = [];
      for (var i = 0; i < rawPts.length; i++) {
        if (Array.isArray(rawPts[i]) && rawPts[i].length >= 2) {
          pts.push([numOr(rawPts[i][0], 0), numOr(rawPts[i][1], 0)]);
        }
      }
      var isHi = Boolean(data.isHighlighter);
      normalized.data = {
        points: pts,
        color: typeof data.color === "string" ? data.color : (isHi ? opts.highlighterColor : opts.penColor),
        strokeWidth: clamp(numOr(data.strokeWidth, isHi ? opts.highlighterWidth : opts.penWidth), 1, 60),
        isHighlighter: isHi,
        opacity: clamp(numOr(data.opacity, isHi ? 0.38 : 1), 0.05, 1)
      };
    } else if (type === "comment") {
      normalized.width = 32;
      normalized.height = 32;
      normalized.data = {
        title: typeof data.title === "string" ? data.title : "",
        text: typeof data.text === "string" ? data.text : "",
        resolved: Boolean(data.resolved),
        color: typeof data.color === "string" ? data.color : "#f59e0b"
      };
    } else if (type === "shape") {
      var st = (data.shapeType === "rect" || data.shapeType === "circle" || data.shapeType === "callout")
        ? data.shapeType
        : opts.shapeType;
      normalized.data = {
        shapeType: st,
        strokeColor: typeof data.strokeColor === "string" ? data.strokeColor : opts.shapeStroke,
        fillColor: typeof data.fillColor === "string" ? data.fillColor : opts.shapeFill,
        strokeWidth: clamp(numOr(data.strokeWidth, 2), 1, 20),
        text: typeof data.text === "string" ? data.text : ""
      };
    } else if (type === "connector") {
      normalized.data = {
        style: (data.style === "straight" || data.style === "bezier") ? data.style : opts.connectorStyle,
        color: typeof data.color === "string" ? data.color : "#2563eb",
        strokeWidth: clamp(numOr(data.strokeWidth, 2.5), 1, 20),
        arrowEnd: data.arrowEnd === undefined ? true : Boolean(data.arrowEnd),
        label: typeof data.label === "string" ? data.label : "",
        start: normalizeEndpoint(data.start),
        end: normalizeEndpoint(data.end)
      };
    } else if (type === "frame") {
      var nodeIds = Array.isArray(data.nodeIds)
        ? data.nodeIds.filter(function (id) { return typeof id === "string" && id; })
        : [];
      normalized.data = {
        title: typeof data.title === "string" ? data.title : "Frame",
        nodeIds: nodeIds,
        padding: clamp(numOr(data.padding, 40), 8, 200),
        color: typeof data.color === "string" ? data.color : opts.frameColor
      };
    }

    return normalized;
  }

  function loadInitialEmbeddedAnnotations() {
    var state = ensureState();
    if (state.annotations.items.length > 0) return;
    var el = document.getElementById("annotation-data");
    if (!el) return;
    try {
      var rawText = (el.textContent || "").replace(/<\\\//g, "</");
      var parsed = JSON.parse(rawText);
      if (parsed && Array.isArray(parsed.items)) {
        state.annotations.version = 1;
        state.annotations.updatedAt = typeof parsed.updatedAt === "string"
          ? parsed.updatedAt
          : new Date().toISOString();
        state.annotations.items = parsed.items.map(function (it, idx) {
          return normalizeItem(it, idx + 1);
        });
      }
    } catch (_) {
      // Fall back to empty state if embedded JSON is missing or malformed
    }
  }

  // === History & Undo/Redo ===
  function snapshotItemsJson() {
    return JSON.stringify(ensureState().annotations.items);
  }

  function commitHistory(beforeJson) {
    var state = ensureState();
    var afterJson = snapshotItemsJson();
    if (beforeJson === afterJson) return false;
    state.history.undoStack.push(beforeJson);
    while (state.history.undoStack.length > state.history.maxDepth) {
      state.history.undoStack.shift();
    }
    state.history.redoStack = [];
    state.annotations.updatedAt = new Date().toISOString();
    state.ui.dirty = true;
    emitBus("annotations:changed", { items: state.annotations.items });
    return true;
  }

  function applyItemsSnapshot(jsonStr) {
    var state = ensureState();
    var parsed = JSON.parse(jsonStr);
    if (!Array.isArray(parsed)) return;
    state.annotations.items = parsed.map(function (it, idx) {
      return normalizeItem(it, idx + 1);
    });
    var validSet = {};
    state.annotations.items.forEach(function (it) { validSet[it.id] = true; });
    state.selection.ids = state.selection.ids.filter(function (id) { return Boolean(validSet[id]); });
    state.selection.editingId = null;
    if (state.ui.activeCommentId && !validSet[state.ui.activeCommentId]) {
      closeCommentPopup();
    }
    state.annotations.updatedAt = new Date().toISOString();
    state.ui.dirty = true;
    renderAnnotations();
    emitBus("annotations:changed", { items: state.annotations.items });
  }

  function undo() {
    var state = ensureState();
    if (state.history.undoStack.length === 0) return false;
    var currentJson = snapshotItemsJson();
    var prevJson = state.history.undoStack.pop();
    state.history.redoStack.push(currentJson);
    applyItemsSnapshot(prevJson);
    return true;
  }

  function redo() {
    var state = ensureState();
    if (state.history.redoStack.length === 0) return false;
    var currentJson = snapshotItemsJson();
    var nextJson = state.history.redoStack.pop();
    state.history.undoStack.push(currentJson);
    applyItemsSnapshot(nextJson);
    return true;
  }

  // === Geometry, Anchors & Connectors ===
  function getNodeRect(nodeId) {
    if (!nodeId) return null;
    if (StudyMap.layout && typeof StudyMap.layout.getNodeRect === "function") {
      var rect = StudyMap.layout.getNodeRect(nodeId);
      if (rect && Number.isFinite(rect.x) && Number.isFinite(rect.y)) return rect;
    }
    var nodes = ensureState().tree.nodes || {};
    var node = nodes[nodeId];
    if (!node || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return null;
    return {
      id: node.id,
      x: node.x,
      y: node.y,
      width: numOr(node.width, 280),
      height: numOr(node.height, 84)
    };
  }

  function findItemById(id) {
    var items = ensureState().annotations.items;
    for (var i = 0; i < items.length; i++) {
      if (items[i].id === id) return items[i];
    }
    return null;
  }

  function resolveSingleEndpoint(ep, visitedIds) {
    var normalized = normalizeEndpoint(ep);
    if (normalized.kind === "node" && normalized.id) {
      var nr = getNodeRect(normalized.id);
      if (nr) {
        return {
          x: nr.x + normalized.rx * nr.width,
          y: nr.y + normalized.ry * nr.height,
          kind: "node",
          id: normalized.id
        };
      }
    } else if (normalized.kind === "annotation" && normalized.id && !visitedIds[normalized.id]) {
      var target = findItemById(normalized.id);
      if (target && target.type !== "connector") {
        visitedIds[normalized.id] = true;
        var ar = getItemWorldRectInternal(target, visitedIds);
        return {
          x: ar.x + normalized.rx * ar.width,
          y: ar.y + normalized.ry * ar.height,
          kind: "annotation",
          id: normalized.id
        };
      }
    }
    return {
      x: normalized.x,
      y: normalized.y,
      kind: "point",
      id: null
    };
  }

  function resolveConnectorEndpoints(item, visitedIds) {
    var visited = visitedIds || {};
    if (item && item.id) visited[item.id] = true;
    var data = (item && item.data) || {};
    return {
      start: resolveSingleEndpoint(data.start, visited),
      end: resolveSingleEndpoint(data.end, visited)
    };
  }

  function getItemWorldRectInternal(item, visitedIds) {
    if (!item) return { x: 0, y: 0, width: 0, height: 0 };
    if (item.type === "frame") {
      var nodeIds = (item.data && Array.isArray(item.data.nodeIds)) ? item.data.nodeIds : [];
      var minX = Infinity;
      var minY = Infinity;
      var maxX = -Infinity;
      var maxY = -Infinity;
      var found = 0;
      for (var i = 0; i < nodeIds.length; i++) {
        var nr = getNodeRect(nodeIds[i]);
        if (!nr) continue;
        found++;
        if (nr.x < minX) minX = nr.x;
        if (nr.y < minY) minY = nr.y;
        if (nr.x + nr.width > maxX) maxX = nr.x + nr.width;
        if (nr.y + nr.height > maxY) maxY = nr.y + nr.height;
      }
      if (found > 0) {
        var pad = (item.data && Number.isFinite(item.data.padding)) ? item.data.padding : 40;
        return {
          x: minX - pad,
          y: minY - pad - FRAME_HEADER_HEIGHT,
          width: (maxX - minX) + pad * 2,
          height: (maxY - minY) + pad * 2 + FRAME_HEADER_HEIGHT
        };
      }
      return {
        x: numOr(item.dx, 0),
        y: numOr(item.dy, 0),
        width: Math.max(120, numOr(item.width, 360)),
        height: Math.max(90, numOr(item.height, 240))
      };
    }

    if (item.type === "connector") {
      var eps = resolveConnectorEndpoints(item, visitedIds || {});
      return {
        x: Math.min(eps.start.x, eps.end.x),
        y: Math.min(eps.start.y, eps.end.y),
        width: Math.max(1, Math.abs(eps.end.x - eps.start.x)),
        height: Math.max(1, Math.abs(eps.end.y - eps.start.y))
      };
    }

    var anchorRect = item.anchorNodeId ? getNodeRect(item.anchorNodeId) : null;
    var baseX = anchorRect ? anchorRect.x : 0;
    var baseY = anchorRect ? anchorRect.y : 0;
    return {
      x: baseX + numOr(item.dx, 0),
      y: baseY + numOr(item.dy, 0),
      width: numOr(item.width, 100),
      height: numOr(item.height, 60)
    };
  }

  function getItemWorldRect(item) {
    return getItemWorldRectInternal(item, {});
  }

  function findAnchorNodeAt(wx, wy) {
    if (StudyMap.layout && typeof StudyMap.layout.findAnchorNodeAt === "function") {
      var found = StudyMap.layout.findAnchorNodeAt(wx, wy);
      if (typeof found === "string") return getNodeRect(found);
      if (found && typeof found === "object" && found.id) {
        return getNodeRect(found.id) || found;
      }
    }
    var nodes = ensureState().tree.nodes || {};
    var margin = 40;
    var best = null;
    var keys = Object.keys(nodes);
    for (var i = 0; i < keys.length; i++) {
      var n = nodes[keys[i]];
      if (!n || !Number.isFinite(n.x)) continue;
      var nw = numOr(n.width, 280);
      var nh = numOr(n.height, 84);
      if (wx >= n.x - margin && wx <= n.x + nw + margin &&
          wy >= n.y - margin && wy <= n.y + nh + margin) {
        if (!best || (best.isVirtual && !n.isVirtual)) {
          best = { id: n.id, x: n.x, y: n.y, width: nw, height: nh, isVirtual: Boolean(n.isVirtual) };
        }
      }
    }
    return best;
  }

  function applyWorldPositionToAnchoredItem(item, worldX, worldY) {
    if (!item || item.type === "connector" || item.type === "frame") {
      if (item && item.type === "frame") {
        item.dx = Math.round(worldX * 100) / 100;
        item.dy = Math.round(worldY * 100) / 100;
      }
      return;
    }
    var cx = item.type === "comment" ? worldX + 16 : worldX + numOr(item.width, 0) / 2;
    var cy = item.type === "comment" ? worldY + 16 : worldY + numOr(item.height, 0) / 2;
    var anchor = findAnchorNodeAt(cx, cy);
    if (anchor) {
      item.anchorNodeId = anchor.id;
      item.dx = Math.round((worldX - anchor.x) * 100) / 100;
      item.dy = Math.round((worldY - anchor.y) * 100) / 100;
    } else {
      item.anchorNodeId = null;
      item.dx = Math.round(worldX * 100) / 100;
      item.dy = Math.round(worldY * 100) / 100;
    }
  }

  function findSnapTarget(wx, wy, excludeItemId) {
    var items = ensureState().annotations.items.slice().sort(function (a, b) {
      return b.zIndex - a.zIndex;
    });
    var padAnn = 10;
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (!it.visible || it.id === excludeItemId || it.type === "connector" || it.type === "frame") {
        continue;
      }
      var ar = getItemWorldRect(it);
      if (wx >= ar.x - padAnn && wx <= ar.x + ar.width + padAnn &&
          wy >= ar.y - padAnn && wy <= ar.y + ar.height + padAnn) {
        return {
          kind: "annotation",
          id: it.id,
          rx: clamp((wx - ar.x) / Math.max(1, ar.width), 0, 1),
          ry: clamp((wy - ar.y) / Math.max(1, ar.height), 0, 1),
          x: wx,
          y: wy
        };
      }
    }

    var nodes = ensureState().tree.nodes || {};
    var nodeKeys = Object.keys(nodes);
    var padNode = 14;
    var fallbackVirtual = null;
    for (var j = 0; j < nodeKeys.length; j++) {
      var n = nodes[nodeKeys[j]];
      if (!n || !Number.isFinite(n.x)) continue;
      var nr = getNodeRect(n.id);
      if (!nr) continue;
      if (wx >= nr.x - padNode && wx <= nr.x + nr.width + padNode &&
          wy >= nr.y - padNode && wy <= nr.y + nr.height + padNode) {
        var ep = {
          kind: "node",
          id: n.id,
          rx: clamp((wx - nr.x) / Math.max(1, nr.width), 0, 1),
          ry: clamp((wy - nr.y) / Math.max(1, nr.height), 0, 1),
          x: wx,
          y: wy
        };
        if (!n.isVirtual) return ep;
        if (!fallbackVirtual) fallbackVirtual = ep;
      }
    }
    if (fallbackVirtual) return fallbackVirtual;

    return { kind: "point", id: null, rx: 0, ry: 0, x: wx, y: wy };
  }

  function computeConnectorGeometry(startPt, endPt, style) {
    var sx = startPt.x;
    var sy = startPt.y;
    var ex = endPt.x;
    var ey = endPt.y;
    var dx = ex - sx;
    var dy = ey - sy;
    if (style === "straight") {
      return {
        pathD: function (ox, oy) {
          return "M " + (sx - ox) + " " + (sy - oy) + " L " + (ex - ox) + " " + (ey - oy);
        },
        midX: (sx + ex) / 2,
        midY: (sy + ey) / 2,
        minX: Math.min(sx, ex),
        minY: Math.min(sy, ey),
        maxX: Math.max(sx, ex),
        maxY: Math.max(sy, ey)
      };
    }

    var dist = Math.hypot(dx, dy);
    var offset = Math.max(40, Math.min(180, dist * 0.42));
    var c1x, c1y, c2x, c2y;
    if (Math.abs(dx) >= Math.abs(dy)) {
      var dirX = dx >= 0 ? 1 : -1;
      c1x = sx + dirX * offset;
      c1y = sy;
      c2x = ex - dirX * offset;
      c2y = ey;
    } else {
      var dirY = dy >= 0 ? 1 : -1;
      c1x = sx;
      c1y = sy + dirY * offset;
      c2x = ex;
      c2y = ey - dirY * offset;
    }

    var midX = 0.125 * sx + 0.375 * c1x + 0.375 * c2x + 0.125 * ex;
    var midY = 0.125 * sy + 0.375 * c1y + 0.375 * c2y + 0.125 * ey;
    return {
      pathD: function (ox, oy) {
        return "M " + (sx - ox) + " " + (sy - oy) +
          " C " + (c1x - ox) + " " + (c1y - oy) + ", " +
          (c2x - ox) + " " + (c2y - oy) + ", " +
          (ex - ox) + " " + (ey - oy);
      },
      midX: midX,
      midY: midY,
      minX: Math.min(sx, ex, c1x, c2x),
      minY: Math.min(sy, ey, c1y, c2y),
      maxX: Math.max(sx, ex, c1x, c2x),
      maxY: Math.max(sy, ey, c1y, c2y)
    };
  }

  function pointsToSvgPath(points, offsetX, offsetY) {
    if (!points || points.length === 0) return "";
    var ox = offsetX || 0;
    var oy = offsetY || 0;
    var parts = ["M " + (points[0][0] - ox) + " " + (points[0][1] - oy)];
    for (var i = 1; i < points.length; i++) {
      parts.push("L " + (points[i][0] - ox) + " " + (points[i][1] - oy));
    }
    if (points.length === 1) {
      parts.push("L " + (points[0][0] - ox + 0.5) + " " + (points[0][1] - oy + 0.5));
    }
    return parts.join(" ");
  }

  function distToSegment(px, py, ax, ay, bx, by) {
    var abx = bx - ax;
    var aby = by - ay;
    var lenSq = abx * abx + aby * aby;
    if (lenSq <= 0.0001) return Math.hypot(px - ax, py - ay);
    var t = clamp(((px - ax) * abx + (py - ay) * aby) / lenSq, 0, 1);
    var cx = ax + t * abx;
    var cy = ay + t * aby;
    return Math.hypot(px - cx, py - cy);
  }

  function isFreehandHit(item, wx, wy) {
    if (!item || item.type !== "freehand" || !item.visible || item.locked) return false;
    var rect = getItemWorldRect(item);
    var tol = Math.max(12, numOr(item.data.strokeWidth, 3) / 2 + 8);
    if (wx < rect.x - tol || wx > rect.x + rect.width + tol ||
        wy < rect.y - tol || wy > rect.y + rect.height + tol) {
      return false;
    }
    var pts = item.data.points || [];
    if (pts.length === 0) return false;
    if (pts.length === 1) {
      return Math.hypot(wx - (rect.x + pts[0][0]), wy - (rect.y + pts[0][1])) <= tol;
    }
    for (var i = 0; i < pts.length - 1; i++) {
      var ax = rect.x + pts[i][0];
      var ay = rect.y + pts[i][1];
      var bx = rect.x + pts[i + 1][0];
      var by = rect.y + pts[i + 1][1];
      if (distToSegment(wx, wy, ax, ay, bx, by) <= tol) {
        return true;
      }
    }
    return false;
  }

  function detachConnectorsTargeting(deletedId) {
    var items = ensureState().annotations.items;
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (it.type !== "connector") continue;
      ["start", "end"].forEach(function (endKey) {
        var ep = it.data[endKey];
        if (ep && ep.kind === "annotation" && ep.id === deletedId) {
          var resolved = resolveSingleEndpoint(ep, {});
          it.data[endKey] = {
            kind: "point",
            id: null,
            rx: 0,
            ry: 0,
            x: resolved.x,
            y: resolved.y
          };
        }
      });
    }
  }

  // === Public Annotation Mutations ===
  function getNextZIndex() {
    var items = ensureState().annotations.items;
    var maxZ = 0;
    for (var i = 0; i < items.length; i++) {
      if (items[i].zIndex > maxZ) maxZ = items[i].zIndex;
    }
    return maxZ + 1;
  }

  function getMinZIndex() {
    var items = ensureState().annotations.items;
    if (items.length === 0) return 1;
    var minZ = items[0].zIndex;
    for (var i = 1; i < items.length; i++) {
      if (items[i].zIndex < minZ) minZ = items[i].zIndex;
    }
    return minZ - 1;
  }

  function createItem(partial) {
    var state = ensureState();
    var beforeJson = snapshotItemsJson();
    var src = partial && typeof partial === "object" ? cloneJson(partial) : {};
    var nextZ = Number.isFinite(src.zIndex) ? src.zIndex : getNextZIndex();
    var item = normalizeItem(src, nextZ);

    if (item.type !== "connector" && item.type !== "frame") {
      if (src.worldX !== undefined && src.worldY !== undefined &&
          src.anchorNodeId === undefined && src.dx === undefined && src.dy === undefined) {
        applyWorldPositionToAnchoredItem(item, numOr(src.worldX, 0), numOr(src.worldY, 0));
      } else if (src.anchorNodeId === undefined && src.dx === undefined && src.dy === undefined) {
        var centerWorld = getViewportCenterWorld();
        applyWorldPositionToAnchoredItem(item, centerWorld.x - item.width / 2, centerWorld.y - item.height / 2);
      }
    } else if (item.type === "frame" && src.worldX !== undefined && src.worldY !== undefined &&
               src.dx === undefined && src.dy === undefined) {
      item.dx = numOr(src.worldX, 0);
      item.dy = numOr(src.worldY, 0);
    }

    state.annotations.items.push(item);
    state.selection.ids = [item.id];
    state.selection.editingId = null;
    commitHistory(beforeJson);
    renderAnnotations();
    return item;
  }

  function updateItem(id, patch, recordHistory) {
    var item = findItemById(id);
    if (!item || !patch || typeof patch !== "object") return null;
    var shouldRecord = recordHistory === undefined ? true : Boolean(recordHistory);
    var beforeJson = shouldRecord ? snapshotItemsJson() : null;

    if (patch.locked !== undefined) item.locked = Boolean(patch.locked);
    if (patch.visible !== undefined) item.visible = Boolean(patch.visible);
    if (patch.zIndex !== undefined && Number.isFinite(Number(patch.zIndex))) {
      item.zIndex = Number(patch.zIndex);
    }
    if (patch.anchorNodeId !== undefined) item.anchorNodeId = patch.anchorNodeId;
    if (patch.dx !== undefined && Number.isFinite(Number(patch.dx))) item.dx = Number(patch.dx);
    if (patch.dy !== undefined && Number.isFinite(Number(patch.dy))) item.dy = Number(patch.dy);
    if (patch.width !== undefined && Number.isFinite(Number(patch.width))) {
      item.width = Math.max(12, Number(patch.width));
    }
    if (patch.height !== undefined && Number.isFinite(Number(patch.height))) {
      item.height = Math.max(12, Number(patch.height));
    }
    if (patch.data && typeof patch.data === "object") {
      Object.assign(item.data, cloneJson(patch.data));
    }
    var normalized = normalizeItem(item, item.zIndex);
    Object.assign(item, normalized);

    if (shouldRecord) {
      commitHistory(beforeJson);
    }
    renderAnnotations();
    return item;
  }

  function selectIds(ids) {
    var state = ensureState();
    var valid = {};
    state.annotations.items.forEach(function (it) { valid[it.id] = true; });
    state.selection.ids = Array.isArray(ids)
      ? ids.filter(function (id) { return Boolean(valid[id]); })
      : [];
    renderAnnotations();
    emitBus("selection:changed", { ids: state.selection.ids.slice() });
  }

  function deleteSelected() {
    var state = ensureState();
    if (!state.selection.ids || state.selection.ids.length === 0) return 0;
    var selectedMap = {};
    state.selection.ids.forEach(function (id) { selectedMap[id] = true; });
    var beforeJson = snapshotItemsJson();
    var deletedIds = [];

    state.annotations.items.forEach(function (it) {
      if (selectedMap[it.id] && !it.locked) {
        deletedIds.push(it.id);
      }
    });

    if (deletedIds.length === 0) {
      var hasLocked = state.selection.ids.some(function (id) {
        var found = findItemById(id);
        return found && found.locked;
      });
      if (hasLocked) {
        showToast("ロックされた要素は削除できません");
      }
      return 0;
    }

    deletedIds.forEach(function (did) {
      detachConnectorsTargeting(did);
    });
    var delMap = {};
    deletedIds.forEach(function (id) { delMap[id] = true; });
    state.annotations.items = state.annotations.items.filter(function (it) {
      return !delMap[it.id];
    });
    state.selection.ids = state.selection.ids.filter(function (id) { return !delMap[id]; });
    if (delMap[state.selection.editingId]) state.selection.editingId = null;
    if (state.ui.activeCommentId && delMap[state.ui.activeCommentId]) {
      closeCommentPopup();
    }

    commitHistory(beforeJson);
    renderAnnotations();
    return deletedIds.length;
  }

  function toggleLock(id) {
    var item = findItemById(id);
    if (!item) return false;
    var beforeJson = snapshotItemsJson();
    item.locked = !item.locked;
    if (item.locked && ensureState().selection.editingId === item.id) {
      ensureState().selection.editingId = null;
    }
    commitHistory(beforeJson);
    renderAnnotations();
    return item.locked;
  }

  function toggleVisible(id) {
    var item = findItemById(id);
    if (!item) return false;
    var beforeJson = snapshotItemsJson();
    item.visible = !item.visible;
    if (!item.visible && ensureState().ui.activeCommentId === item.id) {
      closeCommentPopup();
    }
    commitHistory(beforeJson);
    renderAnnotations();
    return item.visible;
  }

  function bringToFront(id) {
    var item = findItemById(id);
    if (!item) return;
    var maxZ = getNextZIndex() - 1;
    if (item.zIndex === maxZ && ensureState().annotations.items.filter(function (x) {
      return x.zIndex === maxZ;
    }).length === 1) {
      return;
    }
    var beforeJson = snapshotItemsJson();
    item.zIndex = getNextZIndex();
    commitHistory(beforeJson);
    renderAnnotations();
  }

  function sendToBack(id) {
    var item = findItemById(id);
    if (!item) return;
    var minZ = getMinZIndex() + 1;
    if (item.zIndex === minZ && ensureState().annotations.items.filter(function (x) {
      return x.zIndex === minZ;
    }).length === 1) {
      return;
    }
    var beforeJson = snapshotItemsJson();
    item.zIndex = getMinZIndex();
    commitHistory(beforeJson);
    renderAnnotations();
  }

  // === Tool & Option Synchronization ===
  function setTool(tool) {
    var state = ensureState();
    var nextTool = VALID_TOOLS.indexOf(tool) !== -1 ? tool : "select";
    state.tool = nextTool;
    if (state.mode !== "annotate") {
      if (StudyMap.canvas && typeof StudyMap.canvas.setMode === "function") {
        StudyMap.canvas.setMode("annotate");
      } else {
        state.mode = "annotate";
      }
    }
    var app = document.getElementById("app");
    if (app) {
      app.setAttribute("data-tool", nextTool);
    }
    syncToolOptionInputs();
    emitBus("tool:change", { tool: nextTool });
  }

  // Each option appears only for the tools that use it or for selected items that have it
  var OPTION_FIELDS = [
    { id: "opt-sticky-color", tools: ["sticky"], types: ["sticky"], key: "color", option: "stickyColor" },
    { id: "opt-font-size", tools: ["sticky", "text"], types: ["sticky", "text"], key: "fontSize", option: "fontSize" },
    {
      id: "opt-pen-color", tools: ["pen", "highlighter"], types: ["freehand", "text"], key: "color",
      option: "penColor", highlighterOption: "highlighterColor"
    },
    {
      id: "opt-pen-width", tools: ["pen", "highlighter"], types: ["freehand"], key: "strokeWidth",
      option: "penWidth", highlighterOption: "highlighterWidth"
    },
    { id: "opt-shape-type", tools: ["shape"], types: ["shape"], key: "shapeType", option: "shapeType" },
    { id: "opt-shape-stroke", tools: ["shape"], types: ["shape"], key: "strokeColor", option: "shapeStroke" },
    { id: "opt-shape-fill", tools: ["shape"], types: ["shape"], key: "fillColor", option: "shapeFill" },
    { id: "opt-connector-style", tools: ["connector"], types: ["connector"], key: "style", option: "connectorStyle" },
    { id: "opt-frame-color", tools: ["frame"], types: ["frame"], key: "color", option: "frameColor" }
  ];

  function syncToolOptionInputs() {
    var state = ensureState();
    var isSelectTool = state.tool === "select";
    var selected = isSelectTool
      ? state.selection.ids.map(findItemById).filter(function (item) { return item && !item.locked; })
      : [];
    var anyVisible = false;

    OPTION_FIELDS.forEach(function (field) {
      var el = document.getElementById(field.id);
      if (!el) return;
      var match = selected.filter(function (item) { return field.types.indexOf(item.type) !== -1; })[0];
      var isVisible = state.mode === "annotate" &&
        (isSelectTool ? Boolean(match) : field.tools.indexOf(state.tool) !== -1);
      var option = state.tool === "highlighter" && field.highlighterOption ? field.highlighterOption : field.option;
      if (document.activeElement !== el) {
        el.value = String(match ? match.data[field.key] : state.toolOptions[option]);
      }
      el.closest(".opt-field").classList.toggle("is-hidden", !isVisible);
      anyVisible = anyVisible || isVisible;
    });

    var bar = document.getElementById("tool-options-bar");
    if (bar) bar.classList.toggle("is-hidden", !anyVisible);
  }

  function applyOptionToSelected(typeFilter, dataKey, value, commit) {
    var state = ensureState();
    if (!state.selection.ids.length) {
      if (commit) optionBeforeJson = null;
      return;
    }
    if (!optionBeforeJson) {
      optionBeforeJson = snapshotItemsJson();
    }
    var changed = false;
    state.selection.ids.forEach(function (id) {
      var item = findItemById(id);
      if (!item || item.locked) return;
      if (typeFilter.indexOf(item.type) === -1) return;
      if (item.data[dataKey] !== value) {
        item.data[dataKey] = value;
        changed = true;
      }
    });
    if (changed) {
      renderAnnotations();
    }
    if (commit) {
      var snap = optionBeforeJson;
      optionBeforeJson = null;
      commitHistory(snap);
    }
  }

  // === Rendering: Frames, Foreground Items & Preview ===
  function createSvgEl(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        el.setAttribute(keys[i], String(attrs[keys[i]]));
      }
    }
    return el;
  }

  function getViewportCenterWorld() {
    var vp = document.getElementById("canvas-viewport");
    if (StudyMap.canvas && typeof StudyMap.canvas.screenToWorld === "function" && vp) {
      var r = vp.getBoundingClientRect();
      return StudyMap.canvas.screenToWorld(r.left + r.width / 2, r.top + r.height / 2);
    }
    return { x: 200, y: 200 };
  }

  var isRerendering = false;

  function findInlineEditor(itemId) {
    var host = document.querySelector('.ann-item[data-ann-id="' + itemId + '"]');
    return host ? host.querySelector(".ann-inline-textarea, .ann-inline-input") : null;
  }

  // Enter/Escape that only confirm or cancel an IME conversion must not end the edit
  function isImeKey(e) {
    return e.isComposing || e.keyCode === 229;
  }

  function isSaveKey(e) {
    return (e.ctrlKey || e.metaKey) && !e.altKey && String(e.key).toLowerCase() === "s";
  }

  function startInlineEdit(itemId) {
    var item = findItemById(itemId);
    if (!item || item.locked) return;
    if (item.type !== "sticky" && item.type !== "text" &&
        item.type !== "shape" && item.type !== "connector" && item.type !== "frame") {
      return;
    }
    var state = ensureState();
    state.selection.ids = [item.id];
    state.selection.editingId = item.id;
    inlineEditOriginal = item.type === "connector"
      ? (item.data.label || "")
      : item.type === "frame"
        ? (item.data.title || "")
        : (item.data.text || "");
    renderAnnotations();
    var editor = findInlineEditor(item.id);
    if (editor) {
      editor.focus();
      if (typeof editor.select === "function") editor.select();
    }
  }

  function finishInlineEdit(itemId, nextValue, cancel) {
    var state = ensureState();
    if (state.selection.editingId !== itemId) return;
    var item = findItemById(itemId);
    state.selection.editingId = null;
    if (item && !item.locked && !cancel) {
      var field = item.type === "connector" ? "label" : item.type === "frame" ? "title" : "text";
      var val = String(nextValue || "");
      if (item.data[field] !== val) {
        var beforeJson = snapshotItemsJson();
        item.data[field] = val;
        commitHistory(beforeJson);
      }
    }
    inlineEditOriginal = null;
    renderAnnotations();
  }

  function attachInlineEditorHandlers(editor, item) {
    editor.addEventListener("pointerdown", function (e) { e.stopPropagation(); });
    editor.addEventListener("dblclick", function (e) { e.stopPropagation(); });
    editor.addEventListener("keydown", function (e) {
      // Commit first, then let the viewer's save shortcut handle the event
      if (isSaveKey(e)) {
        finishInlineEdit(item.id, editor.value, false);
        return;
      }
      e.stopPropagation();
      if (isImeKey(e)) return;
      if (e.key === "Escape") {
        e.preventDefault();
        finishInlineEdit(item.id, inlineEditOriginal, true);
      } else if (e.key === "Enter" && (editor.tagName === "INPUT" || !e.shiftKey && item.type !== "sticky" && item.type !== "text")) {
        e.preventDefault();
        finishInlineEdit(item.id, editor.value, false);
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        finishInlineEdit(item.id, editor.value, false);
      }
    });
    editor.addEventListener("blur", function () {
      if (isRerendering) return;
      finishInlineEdit(item.id, editor.value, false);
    });
  }

  function appendResizeHandle(container, item) {
    var handle = document.createElement("div");
    handle.className = "ann-resize-handle";
    handle.setAttribute("data-resize-id", item.id);
    handle.title = "Resize";
    handle.style.position = "absolute";
    handle.style.right = "-5px";
    handle.style.bottom = "-5px";
    handle.style.width = "12px";
    handle.style.height = "12px";
    handle.style.cursor = "nwse-resize";
    container.appendChild(handle);
  }

  function renderFrameElement(item, isSelected, isEditing) {
    var rect = getItemWorldRect(item);
    var el = document.createElement("div");
    el.className = "ann-item ann-frame" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (isEditing ? " is-editing" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "frame");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = rect.width + "px";
    el.style.height = rect.height + "px";
    el.style.zIndex = String(item.zIndex);
    el.style.borderColor = item.data.color;

    var header = document.createElement("div");
    header.className = "ann-frame-header";
    header.style.borderBottomColor = item.data.color;
    if (isEditing) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "ann-inline-input";
      input.value = item.data.title || "";
      attachInlineEditorHandlers(input, item);
      header.appendChild(input);
    } else {
      var titleSpan = document.createElement("span");
      titleSpan.className = "ann-frame-title";
      titleSpan.textContent = item.data.title || "Frame";
      header.appendChild(titleSpan);
    }
    if (item.locked) {
      var lockBadge = document.createElement("span");
      lockBadge.className = "ann-lock-badge";
      lockBadge.textContent = "🔒";
      header.appendChild(lockBadge);
    }
    el.appendChild(header);

    if (isSelected && !item.locked && (!item.data.nodeIds || item.data.nodeIds.length === 0)) {
      appendResizeHandle(el, item);
    }
    return el;
  }

  function renderStickyElement(item, isSelected, isEditing) {
    var rect = getItemWorldRect(item);
    var el = document.createElement("div");
    el.className = "ann-item ann-sticky" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (isEditing ? " is-editing" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "sticky");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = rect.width + "px";
    el.style.height = rect.height + "px";
    el.style.zIndex = String(item.zIndex);
    el.style.backgroundColor = item.data.color;

    if (isEditing) {
      var ta = document.createElement("textarea");
      ta.className = "ann-inline-textarea";
      ta.value = item.data.text || "";
      ta.style.fontSize = item.data.fontSize + "px";
      attachInlineEditorHandlers(ta, item);
      el.appendChild(ta);
    } else {
      var body = document.createElement("div");
      body.className = "ann-sticky-body";
      body.style.fontSize = item.data.fontSize + "px";
      body.textContent = item.data.text || "";
      el.appendChild(body);
    }
    if (isSelected && !item.locked) appendResizeHandle(el, item);
    return el;
  }

  function renderTextElement(item, isSelected, isEditing) {
    var rect = getItemWorldRect(item);
    var el = document.createElement("div");
    el.className = "ann-item ann-text" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (isEditing ? " is-editing" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "text");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = rect.width + "px";
    el.style.minHeight = rect.height + "px";
    el.style.zIndex = String(item.zIndex);

    if (isEditing) {
      var ta = document.createElement("textarea");
      ta.className = "ann-inline-textarea";
      ta.value = item.data.text || "";
      ta.style.fontSize = item.data.fontSize + "px";
      ta.style.color = item.data.color;
      attachInlineEditorHandlers(ta, item);
      el.appendChild(ta);
    } else {
      var body = document.createElement("div");
      body.className = "ann-text-body";
      body.style.fontSize = item.data.fontSize + "px";
      body.style.color = item.data.color;
      body.textContent = item.data.text || "";
      el.appendChild(body);
    }
    if (isSelected && !item.locked) appendResizeHandle(el, item);
    return el;
  }

  function renderFreehandElement(item, isSelected) {
    var rect = getItemWorldRect(item);
    var sw = numOr(item.data.strokeWidth, 3);
    var pad = Math.ceil(sw / 2) + 6;
    var w = Math.max(4, rect.width) + pad * 2;
    var h = Math.max(4, rect.height) + pad * 2;

    var el = document.createElement("div");
    el.className = "ann-item ann-freehand" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "freehand");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = (rect.x - pad) + "px";
    el.style.top = (rect.y - pad) + "px";
    el.style.width = w + "px";
    el.style.height = h + "px";
    el.style.zIndex = String(item.zIndex);

    var svg = createSvgEl("svg", {
      class: "ann-freehand-svg",
      width: w,
      height: h,
      viewBox: (-pad) + " " + (-pad) + " " + w + " " + h
    });
    svg.style.display = "block";
    svg.style.overflow = "visible";

    var pathD = pointsToSvgPath(item.data.points, 0, 0);
    var path = createSvgEl("path", {
      d: pathD,
      fill: "none",
      stroke: item.data.color,
      "stroke-width": sw,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      opacity: item.data.isHighlighter ? (item.data.opacity ?? 0.38) : (item.data.opacity ?? 1)
    });
    svg.appendChild(path);
    el.appendChild(svg);
    return el;
  }

  function renderCommentElement(item, isSelected) {
    var rect = getItemWorldRect(item);
    var el = document.createElement("div");
    el.className = "ann-item ann-comment" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (item.data.resolved ? " is-resolved" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "comment");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = "32px";
    el.style.height = "32px";
    el.style.zIndex = String(item.zIndex);
    el.title = item.data.title || item.data.text || "Comment";

    var svg = createSvgEl("svg", {
      viewBox: "0 0 24 24",
      width: "28",
      height: "28",
      "aria-hidden": "true"
    });
    var bgPath = createSvgEl("path", {
      d: "M12 2C7.58 2 4 5.36 4 9.5c0 4.98 6.72 11.44 7.48 12.15a.75.75 0 0 0 1.04 0C13.28 20.94 20 14.48 20 9.5 20 5.36 16.42 2 12 2z",
      fill: item.data.resolved ? "#10b981" : (item.data.color || "#f59e0b"),
      stroke: "#ffffff",
      "stroke-width": "1.6"
    });
    var dot = createSvgEl("circle", {
      cx: "12",
      cy: "9.5",
      r: "3",
      fill: "#ffffff"
    });
    svg.appendChild(bgPath);
    svg.appendChild(dot);
    el.appendChild(svg);
    return el;
  }

  function renderShapeElement(item, isSelected, isEditing) {
    var rect = getItemWorldRect(item);
    var w = Math.max(24, rect.width);
    var h = Math.max(24, rect.height);
    var sw = numOr(item.data.strokeWidth, 2);

    var el = document.createElement("div");
    el.className = "ann-item ann-shape" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (isEditing ? " is-editing" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "shape");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = w + "px";
    el.style.height = h + "px";
    el.style.zIndex = String(item.zIndex);

    var svg = createSvgEl("svg", {
      class: "ann-shape-svg",
      width: w,
      height: h,
      viewBox: "0 0 " + w + " " + h
    });
    svg.style.position = "absolute";
    svg.style.left = "0";
    svg.style.top = "0";
    svg.style.width = "100%";
    svg.style.height = "100%";
    svg.style.pointerEvents = "none";

    var half = sw / 2;
    var shapeNode;
    if (item.data.shapeType === "circle") {
      shapeNode = createSvgEl("ellipse", {
        cx: w / 2,
        cy: h / 2,
        rx: Math.max(2, (w - sw) / 2),
        ry: Math.max(2, (h - sw) / 2),
        fill: item.data.fillColor,
        stroke: item.data.strokeColor,
        "stroke-width": sw
      });
    } else if (item.data.shapeType === "callout") {
      var tailH = Math.min(18, h * 0.22);
      var boxH = Math.max(16, h - tailH - half);
      var r = Math.min(10, w / 4, boxH / 4);
      var d = [
        "M", half + r, half,
        "L", w - half - r, half,
        "Q", w - half, half, w - half, half + r,
        "L", w - half, boxH - r,
        "Q", w - half, boxH, w - half - r, boxH,
        "L", Math.min(w - half - r, Math.max(half + 36, w * 0.35)), boxH,
        "L", Math.max(half + 14, w * 0.2), h - half,
        "L", Math.max(half + 16, w * 0.22), boxH,
        "L", half + r, boxH,
        "Q", half, boxH, half, boxH - r,
        "L", half, half + r,
        "Q", half, half, half + r, half,
        "Z"
      ].join(" ");
      shapeNode = createSvgEl("path", {
        d: d,
        fill: item.data.fillColor,
        stroke: item.data.strokeColor,
        "stroke-width": sw,
        "stroke-linejoin": "round"
      });
    } else {
      shapeNode = createSvgEl("rect", {
        x: half,
        y: half,
        width: Math.max(4, w - sw),
        height: Math.max(4, h - sw),
        rx: 8,
        ry: 8,
        fill: item.data.fillColor,
        stroke: item.data.strokeColor,
        "stroke-width": sw
      });
    }
    svg.appendChild(shapeNode);
    el.appendChild(svg);

    if (isEditing) {
      var ta = document.createElement("textarea");
      ta.className = "ann-inline-textarea";
      ta.value = item.data.text || "";
      attachInlineEditorHandlers(ta, item);
      el.appendChild(ta);
    } else {
      var labelDiv = document.createElement("div");
      labelDiv.className = "ann-shape-text";
      labelDiv.textContent = item.data.text || "";
      el.appendChild(labelDiv);
    }
    if (isSelected && !item.locked) appendResizeHandle(el, item);
    return el;
  }

  function renderConnectorElement(item, isSelected, isEditing) {
    var eps = resolveConnectorEndpoints(item);
    var geom = computeConnectorGeometry(eps.start, eps.end, item.data.style);
    var pad = 40;
    var ox = geom.minX - pad;
    var oy = geom.minY - pad;
    var w = Math.max(20, (geom.maxX - geom.minX) + pad * 2);
    var h = Math.max(20, (geom.maxY - geom.minY) + pad * 2);

    var el = document.createElement("div");
    el.className = "ann-item ann-connector" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (isEditing ? " is-editing" : "");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "connector");
    el.style.position = "absolute";
    el.style.boxSizing = "border-box";
    el.style.left = ox + "px";
    el.style.top = oy + "px";
    el.style.width = w + "px";
    el.style.height = h + "px";
    el.style.zIndex = String(item.zIndex);
    el.style.pointerEvents = "none";

    var svg = createSvgEl("svg", {
      class: "ann-connector-svg",
      width: w,
      height: h,
      viewBox: "0 0 " + w + " " + h
    });
    svg.style.display = "block";
    svg.style.overflow = "visible";
    svg.style.pointerEvents = "none";

    var markerId = "ann-arrow-" + item.id;
    if (item.data.arrowEnd !== false) {
      var defs = createSvgEl("defs");
      var marker = createSvgEl("marker", {
        id: markerId,
        viewBox: "0 0 10 10",
        refX: "8.5",
        refY: "5",
        markerWidth: "7",
        markerHeight: "7",
        orient: "auto-start-reverse"
      });
      var arrowPath = createSvgEl("path", {
        d: "M 0 1 L 9 5 L 0 9 z",
        fill: item.data.color
      });
      marker.appendChild(arrowPath);
      defs.appendChild(marker);
      svg.appendChild(defs);
    }

    var dStr = geom.pathD(ox, oy);
    var lineCursor = item.locked ? "pointer" : "move";
    var hitPath = createSvgEl("path", {
      class: "ann-connector-hit",
      d: dStr,
      fill: "none",
      stroke: "transparent"
    });
    hitPath.style.strokeWidth = "calc(16px * var(--inverse-scale, 1))";
    hitPath.style.pointerEvents = "stroke";
    hitPath.style.cursor = lineCursor;

    var visPath = createSvgEl("path", {
      d: dStr,
      fill: "none",
      stroke: item.data.color,
      "stroke-width": numOr(item.data.strokeWidth, 2.5),
      "stroke-linecap": "round"
    });
    if (item.data.arrowEnd !== false) {
      visPath.setAttribute("marker-end", "url(#" + markerId + ")");
    }
    visPath.style.pointerEvents = "stroke";
    visPath.style.cursor = lineCursor;

    svg.appendChild(hitPath);
    svg.appendChild(visPath);
    el.appendChild(svg);

    if (isEditing) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "ann-inline-input ann-connector-input";
      input.value = item.data.label || "";
      input.style.position = "absolute";
      input.style.left = (geom.midX - ox) + "px";
      input.style.top = (geom.midY - oy) + "px";
      input.style.transform = "translate(-50%, -50%)";
      input.style.pointerEvents = "auto";
      attachInlineEditorHandlers(input, item);
      el.appendChild(input);
    } else if (item.data.label) {
      var lbl = document.createElement("div");
      lbl.className = "ann-connector-label";
      lbl.textContent = item.data.label;
      lbl.style.position = "absolute";
      lbl.style.left = (geom.midX - ox) + "px";
      lbl.style.top = (geom.midY - oy) + "px";
      lbl.style.transform = "translate(-50%, -50%)";
      lbl.style.pointerEvents = "auto";
      el.appendChild(lbl);
    }
    return el;
  }

  // Drawn above every item so a connected note never covers the handle
  function appendEndpointHandles(parent, item) {
    var eps = resolveConnectorEndpoints(item);
    ["start", "end"].forEach(function (endKey) {
      var handle = document.createElement("div");
      handle.className = "ann-endpoint-handle";
      handle.setAttribute("data-connector-id", item.id);
      handle.setAttribute("data-endpoint", endKey);
      handle.title = "ドラッグしてつなぎ先を変更";
      handle.style.left = eps[endKey].x + "px";
      handle.style.top = eps[endKey].y + "px";
      handle.style.zIndex = "2147483000";
      parent.appendChild(handle);
    });
  }

  function captureOpenEditor(editingId) {
    var active = document.activeElement;
    if (!editingId || !active || !active.matches(".ann-inline-textarea, .ann-inline-input")) return null;
    return { value: active.value, start: active.selectionStart, end: active.selectionEnd };
  }

  function restoreOpenEditor(editingId, snapshot) {
    if (!snapshot) return;
    var editor = findInlineEditor(editingId);
    if (!editor) return;
    editor.value = snapshot.value;
    editor.focus();
    editor.setSelectionRange(snapshot.start, snapshot.end);
  }

  function renderAnnotations() {
    var state = ensureState();
    var openEditor = captureOpenEditor(state.selection.editingId);
    isRerendering = true;
    var framesLayer = document.getElementById("annotation-frames-layer");
    var itemsLayer = document.getElementById("annotation-items-layer");
    var selSet = {};
    state.selection.ids.forEach(function (id) { selSet[id] = true; });
    var editingId = state.selection.editingId;

    var sorted = state.annotations.items.slice().sort(function (a, b) {
      return a.zIndex - b.zIndex;
    });

    if (framesLayer) {
      var frameFrag = document.createDocumentFragment();
      for (var i = 0; i < sorted.length; i++) {
        var fItem = sorted[i];
        if (fItem.type !== "frame" || !fItem.visible) continue;
        frameFrag.appendChild(renderFrameElement(fItem, Boolean(selSet[fItem.id]), editingId === fItem.id));
      }
      framesLayer.replaceChildren(frameFrag);
    }

    if (itemsLayer) {
      var itemFrag = document.createDocumentFragment();
      for (var j = 0; j < sorted.length; j++) {
        var it = sorted[j];
        if (it.type === "frame" || !it.visible) continue;
        var isSel = Boolean(selSet[it.id]);
        var isEdit = editingId === it.id;
        var dom = null;
        if (it.type === "sticky") dom = renderStickyElement(it, isSel, isEdit);
        else if (it.type === "text") dom = renderTextElement(it, isSel, isEdit);
        else if (it.type === "freehand") dom = renderFreehandElement(it, isSel);
        else if (it.type === "comment") dom = renderCommentElement(it, isSel);
        else if (it.type === "shape") dom = renderShapeElement(it, isSel, isEdit);
        else if (it.type === "connector") dom = renderConnectorElement(it, isSel, isEdit);
        if (dom) itemFrag.appendChild(dom);
        if (it.type === "connector" && isSel && !isEdit && !it.locked) appendEndpointHandles(itemFrag, it);
      }
      itemsLayer.replaceChildren(itemFrag);
    }

    restoreOpenEditor(editingId, openEditor);
    isRerendering = false;
    renderLayerPanel();
    renderFramePanel();
    updateHistoryButtons();
    syncToolOptionInputs();
    positionCommentPopupIfOpen();
  }

  function clearPreview() {
    var layer = document.getElementById("annotation-preview-layer");
    if (layer) layer.replaceChildren();
  }

  function renderPreviewShape(x, y, w, h, borderColor, fillColor, isDashed) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer) return;
    var box = document.createElement("div");
    box.className = "ann-preview-box";
    box.style.position = "absolute";
    box.style.left = x + "px";
    box.style.top = y + "px";
    box.style.width = Math.max(2, w) + "px";
    box.style.height = Math.max(2, h) + "px";
    box.style.border = "2px " + (isDashed ? "dashed " : "solid ") + borderColor;
    box.style.backgroundColor = fillColor || "transparent";
    box.style.pointerEvents = "none";
    layer.replaceChildren(box);
  }

  function renderPreviewFreehand(points, color, width, isHighlighter) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer || !points.length) return;
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (var i = 0; i < points.length; i++) {
      if (points[i][0] < minX) minX = points[i][0];
      if (points[i][1] < minY) minY = points[i][1];
      if (points[i][0] > maxX) maxX = points[i][0];
      if (points[i][1] > maxY) maxY = points[i][1];
    }
    var pad = Math.ceil(width / 2) + 8;
    var w = Math.max(4, maxX - minX) + pad * 2;
    var h = Math.max(4, maxY - minY) + pad * 2;
    var ox = minX - pad;
    var oy = minY - pad;
    var svg = createSvgEl("svg", {
      width: w,
      height: h,
      viewBox: "0 0 " + w + " " + h
    });
    svg.style.position = "absolute";
    svg.style.left = ox + "px";
    svg.style.top = oy + "px";
    svg.style.pointerEvents = "none";
    svg.style.overflow = "visible";

    var path = createSvgEl("path", {
      d: pointsToSvgPath(points, ox, oy),
      fill: "none",
      stroke: color,
      "stroke-width": width,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      opacity: isHighlighter ? 0.38 : 1
    });
    svg.appendChild(path);
    layer.replaceChildren(svg);
  }

  function renderPreviewConnector(startPt, endPt, style, color) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer) return;
    var geom = computeConnectorGeometry(startPt, endPt, style);
    var pad = 32;
    var ox = geom.minX - pad;
    var oy = geom.minY - pad;
    var w = Math.max(16, (geom.maxX - geom.minX) + pad * 2);
    var h = Math.max(16, (geom.maxY - geom.minY) + pad * 2);
    var svg = createSvgEl("svg", {
      width: w,
      height: h,
      viewBox: "0 0 " + w + " " + h
    });
    svg.style.position = "absolute";
    svg.style.left = ox + "px";
    svg.style.top = oy + "px";
    svg.style.pointerEvents = "none";
    svg.style.overflow = "visible";

    var path = createSvgEl("path", {
      d: geom.pathD(ox, oy),
      fill: "none",
      stroke: color,
      "stroke-width": 2.5,
      "stroke-dasharray": "6 4",
      "stroke-linecap": "round"
    });
    svg.appendChild(path);
    layer.replaceChildren(svg);
  }

  // === Panels: Layers, Frames, Comment Popup, Search & Toast ===
  function updateHistoryButtons() {
    var state = ensureState();
    var undoBtn = document.getElementById("btn-undo");
    var redoBtn = document.getElementById("btn-redo");
    if (undoBtn) undoBtn.disabled = state.history.undoStack.length === 0;
    if (redoBtn) redoBtn.disabled = state.history.redoStack.length === 0;
  }

  function describeItem(item) {
    var text = "";
    if (item.type === "sticky" || item.type === "text" || item.type === "shape") {
      text = (item.data.text || "").trim();
    } else if (item.type === "comment") {
      text = (item.data.title || item.data.text || "").trim();
    } else if (item.type === "connector") {
      text = (item.data.label || "").trim();
    } else if (item.type === "frame") {
      text = (item.data.title || "").trim();
    } else if (item.type === "freehand") {
      text = item.data.isHighlighter ? "蛍光ペン" : "ペン描画";
    }
    if (!text) text = "(" + item.type + ")";
    if (text.length > 28) text = text.slice(0, 28) + "…";
    return item.type + ": " + text;
  }

  function renderLayerPanel() {
    var list = document.getElementById("layer-list");
    if (!list) return;
    var state = ensureState();
    var selSet = {};
    state.selection.ids.forEach(function (id) { selSet[id] = true; });
    var sortedDesc = state.annotations.items.slice().sort(function (a, b) {
      return b.zIndex - a.zIndex;
    });

    var frag = document.createDocumentFragment();
    sortedDesc.forEach(function (item) {
      var row = document.createElement("div");
      row.className = "layer-row" + (selSet[item.id] ? " is-selected" : "");
      row.setAttribute("data-ann-id", item.id);

      var labelBtn = document.createElement("button");
      labelBtn.type = "button";
      labelBtn.className = "layer-label-btn";
      labelBtn.textContent = describeItem(item);
      labelBtn.addEventListener("click", function () {
        selectIds([item.id]);
        if (StudyMap.canvas && typeof StudyMap.canvas.focusWorldRect === "function") {
          StudyMap.canvas.focusWorldRect(getItemWorldRect(item), 80);
        }
      });

      var actions = document.createElement("div");
      actions.className = "layer-actions";

      var visBtn = document.createElement("button");
      visBtn.type = "button";
      visBtn.className = "layer-action-btn" + (item.visible ? "" : " is-off");
      visBtn.title = item.visible ? "非表示にする" : "表示する";
      visBtn.textContent = item.visible ? "👁" : "🚫";
      visBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        toggleVisible(item.id);
      });

      var lockBtn = document.createElement("button");
      lockBtn.type = "button";
      lockBtn.className = "layer-action-btn" + (item.locked ? " is-locked" : "");
      lockBtn.title = item.locked ? "ロック解除" : "ロック";
      lockBtn.textContent = item.locked ? "🔒" : "🔓";
      lockBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        toggleLock(item.id);
      });

      var frontBtn = document.createElement("button");
      frontBtn.type = "button";
      frontBtn.className = "layer-action-btn";
      frontBtn.title = "最前面へ";
      frontBtn.textContent = "⬆";
      frontBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        bringToFront(item.id);
      });

      var backBtn = document.createElement("button");
      backBtn.type = "button";
      backBtn.className = "layer-action-btn";
      backBtn.title = "最背面へ";
      backBtn.textContent = "⬇";
      backBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        sendToBack(item.id);
      });

      actions.appendChild(visBtn);
      actions.appendChild(lockBtn);
      actions.appendChild(frontBtn);
      actions.appendChild(backBtn);
      row.appendChild(labelBtn);
      row.appendChild(actions);
      frag.appendChild(row);
    });
    list.replaceChildren(frag);
  }

  function renderFramePanel() {
    var list = document.getElementById("frame-list");
    if (!list) return;
    var state = ensureState();
    var frames = state.annotations.items.filter(function (it) { return it.type === "frame"; });
    var frag = document.createDocumentFragment();
    if (frames.length === 0) {
      var empty = document.createElement("div");
      empty.className = "panel-empty";
      empty.textContent = "フレームはまだありません (Fキーで作成)";
      frag.appendChild(empty);
    } else {
      frames.forEach(function (frame) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "frame-row";
        btn.setAttribute("data-ann-id", frame.id);
        var count = (frame.data.nodeIds || []).length;
        btn.textContent = (frame.data.title || "Frame") + (count ? " (" + count + ")" : "");
        btn.addEventListener("click", function () {
          selectIds([frame.id]);
          if (StudyMap.canvas && typeof StudyMap.canvas.focusWorldRect === "function") {
            StudyMap.canvas.focusWorldRect(getItemWorldRect(frame), 60);
          }
        });
        frag.appendChild(btn);
      });
    }
    list.replaceChildren(frag);
  }

  function positionCommentPopupIfOpen() {
    var popup = document.getElementById("comment-popup");
    var state = ensureState();
    if (!popup || !state.ui.activeCommentId) return;
    var item = findItemById(state.ui.activeCommentId);
    if (!item || item.type !== "comment") {
      closeCommentPopup();
      return;
    }
    var rect = getItemWorldRect(item);
    var left = 120;
    var top = 120;
    if (StudyMap.canvas && typeof StudyMap.canvas.worldToScreen === "function") {
      var sp = StudyMap.canvas.worldToScreen(rect.x + rect.width + 8, rect.y);
      left = clamp(sp.x, 16, Math.max(16, global.innerWidth - 300));
      top = clamp(sp.y, 72, Math.max(72, global.innerHeight - 260));
    }
    popup.style.position = "fixed";
    popup.style.left = left + "px";
    popup.style.top = top + "px";
  }

  var commitOpenComment = null;

  var POPUP_ICONS = {
    close: "M5 5l10 10M15 5L5 15",
    check: "M4 10.5l4 4 8-9",
    undo: "M7 4L3.5 7.5 7 11M4 7.5h7.5a4.5 4.5 0 0 1 0 9H7",
    trash: "M3.5 5.5h13M8 5.5V3.5h4v2M5 5.5l.8 11h8.4l.8-11M8.5 8.5v5M11.5 8.5v5"
  };

  function setPopupButtonContent(button, iconName, label) {
    var icon = createSvgEl("svg", { viewBox: "0 0 20 20", "aria-hidden": "true" });
    icon.appendChild(createSvgEl("path", { d: POPUP_ICONS[iconName] }));
    button.replaceChildren(icon);
    if (label) {
      var text = document.createElement("span");
      text.textContent = label;
      button.appendChild(text);
    }
  }

  function updateResolveButton(button, isResolved) {
    setPopupButtonContent(button, isResolved ? "undo" : "check", isResolved ? "未解決に戻す" : "解決済みにする");
    button.classList.toggle("is-resolved", isResolved);
  }

  function openCommentPopup(id) {
    var popup = document.getElementById("comment-popup");
    var item = findItemById(id);
    if (!popup || !item || item.type !== "comment") return;
    var state = ensureState();
    if (state.ui.activeCommentId === item.id) return;
    closeCommentPopup();
    state.ui.activeCommentId = item.id;
    state.selection.ids = [item.id];

    var header = document.createElement("div");
    header.className = "comment-popup-header";
    var heading = document.createElement("strong");
    heading.textContent = "コメント";
    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "comment-popup-btn comment-popup-close";
    closeBtn.title = "閉じる";
    closeBtn.setAttribute("aria-label", "閉じる");
    setPopupButtonContent(closeBtn, "close");
    closeBtn.addEventListener("click", closeCommentPopup);
    header.appendChild(heading);
    header.appendChild(closeBtn);

    var titleInput = document.createElement("input");
    titleInput.type = "text";
    titleInput.className = "comment-popup-title";
    titleInput.placeholder = "タイトル";
    titleInput.value = item.data.title || "";
    titleInput.disabled = item.locked;

    var textArea = document.createElement("textarea");
    textArea.className = "comment-popup-text";
    textArea.placeholder = "コメント本文...";
    textArea.rows = 3;
    textArea.value = item.data.text || "";
    textArea.disabled = item.locked;

    var commitFields = function () {
      var target = findItemById(item.id);
      if (!target || target.locked) return;
      if (target.data.title !== titleInput.value || target.data.text !== textArea.value) {
        var beforeJson = snapshotItemsJson();
        target.data.title = titleInput.value;
        target.data.text = textArea.value;
        commitHistory(beforeJson);
        renderAnnotations();
      }
    };
    titleInput.addEventListener("change", commitFields);
    textArea.addEventListener("change", commitFields);
    [titleInput, textArea].forEach(function (field) {
      field.addEventListener("keydown", function (e) {
        if (isSaveKey(e)) commitFields();
        else e.stopPropagation();
      });
    });

    var footer = document.createElement("div");
    footer.className = "comment-popup-footer";

    var resolveBtn = document.createElement("button");
    resolveBtn.type = "button";
    resolveBtn.className = "comment-popup-btn comment-popup-resolve";
    updateResolveButton(resolveBtn, item.data.resolved);
    resolveBtn.disabled = item.locked;
    resolveBtn.addEventListener("click", function () {
      var target = findItemById(item.id);
      if (!target || target.locked) return;
      var beforeJson = snapshotItemsJson();
      target.data.resolved = !target.data.resolved;
      commitHistory(beforeJson);
      updateResolveButton(resolveBtn, target.data.resolved);
      renderAnnotations();
    });

    var delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "comment-popup-btn comment-popup-delete";
    setPopupButtonContent(delBtn, "trash", "削除");
    delBtn.disabled = item.locked;
    delBtn.addEventListener("click", function () {
      commitFields();
      state.selection.ids = [item.id];
      deleteSelected();
      closeCommentPopup();
    });

    footer.appendChild(resolveBtn);
    footer.appendChild(delBtn);
    popup.replaceChildren(header, titleInput, textArea, footer);
    popup.classList.remove("is-hidden");
    commitOpenComment = commitFields;
    positionCommentPopupIfOpen();
    // The pointer press that opened the popup moves focus afterwards, so focus on the next task
    setTimeout(function () {
      if (textArea.isConnected) textArea.focus();
    }, 0);
  }

  function closeCommentPopup() {
    var popup = document.getElementById("comment-popup");
    var state = ensureState();
    var commit = commitOpenComment;
    commitOpenComment = null;
    state.ui.activeCommentId = null;
    if (commit) commit();
    if (popup) {
      popup.classList.add("is-hidden");
      popup.replaceChildren();
    }
  }

  function search(query) {
    var state = ensureState();
    var q = String(query || "").trim().toLowerCase();
    state.search.query = String(query || "");
    var results = [];

    if (q) {
      var nodes = state.tree.nodes || {};
      Object.keys(nodes).forEach(function (nid) {
        var n = nodes[nid];
        if (!n) return;
        var title = String(n.title || "");
        var path = String(n.path || "");
        if (title.toLowerCase().indexOf(q) !== -1 || path.toLowerCase().indexOf(q) !== -1) {
          results.push({
            kind: "node",
            id: n.id,
            type: n.isVirtual ? "section" : "node",
            label: title || path,
            rect: getNodeRect(n.id) || { x: n.x || 0, y: n.y || 0, width: n.width || 280, height: n.height || 84 }
          });
        }
      });

      state.annotations.items.forEach(function (it) {
        var haystack = "";
        if (it.type === "sticky" || it.type === "text" || it.type === "shape") {
          haystack = it.data.text || "";
        } else if (it.type === "comment") {
          haystack = (it.data.title || "") + " " + (it.data.text || "");
        } else if (it.type === "connector") {
          haystack = it.data.label || "";
        } else if (it.type === "frame") {
          haystack = it.data.title || "";
        }
        if (haystack.trim() && haystack.toLowerCase().indexOf(q) !== -1) {
          results.push({
            kind: "annotation",
            id: it.id,
            type: it.type,
            label: haystack.trim(),
            rect: getItemWorldRect(it)
          });
        }
      });
    }

    state.search.results = results;
    state.search.activeIndex = results.length > 0 ? 0 : -1;
    searchHasJumped = false;
    renderSearchResults();
    return results;
  }

  function renderSearchResults() {
    var state = ensureState();
    var countEl = document.getElementById("search-count");
    var listEl = document.getElementById("search-results");
    var results = state.search.results || [];
    var idx = state.search.activeIndex;
    if (countEl) {
      countEl.textContent = results.length > 0 ? ((idx + 1) + "/" + results.length) : "0/0";
    }
    if (!listEl) return;
    var frag = document.createDocumentFragment();
    results.forEach(function (hit, i) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "search-result-item" + (i === idx ? " is-active" : "");
      var text = "[" + hit.type + "] " + hit.label;
      btn.textContent = text.length > 60 ? text.slice(0, 60) + "…" : text;
      btn.addEventListener("click", function () {
        jumpToSearchResult(i);
      });
      frag.appendChild(btn);
    });
    listEl.replaceChildren(frag);
  }

  function jumpToSearchResult(index) {
    var state = ensureState();
    var results = state.search.results || [];
    if (results.length === 0) return;
    var wrapped = ((index % results.length) + results.length) % results.length;
    state.search.activeIndex = wrapped;
    searchHasJumped = true;
    var hit = results[wrapped];
    if (hit.kind === "annotation") {
      selectIds([hit.id]);
    }
    if (StudyMap.canvas && typeof StudyMap.canvas.focusWorldRect === "function") {
      StudyMap.canvas.focusWorldRect(hit.rect, 80);
    }
    renderSearchResults();
  }

  function setSearchButtonActive(isActive) {
    var btn = document.getElementById("btn-toggle-search");
    if (btn) btn.classList.toggle("is-active", isActive);
  }

  function openSearchBar() {
    var state = ensureState();
    var bar = document.getElementById("search-bar");
    var input = document.getElementById("search-input");
    state.ui.searchOpen = true;
    if (bar) bar.classList.remove("is-hidden");
    setSearchButtonActive(true);
    if (input) {
      input.focus();
      input.select();
    }
  }

  function closeSearchBar() {
    var state = ensureState();
    var bar = document.getElementById("search-bar");
    state.ui.searchOpen = false;
    if (bar) bar.classList.add("is-hidden");
    setSearchButtonActive(false);
  }

  function showToast(message) {
    var container = document.getElementById("toast-container");
    if (!container) return;
    var toast = document.createElement("div");
    toast.className = "toast";
    toast.textContent = String(message || "");
    container.appendChild(toast);
    setTimeout(function () {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 2600);
  }

  // === Pointer & Keyboard Interaction ===
  function isEditableTarget(target) {
    if (!target || !target.tagName) return false;
    var tag = target.tagName.toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (target.isContentEditable) return true;
    return false;
  }

  function isUiOverlayTarget(target) {
    if (!target || typeof target.closest !== "function") return false;
    return Boolean(target.closest(
      "#toolbar, #tool-rail, #tool-options-bar, #layer-panel, #frame-panel, #search-bar, " +
      "#minimap, #comment-popup, #autosave-banner, #interact-banner"
    ));
  }

  function screenToWorld(clientX, clientY) {
    if (StudyMap.canvas && typeof StudyMap.canvas.screenToWorld === "function") {
      return StudyMap.canvas.screenToWorld(clientX, clientY);
    }
    return { x: clientX, y: clientY };
  }

  function eraseAtWorldPoint(wx, wy) {
    var state = ensureState();
    var removed = false;
    for (var i = state.annotations.items.length - 1; i >= 0; i--) {
      var item = state.annotations.items[i];
      if (isFreehandHit(item, wx, wy)) {
        detachConnectorsTargeting(item.id);
        state.annotations.items.splice(i, 1);
        state.selection.ids = state.selection.ids.filter(function (id) { return id !== item.id; });
        removed = true;
      }
    }
    if (removed) {
      renderAnnotations();
    }
    return removed;
  }

  // === Connector Editing ===
  function beginConnectorDrag(item, endKeys, world) {
    interaction = {
      kind: "connector-drag",
      itemId: item.id,
      endKeys: endKeys,
      startWorld: world,
      origin: resolveConnectorEndpoints(item),
      moved: false,
      beforeJson: snapshotItemsJson()
    };
  }

  function draggedEndpointPosition(act, endKey, world) {
    return {
      x: act.origin[endKey].x + world.x - act.startWorld.x,
      y: act.origin[endKey].y + world.y - act.startWorld.y
    };
  }

  function getSnapTargetRect(endpoint) {
    if (endpoint.kind === "node") return getNodeRect(endpoint.id);
    return endpoint.kind === "annotation" ? getItemWorldRect(findItemById(endpoint.id)) : null;
  }

  function updateConnectorDrag(act, world) {
    var item = findItemById(act.itemId);
    if (!item) return;
    var scale = ensureState().viewport.scale || 1;
    var distance = Math.hypot(world.x - act.startWorld.x, world.y - act.startWorld.y) * scale;
    if (!act.moved && distance < 3) return;
    act.moved = true;
    act.endKeys.forEach(function (endKey) {
      var pos = draggedEndpointPosition(act, endKey, world);
      item.data[endKey] = normalizeEndpoint({ kind: "point", rx: 0, ry: 0, x: pos.x, y: pos.y });
    });
    renderAnnotations();

    // Outline what a single dragged end would attach to
    clearPreview();
    if (act.endKeys.length === 1) {
      var drop = draggedEndpointPosition(act, act.endKeys[0], world);
      var rect = getSnapTargetRect(findSnapTarget(drop.x, drop.y, item.id));
      if (rect) renderPreviewShape(rect.x, rect.y, rect.width, rect.height, "#2563eb", "transparent", true);
    }
  }

  function finishConnectorDrag(act, world) {
    var item = findItemById(act.itemId);
    if (!item || !act.moved) return;
    act.endKeys.forEach(function (endKey) {
      var pos = draggedEndpointPosition(act, endKey, world);
      item.data[endKey] = normalizeEndpoint(findSnapTarget(pos.x, pos.y, item.id));
    });
    commitHistory(act.beforeJson);
    renderAnnotations();
  }

  function finishCreation(item, shouldEdit) {
    setTool("select");
    if (shouldEdit) startInlineEdit(item.id);
  }

  function handlePointerDown(e) {
    var state = ensureState();
    if (state.mode !== "annotate" || e.button !== 0 || spacePressed) return;
    if (isUiOverlayTarget(e.target)) return;
    if (e.target && e.target.closest && e.target.closest(".ann-inline-textarea, .ann-inline-input")) {
      return;
    }

    var world = screenToWorld(e.clientX, e.clientY);
    var tool = state.tool || "select";

    if (tool === "select") {
      var endpointEl = e.target && e.target.closest ? e.target.closest(".ann-endpoint-handle") : null;
      if (endpointEl) {
        var connector = findItemById(endpointEl.getAttribute("data-connector-id"));
        if (connector && !connector.locked) {
          e.stopPropagation();
          beginConnectorDrag(connector, [endpointEl.getAttribute("data-endpoint")], world);
          return;
        }
      }

      var resizeEl = e.target && e.target.closest ? e.target.closest(".ann-resize-handle[data-resize-id]") : null;
      if (resizeEl) {
        var rId = resizeEl.getAttribute("data-resize-id");
        var rItem = findItemById(rId);
        if (rItem && !rItem.locked) {
          e.stopPropagation();
          var rRect = getItemWorldRect(rItem);
          interaction = {
            kind: "resize",
            itemId: rItem.id,
            startWorld: world,
            origRect: rRect,
            beforeJson: snapshotItemsJson()
          };
          selectIds([rItem.id]);
          return;
        }
      }

      var itemEl = e.target && e.target.closest ? e.target.closest(".ann-item[data-ann-id]") : null;
      if (itemEl) {
        var id = itemEl.getAttribute("data-ann-id");
        var item = findItemById(id);
        if (item) {
          e.stopPropagation();
          if (e.shiftKey) {
            var nextSel = state.selection.ids.slice();
            var idx = nextSel.indexOf(id);
            if (idx === -1) nextSel.push(id);
            else nextSel.splice(idx, 1);
            selectIds(nextSel);
          } else if (state.selection.ids.indexOf(id) === -1) {
            selectIds([id]);
          }

          if (item.type === "comment" && !e.shiftKey) {
            openCommentPopup(item.id);
          } else {
            closeCommentPopup();
          }

          if (!item.locked && item.type === "connector") {
            beginConnectorDrag(item, ["start", "end"], world);
          } else if (!item.locked &&
              !(item.type === "frame" && item.data.nodeIds && item.data.nodeIds.length > 0)) {
            var iRect = getItemWorldRect(item);
            interaction = {
              kind: "move",
              itemId: item.id,
              startWorld: world,
              origWorldX: iRect.x,
              origWorldY: iRect.y,
              moved: false,
              beforeJson: snapshotItemsJson()
            };
          }
          return;
        }
      }

      closeCommentPopup();
      if (!e.shiftKey && state.selection.ids.length > 0) {
        selectIds([]);
      }
      return;
    }

    closeCommentPopup();

    if (tool === "pen" || tool === "highlighter") {
      var isHi = tool === "highlighter";
      interaction = {
        kind: "freehand",
        isHighlighter: isHi,
        color: isHi ? state.toolOptions.highlighterColor : state.toolOptions.penColor,
        strokeWidth: isHi ? state.toolOptions.highlighterWidth : state.toolOptions.penWidth,
        points: [[world.x, world.y]]
      };
      renderPreviewFreehand(interaction.points, interaction.color, interaction.strokeWidth, isHi);
      return;
    }

    if (tool === "eraser") {
      var beforeJson = snapshotItemsJson();
      var hit = eraseAtWorldPoint(world.x, world.y);
      interaction = {
        kind: "eraser",
        beforeJson: beforeJson,
        erasedAny: hit
      };
      return;
    }

    if (tool === "comment") {
      var existingPin = e.target && e.target.closest ? e.target.closest(".ann-comment[data-ann-id]") : null;
      if (existingPin) {
        openCommentPopup(existingPin.getAttribute("data-ann-id"));
        return;
      }
      var pin = createItem({
        type: "comment",
        worldX: world.x - 16,
        worldY: world.y - 16,
        data: { title: "", text: "", resolved: false, color: "#f59e0b" }
      });
      finishCreation(pin, false);
      openCommentPopup(pin.id);
      return;
    }

    if (tool === "connector") {
      var startEp = findSnapTarget(world.x, world.y, null);
      interaction = {
        kind: "connector",
        startWorld: world,
        startEp: startEp,
        endEp: { kind: "point", id: null, rx: 0, ry: 0, x: world.x, y: world.y }
      };
      renderPreviewConnector(world, world, state.toolOptions.connectorStyle, "#2563eb");
      return;
    }

    if (tool === "sticky" || tool === "text" || tool === "shape" || tool === "frame") {
      interaction = {
        kind: "box-create",
        tool: tool,
        startWorld: world,
        currWorld: world
      };
    }
  }

  function handlePointerMove(e) {
    if (!interaction) return;
    var state = ensureState();
    var world = screenToWorld(e.clientX, e.clientY);

    if (interaction.kind === "move") {
      var dx = world.x - interaction.startWorld.x;
      var dy = world.y - interaction.startWorld.y;
      if (!interaction.moved && Math.hypot(dx, dy) < 2) return;
      interaction.moved = true;
      var item = findItemById(interaction.itemId);
      if (!item) return;
      var targetX = interaction.origWorldX + dx;
      var targetY = interaction.origWorldY + dy;
      var anchorRect = item.anchorNodeId ? getNodeRect(item.anchorNodeId) : null;
      item.dx = targetX - (anchorRect ? anchorRect.x : 0);
      item.dy = targetY - (anchorRect ? anchorRect.y : 0);
      renderAnnotations();
      return;
    }

    if (interaction.kind === "connector-drag") {
      updateConnectorDrag(interaction, world);
      return;
    }

    if (interaction.kind === "resize") {
      var rItem = findItemById(interaction.itemId);
      if (!rItem) return;
      var rdx = world.x - interaction.startWorld.x;
      var rdy = world.y - interaction.startWorld.y;
      rItem.width = Math.max(rItem.type === "frame" ? 140 : 60, Math.round(interaction.origRect.width + rdx));
      rItem.height = Math.max(rItem.type === "frame" ? 100 : 36, Math.round(interaction.origRect.height + rdy));
      renderAnnotations();
      return;
    }

    if (interaction.kind === "freehand") {
      var pts = interaction.points;
      var last = pts[pts.length - 1];
      if (!last || Math.hypot(world.x - last[0], world.y - last[1]) >= 2) {
        pts.push([world.x, world.y]);
        renderPreviewFreehand(pts, interaction.color, interaction.strokeWidth, interaction.isHighlighter);
      }
      return;
    }

    if (interaction.kind === "eraser") {
      if (eraseAtWorldPoint(world.x, world.y)) {
        interaction.erasedAny = true;
      }
      return;
    }

    if (interaction.kind === "connector") {
      var endEp = findSnapTarget(world.x, world.y, null);
      interaction.endEp = endEp;
      renderPreviewConnector(interaction.startWorld, world, state.toolOptions.connectorStyle, "#2563eb");
      return;
    }

    if (interaction.kind === "box-create") {
      interaction.currWorld = world;
      var bx = Math.min(interaction.startWorld.x, world.x);
      var by = Math.min(interaction.startWorld.y, world.y);
      var bw = Math.abs(world.x - interaction.startWorld.x);
      var bh = Math.abs(world.y - interaction.startWorld.y);
      var opts = state.toolOptions;
      if (interaction.tool === "frame") {
        renderPreviewShape(bx, by, bw, bh, opts.frameColor, "rgba(100,116,139,0.08)", true);
      } else if (interaction.tool === "sticky") {
        renderPreviewShape(bx, by, bw, bh, "#ca8a04", opts.stickyColor, false);
      } else if (interaction.tool === "shape") {
        renderPreviewShape(bx, by, bw, bh, opts.shapeStroke, opts.shapeFill, false);
      } else {
        renderPreviewShape(bx, by, bw, bh, "#2563eb", "transparent", true);
      }
    }
  }

  function handlePointerUp(e) {
    if (!interaction) return;
    var act = interaction;
    interaction = null;
    clearPreview();

    var state = ensureState();
    var world = screenToWorld(e.clientX, e.clientY);

    if (act.kind === "move") {
      var movedItem = findItemById(act.itemId);
      if (movedItem && act.moved) {
        var currRect = getItemWorldRect(movedItem);
        applyWorldPositionToAnchoredItem(movedItem, currRect.x, currRect.y);
        commitHistory(act.beforeJson);
        renderAnnotations();
      }
      return;
    }

    if (act.kind === "connector-drag") {
      finishConnectorDrag(act, world);
      return;
    }

    if (act.kind === "resize") {
      commitHistory(act.beforeJson);
      renderAnnotations();
      return;
    }

    if (act.kind === "freehand") {
      var pts = act.points;
      if (pts.length === 1) {
        pts.push([pts[0][0] + 0.5, pts[0][1] + 0.5]);
      }
      var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (var i = 0; i < pts.length; i++) {
        if (pts[i][0] < minX) minX = pts[i][0];
        if (pts[i][1] < minY) minY = pts[i][1];
        if (pts[i][0] > maxX) maxX = pts[i][0];
        if (pts[i][1] > maxY) maxY = pts[i][1];
      }
      var relPts = pts.map(function (p) {
        return [Math.round((p[0] - minX) * 100) / 100, Math.round((p[1] - minY) * 100) / 100];
      });
      createItem({
        type: "freehand",
        worldX: minX,
        worldY: minY,
        width: Math.max(8, Math.round(maxX - minX)),
        height: Math.max(8, Math.round(maxY - minY)),
        data: {
          points: relPts,
          color: act.color,
          strokeWidth: act.strokeWidth,
          isHighlighter: act.isHighlighter,
          opacity: act.isHighlighter ? 0.38 : 1
        }
      });
      return;
    }

    if (act.kind === "eraser") {
      if (act.erasedAny) {
        commitHistory(act.beforeJson);
        renderAnnotations();
      }
      return;
    }

    if (act.kind === "connector") {
      if (Math.hypot(world.x - act.startWorld.x, world.y - act.startWorld.y) < 6) {
        return;
      }
      var endEp = findSnapTarget(world.x, world.y, null);
      var connector = createItem({
        type: "connector",
        data: {
          style: state.toolOptions.connectorStyle,
          color: "#2563eb",
          strokeWidth: 2.5,
          arrowEnd: true,
          label: "",
          start: act.startEp,
          end: endEp
        }
      });
      finishCreation(connector, false);
      return;
    }

    if (act.kind === "box-create") {
      var dragW = Math.abs(world.x - act.startWorld.x);
      var dragH = Math.abs(world.y - act.startWorld.y);
      var isClick = dragW < 14 && dragH < 14;
      var created = null;
      var x = isClick ? act.startWorld.x : Math.min(act.startWorld.x, world.x);
      var y = isClick ? act.startWorld.y : Math.min(act.startWorld.y, world.y);

      if (act.tool === "sticky") {
        created = createItem({
          type: "sticky",
          worldX: x,
          worldY: y,
          width: isClick ? 220 : Math.max(100, Math.round(dragW)),
          height: isClick ? 140 : Math.max(80, Math.round(dragH)),
          data: { text: "", color: state.toolOptions.stickyColor, fontSize: state.toolOptions.fontSize }
        });
      } else if (act.tool === "text") {
        created = createItem({
          type: "text",
          worldX: x,
          worldY: y,
          width: isClick ? 200 : Math.max(100, Math.round(dragW)),
          height: isClick ? 48 : Math.max(36, Math.round(dragH)),
          data: { text: "", color: "#0f172a", fontSize: state.toolOptions.fontSize }
        });
      } else if (act.tool === "shape") {
        created = createItem({
          type: "shape",
          worldX: x,
          worldY: y,
          width: isClick ? 180 : Math.max(60, Math.round(dragW)),
          height: isClick ? 110 : Math.max(48, Math.round(dragH)),
          data: {
            shapeType: state.toolOptions.shapeType,
            strokeColor: state.toolOptions.shapeStroke,
            fillColor: state.toolOptions.shapeFill,
            strokeWidth: 2,
            text: ""
          }
        });
      } else if (act.tool === "frame") {
        var fw = isClick ? 360 : Math.max(140, Math.round(dragW));
        var fh = isClick ? 240 : Math.max(100, Math.round(dragH));
        var capturedIds = [];
        if (!isClick) {
          var nodes = state.tree.nodes || {};
          Object.keys(nodes).forEach(function (nid) {
            var nr = getNodeRect(nid);
            if (!nr) return;
            var ncx = nr.x + nr.width / 2;
            var ncy = nr.y + nr.height / 2;
            var centerInside = ncx >= x && ncx <= x + fw && ncy >= y && ncy <= y + fh;
            var fullyInside = nr.x >= x && nr.x + nr.width <= x + fw &&
              nr.y >= y && nr.y + nr.height <= y + fh;
            if (centerInside || fullyInside) {
              capturedIds.push(nid);
            }
          });
          capturedIds.sort();
        }
        created = createItem({
          type: "frame",
          worldX: x,
          worldY: y,
          width: fw,
          height: fh,
          data: {
            title: "Frame",
            nodeIds: capturedIds,
            padding: 40,
            color: state.toolOptions.frameColor
          }
        });
      }
      if (created) finishCreation(created, true);
    }
  }

  function handleDoubleClick(e) {
    var itemEl = e.target && e.target.closest ? e.target.closest(".ann-item[data-ann-id]") : null;
    if (!itemEl) return;
    var state = ensureState();
    if (state.mode !== "annotate") return;
    e.stopPropagation();
    e.preventDefault();
    var id = itemEl.getAttribute("data-ann-id");
    var item = findItemById(id);
    if (!item || item.locked) return;
    if (item.type === "comment") {
      openCommentPopup(item.id);
    } else {
      startInlineEdit(item.id);
    }
  }

  function handleEscapeCapture(e) {
    if (e.key !== "Escape" || isImeKey(e)) return;
    var state = ensureState();
    if (state.selection.editingId) {
      e.preventDefault();
      e.stopPropagation();
      finishInlineEdit(state.selection.editingId, inlineEditOriginal, true);
      return;
    }
    if (interaction) {
      e.preventDefault();
      e.stopPropagation();
      var cancelled = interaction;
      interaction = null;
      clearPreview();
      // Drags edit items live, so cancelling has to put the original positions back
      if (["move", "resize", "connector-drag"].indexOf(cancelled.kind) !== -1) {
        applyItemsSnapshot(cancelled.beforeJson);
      }
      renderAnnotations();
      return;
    }
    if (state.ui.activeCommentId) {
      e.preventDefault();
      e.stopPropagation();
      closeCommentPopup();
      return;
    }
    if (state.ui.searchOpen) {
      e.preventDefault();
      e.stopPropagation();
      closeSearchBar();
    }
  }

  function handleKeyDown(e) {
    var state = ensureState();
    var ctrl = e.ctrlKey || e.metaKey;
    var lowerKey = (e.key || "").toLowerCase();

    if (ctrl && lowerKey === "f") {
      if (!e.defaultPrevented) {
        e.preventDefault();
        openSearchBar();
      }
      return;
    }

    if (e.defaultPrevented || isEditableTarget(e.target)) return;

    if (ctrl && !e.shiftKey && lowerKey === "z") {
      e.preventDefault();
      undo();
      return;
    }
    if ((ctrl && lowerKey === "y") || (ctrl && e.shiftKey && lowerKey === "z")) {
      e.preventDefault();
      redo();
      return;
    }

    if ((e.key === "Delete" || e.key === "Backspace") && state.mode === "annotate") {
      if (state.selection.ids.length > 0) {
        e.preventDefault();
        deleteSelected();
      }
    }
  }

  // === DOM Wiring & Initialization ===
  function wireControls() {
    var viewport = document.getElementById("canvas-viewport");
    if (viewport) {
      viewport.addEventListener("pointerdown", handlePointerDown);
      viewport.addEventListener("dblclick", handleDoubleClick, true);
    }
    global.addEventListener("pointermove", handlePointerMove);
    global.addEventListener("pointerup", handlePointerUp);
    global.addEventListener("pointercancel", handlePointerUp);
    global.addEventListener("keydown", function (e) {
      if (e.code === "Space" && !isEditableTarget(e.target)) {
        spacePressed = true;
      }
    }, true);
    global.addEventListener("keyup", function (e) {
      if (e.code === "Space") {
        spacePressed = false;
      }
    }, true);
    global.addEventListener("blur", function () {
      spacePressed = false;
    });
    global.addEventListener("keydown", handleEscapeCapture, true);
    global.addEventListener("keydown", handleKeyDown, false);

    var bindClick = function (id, fn) {
      var el = document.getElementById(id);
      if (el) el.addEventListener("click", fn);
    };

    bindClick("btn-undo", undo);
    bindClick("btn-redo", redo);
    // Panel and search toggle buttons are wired once in core_canvas.js
    bindClick("search-next", function () {
      jumpToSearchResult(ensureState().search.activeIndex + 1);
    });
    bindClick("search-prev", function () {
      jumpToSearchResult(ensureState().search.activeIndex - 1);
    });

    var searchInput = document.getElementById("search-input");
    if (searchInput) {
      searchInput.addEventListener("input", function () {
        search(searchInput.value);
      });
      searchInput.addEventListener("keydown", function (e) {
        if (isImeKey(e)) return;
        if (e.key === "Enter") {
          e.preventDefault();
          var delta = e.shiftKey ? -1 : 1;
          var s = ensureState().search;
          if (s.results.length > 0) {
            if (!searchHasJumped && delta === 1) {
              jumpToSearchResult(Math.max(0, s.activeIndex));
            } else {
              jumpToSearchResult(s.activeIndex + delta);
            }
          }
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeSearchBar();
        }
      });
    }

    var bindOption = function (id, handler) {
      var el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("input", function () { handler(el.value, false); });
      el.addEventListener("change", function () { handler(el.value, true); });
    };

    bindOption("opt-sticky-color", function (val, commit) {
      ensureState().toolOptions.stickyColor = val;
      applyOptionToSelected(["sticky"], "color", val, commit);
    });
    bindOption("opt-font-size", function (val, commit) {
      var fs = clamp(numOr(val, 15), 10, 72);
      ensureState().toolOptions.fontSize = fs;
      applyOptionToSelected(["sticky", "text"], "fontSize", fs, commit);
    });
    bindOption("opt-pen-color", function (val, commit) {
      var st = ensureState();
      if (st.tool === "highlighter") st.toolOptions.highlighterColor = val;
      else st.toolOptions.penColor = val;
      applyOptionToSelected(["freehand", "text"], "color", val, commit);
    });
    bindOption("opt-pen-width", function (val, commit) {
      var st = ensureState();
      var pw = clamp(numOr(val, 3), 1, 60);
      if (st.tool === "highlighter") st.toolOptions.highlighterWidth = pw;
      else st.toolOptions.penWidth = pw;
      applyOptionToSelected(["freehand"], "strokeWidth", pw, commit);
    });
    bindOption("opt-shape-type", function (val, commit) {
      ensureState().toolOptions.shapeType = val;
      applyOptionToSelected(["shape"], "shapeType", val, commit);
    });
    bindOption("opt-shape-stroke", function (val, commit) {
      ensureState().toolOptions.shapeStroke = val;
      applyOptionToSelected(["shape"], "strokeColor", val, commit);
    });
    bindOption("opt-shape-fill", function (val, commit) {
      ensureState().toolOptions.shapeFill = val;
      applyOptionToSelected(["shape"], "fillColor", val, commit);
    });
    bindOption("opt-connector-style", function (val, commit) {
      ensureState().toolOptions.connectorStyle = val;
      applyOptionToSelected(["connector"], "style", val, commit);
    });
    bindOption("opt-frame-color", function (val, commit) {
      ensureState().toolOptions.frameColor = val;
      applyOptionToSelected(["frame"], "color", val, commit);
    });

    if (StudyMap.bus && typeof StudyMap.bus.on === "function") {
      StudyMap.bus.on("layout:updated", function () {
        renderAnnotations();
      });
      StudyMap.bus.on("viewport:changed", function () {
        positionCommentPopupIfOpen();
      });
      StudyMap.bus.on("mode:change", function (payload) {
        var mode = payload && payload.mode ? payload.mode : ensureState().mode;
        if (mode !== "annotate") {
          interaction = null;
          clearPreview();
          if (ensureState().selection.editingId) {
            finishInlineEdit(ensureState().selection.editingId, inlineEditOriginal, true);
          }
          closeCommentPopup();
        }
        syncToolOptionInputs();
      });
      StudyMap.bus.on("tool:change", function () {
        syncToolOptionInputs();
      });
      StudyMap.bus.on("search:open", openSearchBar);
      StudyMap.bus.on("escape:pressed", function () {
        var st = ensureState();
        if (st.ui.activeCommentId) closeCommentPopup();
        if (st.ui.searchOpen) closeSearchBar();
        if (st.selection.ids.length > 0) selectIds([]);
      });
    }
  }

  function init() {
    ensureState();
    loadInitialEmbeddedAnnotations();
    if (!initialized) {
      initialized = true;
      wireControls();
    }
    syncToolOptionInputs();
    renderAnnotations();
  }

  // === Export ===
  StudyMap.annotations = {
    init: init,
    setTool: setTool,
    createItem: createItem,
    updateItem: updateItem,
    deleteSelected: deleteSelected,
    selectIds: selectIds,
    toggleLock: toggleLock,
    toggleVisible: toggleVisible,
    bringToFront: bringToFront,
    sendToBack: sendToBack,
    undo: undo,
    redo: redo,
    getItemWorldRect: getItemWorldRect,
    resolveConnectorEndpoints: resolveConnectorEndpoints,
    renderAnnotations: renderAnnotations,
    search: search,
    openSearch: openSearchBar,
    closeSearch: closeSearchBar,
    jumpToSearchResult: jumpToSearchResult,
    openCommentPopup: openCommentPopup,
    closeCommentPopup: closeCommentPopup,
    showToast: showToast,
    normalizeItem: normalizeItem
  };
})(window);
