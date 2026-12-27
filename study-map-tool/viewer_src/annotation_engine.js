(function (global) {
  "use strict";

  // === Namespace & Constants ===
  var StudyMap = global.StudyMap = global.StudyMap || {};
  var SVG_NS = "http://www.w3.org/2000/svg";
  var VALID_TOOLS = [
    "select", "sticky", "text", "pen", "highlighter",
    "eraser", "shape", "connector"
  ];
  var VALID_TYPES = [
    "sticky", "text", "freehand", "shape", "connector", "image"
  ];
  var DEFAULT_TOOL_OPTIONS = {
    stickyColor: "#fef08a",
    fontSize: 15,
    penPresets: [
      { color: "#e36e69", width: 3 },
      { color: "#445ba5", width: 3 },
      { color: "#3b7234", width: 3 },
      { color: "#1a1a1a", width: 2 },
      { color: "#a37f2c", width: 6 }
    ],
    penPreset: 0,
    highlighterPresets: [
      { color: "#f4dc67", width: 18 },
      { color: "#6fc369", width: 18 },
      { color: "#7b9deb", width: 18 },
      { color: "#e36e69", width: 18 },
      { color: "#8f81e6", width: 18 }
    ],
    highlighterPreset: 0,
    shapeType: "rect",
    shapeStroke: "#2563eb",
    shapeFill: "#eff6ff",
    connectorKind: "arrow",
    connectorColor: "#2563eb",
    connectorWidth: 2.5,
    connectorDash: "solid",
    customColors: []
  };
  // A list holds every usable value, a pair the smallest and the largest number
  var TOOL_OPTION_CHOICES = {
    fontSize: { min: 10, max: 72 },
    penPreset: [0, 1, 2, 3, 4],
    highlighterPreset: [0, 1, 2, 3, 4],
    shapeType: ["rect", "rounded", "circle", "diamond", "star", "triangle", "callout", "arrow"],
    connectorKind: ["line", "arrow", "elbow", "block"],
    connectorWidth: { min: 1, max: 20 },
    connectorDash: ["solid", "dashed", "dotted"]
  };
  var LINE_STYLES = ["straight", "elbow", "bezier"];
  var COLOR_RE = /^#[0-9a-f]{6}$/i;
  // On-screen distances. A click never moves an item, however far the map is zoomed out
  var DRAG_THRESHOLD = 3;
  // This near to the line without it, a middle point is put on that line
  var BEND_SNAP = 6;
  // This near to a right angle, an image is turned to it. A photo that is only a little askew can still be put right
  var ROTATE_SNAP = 4;
  // Shorter legs have no room for the dot that bends them
  var MIN_BENDABLE_LEG = 44;
  // The shorter side of an image, in map pixels. No note is smaller than this
  var MIN_IMAGE_SIDE = 12;
  // Width of the outline of a block arrow
  var BLOCK_OUTLINE = 2;

  var initialized = false;
  var interaction = null;
  var inlineEditOriginal = null;
  var optionBeforeJson = null;
  var spacePressed = false;
  // The drawn lines and the dots on them, kept from the last rendering to be fitted to the zoom
  var lineViews = [];
  var midHandles = [];

  // === State Initialization & Normalization ===
  function ensureState() {
    var state = StudyMap.state = StudyMap.state || {};
    state.mode = state.mode || "nav";
    state.tool = state.tool || "select";
    state.toolOptions = Object.assign({}, DEFAULT_TOOL_OPTIONS, state.toolOptions || {});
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
      searchOpen: false,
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

  function isUsableStep(step) {
    return Boolean(step) && Number.isFinite(step.t) && Number.isFinite(step.d);
  }

  function normalizeBends(raw) {
    return (Array.isArray(raw) ? raw : []).filter(function (bend) {
      return bend && Number.isFinite(bend.t) && Number.isFinite(bend.dx) && Number.isFinite(bend.dy);
    }).map(function (bend) {
      return { t: clamp(bend.t, 0, 1), dx: bend.dx, dy: bend.dy };
    });
  }

  function normalizeElbow(raw) {
    if (!raw || (raw.first !== "x" && raw.first !== "y")) return null;
    if (!Array.isArray(raw.at) || !raw.at.every(isUsableStep)) return null;
    return {
      first: raw.first,
      at: raw.at.map(function (step) {
        return { t: clamp(step.t, 0, 1), d: step.d };
      })
    };
  }

  // The colour and the width that the pen or the highlighter draws with
  function getPenLook(isHighlighter) {
    var opts = ensureState().toolOptions;
    return isHighlighter ? opts.highlighterPresets[opts.highlighterPreset] : opts.penPresets[opts.penPreset];
  }

  function normalizeItem(raw, fallbackZ) {
    var state = ensureState();
    var opts = state.toolOptions;
    var src = raw && typeof raw === "object" ? raw : {};
    var type = VALID_TYPES.indexOf(src.type) !== -1 ? src.type : "sticky";
    var data = src.data && typeof src.data === "object" ? cloneJson(src.data) : {};
    var defaultW = type === "sticky" ? 220 :
      type === "text" ? 200 :
      type === "shape" ? 180 : 120;
    var defaultH = type === "sticky" ? 140 :
      type === "text" ? 48 :
      type === "shape" ? 110 : 60;

    var normalized = {
      id: (typeof src.id === "string" && src.id) ? src.id : generateId(),
      type: type,
      zIndex: numOr(src.zIndex, numOr(fallbackZ, 1)),
      locked: Boolean(src.locked),
      visible: src.visible === undefined ? true : Boolean(src.visible),
      anchorNodeId: type === "connector"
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
      var penLook = getPenLook(isHi);
      normalized.data = {
        points: pts,
        color: typeof data.color === "string" ? data.color : penLook.color,
        strokeWidth: clamp(numOr(data.strokeWidth, penLook.width), 1, 60),
        isHighlighter: isHi,
        opacity: clamp(numOr(data.opacity, isHi ? 0.38 : 1), 0.05, 1)
      };
    } else if (type === "shape") {
      normalized.data = {
        shapeType: TOOL_OPTION_CHOICES.shapeType.indexOf(data.shapeType) !== -1 ? data.shapeType : opts.shapeType,
        strokeColor: typeof data.strokeColor === "string" ? data.strokeColor : opts.shapeStroke,
        fillColor: typeof data.fillColor === "string" ? data.fillColor : opts.shapeFill,
        strokeWidth: clamp(numOr(data.strokeWidth, 2), 1, 20),
        text: typeof data.text === "string" ? data.text : ""
      };
    } else if (type === "image") {
      normalized.data = {
        imageId: typeof data.imageId === "string" ? data.imageId : "",
        rotation: StudyMap.rotation.normalize(numOr(data.rotation, 0))
      };
    } else if (type === "connector") {
      normalized.data = {
        style: LINE_STYLES.indexOf(data.style) !== -1 ? data.style : "bezier",
        dash: TOOL_OPTION_CHOICES.connectorDash.indexOf(data.dash) !== -1 ? data.dash : "solid",
        color: typeof data.color === "string" ? data.color : "#2563eb",
        strokeWidth: clamp(numOr(data.strokeWidth, 2.5), 1, 20),
        arrowEnd: data.arrowEnd === undefined ? true : Boolean(data.arrowEnd),
        isBlock: Boolean(data.isBlock),
        label: typeof data.label === "string" ? data.label : "",
        start: normalizeEndpoint(data.start),
        end: normalizeEndpoint(data.end),
        bends: normalizeBends(data.bends),
        elbow: normalizeElbow(data.elbow)
      };
    }

    return normalized;
  }

  // Frames and comments were removed. A frame kept in an older file is left out here, because
  // normalizeItem would turn it into an empty sticky note. A comment becomes a sticky note with its writing.
  function normalizeSavedItems(rawItems) {
    return rawItems.filter(function (it) {
      return !it || it.type !== "frame";
    }).map(function (it, idx) {
      return normalizeItem(it && it.type === "comment" ? commentToSticky(it) : it, idx + 1);
    });
  }

  function commentToSticky(comment) {
    var data = comment.data || {};
    return Object.assign({}, comment, {
      type: "sticky",
      width: undefined,
      height: undefined,
      data: { text: [data.title, data.text].filter(Boolean).join("\n") }
    });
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
        state.annotations.items = normalizeSavedItems(parsed.items);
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
    state.annotations.updatedAt = new Date().toISOString();
    state.ui.dirty = true;
    renderAnnotations();
    emitBus("annotations:changed", { items: state.annotations.items });
  }

  function undo() {
    finishOptionChange();
    var state = ensureState();
    if (state.history.undoStack.length === 0) return false;
    var currentJson = snapshotItemsJson();
    var prevJson = state.history.undoStack.pop();
    state.history.redoStack.push(currentJson);
    applyItemsSnapshot(prevJson);
    return true;
  }

  function redo() {
    finishOptionChange();
    var state = ensureState();
    if (state.history.redoStack.length === 0) return false;
    var currentJson = snapshotItemsJson();
    var nextJson = state.history.redoStack.pop();
    state.history.undoStack.push(currentJson);
    applyItemsSnapshot(nextJson);
    return true;
  }

  // === Geometry, Anchors & Connectors ===
  function getScale() {
    return ensureState().viewport.scale || 1;
  }

  function getScreenDistance(from, to) {
    return Math.hypot(to.x - from.x, to.y - from.y) * getScale();
  }

  // A CSS length that looks the same at every zoom level
  function screenPx(px) {
    return "calc(" + px + "px * var(--inverse-scale, 1))";
  }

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
        var place = StudyMap.rotation.toMap({
          x: ar.x + normalized.rx * ar.width,
          y: ar.y + normalized.ry * ar.height
        }, ar);
        return {
          x: place.x,
          y: place.y,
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
    if (item.type === "connector") {
      var eps = resolveConnectorEndpoints(item, visitedIds || {});
      var shape = StudyMap.lineShape.measure(eps.start, eps.end, item.data);
      return {
        x: shape.minX,
        y: shape.minY,
        width: Math.max(1, shape.maxX - shape.minX),
        height: Math.max(1, shape.maxY - shape.minY)
      };
    }

    var anchorRect = item.anchorNodeId ? getNodeRect(item.anchorNodeId) : null;
    var baseX = anchorRect ? anchorRect.x : 0;
    var baseY = anchorRect ? anchorRect.y : 0;
    return {
      x: baseX + numOr(item.dx, 0),
      y: baseY + numOr(item.dy, 0),
      width: numOr(item.width, 100),
      height: numOr(item.height, 60),
      rotation: item.type === "image" ? item.data.rotation : 0
    };
  }

  function getItemWorldRect(item) {
    return getItemWorldRectInternal(item, {});
  }

  // A turned image takes another space on the map than its upright rectangle
  function getItemBounds(item) {
    return StudyMap.rotation.getBounds(getItemWorldRect(item));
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
    if (!item || item.type === "connector") return;
    var cx = worldX + numOr(item.width, 0) / 2;
    var cy = worldY + numOr(item.height, 0) / 2;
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
      if (!it.visible || it.id === excludeItemId || it.type === "connector") {
        continue;
      }
      var ar = getItemWorldRect(it);
      var upright = StudyMap.rotation.toUpright({ x: wx, y: wy }, ar);
      if (upright.x >= ar.x - padAnn && upright.x <= ar.x + ar.width + padAnn &&
          upright.y >= ar.y - padAnn && upright.y <= ar.y + ar.height + padAnn) {
        return {
          kind: "annotation",
          id: it.id,
          rx: clamp((upright.x - ar.x) / Math.max(1, ar.width), 0, 1),
          ry: clamp((upright.y - ar.y) / Math.max(1, ar.height), 0, 1),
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

    if (item.type !== "connector") {
      if (src.worldX !== undefined && src.worldY !== undefined &&
          src.anchorNodeId === undefined && src.dx === undefined && src.dy === undefined) {
        applyWorldPositionToAnchoredItem(item, numOr(src.worldX, 0), numOr(src.worldY, 0));
      } else if (src.anchorNodeId === undefined && src.dx === undefined && src.dy === undefined) {
        var centerWorld = getViewportCenterWorld();
        applyWorldPositionToAnchoredItem(item, centerWorld.x - item.width / 2, centerWorld.y - item.height / 2);
      }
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
    finishOptionChange();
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
    emitBus("tool:change", { tool: nextTool });
  }

  // Shown at once, but only finishOptionChange makes it a step to undo: a slider is moved in many steps
  function applyOptionToSelected(typeFilter, dataKey, value) {
    var state = ensureState();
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
  }

  // Runs when a setting is let go and before every press. The browser reports a typed number or a chosen
  // colour only after a press on the map, which may have selected another note by then.
  function finishOptionChange() {
    if (!optionBeforeJson) return;
    var beforeJson = optionBeforeJson;
    optionBeforeJson = null;
    commitHistory(beforeJson);
  }

  // === Rendering: Items & Preview ===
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
        item.type !== "shape" && item.type !== "connector") {
      return;
    }
    var state = ensureState();
    state.selection.ids = [item.id];
    state.selection.editingId = item.id;
    inlineEditOriginal = item.type === "connector"
      ? (item.data.label || "")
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
      var field = item.type === "connector" ? "label" : "text";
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
    handle.style.cursor = StudyMap.rotation.getResizeCursor(item.data.rotation || 0);
    container.appendChild(handle);
  }

  function appendRotateHandle(container, item) {
    var handle = document.createElement("div");
    handle.className = "ann-rotate-handle";
    handle.setAttribute("data-rotate-id", item.id);
    handle.title = "ドラッグで回転（Shift で 15° ずつ）";
    var icon = createSvgEl("svg", { viewBox: "0 0 16 16" });
    icon.appendChild(createSvgEl("path", { d: "M13.5 8a5.5 5.5 0 1 1-1.8-4.1M12.2 1v3.2H9" }));
    handle.appendChild(icon);
    container.appendChild(handle);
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
      body.className = "ann-sticky-body" + (StudyMap.palette.isDark(item.data.color) ? " is-on-dark" : "");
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

    var outline = StudyMap.shapeOutline.measure(item.data.shapeType, w, h, sw);
    svg.appendChild(createSvgEl("path", {
      d: outline.path,
      fill: item.data.fillColor,
      stroke: item.data.strokeColor,
      "stroke-width": sw,
      "stroke-linejoin": "round"
    }));
    el.appendChild(svg);

    var body = document.createElement("div");
    body.className = "ann-shape-text" + (StudyMap.palette.isDark(item.data.fillColor) ? " is-on-dark" : "");
    body.style.left = outline.text.x + "px";
    body.style.top = outline.text.y + "px";
    body.style.width = outline.text.width + "px";
    body.style.height = outline.text.height + "px";
    if (isEditing) {
      var ta = document.createElement("textarea");
      ta.className = "ann-inline-textarea";
      ta.value = item.data.text || "";
      attachInlineEditorHandlers(ta, item);
      body.appendChild(ta);
    } else {
      body.textContent = item.data.text || "";
    }
    el.appendChild(body);
    if (isSelected && !item.locked) appendResizeHandle(el, item);
    return el;
  }

  function renderImageElement(item, isSelected) {
    var rect = getItemWorldRect(item);
    var picture = StudyMap.imageView.getElement(item);
    var el = document.createElement("div");
    el.className = "ann-item ann-image" +
      (isSelected ? " is-selected" : "") +
      (item.locked ? " is-locked" : "") +
      (picture ? "" : " is-missing");
    el.setAttribute("data-ann-id", item.id);
    el.setAttribute("data-ann-type", "image");
    el.style.left = rect.x + "px";
    el.style.top = rect.y + "px";
    el.style.width = rect.width + "px";
    el.style.height = rect.height + "px";
    el.style.zIndex = String(item.zIndex);
    el.style.transform = "rotate(" + rect.rotation + "deg)";
    if (picture) el.appendChild(picture);
    else el.textContent = "画像がありません";
    if (isSelected && !item.locked) {
      appendResizeHandle(el, item);
      appendRotateHandle(el, item);
    }
    return el;
  }

  // === Rendering: Lines ===
  // On-screen sizes of a line, for its body and its arrowhead
  function getLineSizes(data) {
    if (data.isBlock) {
      var body = data.strokeWidth * 3 + 6;
      return { body: body, headLength: body * 1.3, headHalf: body };
    }
    return {
      body: data.strokeWidth,
      headLength: data.arrowEnd ? data.strokeWidth * 1.8 + 11.25 : 0,
      headHalf: data.strokeWidth * 0.8 + 5
    };
  }

  // On-screen distance from the middle of a line to the outermost edge of its body or its head
  function getLineReach(item) {
    var sizes = getLineSizes(item.data);
    return sizes.headLength ? sizes.headHalf : sizes.body / 2;
  }

  // The round ends of the stroke make every dash longer by its width
  function getDashes(data) {
    if (data.isBlock || data.dash === "solid") return "";
    var width = data.strokeWidth;
    return data.dash === "dotted"
      ? screenPx(0) + " " + screenPx(width * 2 + 1)
      : screenPx(width * 2.5) + " " + screenPx(width * 3);
  }

  function createLineView(item, isSelected, isEditing) {
    var data = item.data;
    var eps = resolveConnectorEndpoints(item);
    var shape = StudyMap.lineShape.measure(eps.start, eps.end, data);
    var pad = 40;
    var ox = shape.minX - pad;
    var oy = shape.minY - pad;
    var w = Math.max(20, (shape.maxX - shape.minX) + pad * 2);
    var h = Math.max(20, (shape.maxY - shape.minY) + pad * 2);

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

    var sizes = getLineSizes(data);
    var lineCursor = item.locked ? "pointer" : "move";
    var hitPath = createSvgEl("path", {
      class: "ann-connector-hit",
      d: StudyMap.lineShape.toPath(shape.legs, ox, oy),
      fill: "none",
      stroke: "transparent",
      "stroke-linejoin": "round"
    });
    hitPath.style.strokeWidth = screenPx(Math.max(16, sizes.body + 8));
    hitPath.style.pointerEvents = "stroke";
    hitPath.style.cursor = lineCursor;

    var visPath = createSvgEl("path", {
      class: "ann-connector-line",
      fill: "none",
      stroke: data.color,
      "stroke-linecap": data.isBlock ? "butt" : "round",
      "stroke-linejoin": "round"
    });
    visPath.style.strokeWidth = screenPx(sizes.body);
    visPath.style.strokeDasharray = getDashes(data);
    visPath.style.pointerEvents = "stroke";
    visPath.style.cursor = lineCursor;

    svg.appendChild(hitPath);
    svg.appendChild(visPath);
    el.appendChild(svg);

    var view = { el: el, data: data, shape: shape, ox: ox, oy: oy, line: visPath, head: null, inside: null };
    if (sizes.headLength) {
      // Its tip is at 0, 0 and it is as large as on the screen
      view.head = createSvgEl("path", {
        class: "ann-connector-head",
        d: "M 0 0 L " + -sizes.headLength + " " + -sizes.headHalf + " L " + -sizes.headLength + " " + sizes.headHalf + " Z",
        fill: data.isBlock ? "#ffffff" : data.color
      });
      view.head.style.pointerEvents = "none";
      svg.appendChild(view.head);
    }
    if (data.isBlock) {
      view.head.setAttribute("stroke", data.color);
      view.head.setAttribute("stroke-width", BLOCK_OUTLINE);
      view.head.setAttribute("stroke-linejoin", "round");
      view.inside = createSvgEl("path", { fill: "none", stroke: "#ffffff", "stroke-linejoin": "round" });
      view.inside.style.strokeWidth = screenPx(sizes.body - BLOCK_OUTLINE * 2);
      view.inside.style.pointerEvents = "none";
      svg.appendChild(view.inside);
    }

    if (isEditing) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "ann-inline-input ann-connector-input";
      input.value = data.label || "";
      input.style.position = "absolute";
      input.style.left = (shape.middle.x - ox) + "px";
      input.style.top = (shape.middle.y - oy) + "px";
      input.style.transform = "translate(-50%, -50%)";
      input.style.pointerEvents = "auto";
      attachInlineEditorHandlers(input, item);
      el.appendChild(input);
    } else if (data.label) {
      var lbl = document.createElement("div");
      lbl.className = "ann-connector-label";
      lbl.textContent = data.label;
      lbl.style.position = "absolute";
      lbl.style.left = (shape.middle.x - ox) + "px";
      lbl.style.top = (shape.middle.y - oy) + "px";
      lbl.style.transform = "translate(-50%, -50%)";
      lbl.style.pointerEvents = "auto";
      el.appendChild(lbl);
    }
    return view;
  }

  // An arrowhead keeps its on-screen size, so how much of the line it covers depends on the zoom. The line
  // stops where the head begins, and the head points from there to the end of the line: zoomed out, the bend
  // at the end of a curve is shorter than the head and must not turn it away from the visible line.
  function fitLineToZoom(view) {
    var lineShape = StudyMap.lineShape;
    var legs = view.shape.legs;
    var pixel = 1 / getScale();
    if (view.head) {
      var headLength = getLineSizes(view.data).headLength;
      var tip = legs[legs.length - 1].to;
      var body = lineShape.cutEnd(legs, headLength * pixel);
      var base = body.length ? body[body.length - 1].to : legs[0].from;
      var angle = Math.atan2(tip.y - base.y, tip.x - base.x) * 180 / Math.PI;
      view.head.setAttribute("transform", "translate(" + (tip.x - view.ox) + " " + (tip.y - view.oy) +
        ") rotate(" + angle + ") scale(" + pixel + ")");
      if (view.inside) {
        // Runs on into the head, to take away the line between the head and the body
        var opened = lineShape.cutEnd(legs, (headLength - BLOCK_OUTLINE) * pixel);
        view.inside.setAttribute("d", lineShape.toPath(
          lineShape.cutStart(opened, BLOCK_OUTLINE * pixel), view.ox, view.oy));
      }
      legs = body;
    }
    view.line.setAttribute("d", lineShape.toPath(legs, view.ox, view.oy));
  }

  function fitLinesToZoom() {
    var scale = getScale();
    lineViews.forEach(fitLineToZoom);
    midHandles.forEach(function (mid) {
      mid.el.classList.toggle("is-hidden", mid.legLength * scale < MIN_BENDABLE_LEG);
    });
  }

  function createLineHandle(item, point, className, title) {
    var handle = document.createElement("div");
    handle.className = "ann-line-handle " + className;
    handle.setAttribute("data-connector-id", item.id);
    handle.title = title;
    handle.style.left = point.x + "px";
    handle.style.top = point.y + "px";
    handle.style.zIndex = "2147483000";
    return handle;
  }

  // Drawn above every item so a connected note never covers them
  function appendLineHandles(parent, item) {
    var lineShape = StudyMap.lineShape;
    var eps = resolveConnectorEndpoints(item);
    var isElbow = item.data.style === "elbow";
    lineShape.getLegs(eps.start, eps.end, item.data).forEach(function (leg, index) {
      var dot = createLineHandle(item, lineShape.pointOnLeg(leg, 0.5), "ann-mid-handle",
        isElbow ? "ドラッグして線を動かす" : "ドラッグして線を曲げる");
      dot.setAttribute("data-leg", String(index));
      if (isElbow) dot.style.cursor = leg.from.y === leg.to.y ? "ns-resize" : "ew-resize";
      midHandles.push({ el: dot, legLength: Math.hypot(leg.to.x - leg.from.x, leg.to.y - leg.from.y) });
      parent.appendChild(dot);
    });
    if (!isElbow) {
      lineShape.getBendPoints(eps.start, eps.end, item.data.bends).forEach(function (point, index) {
        var bend = createLineHandle(item, point, "ann-bend-handle", "ドラッグして動かす（線の上に戻すと消える）");
        bend.setAttribute("data-bend", String(index));
        parent.appendChild(bend);
      });
    }
    ["start", "end"].forEach(function (endKey) {
      var handle = createLineHandle(item, eps[endKey], "ann-endpoint-handle", "ドラッグしてつなぎ先を変更");
      handle.setAttribute("data-endpoint", endKey);
      parent.appendChild(handle);
    });
  }

  // === Rendering: Everything ===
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
    var itemsLayer = document.getElementById("annotation-items-layer");
    var selSet = {};
    state.selection.ids.forEach(function (id) { selSet[id] = true; });
    var editingId = state.selection.editingId;

    var sorted = state.annotations.items.slice().sort(function (a, b) {
      return a.zIndex - b.zIndex;
    });

    if (itemsLayer) {
      lineViews = [];
      midHandles = [];
      var itemFrag = document.createDocumentFragment();
      for (var i = 0; i < sorted.length; i++) {
        var it = sorted[i];
        if (!it.visible) continue;
        var isSel = Boolean(selSet[it.id]);
        var isEdit = editingId === it.id;
        var dom = null;
        if (it.type === "sticky") dom = renderStickyElement(it, isSel, isEdit);
        else if (it.type === "text") dom = renderTextElement(it, isSel, isEdit);
        else if (it.type === "freehand") dom = renderFreehandElement(it, isSel);
        else if (it.type === "shape") dom = renderShapeElement(it, isSel, isEdit);
        else if (it.type === "image") dom = renderImageElement(it, isSel);
        else if (it.type === "connector") {
          var lineView = createLineView(it, isSel, isEdit);
          lineViews.push(lineView);
          dom = lineView.el;
        }
        if (dom) itemFrag.appendChild(dom);
        if (it.type === "connector" && isSel && !isEdit && !it.locked) appendLineHandles(itemFrag, it);
      }
      itemsLayer.replaceChildren(itemFrag);
      fitLinesToZoom();
    }

    restoreOpenEditor(editingId, openEditor);
    isRerendering = false;
    renderLayerPanel();
    updateHistoryButtons();
    emitBus("annotations:rendered");
  }

  function clearPreview() {
    var layer = document.getElementById("annotation-preview-layer");
    if (layer) layer.replaceChildren();
  }

  function renderPreviewBox(x, y, w, h, borderColor, fillColor, isDashed, rotation) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer) return;
    var box = document.createElement("div");
    box.className = "ann-preview-box";
    box.style.position = "absolute";
    box.style.left = x + "px";
    box.style.top = y + "px";
    box.style.width = Math.max(2, w) + "px";
    box.style.height = Math.max(2, h) + "px";
    box.style.border = screenPx(2) + (isDashed ? " dashed " : " solid ") + borderColor;
    box.style.backgroundColor = fillColor || "transparent";
    box.style.transform = "rotate(" + (rotation || 0) + "deg)";
    box.style.pointerEvents = "none";
    layer.replaceChildren(box);
  }

  // The shape itself, as large as it has been drawn so far
  function renderPreviewShape(x, y, w, h) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer) return;
    layer.replaceChildren(renderShapeElement(normalizeItem({
      type: "shape", dx: x, dy: y, width: w, height: h, data: getNewShapeData()
    }), false, false));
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

  // The line as it will be once the pointer is let go
  function renderPreviewConnector(startPt, endPt) {
    var layer = document.getElementById("annotation-preview-layer");
    if (!layer) return;
    var view = createLineView(normalizeItem({
      type: "connector",
      data: getNewLineData(
        { kind: "point", x: startPt.x, y: startPt.y },
        { kind: "point", x: endPt.x, y: endPt.y }
      )
    }), false, false);
    fitLineToZoom(view);
    view.el.querySelectorAll("path").forEach(function (path) {
      path.style.pointerEvents = "none";
    });
    layer.replaceChildren(view.el);
  }

  // === Panels: Layers & Toast ===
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
    } else if (item.type === "connector") {
      text = (item.data.label || "").trim();
    } else if (item.type === "freehand") {
      text = item.data.isHighlighter ? "蛍光ペン" : "ペン描画";
    } else if (item.type === "image") {
      text = "貼り付けた画像";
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
          StudyMap.canvas.focusWorldRect(getItemBounds(item), 80);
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

  // === Saved Tool Settings & Reset ===
  function isColor(value) {
    return typeof value === "string" && COLOR_RE.test(value);
  }

  function isPreset(value) {
    return Boolean(value) && isColor(value.color) && Number.isFinite(value.width) &&
      value.width >= 1 && value.width <= 60;
  }

  // Only known settings with a usable value are taken from a saved file
  function isValidToolOption(key, value) {
    var choices = TOOL_OPTION_CHOICES[key];
    if (Array.isArray(choices)) return choices.indexOf(value) !== -1;
    if (choices) return Number.isFinite(value) && value >= choices.min && value <= choices.max;
    if (key === "customColors") return Array.isArray(value) && value.every(isColor);
    if (Array.isArray(DEFAULT_TOOL_OPTIONS[key])) {
      return Array.isArray(value) && value.length === DEFAULT_TOOL_OPTIONS[key].length && value.every(isPreset);
    }
    return isColor(value);
  }

  function applyToolOptions(raw) {
    var state = ensureState();
    if (raw && typeof raw === "object") {
      Object.keys(DEFAULT_TOOL_OPTIONS).forEach(function (key) {
        if (isValidToolOption(key, raw[key])) state.toolOptions[key] = raw[key];
      });
    }
    emitBus("tool:options");
  }

  // Removes every note and image and their history, and puts the tool settings back to their defaults
  function clearAll() {
    var state = ensureState();
    if (state.selection.editingId) {
      finishInlineEdit(state.selection.editingId, inlineEditOriginal, true);
    }
    interaction = null;
    clearPreview();
    state.annotations.items = [];
    state.annotations.updatedAt = new Date().toISOString();
    StudyMap.imageStore.reset();
    state.selection.ids = [];
    state.selection.editingId = null;
    state.history.undoStack = [];
    state.history.redoStack = [];
    state.toolOptions = Object.assign({}, DEFAULT_TOOL_OPTIONS);
    state.ui.dirty = true;
    renderAnnotations();
    emitBus("annotations:changed", { items: state.annotations.items });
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
      "#toolbar, #tool-rail, #tool-panel, #line-toolbar, #layer-panel, #search-bar, " +
      "#minimap, #autosave-banner, #interact-banner, #page-nav, " +
      "#record-panel, #reset-dialog"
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

  function getNewShapeData() {
    var opts = ensureState().toolOptions;
    return {
      shapeType: opts.shapeType,
      strokeColor: opts.shapeStroke,
      fillColor: opts.shapeFill,
      strokeWidth: 2,
      text: ""
    };
  }

  // === Connector Editing ===
  function getNewLineData(start, end) {
    var opts = ensureState().toolOptions;
    return {
      style: opts.connectorKind === "elbow" ? "elbow" : "straight",
      dash: opts.connectorDash,
      color: opts.connectorColor,
      strokeWidth: opts.connectorWidth,
      arrowEnd: opts.connectorKind !== "line",
      isBlock: opts.connectorKind === "block",
      label: "",
      start: start,
      end: end
    };
  }

  function beginConnectorDrag(item, endKeys, world) {
    interaction = {
      kind: "connector-drag",
      itemId: item.id,
      endKeys: endKeys,
      startWorld: world,
      origin: resolveConnectorEndpoints(item),
      bends: item.data.bends,
      elbow: item.data.elbow,
      moved: false,
      beforeJson: snapshotItemsJson()
    };
  }

  // When a single end moves, the middle points stay where they are on the map
  function keepBendsInPlace(act, item) {
    if (act.endKeys.length !== 1) return;
    Object.assign(item.data, StudyMap.lineShape.keepInPlace(act, act.origin, resolveConnectorEndpoints(item)));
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
    if (!act.moved && getScreenDistance(act.startWorld, world) < DRAG_THRESHOLD) return;
    act.moved = true;
    act.endKeys.forEach(function (endKey) {
      var pos = draggedEndpointPosition(act, endKey, world);
      item.data[endKey] = normalizeEndpoint({ kind: "point", rx: 0, ry: 0, x: pos.x, y: pos.y });
    });
    keepBendsInPlace(act, item);
    renderAnnotations();

    // Outline what a single dragged end would attach to
    clearPreview();
    if (act.endKeys.length === 1) {
      var drop = draggedEndpointPosition(act, act.endKeys[0], world);
      var rect = getSnapTargetRect(findSnapTarget(drop.x, drop.y, item.id));
      if (rect) renderPreviewBox(rect.x, rect.y, rect.width, rect.height, "#2563eb", "transparent", true, rect.rotation);
    }
  }

  function finishConnectorDrag(act, world) {
    var item = findItemById(act.itemId);
    if (!item || !act.moved) return;
    act.endKeys.forEach(function (endKey) {
      var pos = draggedEndpointPosition(act, endKey, world);
      item.data[endKey] = normalizeEndpoint(findSnapTarget(pos.x, pos.y, item.id));
    });
    keepBendsInPlace(act, item);
    commitHistory(act.beforeJson);
    renderAnnotations();
  }

  // A dot halfway a leg makes a new middle point, which splits the leg into two with dots of their own.
  // On an elbow line, whose legs stay level and upright, the dot moves its leg sideways instead.
  function beginBendDrag(item, handle, world) {
    var lineShape = StudyMap.lineShape;
    var ends = resolveConnectorEndpoints(item);
    var legIndex = handle.getAttribute("data-leg");
    var act = {
      kind: "bend-drag",
      itemId: item.id,
      startWorld: world,
      ends: ends,
      moved: false,
      beforeJson: snapshotItemsJson()
    };
    if (item.data.style === "elbow") {
      act.corners = lineShape.getElbowCorners(ends.start, ends.end, item.data.elbow);
      act.index = Number(legIndex);
    } else if (legIndex !== null) {
      act.index = Number(legIndex);
      act.otherBends = item.data.bends;
      act.origin = lineShape.pointOnLeg(lineShape.getLegs(ends.start, ends.end, item.data)[act.index], 0.5);
    } else {
      act.index = Number(handle.getAttribute("data-bend"));
      act.otherBends = item.data.bends.filter(function (_, index) { return index !== act.index; });
      act.origin = lineShape.getBendPoints(ends.start, ends.end, item.data.bends)[act.index];
    }
    interaction = act;
  }

  function updateBendDrag(act, world) {
    var lineShape = StudyMap.lineShape;
    var item = findItemById(act.itemId);
    if (!item) return;
    if (!act.moved && getScreenDistance(act.startWorld, world) < DRAG_THRESHOLD) return;
    act.moved = true;
    var start = act.ends.start;
    var end = act.ends.end;
    var offset = { x: world.x - act.startWorld.x, y: world.y - act.startWorld.y };
    if (act.corners) {
      var corners = lineShape.moveElbowLeg(act.corners, act.index, offset, BEND_SNAP / getScale());
      item.data.elbow = lineShape.toElbow(corners, start, end);
    } else {
      var point = { x: act.origin.x + offset.x, y: act.origin.y + offset.y };
      var unbent = lineShape.getLegs(start, end, { style: item.data.style, bends: act.otherBends });
      var onLine = lineShape.getNearestPoint(unbent, point);
      act.isOnLine = getScreenDistance(point, onLine) <= BEND_SNAP;
      item.data.bends = act.otherBends.slice();
      item.data.bends.splice(act.index, 0, lineShape.toBend(act.isOnLine ? onLine : point, start, end));
    }
    renderAnnotations();
  }

  // A middle point put back on the line no longer bends it, so it is taken away
  function finishBendDrag(act) {
    var item = findItemById(act.itemId);
    if (!item || !act.moved) return;
    if (act.isOnLine) item.data.bends = act.otherBends;
    commitHistory(act.beforeJson);
    renderAnnotations();
  }

  // Copies lie beside their line, a little way off on the screen, and are joined to nothing
  function duplicateSelectedLines() {
    var state = ensureState();
    var beforeJson = snapshotItemsJson();
    var topZ = getNextZIndex();
    var copies = state.annotations.items.filter(function (item) {
      return item.type === "connector" && !item.locked && state.selection.ids.indexOf(item.id) !== -1;
    }).map(function (item, index) {
      var ends = resolveConnectorEndpoints(item);
      var gap = getCopyGap(ends);
      function shift(point) {
        return { kind: "point", x: point.x + gap.x, y: point.y + gap.y };
      }
      var data = Object.assign({}, item.data, { start: shift(ends.start), end: shift(ends.end) });
      return normalizeItem(Object.assign({}, item, { id: null, zIndex: topZ + index, data: data }));
    });
    if (!copies.length) return;
    state.annotations.items = state.annotations.items.concat(copies);
    state.selection.ids = copies.map(function (copy) { return copy.id; });
    commitHistory(beforeJson);
    renderAnnotations();
  }

  // Across the line, downwards or to the right. Along it, the copy would only look like a longer line
  function getCopyGap(ends) {
    var dx = ends.end.x - ends.start.x;
    var dy = ends.end.y - ends.start.y;
    var length = Math.hypot(dx, dy) || 1;
    var turn = dx > 0 || (dx === 0 && dy < 0) ? 1 : -1;
    var gap = 24 / getScale();
    return { x: -dy / length * turn * gap, y: dx / length * turn * gap };
  }

  // === Resizing & Turning ===
  // In the directions of the item itself. An image keeps its proportions
  function updateResize(act, world) {
    var item = findItemById(act.itemId);
    if (!item) return;
    var orig = act.origRect;
    var from = StudyMap.rotation.toUpright(act.startWorld, orig);
    var to = StudyMap.rotation.toUpright(world, orig);
    var newWidth = orig.width + to.x - from.x;
    var newHeight = orig.height + to.y - from.y;
    if (item.type === "image") {
      var share = Math.max(
        newWidth / orig.width,
        newHeight / orig.height,
        MIN_IMAGE_SIDE / Math.min(orig.width, orig.height)
      );
      var resized = StudyMap.rotation.resize(
        orig,
        Math.round(orig.width * share * 100) / 100,
        Math.round(orig.height * share * 100) / 100
      );
      item.width = resized.width;
      item.height = resized.height;
      item.dx = Math.round((act.origDx + resized.x - orig.x) * 100) / 100;
      item.dy = Math.round((act.origDy + resized.y - orig.y) * 100) / 100;
    } else {
      item.width = Math.max(60, Math.round(newWidth));
      item.height = Math.max(36, Math.round(newHeight));
    }
    renderAnnotations();
  }

  function updateRotation(act, world, isStepped) {
    var item = findItemById(act.itemId);
    if (!item) return;
    item.data.rotation = StudyMap.rotation.drag(act.origRect, act.startWorld, world, isStepped, ROTATE_SNAP / getScale());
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

      var bendEl = e.target && e.target.closest ? e.target.closest(".ann-bend-handle, .ann-mid-handle") : null;
      if (bendEl) {
        var bentLine = findItemById(bendEl.getAttribute("data-connector-id"));
        if (bentLine && !bentLine.locked) {
          e.stopPropagation();
          beginBendDrag(bentLine, bendEl, world);
          return;
        }
      }

      var sizeEl = e.target && e.target.closest ? e.target.closest(".ann-resize-handle, .ann-rotate-handle") : null;
      if (sizeEl) {
        var isRotation = sizeEl.hasAttribute("data-rotate-id");
        var rItem = findItemById(sizeEl.getAttribute(isRotation ? "data-rotate-id" : "data-resize-id"));
        if (rItem && !rItem.locked) {
          e.stopPropagation();
          interaction = {
            kind: isRotation ? "rotate" : "resize",
            itemId: rItem.id,
            startWorld: world,
            origRect: getItemWorldRect(rItem),
            origDx: rItem.dx,
            origDy: rItem.dy,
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

          if (!item.locked && item.type === "connector") {
            beginConnectorDrag(item, ["start", "end"], world);
          } else if (!item.locked) {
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

      if (!e.shiftKey && state.selection.ids.length > 0) {
        selectIds([]);
      }
      return;
    }

    if (tool === "pen" || tool === "highlighter") {
      var isHi = tool === "highlighter";
      var penLook = getPenLook(isHi);
      interaction = {
        kind: "freehand",
        isHighlighter: isHi,
        color: penLook.color,
        strokeWidth: penLook.width,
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

    if (tool === "connector") {
      var startEp = findSnapTarget(world.x, world.y, null);
      interaction = {
        kind: "connector",
        startWorld: world,
        startEp: startEp,
        endEp: { kind: "point", id: null, rx: 0, ry: 0, x: world.x, y: world.y }
      };
      return;
    }

    if (tool === "sticky" || tool === "text" || tool === "shape") {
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
      if (!interaction.moved && getScreenDistance(interaction.startWorld, world) < DRAG_THRESHOLD) return;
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

    if (interaction.kind === "bend-drag") {
      updateBendDrag(interaction, world);
      return;
    }

    if (interaction.kind === "resize") {
      updateResize(interaction, world);
      return;
    }

    if (interaction.kind === "rotate") {
      updateRotation(interaction, world, e.shiftKey);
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
      renderPreviewConnector(interaction.startWorld, world);
      return;
    }

    if (interaction.kind === "box-create") {
      interaction.currWorld = world;
      var bx = Math.min(interaction.startWorld.x, world.x);
      var by = Math.min(interaction.startWorld.y, world.y);
      var bw = Math.abs(world.x - interaction.startWorld.x);
      var bh = Math.abs(world.y - interaction.startWorld.y);
      var opts = state.toolOptions;
      if (interaction.tool === "sticky") {
        renderPreviewBox(bx, by, bw, bh, "#ca8a04", opts.stickyColor, false);
      } else if (interaction.tool === "shape") {
        renderPreviewShape(bx, by, bw, bh);
      } else {
        renderPreviewBox(bx, by, bw, bh, "#2563eb", "transparent", true);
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

    if (act.kind === "bend-drag") {
      finishBendDrag(act);
      return;
    }

    if (act.kind === "resize" || act.kind === "rotate") {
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
      if (getScreenDistance(act.startWorld, world) < 6) {
        return;
      }
      var endEp = findSnapTarget(world.x, world.y, null);
      var connector = createItem({ type: "connector", data: getNewLineData(act.startEp, endEp) });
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
        var usual = StudyMap.shapeOutline.getUsualSize(state.toolOptions.shapeType);
        created = createItem({
          type: "shape",
          worldX: x,
          worldY: y,
          width: isClick ? usual.width : Math.max(60, Math.round(dragW)),
          height: isClick ? usual.height : Math.max(48, Math.round(dragH)),
          data: getNewShapeData()
        });
      }
      if (created) finishCreation(created, true);
    }
  }

  function handleDoubleClick(e) {
    var itemEl = e.target && e.target.closest
      ? e.target.closest(".ann-item[data-ann-id], .ann-bend-handle, .ann-mid-handle")
      : null;
    if (!itemEl) return;
    var state = ensureState();
    if (state.mode !== "annotate") return;
    e.stopPropagation();
    e.preventDefault();
    var id = itemEl.getAttribute("data-ann-id") || itemEl.getAttribute("data-connector-id");
    var item = findItemById(id);
    if (!item || item.locked) return;
    startInlineEdit(item.id);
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
      if (["move", "resize", "rotate", "connector-drag", "bend-drag"].indexOf(cancelled.kind) !== -1) {
        applyItemsSnapshot(cancelled.beforeJson);
      }
      renderAnnotations();
      return;
    }
    if (state.ui.searchOpen) {
      e.preventDefault();
      e.stopPropagation();
      StudyMap.canvas.closeSearch();
    }
  }

  function handleKeyDown(e) {
    var state = ensureState();
    var ctrl = e.ctrlKey || e.metaKey;
    var lowerKey = (e.key || "").toLowerCase();

    if (ctrl && lowerKey === "f") {
      if (!e.defaultPrevented) {
        e.preventDefault();
        StudyMap.canvas.openSearch();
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
    global.addEventListener("pointerdown", finishOptionChange, true);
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
    // Panel and search toggle buttons are wired once in core_canvas.js; the search itself in search_panel.js

    if (StudyMap.bus && typeof StudyMap.bus.on === "function") {
      StudyMap.bus.on("layout:updated", function () {
        renderAnnotations();
      });
      StudyMap.bus.on("viewport:changed", function () {
        fitLinesToZoom();
      });
      StudyMap.bus.on("mode:change", function (payload) {
        var mode = payload && payload.mode ? payload.mode : ensureState().mode;
        if (mode !== "annotate") {
          interaction = null;
          clearPreview();
          if (ensureState().selection.editingId) {
            finishInlineEdit(ensureState().selection.editingId, inlineEditOriginal, true);
          }
        }
      });
      StudyMap.bus.on("escape:pressed", function () {
        var st = ensureState();
        if (st.ui.searchOpen) StudyMap.canvas.closeSearch();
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
    renderAnnotations();
  }

  // While something is being moved, the toolbar of a line stays out of the way
  function isDragging() {
    return Boolean(interaction && interaction.moved);
  }

  // === Export ===
  StudyMap.annotations = {
    init: init,
    setTool: setTool,
    createItem: createItem,
    updateItem: updateItem,
    deleteSelected: deleteSelected,
    duplicateSelectedLines: duplicateSelectedLines,
    applyOptionToSelected: applyOptionToSelected,
    finishOptionChange: finishOptionChange,
    startInlineEdit: startInlineEdit,
    isDragging: isDragging,
    selectIds: selectIds,
    toggleLock: toggleLock,
    toggleVisible: toggleVisible,
    bringToFront: bringToFront,
    sendToBack: sendToBack,
    undo: undo,
    redo: redo,
    getItemWorldRect: getItemWorldRect,
    getItemBounds: getItemBounds,
    getLineReach: getLineReach,
    resolveConnectorEndpoints: resolveConnectorEndpoints,
    renderAnnotations: renderAnnotations,
    showToast: showToast,
    normalizeSavedItems: normalizeSavedItems,
    applyToolOptions: applyToolOptions,
    clearAll: clearAll
  };
})(window);
