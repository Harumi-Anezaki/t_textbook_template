(function (global) {
  "use strict";

  // === Namespace & Constants ===
  const StudyMap = (global.StudyMap = global.StudyMap || {});

  const SVG_NS = "http://www.w3.org/2000/svg";
  const COLUMN_GAP = 140;
  const SIBLING_GAP = 80;
  const GROUP_GAP = 400;
  // A4 landscape (297 : 210); the number of columns is chosen so that the whole map fits this shape at the largest size
  const TARGET_ASPECT = Math.SQRT2;
  const ORIGIN_X = 60;
  const ORIGIN_Y = 60;
  const CULL_MARGIN = 240;
  const ANCHOR_MARGIN = 40;

  const dom = {
    edgesLayer: null,
    nodesLayer: null
  };

  const cardById = new Map();
  let initialized = false;
  // The column of each top-level group, chosen at the first layout and kept afterwards
  let groupColumns = null;

  // === Helpers ===
  function encodeRelativePath(relPath) {
    if (!relPath) return "";
    const cleaned = String(relPath).replace(/^\.\//, "");
    const encoded = cleaned
      .split("/")
      .filter(function (part) {
        return part.length > 0;
      })
      .map(encodeURIComponent)
      .join("/");
    return "./" + encoded;
  }

  function buildIframeSrc(node) {
    const safeFile = encodeRelativePath(node.file);
    return safeFile + "?nodeId=" + encodeURIComponent(node.id);
  }

  function rectsOverlap(a, b) {
    return (
      a.x < b.x + b.width &&
      a.x + a.width > b.x &&
      a.y < b.y + b.height &&
      a.y + a.height > b.y
    );
  }

  function parseTreeData() {
    const state = StudyMap.state;
    const scriptEl = global.document.getElementById("tree-data");
    let raw = null;
    if (scriptEl && scriptEl.textContent) {
      try {
        raw = JSON.parse(scriptEl.textContent);
      } catch (err) {
        if (global.console && typeof global.console.error === "function") {
          global.console.error("Failed to parse #tree-data:", err);
        }
      }
    }

    const nodes = {};
    const rootIds = raw && Array.isArray(raw.rootIds) ? raw.rootIds.slice() : [];
    const rawNodes = raw && raw.nodes && typeof raw.nodes === "object" ? raw.nodes : {};

    Object.keys(rawNodes).forEach(function (id) {
      const src = rawNodes[id];
      if (!src || !src.id) return;
      const isVirtual = Boolean(src.isVirtual);
      const defaultW = isVirtual ? 280 : 960;
      const defaultH = isVirtual ? 84 : 600;
      const width = Number.isFinite(Number(src.width)) && Number(src.width) > 0 ? Number(src.width) : defaultW;
      const height = Number.isFinite(Number(src.height)) && Number(src.height) > 0 ? Number(src.height) : defaultH;
      nodes[src.id] = {
        id: src.id,
        path: String(src.path || ""),
        segments: Array.isArray(src.segments) ? src.segments.slice() : [],
        title: String(src.title || src.id),
        text: String(src.text || ""),
        quizCount: Number(src.quizCount) > 0 ? Math.floor(Number(src.quizCount)) : 0,
        file: src.file || null,
        thumbnail: src.thumbnail || null,
        isVirtual: isVirtual,
        depth: Number.isFinite(Number(src.depth)) ? Number(src.depth) : 0,
        parentId: src.parentId || null,
        childrenIds: Array.isArray(src.childrenIds) ? src.childrenIds.slice() : [],
        baseWidth: width,
        width: width,
        height: height,
        x: 0,
        y: 0
      };
    });

    state.tree.rootIds = rootIds.filter(function (id) {
      return Boolean(nodes[id]);
    });
    state.tree.nodes = nodes;
  }

  // === Top-Level Groups in Columns, Left-to-Right Tree Inside ===
  function shiftSubtreeY(nodeId, deltaY, visited) {
    if (!deltaY || visited.has(nodeId)) return;
    visited.add(nodeId);
    const node = StudyMap.state.tree.nodes[nodeId];
    if (!node) return;
    node.y += deltaY;
    for (let i = 0; i < node.childrenIds.length; i += 1) {
      shiftSubtreeY(node.childrenIds[i], deltaY, visited);
    }
  }

  // Groups keep their order, going down a column and on to the top of the next one. For each number of
  // columns the split with the lowest tallest column is found, and the number whose map fits the
  // TARGET_ASPECT frame at the largest size wins. Returns the column index of each group, by root id.
  function planGroupColumns(groups) {
    const count = groups.length;
    const sums = [0];
    for (let i = 0; i < count; i += 1) {
      sums[i + 1] = sums[i] + groups[i].height;
    }
    function stackHeight(from, to) {
      return sums[to] - sums[from] + (to - from - 1) * GROUP_GAP;
    }

    // tallest[k][i]: the lowest height of the tallest column when the first i groups fill k columns;
    // lastStart[k][i]: the first group of the last of those columns
    const tallest = [[], []];
    const lastStart = [[], []];
    for (let i = 1; i <= count; i += 1) {
      tallest[1][i] = stackHeight(0, i);
      lastStart[1][i] = 0;
    }
    for (let k = 2; k <= count; k += 1) {
      tallest[k] = [];
      lastStart[k] = [];
      for (let i = k; i <= count; i += 1) {
        tallest[k][i] = Infinity;
        for (let start = k - 1; start < i; start += 1) {
          const height = Math.max(tallest[k - 1][start], stackHeight(start, i));
          // On a tie the last column starts later, so that the earlier columns fill up first
          if (height <= tallest[k][i]) {
            tallest[k][i] = height;
            lastStart[k][i] = start;
          }
        }
      }
    }

    let bestColumns = new Map();
    let bestFrame = Infinity;
    for (let k = 1; k <= count; k += 1) {
      const columnOf = new Map();
      let width = (k - 1) * GROUP_GAP;
      let end = count;
      for (let column = k; column >= 1; column -= 1) {
        const start = lastStart[column][end];
        let columnWidth = 0;
        for (let i = start; i < end; i += 1) {
          columnOf.set(groups[i].rootId, column - 1);
          columnWidth = Math.max(columnWidth, groups[i].width);
        }
        width += columnWidth;
        end = start;
      }
      // The smaller the frame of that shape that holds the map, the larger the map shows in it
      const frame = Math.max(width / TARGET_ASPECT, tallest[k][count]);
      if (frame < bestFrame) {
        bestFrame = frame;
        bestColumns = columnOf;
      }
    }
    return bestColumns;
  }

  function computeLayout() {
    const nodes = StudyMap.state.tree.nodes || {};
    const rootIds = StudyMap.state.tree.rootIds || [];
    const placed = new Set();
    let groupIds = [];

    // Widest node at each level of one group, visited in the same order as layoutSubtree
    function collectLevelWidths(rootId) {
      const widths = [];
      const seen = new Set();
      (function visit(nodeId, level) {
        const node = nodes[nodeId];
        if (!node || placed.has(nodeId) || seen.has(nodeId)) return;
        seen.add(nodeId);
        widths[level] = Math.max(widths[level] || 0, node.width);
        for (let i = 0; i < node.childrenIds.length; i += 1) {
          visit(node.childrenIds[i], level + 1);
        }
      })(rootId, 0);
      return widths;
    }

    function layoutSubtree(nodeId, topY, level, columnX) {
      const node = nodes[nodeId];
      if (!node || placed.has(nodeId)) {
        return { height: 0, centerY: topY };
      }
      placed.add(nodeId);
      groupIds.push(nodeId);

      node.x = columnX[level] !== undefined ? columnX[level] : columnX[0];

      const validChildren = node.childrenIds.filter(function (cid) {
        return Boolean(nodes[cid]) && !placed.has(cid);
      });

      if (validChildren.length === 0) {
        node.y = topY;
        return {
          height: node.height,
          centerY: topY + node.height / 2
        };
      }

      let cursorY = topY;
      let firstChildCenterY = 0;
      let lastChildCenterY = 0;

      for (let i = 0; i < validChildren.length; i += 1) {
        const childId = validChildren[i];
        const res = layoutSubtree(childId, cursorY, level + 1, columnX);
        if (i === 0) {
          firstChildCenterY = res.centerY;
        }
        lastChildCenterY = res.centerY;
        cursorY += res.height + SIBLING_GAP;
      }

      const childrenSpan = Math.max(0, cursorY - SIBLING_GAP - topY);

      if (node.height > childrenSpan) {
        const shiftDown = (node.height - childrenSpan) / 2;
        const shiftVisited = new Set();
        for (let i = 0; i < validChildren.length; i += 1) {
          shiftSubtreeY(validChildren[i], shiftDown, shiftVisited);
        }
        node.y = topY;
        return {
          height: node.height,
          centerY: topY + node.height / 2
        };
      }

      const midChildrenY = (firstChildCenterY + lastChildCenterY) / 2;
      const desiredY = midChildrenY - node.height / 2;
      const minAllowedY = topY;
      const maxAllowedY = topY + childrenSpan - node.height;
      node.y = Math.min(maxAllowedY, Math.max(minAllowedY, desiredY));

      return {
        height: childrenSpan,
        centerY: node.y + node.height / 2
      };
    }

    // Each top-level page and its descendants form a group, laid out with its top-left corner at (0, 0)
    function layoutGroup(rootId) {
      const widths = collectLevelWidths(rootId);
      if (widths.length === 0) return null;
      const columnX = [];
      let x = 0;
      for (let level = 0; level < widths.length; level += 1) {
        columnX[level] = x;
        x += (widths[level] || 280) + COLUMN_GAP;
      }
      groupIds = [];
      const size = layoutSubtree(rootId, 0, 0, columnX);
      return { rootId: rootId, ids: groupIds, width: x - COLUMN_GAP, height: size.height };
    }

    function moveGroup(group, left, top) {
      for (let i = 0; i < group.ids.length; i += 1) {
        const node = nodes[group.ids[i]];
        node.x += left;
        node.y += top;
      }
    }

    const groups = [];
    for (let i = 0; i < rootIds.length; i += 1) {
      const group = layoutGroup(rootIds[i]);
      if (group) groups.push(group);
    }

    // The first layout uses the heights measured by the build. Keeping its columns means that a page
    // that grows only pushes down the groups below it in the same column.
    if (!groupColumns) groupColumns = planGroupColumns(groups);
    const columns = [];
    groups.forEach(function (group) {
      const index = groupColumns.has(group.rootId) ? groupColumns.get(group.rootId) : columns.length;
      if (!columns[index]) columns[index] = [];
      columns[index].push(group);
    });

    // Groups in a column are left-aligned and stacked from the top; columns line up left to right
    let left = ORIGIN_X;
    columns.forEach(function (column) {
      let top = ORIGIN_Y;
      let width = 0;
      column.forEach(function (group) {
        moveGroup(group, left, top);
        top += group.height + GROUP_GAP;
        width = Math.max(width, group.width);
      });
      left += width + GROUP_GAP;
    });

    // Place any remaining unlinked nodes safely to the right of the columns, top-aligned
    Object.keys(nodes).forEach(function (id) {
      if (placed.has(id)) return;
      const group = layoutGroup(id);
      if (!group) return;
      moveGroup(group, left, ORIGIN_Y);
      left += group.width + GROUP_GAP;
    });
  }

  function getNodeRect(nodeId) {
    const node = StudyMap.state.tree.nodes[nodeId];
    if (!node) return null;
    return {
      id: node.id,
      x: node.x,
      y: node.y,
      width: node.width,
      height: node.height
    };
  }

  // The number is shown on its own, so a title that starts with it does not repeat it
  function getPageLabel(node) {
    const title = String(node.title || "").replace(/\s+/g, " ").trim() || node.path || node.id;
    const path = String(node.path || "");
    if (path && title.indexOf(path) === 0) {
      const rest = title.slice(path.length).replace(/^[\s.:：、。_-]+/, "");
      if (rest) return rest;
    }
    return title;
  }

  function findAnchorNodeAt(wx, wy) {
    const nodes = StudyMap.state.tree.nodes || {};
    let bestReal = null;
    let bestRealDist = Infinity;
    let bestVirtual = null;
    let bestVirtualDist = Infinity;

    Object.keys(nodes).forEach(function (id) {
      const node = nodes[id];
      if (!node) return;
      const inside =
        wx >= node.x - ANCHOR_MARGIN &&
        wx <= node.x + node.width + ANCHOR_MARGIN &&
        wy >= node.y - ANCHOR_MARGIN &&
        wy <= node.y + node.height + ANCHOR_MARGIN;
      if (!inside) return;

      const cx = node.x + node.width / 2;
      const cy = node.y + node.height / 2;
      const dist = (wx - cx) * (wx - cx) + (wy - cy) * (wy - cy);

      if (!node.isVirtual) {
        if (dist < bestRealDist) {
          bestRealDist = dist;
          bestReal = node;
        }
      } else if (dist < bestVirtualDist) {
        bestVirtualDist = dist;
        bestVirtual = node;
      }
    });

    return bestReal || bestVirtual;
  }

  // === Tree Edges & LOD/Culled Node Rendering ===
  function renderTreeEdges() {
    const svg = dom.edgesLayer;
    if (!svg) return;
    while (svg.firstChild) {
      svg.removeChild(svg.firstChild);
    }

    const nodes = StudyMap.state.tree.nodes || {};
    Object.keys(nodes).forEach(function (id) {
      const parent = nodes[id];
      if (!parent || !parent.childrenIds) return;
      parent.childrenIds.forEach(function (childId) {
        const child = nodes[childId];
        if (!child) return;

        const x1 = parent.x + parent.width;
        const y1 = parent.y + parent.height / 2;
        const x2 = child.x;
        const y2 = child.y + child.height / 2;
        const handleDx = Math.max(40, Math.abs(x2 - x1) * 0.5);

        const path = global.document.createElementNS(SVG_NS, "path");
        path.setAttribute("class", "tree-edge");
        path.setAttribute("data-from", parent.id);
        path.setAttribute("data-to", child.id);
        path.setAttribute(
          "d",
          "M " +
            x1 +
            " " +
            y1 +
            " C " +
            (x1 + handleDx) +
            " " +
            y1 +
            ", " +
            (x2 - handleDx) +
            " " +
            y2 +
            ", " +
            x2 +
            " " +
            y2
        );
        svg.appendChild(path);
      });
    });
  }

  function createOpenLink(node) {
    const doc = global.document;
    const link = doc.createElement("a");
    link.className = "node-open-link";
    link.href = encodeRelativePath(node.file);
    link.target = "_blank";
    link.rel = "noopener";
    link.title = "新しいタブで開く";
    link.setAttribute("aria-label", node.title + " を新しいタブで開く");
    link.draggable = false;
    // Focusing an off-screen link by Tab would scroll the canvas out of place
    link.tabIndex = -1;

    const icon = doc.createElementNS(SVG_NS, "svg");
    icon.setAttribute("viewBox", "0 0 20 20");
    icon.setAttribute("aria-hidden", "true");
    const path = doc.createElementNS(SVG_NS, "path");
    path.setAttribute("d", "M11 4h5v5M16 4l-7 7M13 11.5V16H4V7h4.5");
    icon.appendChild(path);
    link.appendChild(icon);
    return link;
  }

  // The user marks a page as read here; the mark belongs to the study records
  function createReadToggle(node) {
    const toggle = global.document.createElement("input");
    toggle.type = "checkbox";
    toggle.className = "node-read-toggle";
    toggle.title = "済（読み終えた印）";
    toggle.setAttribute("aria-label", node.title + " を済にする");
    toggle.tabIndex = -1;
    toggle.checked = StudyMap.records.isRead(node.id);
    toggle.addEventListener("change", function () {
      // A focused checkbox would keep the keyboard shortcuts from working
      toggle.blur();
      StudyMap.records.setRead(node.id, toggle.checked);
    });
    return toggle;
  }

  function createNodeCard(node) {
    const doc = global.document;
    const card = doc.createElement("div");
    card.className = "node-card" + (node.isVirtual ? " is-virtual" : "");
    card.setAttribute("data-node-id", node.id);

    // The page shows its own title, so the header holds only the number; the title is its tooltip
    const header = doc.createElement("div");
    header.className = "node-card-header";
    header.title = node.title;
    if (!node.isVirtual) {
      header.appendChild(createReadToggle(node));
      card.classList.toggle("is-read", StudyMap.records.isRead(node.id));
    }

    const pathBadge = doc.createElement("span");
    pathBadge.className = "node-path-badge";
    pathBadge.textContent = node.path || node.id;
    header.appendChild(pathBadge);

    card.appendChild(header);

    if (node.isVirtual) {
      const vBadge = doc.createElement("div");
      vBadge.className = "node-virtual-badge";
      vBadge.textContent = "仮想親ノード（セクション見出し）";
      const vTitle = doc.createElement("div");
      vTitle.className = "node-virtual-title";
      vTitle.textContent = node.title;
      card.appendChild(vBadge);
      card.appendChild(vTitle);
      return {
        card: card,
        contentBox: null,
        mediaEl: null,
        mediaKind: "virtual"
      };
    }

    const contentBox = doc.createElement("div");
    contentBox.className = "node-content-box";
    card.appendChild(contentBox);
    card.appendChild(createOpenLink(node));

    return {
      card: card,
      contentBox: contentBox,
      mediaEl: null,
      mediaKind: "none"
    };
  }

  function setCardMedia(entry, node, kind) {
    if (entry.mediaKind === kind && entry.mediaEl) {
      return;
    }
    const box = entry.contentBox;
    if (!box) return;
    while (box.firstChild) {
      box.removeChild(box.firstChild);
    }

    const doc = global.document;
    if (kind === "iframe" && node.file) {
      const iframe = doc.createElement("iframe");
      iframe.className = "node-frame";
      iframe.name = node.id;
      iframe.dataset.nodeId = node.id;
      iframe.setAttribute("title", node.title);
      iframe.src = buildIframeSrc(node);
      box.appendChild(iframe);
      entry.mediaEl = iframe;
      entry.mediaKind = "iframe";
      return;
    }

    if (kind === "thumb" && node.thumbnail) {
      const img = doc.createElement("img");
      img.className = "node-thumb";
      img.alt = node.title;
      img.draggable = false;
      img.src = encodeRelativePath(node.thumbnail);
      box.appendChild(img);
      entry.mediaEl = img;
      entry.mediaKind = "thumb";
      return;
    }

    const placeholder = doc.createElement("div");
    placeholder.className = "node-culled-placeholder";
    placeholder.textContent = node.title;
    box.appendChild(placeholder);
    entry.mediaEl = placeholder;
    entry.mediaKind = kind;
  }

  function renderTreeNodes() {
    if (!dom.nodesLayer) return;
    renderTreeEdges();

    const state = StudyMap.state;
    const nodes = state.tree.nodes || {};
    const visibleRect =
      StudyMap.canvas && typeof StudyMap.canvas.getVisibleWorldRect === "function"
        ? StudyMap.canvas.getVisibleWorldRect(CULL_MARGIN)
        : { x: -10000, y: -10000, width: 20000, height: 20000 };
    const isCloseLod = state.viewport.scale >= state.viewport.lodThreshold;

    // Remove cards for deleted nodes if any
    cardById.forEach(function (entry, id) {
      if (!nodes[id]) {
        if (entry.card.parentNode) {
          entry.card.parentNode.removeChild(entry.card);
        }
        cardById.delete(id);
      }
    });

    Object.keys(nodes).forEach(function (id) {
      const node = nodes[id];
      let entry = cardById.get(id);
      if (!entry) {
        entry = createNodeCard(node);
        cardById.set(id, entry);
        dom.nodesLayer.appendChild(entry.card);
      }

      const card = entry.card;
      card.style.left = node.x + "px";
      card.style.top = node.y + "px";
      card.style.width = node.width + "px";
      card.style.height = node.height + "px";

      const isInteracting =
        !node.isVirtual &&
        state.mode === "interact" &&
        state.activeInteractNodeId === node.id;
      card.classList.toggle("is-interacting", isInteracting);

      if (node.isVirtual) {
        card.classList.remove("is-culled");
        return;
      }

      const inViewport = rectsOverlap(
        { x: node.x, y: node.y, width: node.width, height: node.height },
        visibleRect
      );

      if (!inViewport) {
        card.classList.add("is-culled");
        setCardMedia(entry, node, "culled");
        return;
      }

      card.classList.remove("is-culled");
      // A page passed during an animated move keeps its image
      if (isCloseLod && (entry.mediaKind === "iframe" || !state.viewport.isAnimating)) {
        setCardMedia(entry, node, "iframe");
      } else {
        setCardMedia(entry, node, node.thumbnail ? "thumb" : "culled");
      }
    });
  }

  // Mounted pages load again and receive their current saved state
  function reloadPages() {
    cardById.forEach(function (entry) {
      if (entry.mediaKind === "iframe") entry.mediaKind = "none";
    });
    renderTreeNodes();
  }

  // === Cross-Frame ResizeObserver Listener & Viewport Anchor Compensation ===
  function resolveNodeFromResizeEvent(event) {
    const data = event && event.data;
    const nodes = StudyMap.state.tree.nodes || {};
    if (data && data.nodeId && nodes[data.nodeId]) {
      return nodes[data.nodeId];
    }
    if (!event || !event.source || !dom.nodesLayer) return null;
    const iframes = dom.nodesLayer.querySelectorAll("iframe.node-frame");
    for (let i = 0; i < iframes.length; i += 1) {
      if (iframes[i].contentWindow === event.source) {
        const nid = iframes[i].dataset.nodeId || iframes[i].name;
        if (nid && nodes[nid]) return nodes[nid];
      }
    }
    return null;
  }

  function handleWindowMessage(event) {
    const data = event && event.data;
    if (!data || data.type !== "node-resize") return;

    const node = resolveNodeFromResizeEvent(event);
    if (!node || node.isVirtual) return;

    const rawH = Number(data.height);
    if (!Number.isFinite(rawH)) return;
    const nextHeight = Math.max(80, Math.ceil(rawH));

    const rawW = Number(data.width);
    const baseW = node.baseWidth || node.width || 960;
    const nextWidth = Number.isFinite(rawW) ? Math.max(baseW, Math.ceil(rawW)) : node.width;

    if (Math.abs(nextHeight - node.height) < 1 && Math.abs(nextWidth - node.width) < 1) {
      return;
    }

    const oldX = node.x;
    const oldY = node.y;

    node.height = nextHeight;
    node.width = nextWidth;
    computeLayout();

    const newX = node.x;
    const newY = node.y;
    const vp = StudyMap.state.viewport;
    vp.panX -= (newX - oldX) * vp.scale;
    vp.panY -= (newY - oldY) * vp.scale;

    renderTreeNodes();
    StudyMap.bus.emit("layout:updated", {
      reason: "node-resize",
      nodeId: node.id
    });
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    initialized = true;

    const doc = global.document;
    dom.edgesLayer = doc.getElementById("tree-edges-layer");
    dom.nodesLayer = doc.getElementById("tree-nodes-layer");

    parseTreeData();
    computeLayout();
    renderTreeNodes();

    StudyMap.bus.on("viewport:changed", renderTreeNodes);
    StudyMap.bus.on("mode:change", renderTreeNodes);
    global.addEventListener("message", handleWindowMessage);

    if (StudyMap.canvas && typeof StudyMap.canvas.fitAll === "function") {
      StudyMap.canvas.fitAll();
    }
  }

  // === Public Exports ===
  StudyMap.layout = {
    init: init,
    computeLayout: computeLayout,
    getNodeRect: getNodeRect,
    getPageLabel: getPageLabel,
    findAnchorNodeAt: findAnchorNodeAt,
    renderTreeNodes: renderTreeNodes,
    reloadPages: reloadPages
  };
})(window);
