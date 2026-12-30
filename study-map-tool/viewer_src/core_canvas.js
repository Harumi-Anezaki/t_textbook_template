(function (global) {
  "use strict";

  // === Namespace & Event Bus ===
  const StudyMap = (global.StudyMap = global.StudyMap || {});

  const listeners = new Map();

  const bus = {
    on: function (event, handler) {
      if (!event || typeof handler !== "function") return function () {};
      let set = listeners.get(event);
      if (!set) {
        set = new Set();
        listeners.set(event, set);
      }
      set.add(handler);
      return function () {
        bus.off(event, handler);
      };
    },
    off: function (event, handler) {
      const set = listeners.get(event);
      if (set) {
        set.delete(handler);
      }
    },
    emit: function (event, payload) {
      const set = listeners.get(event);
      if (!set || set.size === 0) return;
      Array.from(set).forEach(function (handler) {
        try {
          handler(payload);
        } catch (err) {
          if (global.console && typeof global.console.error === "function") {
            global.console.error("StudyMap bus error [" + event + "]:", err);
          }
        }
      });
    }
  };

  // === Shared State Single Source of Truth ===
  const state = {
    mode: "nav",
    tool: "select",
    // Filled in by annotation_engine.js, which holds the defaults
    toolOptions: {},
    activeInteractNodeId: null,
    viewport: {
      panX: 80,
      panY: 80,
      scale: 0.75,
      minScale: 0.01,
      maxScale: 3.0,
      lodThreshold: 0.45,
      isAnimating: false
    },
    tree: {
      rootIds: [],
      nodes: {}
    },
    pageStates: {},
    // The data of the pasted images, by the id that a note of the type "image" holds
    images: {},
    annotations: {
      version: 1,
      updatedAt: "",
      items: []
    },
    selection: {
      ids: [],
      editingId: null
    },
    history: {
      undoStack: [],
      redoStack: [],
      maxDepth: 100
    },
    search: {
      query: "",
      results: [],
      activeIndex: -1
    },
    ui: {
      searchOpen: false,
      dirty: false
    }
  };

  // Trackpad pinches arrive as ctrl+wheel events with small deltas, so they need a higher rate.
  // The cap keeps one ctrl+wheel notch of a mouse from jumping too far.
  const WHEEL_ZOOM_RATE = 0.0015;
  const PINCH_ZOOM_RATE = 0.004;
  const PINCH_MAX_DELTA = 50;
  // Wheel and pinch zoom faster when zoomed out and more finely when zoomed in:
  // the speed at 100% times (1 / scale) ^ ZOOM_SPEED_CURVE, about 2x at 10% and 0.7x at 300%
  const ZOOM_SPEED_CURVE = 0.3;

  // Around the whole map
  const WHOLE_MAP_MARGIN = 40;

  const MULTI_CLICK_MS = 500;
  const MULTI_CLICK_DISTANCE = 10;

  // === Internal Canvas State & DOM Cache ===
  const dom = {};
  const interaction = {
    initialized: false,
    spaceDown: false,
    panning: false,
    panMoved: false,
    panPointerId: null,
    panStartClientX: 0,
    panStartClientY: 0,
    panStartX: 0,
    panStartY: 0,
    minimapDragging: false,
    minimapMapping: null,
    lastPointerDragged: false,
    pageClicks: null,
    pageClickTimer: null
  };

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function isEditableElement(target) {
    if (!target || target.nodeType !== 1) return false;
    const tag = target.tagName;
    return (
      tag === "INPUT" ||
      tag === "TEXTAREA" ||
      tag === "SELECT" ||
      target.isContentEditable === true
    );
  }

  function getViewportRect() {
    if (!dom.viewport) {
      return { left: 0, top: 0, width: global.innerWidth || 1280, height: global.innerHeight || 720 };
    }
    const rect = dom.viewport.getBoundingClientRect();
    return {
      left: rect.left,
      top: rect.top,
      width: rect.width > 0 ? rect.width : global.innerWidth || 1280,
      height: rect.height > 0 ? rect.height : global.innerHeight || 720
    };
  }

  // Never guess a target: only an explicit choice or the current target counts
  function resolveInteractNodeId(preferredId) {
    const nodes = state.tree.nodes || {};
    const candidate = preferredId || state.activeInteractNodeId;
    return candidate && nodes[candidate] && !nodes[candidate].isVirtual ? candidate : null;
  }

  // === Coordinate Transforms & Viewport Rendering ===
  function screenToWorld(sx, sy) {
    const rect = getViewportRect();
    const scale = state.viewport.scale || 1;
    return {
      x: (sx - rect.left - state.viewport.panX) / scale,
      y: (sy - rect.top - state.viewport.panY) / scale
    };
  }

  function worldToScreen(wx, wy) {
    const rect = getViewportRect();
    const scale = state.viewport.scale || 1;
    return {
      x: wx * scale + state.viewport.panX + rect.left,
      y: wy * scale + state.viewport.panY + rect.top
    };
  }

  function getVisibleWorldRect(margin) {
    const pad = typeof margin === "number" && Number.isFinite(margin) ? margin : 0;
    const rect = getViewportRect();
    const scale = state.viewport.scale || 1;
    const x = -state.viewport.panX / scale - pad;
    const y = -state.viewport.panY / scale - pad;
    const width = rect.width / scale + pad * 2;
    const height = rect.height / scale + pad * 2;
    return {
      x: x,
      y: y,
      width: width,
      height: height,
      left: x,
      top: y,
      right: x + width,
      bottom: y + height
    };
  }

  function renderViewport() {
    if (dom.world) {
      dom.world.style.transform =
        "translate(" +
        state.viewport.panX +
        "px, " +
        state.viewport.panY +
        "px) scale(" +
        state.viewport.scale +
        ")";
      dom.world.style.setProperty("--inverse-scale", String(1 / state.viewport.scale));
    }
    if (dom.zoomLabel) {
      dom.zoomLabel.textContent = Math.round(state.viewport.scale * 100) + "%";
    }
    bus.emit("viewport:changed", {
      panX: state.viewport.panX,
      panY: state.viewport.panY,
      scale: state.viewport.scale
    });
  }

  function panBy(dx, dy) {
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) return;
    state.viewport.panX += dx;
    state.viewport.panY += dy;
    renderViewport();
    renderMinimap();
  }

  function zoomAt(factor, clientX, clientY) {
    if (!Number.isFinite(factor) || factor <= 0) return;
    const rect = getViewportRect();
    const cx = typeof clientX === "number" && Number.isFinite(clientX)
      ? clientX
      : rect.left + rect.width / 2;
    const cy = typeof clientY === "number" && Number.isFinite(clientY)
      ? clientY
      : rect.top + rect.height / 2;
    const sx = cx - rect.left;
    const sy = cy - rect.top;

    const oldScale = state.viewport.scale;
    const newScale = clamp(oldScale * factor, state.viewport.minScale, state.viewport.maxScale);
    if (Math.abs(newScale - oldScale) < 1e-6) return;

    const wx = (sx - state.viewport.panX) / oldScale;
    const wy = (sy - state.viewport.panY) / oldScale;

    state.viewport.scale = newScale;
    state.viewport.panX = sx - wx * newScale;
    state.viewport.panY = sy - wy * newScale;
    renderViewport();
    renderMinimap();
  }

  // A positive amount zooms out. Each step moves scale ^ ZOOM_SPEED_CURVE evenly, which gives the
  // speeds above and brings the same amount back to the same scale
  function zoomByAmount(amount, clientX, clientY) {
    if (!Number.isFinite(amount)) return;
    const scale = state.viewport.scale;
    const curved = Math.pow(scale, ZOOM_SPEED_CURVE) - ZOOM_SPEED_CURVE * amount;
    const nextScale = curved > 0 ? Math.pow(curved, 1 / ZOOM_SPEED_CURVE) : state.viewport.minScale;
    zoomAt(nextScale / scale, clientX, clientY);
  }

  function pinchAt(deltaY, clientX, clientY) {
    const delta = clamp(deltaY, -PINCH_MAX_DELTA, PINCH_MAX_DELTA);
    zoomByAmount(delta * PINCH_ZOOM_RATE, clientX, clientY);
  }

  // A pinch inside a textbook iframe is forwarded with coordinates local to that iframe
  function handleFramePinch(event) {
    const data = event.data;
    const x = Number(data.clientX);
    const y = Number(data.clientY);
    if (!Number.isFinite(x) || !Number.isFinite(y) || !dom.treeNodesLayer) return;
    const frames = Array.from(dom.treeNodesLayer.querySelectorAll("iframe.node-frame"));
    const frame = frames.find(function (item) {
      return item.contentWindow === event.source;
    });
    if (!frame) return;
    const rect = frame.getBoundingClientRect();
    const scale = state.viewport.scale;
    pinchAt(Number(data.deltaY), rect.left + x * scale, rect.top + y * scale);
  }

  // === Animated Viewport Moves ===
  // The scale changes geometrically and the centered world point moves along a straight line.
  // Any other change of the viewport (wheel, drag, minimap) stops the move where it is.
  const VIEW_ANIMATION_MIN_MS = 280;
  const VIEW_ANIMATION_MAX_MS = 700;
  let viewAnimation = null;

  function prefersReducedMotion() {
    return Boolean(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  // Pages are mounted only once the move ends, so a long move does not load every page it passes
  function finishViewAnimation() {
    if (!viewAnimation) return;
    global.cancelAnimationFrame(viewAnimation.frame);
    viewAnimation = null;
    state.viewport.isAnimating = false;
    renderViewport();
    renderMinimap();
  }

  function getCenterOffset(vp) {
    return { x: vp.width / 2, y: vp.height / 2 };
  }

  function stepViewAnimation(now) {
    const anim = viewAnimation;
    if (!anim) return;
    const vp = state.viewport;
    if (vp.scale !== anim.lastScale || vp.panX !== anim.lastPanX || vp.panY !== anim.lastPanY) {
      finishViewAnimation();
      return;
    }
    const t = Math.min(1, (now - anim.startTime) / anim.duration);
    const e = easeInOutCubic(t);
    const scale = anim.fromScale * Math.pow(anim.toScale / anim.fromScale, e);
    const cx = anim.fromX + (anim.toX - anim.fromX) * e;
    const cy = anim.fromY + (anim.toY - anim.fromY) * e;
    const center = getCenterOffset(getViewportRect());
    vp.scale = scale;
    vp.panX = center.x - cx * scale;
    vp.panY = center.y - cy * scale;
    anim.lastScale = vp.scale;
    anim.lastPanX = vp.panX;
    anim.lastPanY = vp.panY;
    if (t >= 1) {
      finishViewAnimation();
      return;
    }
    renderViewport();
    renderMinimap();
    anim.frame = global.requestAnimationFrame(stepViewAnimation);
  }

  function animateViewTo(wx, wy, scale) {
    if (viewAnimation) global.cancelAnimationFrame(viewAnimation.frame);
    const vp = state.viewport;
    const center = getCenterOffset(getViewportRect());
    const fromX = (center.x - vp.panX) / vp.scale;
    const fromY = (center.y - vp.panY) / vp.scale;
    const distance = Math.hypot(wx - fromX, wy - fromY) * Math.max(vp.scale, scale);
    const zoomSteps = Math.abs(Math.log2(scale / vp.scale));
    viewAnimation = {
      fromScale: vp.scale,
      toScale: scale,
      fromX: fromX,
      fromY: fromY,
      toX: wx,
      toY: wy,
      startTime: global.performance.now(),
      duration: clamp(250 + distance * 0.25 + zoomSteps * 150, VIEW_ANIMATION_MIN_MS, VIEW_ANIMATION_MAX_MS),
      lastScale: vp.scale,
      lastPanX: vp.panX,
      lastPanY: vp.panY,
      frame: 0
    };
    vp.isAnimating = true;
    viewAnimation.frame = global.requestAnimationFrame(stepViewAnimation);
  }

  function focusWorldRect(rect, padding, options) {
    if (!rect || !Number.isFinite(rect.width) || !Number.isFinite(rect.height)) return;
    const vp = getViewportRect();
    const pad = typeof padding === "number" && Number.isFinite(padding) ? padding : 80;
    const availW = Math.max(80, vp.width - pad * 2);
    const availH = Math.max(80, vp.height - pad * 2);
    const targetW = Math.max(120, rect.width);
    const targetH = Math.max(120, rect.height);

    const fitScale = Math.min(availW / targetW, availH / targetH);
    const nextScale = Math.min(state.viewport.maxScale, 1.2, fitScale);
    focusWorldPoint(rect.x + rect.width / 2, rect.y + rect.height / 2, nextScale, options);
  }

  // Centers a world point at the given scale; { animate: true } moves there smoothly
  function focusWorldPoint(wx, wy, scale, options) {
    if (!Number.isFinite(wx) || !Number.isFinite(wy)) return;
    const vp = getViewportRect();
    const nextScale = clamp(
      Number.isFinite(scale) ? scale : state.viewport.scale,
      state.viewport.minScale,
      state.viewport.maxScale
    );
    if (options && options.animate && !prefersReducedMotion()) {
      animateViewTo(wx, wy, nextScale);
      return;
    }
    if (viewAnimation) {
      global.cancelAnimationFrame(viewAnimation.frame);
      viewAnimation = null;
      state.viewport.isAnimating = false;
    }
    state.viewport.scale = nextScale;
    state.viewport.panX = vp.width / 2 - wx * nextScale;
    state.viewport.panY = vp.height / 2 - wy * nextScale;
    renderViewport();
    renderMinimap();
  }

  function focusNode(nodeId, options) {
    const layout = StudyMap.layout;
    const rect =
      layout && typeof layout.getNodeRect === "function"
        ? layout.getNodeRect(nodeId)
        : state.tree.nodes[nodeId];
    if (rect) {
      focusWorldRect(
        {
          x: rect.x,
          y: rect.y,
          width: rect.width,
          height: rect.height
        },
        80,
        options
      );
    }
  }

  function fitAll() {
    const nodes = Object.values(state.tree.nodes || {});
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;

    nodes.forEach(function (node) {
      if (!node) return;
      minX = Math.min(minX, node.x);
      minY = Math.min(minY, node.y);
      maxX = Math.max(maxX, node.x + node.width);
      maxY = Math.max(maxY, node.y + node.height);
    });

    const anns = StudyMap.annotations;
    const items = (state.annotations && state.annotations.items) || [];
    if (anns && typeof anns.getItemBounds === "function") {
      items.forEach(function (item) {
        if (!item) return;
        const r = anns.getItemBounds(item);
        if (r && Number.isFinite(r.x) && Number.isFinite(r.y)) {
          minX = Math.min(minX, r.x);
          minY = Math.min(minY, r.y);
          maxX = Math.max(maxX, r.x + Math.max(10, r.width || 0));
          maxY = Math.max(maxY, r.y + Math.max(10, r.height || 0));
        }
      });
    }

    if (!Number.isFinite(minX)) {
      state.viewport.panX = 80;
      state.viewport.panY = 120;
      state.viewport.scale = 0.75;
      renderViewport();
      renderMinimap();
      return;
    }

    const vp = getViewportRect();
    const availW = Math.max(120, vp.width - WHOLE_MAP_MARGIN * 2);
    const availH = Math.max(120, vp.height - WHOLE_MAP_MARGIN * 2);
    const worldW = Math.max(100, maxX - minX);
    const worldH = Math.max(100, maxY - minY);

    const targetScale = clamp(
      Math.min(availW / worldW, availH / worldH),
      state.viewport.minScale,
      Math.min(state.viewport.maxScale, 1.0)
    );

    const cx = minX + worldW / 2;
    const cy = minY + worldH / 2;
    state.viewport.scale = targetScale;
    state.viewport.panX = vp.width / 2 - cx * targetScale;
    state.viewport.panY = vp.height / 2 - cy * targetScale;
    renderViewport();
    renderMinimap();
  }

  // === Minimap Rendering & Navigation ===
  function renderMinimap() {
    const canvas = dom.minimapCanvas;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const cssWidth = canvas.clientWidth || 148;
    const cssHeight = canvas.clientHeight || 110;
    const dpr = global.devicePixelRatio || 1;
    const targetW = Math.round(cssWidth * dpr);
    const targetH = Math.round(cssHeight * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const vis = getVisibleWorldRect(0);
    let minX = vis.x;
    let minY = vis.y;
    let maxX = vis.right;
    let maxY = vis.bottom;

    const nodes = Object.values(state.tree.nodes || {});
    nodes.forEach(function (node) {
      if (!node) return;
      minX = Math.min(minX, node.x);
      minY = Math.min(minY, node.y);
      maxX = Math.max(maxX, node.x + node.width);
      maxY = Math.max(maxY, node.y + node.height);
    });

    const pad = 10;
    const worldW = Math.max(100, maxX - minX);
    const worldH = Math.max(100, maxY - minY);
    const miniScale = Math.min((cssWidth - pad * 2) / worldW, (cssHeight - pad * 2) / worldH);
    const offsetX = (cssWidth - worldW * miniScale) / 2 - minX * miniScale;
    const offsetY = (cssHeight - worldH * miniScale) / 2 - minY * miniScale;

    interaction.minimapMapping = {
      minX: minX,
      minY: minY,
      miniScale: miniScale,
      offsetX: offsetX,
      offsetY: offsetY,
      cssWidth: cssWidth,
      cssHeight: cssHeight
    };

    // Draw tree edges faintly
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1;
    nodes.forEach(function (node) {
      if (!node || !node.childrenIds) return;
      node.childrenIds.forEach(function (childId) {
        const child = state.tree.nodes[childId];
        if (!child) return;
        ctx.beginPath();
        ctx.moveTo((node.x + node.width) * miniScale + offsetX, (node.y + node.height / 2) * miniScale + offsetY);
        ctx.lineTo(child.x * miniScale + offsetX, (child.y + child.height / 2) * miniScale + offsetY);
        ctx.stroke();
      });
    });

    // Draw nodes
    nodes.forEach(function (node) {
      if (!node) return;
      const rx = node.x * miniScale + offsetX;
      const ry = node.y * miniScale + offsetY;
      const rw = Math.max(4, node.width * miniScale);
      const rh = Math.max(3, node.height * miniScale);
      const isInteracting = state.mode === "interact" && state.activeInteractNodeId === node.id;
      // Pages the user marked as done are pale green
      const isRead = !node.isVirtual && StudyMap.records && StudyMap.records.isRead(node.id);

      ctx.fillStyle = isInteracting
        ? "#93c5fd"
        : node.isVirtual
          ? "#e2e8f0"
          : isRead
            ? "#bbf7d0"
            : "#ffffff";
      ctx.strokeStyle = isInteracting
        ? "#2563eb"
        : node.isVirtual
          ? "#94a3b8"
          : isRead
            ? "#4ade80"
            : "#64748b";
      ctx.lineWidth = isInteracting ? 1.5 : 1;
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeRect(rx, ry, rw, rh);
    });

    // Draw annotations
    const anns = StudyMap.annotations;
    const items = (state.annotations && state.annotations.items) || [];
    if (anns && typeof anns.getItemBounds === "function") {
      items.forEach(function (item) {
        if (!item) return;
        const r = anns.getItemBounds(item);
        if (!r || !Number.isFinite(r.x)) return;
        const ax = r.x * miniScale + offsetX;
        const ay = r.y * miniScale + offsetY;
        const aw = Math.max(3, (r.width || 8) * miniScale);
        const ah = Math.max(3, (r.height || 8) * miniScale);
        ctx.fillStyle = "rgba(245, 158, 11, 0.7)";
        ctx.fillRect(ax, ay, aw, ah);
      });
    }

    // Draw current viewport box
    const vx = vis.x * miniScale + offsetX;
    const vy = vis.y * miniScale + offsetY;
    const vw = vis.width * miniScale;
    const vh = vis.height * miniScale;
    ctx.fillStyle = "rgba(37, 99, 235, 0.1)";
    ctx.strokeStyle = "#2563eb";
    ctx.lineWidth = 1.5;
    ctx.fillRect(vx, vy, vw, vh);
    ctx.strokeRect(vx, vy, vw, vh);

    ctx.restore();
  }

  function navigateMinimapTo(clientX, clientY) {
    const canvas = dom.minimapCanvas;
    const map = interaction.minimapMapping;
    if (!canvas || !map) return;
    const rect = canvas.getBoundingClientRect();
    const mx = clamp(clientX - rect.left, 0, map.cssWidth);
    const my = clamp(clientY - rect.top, 0, map.cssHeight);
    const wx = (mx - map.offsetX) / map.miniScale;
    const wy = (my - map.offsetY) / map.miniScale;
    const vp = getViewportRect();

    state.viewport.panX = vp.width / 2 - wx * state.viewport.scale;
    state.viewport.panY = vp.height / 2 - wy * state.viewport.scale;
    renderViewport();
    renderMinimap();
  }

  // === Mode, Tool & Panel Controls ===
  function updateModeUI() {
    if (dom.app) {
      dom.app.setAttribute("data-mode", state.mode);
      dom.app.setAttribute("data-tool", state.tool);
    }
    if (dom.modeSwitch) {
      dom.modeSwitch.querySelectorAll("button[data-mode]").forEach(function (btn) {
        const isActive = btn.getAttribute("data-mode") === state.mode;
        btn.classList.toggle("is-active", isActive);
        btn.setAttribute("aria-pressed", String(isActive));
      });
    }
    if (dom.toolRail) {
      dom.toolRail.querySelectorAll("button[data-tool]").forEach(function (btn) {
        const isActive = state.mode === "annotate" && btn.getAttribute("data-tool") === state.tool;
        btn.classList.toggle("is-active", isActive);
        btn.setAttribute("aria-pressed", String(isActive));
      });
    }
    if (dom.interactBanner) {
      const target = state.tree.nodes[state.activeInteractNodeId];
      dom.interactBanner.classList.toggle("is-hidden", state.mode !== "interact" || Boolean(target));
    }
  }

  // Return keyboard focus to the viewer so shortcuts keep working after leaving an iframe
  function releaseIframeFocus() {
    const active = document.activeElement;
    if (active && active.tagName === "IFRAME") {
      active.blur();
      window.focus();
    }
  }

  function setMode(mode, nodeId) {
    if (mode !== "nav" && mode !== "interact" && mode !== "annotate") {
      return;
    }

    if (mode === "interact") {
      const targetId = resolveInteractNodeId(nodeId);
      state.mode = "interact";
      state.activeInteractNodeId = targetId;
      if (targetId) {
        if (state.viewport.scale < state.viewport.lodThreshold) {
          const node = state.tree.nodes[targetId];
          if (node) {
            const vp = getViewportRect();
            const targetScale = Math.max(0.6, state.viewport.lodThreshold + 0.15);
            state.viewport.scale = clamp(targetScale, state.viewport.minScale, state.viewport.maxScale);
            state.viewport.panX = vp.width / 2 - (node.x + node.width / 2) * state.viewport.scale;
            state.viewport.panY = vp.height / 2 - (node.y + node.height / 2) * state.viewport.scale;
            renderViewport();
            renderMinimap();
          }
        }
      }
    } else {
      state.mode = mode;
      state.activeInteractNodeId = null;
      releaseIframeFocus();
    }

    updateModeUI();
    if (StudyMap.layout && typeof StudyMap.layout.renderTreeNodes === "function") {
      StudyMap.layout.renderTreeNodes();
    }
    renderMinimap();
    bus.emit("mode:change", {
      mode: state.mode,
      activeInteractNodeId: state.activeInteractNodeId
    });
  }

  // === Repeated Clicks on a Textbook Page ===
  // Two clicks start interacting, three open the page in a new tab. The iframe stays out of
  // reach until the sequence ends; otherwise it would swallow the remaining clicks.
  function endPageClicks() {
    clearTimeout(interaction.pageClickTimer);
    interaction.pageClicks = null;
    if (dom.app) dom.app.classList.remove("is-counting-clicks");
  }

  function isNearPageClicks(e) {
    const clicks = interaction.pageClicks;
    return Boolean(clicks) && Math.hypot(e.clientX - clicks.x, e.clientY - clicks.y) <= MULTI_CLICK_DISTANCE;
  }

  function countPageClick(e) {
    let clicks = isNearPageClicks(e) ? interaction.pageClicks : null;
    if (!clicks) {
      const card = e.target.closest(".node-card[data-node-id]");
      const node = card && state.tree.nodes[card.getAttribute("data-node-id")];
      if (!node || node.isVirtual) return null;
      clicks = {
        nodeId: node.id,
        count: 0,
        x: e.clientX,
        y: e.clientY,
        startMode: state.mode,
        startViewport: Object.assign({}, state.viewport)
      };
    }
    endPageClicks();
    clicks.count += 1;
    interaction.pageClicks = clicks;
    interaction.pageClickTimer = setTimeout(endPageClicks, MULTI_CLICK_MS);
    if (dom.app) dom.app.classList.add("is-counting-clicks");
    return clicks;
  }

  function openPageInNewTab(nodeId) {
    const link = dom.treeNodesLayer.querySelector('.node-card[data-node-id="' + nodeId + '"] .node-open-link');
    if (link) link.click();
  }

  function handlePageClick(e) {
    if (e.target.closest(".node-read-toggle")) {
      endPageClicks();
      return;
    }
    if (e.target.closest(".node-open-link")) {
      // Only a mouse click can end a drag; detail is 0 for keyboard and scripted clicks
      if (e.detail > 0 && interaction.lastPointerDragged) e.preventDefault();
      return;
    }
    if (state.mode === "annotate" || interaction.lastPointerDragged) {
      endPageClicks();
      return;
    }
    const clicks = countPageClick(e);
    if (!clicks) return;
    if (clicks.count === 3) {
      endPageClicks();
      openPageInNewTab(clicks.nodeId);
      // The second click may have changed the mode and zoomed in
      if (clicks.startMode === "nav") {
        Object.assign(state.viewport, clicks.startViewport);
        setMode("nav");
        renderViewport();
      }
      return;
    }
    const isSelected = state.mode === "interact" && state.activeInteractNodeId === clicks.nodeId;
    if (!isSelected && (clicks.count === 2 || state.mode === "interact")) {
      setMode("interact", clicks.nodeId);
    }
  }

  function activateTool(tool) {
    state.tool = tool;
    if (state.mode !== "annotate") {
      setMode("annotate");
    } else {
      updateModeUI();
    }
    if (StudyMap.annotations && typeof StudyMap.annotations.setTool === "function") {
      StudyMap.annotations.setTool(tool);
    } else {
      bus.emit("tool:change", { tool: tool });
    }
  }

  function openSearchBar() {
    state.ui.searchOpen = true;
    if (dom.searchBar) {
      dom.searchBar.classList.remove("is-hidden");
    }
    if (dom.btnToggleSearch) {
      dom.btnToggleSearch.classList.add("is-active");
    }
    if (dom.searchInput) {
      dom.searchInput.focus();
      dom.searchInput.select();
    }
    bus.emit("ui:panels", { searchOpen: true });
  }

  function closeSearchBar() {
    state.ui.searchOpen = false;
    if (dom.searchBar) {
      dom.searchBar.classList.add("is-hidden");
    }
    if (dom.btnToggleSearch) {
      dom.btnToggleSearch.classList.remove("is-active");
    }
    bus.emit("ui:panels", { searchOpen: false });
  }

  // Both panels open at the same place, so the one that opens closes the other. The records close themselves
  function closeSearchForRecords(opened) {
    if (state.ui.searchOpen && opened.recordPanelOpen) closeSearchBar();
  }

  // === Full Screen ===
  function toggleFullscreen() {
    const doc = global.document;
    if (doc.fullscreenElement) {
      doc.exitFullscreen();
      return;
    }
    doc.documentElement.requestFullscreen().then(keepEscapeKey, function () {
      StudyMap.annotations.showToast("全画面にできませんでした");
    });
  }

  // In full screen, browsers use Escape to leave it and the viewer never gets the key. Browsers that can
  // hand the key over do so, and handleEscape leaves full screen as its last step.
  function keepEscapeKey() {
    const keyboard = global.navigator.keyboard;
    if (keyboard && keyboard.lock) keyboard.lock(["Escape"]).catch(function () {});
  }

  function renderFullscreenButton() {
    const isFullscreen = Boolean(global.document.fullscreenElement);
    dom.btnFullscreen.classList.toggle("is-active", isFullscreen);
    dom.btnFullscreen.setAttribute("aria-pressed", String(isFullscreen));
    dom.btnFullscreen.title = isFullscreen ? "全画面表示を終了" : "全画面表示";
  }

  // === Keyboard & Cross-Frame Shortcut Dispatch ===
  function handleEscape() {
    if (state.selection && state.selection.editingId) {
      bus.emit("escape:pressed", { stage: "editing" });
      return;
    }
    if (state.ui.searchOpen) {
      closeSearchBar();
      return;
    }
    if (state.mode === "annotate" && state.selection && state.selection.ids.length > 0) {
      bus.emit("escape:pressed", { stage: "selection" });
      return;
    }
    if (state.mode !== "nav") {
      setMode("nav");
      return;
    }
    if (global.document.fullscreenElement) global.document.exitFullscreen();
  }

  function handleShortcut(payload, originalEvent) {
    if (!payload) return;
    if (originalEvent && originalEvent.defaultPrevented) return;

    const key = String(payload.key || "");
    const lower = key.toLowerCase();
    const ctrlOrMeta = Boolean(payload.ctrlKey || payload.metaKey);
    const shift = Boolean(payload.shiftKey);
    const alt = Boolean(payload.altKey);
    const editable = originalEvent ? isEditableElement(originalEvent.target) : false;

    if (ctrlOrMeta && lower === "s") {
      if (originalEvent) originalEvent.preventDefault();
      if (StudyMap.persistence && typeof StudyMap.persistence.saveHtml === "function") {
        StudyMap.persistence.saveHtml();
      }
      return;
    }

    if (ctrlOrMeta && lower === "f") {
      if (originalEvent) originalEvent.preventDefault();
      openSearchBar();
      return;
    }

    if (key === "Escape") {
      if (originalEvent) originalEvent.preventDefault();
      handleEscape();
      return;
    }

    if (editable) return;

    if (ctrlOrMeta && lower === "z") {
      if (originalEvent) originalEvent.preventDefault();
      if (StudyMap.annotations) {
        if (shift && typeof StudyMap.annotations.redo === "function") {
          StudyMap.annotations.redo();
        } else if (!shift && typeof StudyMap.annotations.undo === "function") {
          StudyMap.annotations.undo();
        }
      }
      return;
    }

    if (ctrlOrMeta && lower === "y") {
      if (originalEvent) originalEvent.preventDefault();
      if (StudyMap.annotations && typeof StudyMap.annotations.redo === "function") {
        StudyMap.annotations.redo();
      }
      return;
    }

    if ((key === "Delete" || key === "Backspace") && !ctrlOrMeta && !alt) {
      if (state.mode === "annotate" && StudyMap.annotations && typeof StudyMap.annotations.deleteSelected === "function") {
        if (originalEvent) originalEvent.preventDefault();
        StudyMap.annotations.deleteSelected();
      }
      return;
    }

    if (ctrlOrMeta || alt) return;
    // Never treat letters as shortcuts while a text editor is open
    if (state.selection.editingId) return;

    switch (lower) {
      case "h":
        if (originalEvent) originalEvent.preventDefault();
        setMode("nav");
        break;
      case "i":
        if (originalEvent) originalEvent.preventDefault();
        setMode("interact");
        break;
      case "v":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("select");
        break;
      case "n":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("sticky");
        break;
      case "t":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("text");
        break;
      case "p":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("pen");
        break;
      case "s":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("shape");
        break;
      case "l":
        if (originalEvent) originalEvent.preventDefault();
        activateTool("connector");
        break;
      case "0":
        if (originalEvent) originalEvent.preventDefault();
        fitAll();
        break;
      default:
        break;
    }
  }

  // === Typing on the Map ===
  // To keep what is typed in sight, the browser scrolls the map. The map is moved by as much instead
  function moveByScroll() {
    const dx = dom.viewport.scrollLeft - dom.world.offsetLeft;
    const dy = dom.viewport.scrollTop - dom.world.offsetTop;
    if (!dx && !dy) return;
    dom.viewport.scrollTo(dom.world.offsetLeft, dom.world.offsetTop);
    panBy(-dx, -dy);
  }

  // While a note is typed, there is room to scroll on every side of the map, and the panels on the right are left out
  function setTyping(isTyping) {
    moveByScroll();
    const reach = dom.viewport.getBoundingClientRect().right - dom.rightSide.getBoundingClientRect().left;
    dom.viewport.style.setProperty("--panel-reach", reach + "px");
    dom.viewport.classList.toggle("is-typing", isTyping);
    dom.viewport.scrollTo(dom.world.offsetLeft, dom.world.offsetTop);
  }

  // === Pointer & Event Binding ===
  function bindEvents() {
    if (dom.viewport) {
      dom.viewport.addEventListener(
        "pointerdown",
        function (e) {
          const isMiddle = e.button === 1;
          const isSpaceLeft = e.button === 0 && interaction.spaceDown;
          const isNavLeft = e.button === 0 && state.mode !== "annotate";

          if (!isMiddle && !isSpaceLeft && !isNavLeft) return;

          if (isMiddle || isSpaceLeft) {
            e.preventDefault();
            e.stopPropagation();
          }

          interaction.panning = true;
          interaction.panMoved = false;
          interaction.lastPointerDragged = false;
          interaction.panPointerId = e.pointerId;
          interaction.panStartClientX = e.clientX;
          interaction.panStartClientY = e.clientY;
          interaction.panStartX = state.viewport.panX;
          interaction.panStartY = state.viewport.panY;
        },
        true
      );

      dom.viewport.addEventListener(
        "wheel",
        function (e) {
          e.preventDefault();
          if (e.ctrlKey) {
            pinchAt(e.deltaY, e.clientX, e.clientY);
          } else {
            zoomByAmount(e.deltaY * WHEEL_ZOOM_RATE, e.clientX, e.clientY);
          }
        },
        { passive: false }
      );
      dom.viewport.addEventListener("click", handlePageClick);
      dom.viewport.addEventListener("scroll", moveByScroll);
    }

    global.addEventListener("pointermove", function (e) {
      if (interaction.pageClicks && !isNearPageClicks(e)) endPageClicks();
      if (interaction.minimapDragging) {
        navigateMinimapTo(e.clientX, e.clientY);
        return;
      }
      if (!interaction.panning || e.pointerId !== interaction.panPointerId) return;
      const dx = e.clientX - interaction.panStartClientX;
      const dy = e.clientY - interaction.panStartClientY;
      if (!interaction.panMoved && Math.hypot(dx, dy) > 3) {
        interaction.panMoved = true;
        if (dom.app) dom.app.classList.add("is-panning");
      }
      if (interaction.panMoved) {
        state.viewport.panX = interaction.panStartX + dx;
        state.viewport.panY = interaction.panStartY + dy;
        renderViewport();
        renderMinimap();
      }
    });

    function stopPointerOps(e) {
      if (interaction.minimapDragging) {
        interaction.minimapDragging = false;
      }
      if (interaction.panning && (e.pointerId === undefined || e.pointerId === interaction.panPointerId)) {
        interaction.panning = false;
        interaction.lastPointerDragged = interaction.panMoved;
        interaction.panMoved = false;
        interaction.panPointerId = null;
        if (dom.app) dom.app.classList.remove("is-panning");
      }
    }

    global.addEventListener("pointerup", stopPointerOps);
    global.addEventListener("pointercancel", stopPointerOps);

    if (dom.minimapCanvas) {
      dom.minimapCanvas.addEventListener("pointerdown", function (e) {
        if (e.button !== 0) return;
        e.preventDefault();
        interaction.minimapDragging = true;
        navigateMinimapTo(e.clientX, e.clientY);
      });
    }

    if (dom.modeSwitch) {
      dom.modeSwitch.addEventListener("click", function (e) {
        const modeBtn = e.target.closest("button[data-mode]");
        if (modeBtn) setMode(modeBtn.getAttribute("data-mode"));
      });
    }
    if (dom.toolRail) {
      dom.toolRail.addEventListener("click", function (e) {
        const toolBtn = e.target.closest("button[data-tool]");
        if (toolBtn) activateTool(toolBtn.getAttribute("data-tool"));
      });
    }
    if (dom.btnZoomIn) {
      dom.btnZoomIn.addEventListener("click", function () {
        zoomAt(1.25);
      });
    }
    if (dom.btnZoomOut) {
      dom.btnZoomOut.addEventListener("click", function () {
        zoomAt(0.8);
      });
    }

    if (dom.btnExitInteract) {
      dom.btnExitInteract.addEventListener("click", function () {
        setMode("nav");
      });
    }
    if (dom.btnFitAll) {
      dom.btnFitAll.addEventListener("click", fitAll);
    }
    if (dom.btnFullscreen) {
      dom.btnFullscreen.hidden = !global.document.fullscreenEnabled;
      dom.btnFullscreen.addEventListener("click", toggleFullscreen);
      global.document.addEventListener("fullscreenchange", renderFullscreenButton);
    }
    if (dom.btnToggleSearch) {
      dom.btnToggleSearch.addEventListener("click", function () {
        if (state.ui.searchOpen) {
          closeSearchBar();
        } else {
          openSearchBar();
        }
      });
    }
    if (dom.searchClose) {
      dom.searchClose.addEventListener("click", closeSearchBar);
    }

    global.document.addEventListener("keydown", function (e) {
      if (e.code === "Space" && !isEditableElement(e.target)) {
        if (!interaction.spaceDown) {
          interaction.spaceDown = true;
          if (dom.app) dom.app.classList.add("is-space-panning");
        }
        e.preventDefault();
        return;
      }
      handleShortcut(
        {
          key: e.key,
          code: e.code,
          ctrlKey: e.ctrlKey,
          metaKey: e.metaKey,
          shiftKey: e.shiftKey,
          altKey: e.altKey
        },
        e
      );
    });

    global.document.addEventListener("keyup", function (e) {
      if (e.code === "Space" && interaction.spaceDown) {
        interaction.spaceDown = false;
        if (dom.app) dom.app.classList.remove("is-space-panning");
      }
    });

    global.addEventListener("blur", function () {
      interaction.spaceDown = false;
      interaction.panning = false;
      interaction.minimapDragging = false;
      if (dom.app) {
        dom.app.classList.remove("is-space-panning");
        dom.app.classList.remove("is-panning");
      }
    });

    global.addEventListener("message", function (event) {
      const data = event && event.data;
      if (!data) return;
      if (data.type === "viewer-shortcut") {
        handleShortcut(data, null);
      } else if (data.type === "viewer-pinch") {
        handleFramePinch(event);
      }
    });

    global.addEventListener("resize", function () {
      renderViewport();
      renderMinimap();
    });

    bus.on("layout:updated", function () {
      renderViewport();
      renderMinimap();
    });
    bus.on("annotations:changed", function () {
      renderMinimap();
    });
    bus.on("records:changed", function () {
      renderMinimap();
    });
    bus.on("tool:change", function () {
      updateModeUI();
    });
    bus.on("ui:panels", closeSearchForRecords);
  }

  // === Initialization ===
  function cacheDom() {
    const doc = global.document;
    dom.app = doc.getElementById("app");
    dom.viewport = doc.getElementById("canvas-viewport");
    dom.world = doc.getElementById("canvas-world");
    dom.rightSide = doc.getElementById("right-side");
    dom.treeNodesLayer = doc.getElementById("tree-nodes-layer");
    dom.modeSwitch = doc.getElementById("mode-switch");
    dom.toolRail = doc.getElementById("tool-rail");
    dom.zoomLabel = doc.getElementById("zoom-label");
    dom.btnZoomIn = doc.getElementById("btn-zoom-in");
    dom.btnZoomOut = doc.getElementById("btn-zoom-out");
    dom.interactBanner = doc.getElementById("interact-banner");
    dom.btnExitInteract = doc.getElementById("btn-exit-interact");
    dom.btnFitAll = doc.getElementById("btn-fit-all");
    dom.btnFullscreen = doc.getElementById("btn-fullscreen");
    dom.btnToggleSearch = doc.getElementById("btn-toggle-search");
    dom.searchBar = doc.getElementById("search-bar");
    dom.searchInput = doc.getElementById("search-input");
    dom.searchClose = doc.getElementById("search-close");
    dom.minimapCanvas = doc.getElementById("minimap-canvas");
  }

  function init() {
    if (interaction.initialized) return;
    interaction.initialized = true;
    cacheDom();
    bindEvents();
    updateModeUI();
    renderViewport();
    renderMinimap();
  }

  // === Public Exports ===
  StudyMap.state = state;
  StudyMap.bus = bus;
  StudyMap.canvas = {
    init: init,
    setMode: setMode,
    panBy: panBy,
    zoomAt: zoomAt,
    fitAll: fitAll,
    focusWorldRect: focusWorldRect,
    focusWorldPoint: focusWorldPoint,
    focusNode: focusNode,
    openSearch: openSearchBar,
    closeSearch: closeSearchBar,
    getViewportRect: getViewportRect,
    screenToWorld: screenToWorld,
    worldToScreen: worldToScreen,
    getVisibleWorldRect: getVisibleWorldRect,
    setTyping: setTyping,
    renderViewport: renderViewport,
    renderMinimap: renderMinimap
  };
})(window);
