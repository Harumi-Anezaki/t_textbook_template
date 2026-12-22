(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // Searches page titles, the page text read by the build, and the notes.
  // A match in a page is shown inside the live page, which reports where it is.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const MAX_MATCHES_PER_PAGE = 50;
  const SNIPPET_CONTEXT = 30;
  const READING_SCALE = 1;
  const READING_MARGIN = 48;
  const ANIMATED = { animate: true };
  const ANNOTATION_LABELS = {
    sticky: "付箋",
    text: "テキスト",
    shape: "図形",
    comment: "コメント",
    connector: "接続線",
    frame: "フレーム"
  };

  const dom = {};
  const pageTextCache = new Map();
  let initialized = false;
  let hasJumped = false;
  let lastRequestId = 0;
  let pendingFocus = null;

  // === Text Matching ===
  // Lowercased one character at a time, as the page does, so positions stay the same
  function toSearchKey(text) {
    let key = "";
    for (let i = 0; i < text.length; i += 1) {
      const ch = text.charAt(i);
      const lower = ch.toLowerCase();
      key += lower.length === 1 ? lower : ch;
    }
    return key;
  }

  function normalizeText(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function findMatches(key, query, limit) {
    const found = [];
    let from = 0;
    while (found.length < limit) {
      const at = key.indexOf(query, from);
      if (at === -1) break;
      found.push(at);
      from = at + query.length;
    }
    return found;
  }

  function getPageText(node) {
    let entry = pageTextCache.get(node.id);
    if (!entry) {
      const text = normalizeText(node.text);
      entry = { text: text, key: toSearchKey(text) };
      pageTextCache.set(node.id, entry);
    }
    return entry;
  }

  function getAnnotationText(item) {
    const data = item.data || {};
    if (item.type === "comment") return normalizeText((data.title || "") + " " + (data.text || ""));
    if (item.type === "connector") return normalizeText(data.label);
    if (item.type === "frame") return normalizeText(data.title);
    return normalizeText(data.text);
  }

  // === Search ===
  function search(query) {
    const state = StudyMap.state;
    const raw = String(query || "");
    const key = toSearchKey(normalizeText(raw));
    const results = [];
    const capped = {};
    state.search.query = raw;
    state.search.key = key;

    if (key) {
      const nodes = state.tree.nodes || {};
      Object.keys(nodes).sort().forEach(function (nodeId) {
        const node = nodes[nodeId];
        const label = StudyMap.layout.getPageLabel(node);
        const labelAt = toSearchKey(label).indexOf(key);
        if (labelAt !== -1 || toSearchKey(String(node.path || "")).indexOf(key) !== -1) {
          results.push({ kind: "page", nodeId: nodeId, text: label, start: labelAt, length: key.length });
        }
        if (node.isVirtual) return;
        const page = getPageText(node);
        const matches = findMatches(page.key, key, MAX_MATCHES_PER_PAGE + 1);
        if (matches.length > MAX_MATCHES_PER_PAGE) capped[nodeId] = true;
        matches.slice(0, MAX_MATCHES_PER_PAGE).forEach(function (at, index) {
          results.push({
            kind: "page-text",
            nodeId: nodeId,
            index: index,
            text: page.text,
            start: at,
            length: key.length
          });
        });
      });

      state.annotations.items.forEach(function (item) {
        const text = getAnnotationText(item);
        const at = toSearchKey(text).indexOf(key);
        if (at === -1) return;
        results.push({ kind: "annotation", id: item.id, type: item.type, text: text, start: at, length: key.length });
      });
    }

    state.search.results = results;
    state.search.capped = capped;
    state.search.activeIndex = results.length > 0 ? 0 : -1;
    hasJumped = false;
    pendingFocus = null;
    renderResults();
    sendToAllFrames();
    return results;
  }

  // === Rendering ===
  function appendSnippet(parent, hit, isWhole) {
    const text = hit.text;
    if (hit.start < 0) {
      parent.appendChild(document.createTextNode(text));
      return;
    }
    const from = isWhole ? 0 : Math.max(0, hit.start - SNIPPET_CONTEXT);
    const to = isWhole ? text.length : Math.min(text.length, hit.start + hit.length + SNIPPET_CONTEXT);
    const mark = document.createElement("mark");
    mark.textContent = text.slice(hit.start, hit.start + hit.length);
    parent.appendChild(document.createTextNode((from > 0 ? "…" : "") + text.slice(from, hit.start)));
    parent.appendChild(mark);
    parent.appendChild(document.createTextNode(text.slice(hit.start + hit.length, to) + (to < text.length ? "…" : "")));
  }

  function createRow(className, onClick) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = className;
    row.addEventListener("click", onClick);
    return row;
  }

  function createSpan(className, text) {
    const span = document.createElement("span");
    span.className = className;
    if (text !== undefined) span.textContent = text;
    return span;
  }

  function createGroupTitle(text, count) {
    const title = createSpan("search-group-title", text);
    title.appendChild(createSpan("search-group-count", String(count)));
    return title;
  }

  function createPageRow(node, hit, index, firstIndex, matchCount, isCapped) {
    const row = createRow("search-page-row", function () {
      jumpTo(hit ? index : firstIndex);
    });
    if (hit) row.dataset.resultIndex = String(index);
    row.appendChild(createSpan("search-page-number", node.path || ""));
    const title = createSpan("search-page-title");
    if (hit) {
      appendSnippet(title, hit, true);
    } else {
      title.textContent = StudyMap.layout.getPageLabel(node);
    }
    row.appendChild(title);
    if (matchCount > 0) {
      row.appendChild(createSpan("search-page-count", matchCount + (isCapped ? "+" : "") + "件"));
    }
    return row;
  }

  function renderEmpty(message) {
    const empty = document.createElement("p");
    empty.className = "search-empty";
    empty.textContent = message;
    dom.results.replaceChildren(empty);
  }

  function renderResults() {
    const state = StudyMap.state;
    const results = state.search.results || [];
    const active = state.search.activeIndex;
    const hasQuery = Boolean(state.search.key);
    dom.clear.classList.toggle("is-hidden", !dom.input.value);
    dom.count.textContent = results.length > 0 ? active + 1 + " / " + results.length : hasQuery ? "0件" : "";
    dom.prev.disabled = results.length === 0;
    dom.next.disabled = results.length === 0;

    if (!hasQuery) {
      renderEmpty("教材のタイトル・本文と、付箋やコメントなどの書き込みを検索します");
      return;
    }
    if (results.length === 0) {
      renderEmpty("「" + state.search.query.trim() + "」は見つかりませんでした");
      return;
    }

    const nodes = state.tree.nodes || {};
    const frag = document.createDocumentFragment();
    const pageCount = new Set();
    const noteCount = results.filter(function (hit) {
      if (hit.kind !== "annotation") pageCount.add(hit.nodeId);
      return hit.kind === "annotation";
    }).length;
    let lastNodeId = null;

    results.forEach(function (hit, index) {
      if (hit.kind !== "annotation" && index === 0) {
        frag.appendChild(createGroupTitle("教材", pageCount.size));
      }
      if (hit.kind === "annotation" && (index === 0 || results[index - 1].kind !== "annotation")) {
        frag.appendChild(createGroupTitle("書き込み", noteCount));
      }
      if (hit.kind !== "annotation" && hit.nodeId !== lastNodeId) {
        lastNodeId = hit.nodeId;
        const matchCount = results.filter(function (other) {
          return other.kind === "page-text" && other.nodeId === hit.nodeId;
        }).length;
        const isCapped = Boolean(state.search.capped[hit.nodeId]);
        const pageHit = hit.kind === "page" ? hit : null;
        frag.appendChild(createPageRow(nodes[hit.nodeId], pageHit, index, index, matchCount, isCapped));
        if (pageHit) return;
      }

      const row = createRow("search-result-row", function () {
        jumpTo(index);
      });
      row.dataset.resultIndex = String(index);
      if (hit.kind === "annotation") {
        row.appendChild(createSpan("search-result-kind", ANNOTATION_LABELS[hit.type] || hit.type));
      } else {
        row.classList.add("is-page-text");
      }
      const snippet = createSpan("search-snippet");
      appendSnippet(snippet, hit, false);
      row.appendChild(snippet);
      frag.appendChild(row);
    });

    dom.results.replaceChildren(frag);
    const activeRow = dom.results.querySelector('[data-result-index="' + active + '"]');
    if (activeRow) {
      activeRow.classList.add("is-active");
      if (hasJumped) activeRow.scrollIntoView({ block: "nearest" });
    }
  }

  // === Jumping to a Result ===
  function jumpTo(index) {
    const state = StudyMap.state;
    const results = state.search.results || [];
    if (results.length === 0) return;
    const wrapped = ((index % results.length) + results.length) % results.length;
    const hit = results[wrapped];
    state.search.activeIndex = wrapped;
    hasJumped = true;
    pendingFocus = null;

    if (hit.kind === "annotation") {
      const item = state.annotations.items.find(function (it) {
        return it.id === hit.id;
      });
      if (item) {
        StudyMap.annotations.selectIds([item.id]);
        StudyMap.canvas.focusWorldRect(StudyMap.annotations.getItemWorldRect(item), 80, ANIMATED);
      }
    } else if (hit.kind === "page") {
      StudyMap.canvas.focusNode(hit.nodeId, ANIMATED);
    } else {
      focusPageText(hit);
    }
    renderResults();
    sendToAllFrames();
  }

  function isPageLive(nodeId) {
    return getFrames().some(function (frame) {
      return frame.dataset.nodeId === nodeId;
    });
  }

  // The page is shown live at a readable size; it then reports where the match is.
  // A page already shown live is asked first, so the move goes straight to the match.
  function focusPageText(hit) {
    const rect = StudyMap.layout.getNodeRect(hit.nodeId);
    if (!rect) return;
    lastRequestId += 1;
    if (isPageLive(hit.nodeId)) {
      pendingFocus = { requestId: lastRequestId, nodeId: hit.nodeId, scale: StudyMap.state.viewport.scale };
      return;
    }
    const viewport = StudyMap.canvas.getViewportRect();
    const fitWidth = (viewport.width - READING_MARGIN * 2) / Math.max(1, rect.width);
    const liveScale = StudyMap.state.viewport.lodThreshold * 1.1;
    const scale = Math.max(liveScale, Math.min(READING_SCALE, fitWidth));
    const guessY = rect.y + rect.height * (hit.start / Math.max(1, hit.text.length));
    pendingFocus = { requestId: lastRequestId, nodeId: hit.nodeId, scale: scale };
    focusBesidePanel(rect.x + rect.width / 2, guessY, scale);
  }

  // On a wide screen the match is centered in the space left of this panel
  function focusBesidePanel(wx, wy, scale) {
    const viewport = StudyMap.canvas.getViewportRect();
    const panel = dom.bar.getBoundingClientRect();
    const panelLeft = panel.left - viewport.left;
    let shift = 0;
    if (panel.width > 0 && panelLeft > viewport.width * 0.5) {
      shift = (viewport.width / 2 - panelLeft / 2) / scale;
    }
    StudyMap.canvas.focusWorldPoint(wx + shift, wy, scale, ANIMATED);
  }

  function onLocated(frame, data) {
    if (!pendingFocus || data.requestId !== pendingFocus.requestId || frame.dataset.nodeId !== pendingFocus.nodeId) {
      return;
    }
    const scale = pendingFocus.scale;
    pendingFocus = null;
    const rect = data.rect;
    if (!rect || !Number.isFinite(rect.x) || !Number.isFinite(rect.y)) return;
    const box = frame.getBoundingClientRect();
    const ratio = frame.offsetWidth > 0 ? box.width / frame.offsetWidth : StudyMap.state.viewport.scale;
    const point = StudyMap.canvas.screenToWorld(
      box.left + (rect.x + rect.width / 2) * ratio,
      box.top + (rect.y + rect.height / 2) * ratio
    );
    focusBesidePanel(point.x, point.y, scale);
    if (data.hidden) {
      StudyMap.annotations.showToast("閉じている部分の中にあります。開くと表示されます");
    }
  }

  // === Messages to and from Live Pages ===
  function getFrames() {
    return Array.from(document.querySelectorAll("#tree-nodes-layer iframe.node-frame"));
  }

  function sendToFrame(frame) {
    const state = StudyMap.state;
    const nodeId = frame.dataset.nodeId;
    const hit = (state.search.results || [])[state.search.activeIndex];
    const isActivePage = hasJumped && hit && hit.kind === "page-text" && hit.nodeId === nodeId;
    const isTarget = pendingFocus && pendingFocus.nodeId === nodeId;
    if (!frame.contentWindow) return;
    frame.contentWindow.postMessage(
      {
        type: "search-highlight",
        query: state.ui.searchOpen ? state.search.key || "" : "",
        activeIndex: isActivePage ? hit.index : -1,
        requestId: isTarget ? pendingFocus.requestId : 0
      },
      "*"
    );
  }

  function sendToAllFrames() {
    getFrames().forEach(sendToFrame);
  }

  function handleMessage(event) {
    const data = event.data;
    if (!data || (data.type !== "page-ready" && data.type !== "search-located")) return;
    const frame = getFrames().find(function (item) {
      return event.source && item.contentWindow === event.source;
    });
    if (!frame) return;
    if (data.type === "page-ready") {
      if (StudyMap.state.search.key || pendingFocus) sendToFrame(frame);
    } else {
      onLocated(frame, data);
    }
  }

  // === Controls ===
  // Enter/Escape that only confirm an IME conversion must not move or close
  function isImeKey(e) {
    return e.isComposing || e.keyCode === 229;
  }

  function onInputKeyDown(e) {
    if (isImeKey(e)) return;
    if (e.key === "Enter") {
      e.preventDefault();
      const state = StudyMap.state;
      if (state.search.results.length === 0) return;
      if (!hasJumped && !e.shiftKey) {
        jumpTo(Math.max(0, state.search.activeIndex));
      } else {
        jumpTo(state.search.activeIndex + (e.shiftKey ? -1 : 1));
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      StudyMap.canvas.closeSearch();
    }
  }

  function wireControls() {
    dom.input.addEventListener("input", function () {
      search(dom.input.value);
    });
    dom.input.addEventListener("keydown", onInputKeyDown);
    dom.clear.addEventListener("click", function () {
      dom.input.value = "";
      search("");
      dom.input.focus();
    });
    dom.prev.addEventListener("click", function () {
      jumpTo(StudyMap.state.search.activeIndex - 1);
    });
    dom.next.addEventListener("click", function () {
      jumpTo(StudyMap.state.search.activeIndex + (hasJumped ? 1 : 0));
    });
    StudyMap.bus.on("ui:panels", function (payload) {
      if (!payload || payload.searchOpen === undefined) return;
      if (!payload.searchOpen) pendingFocus = null;
      sendToAllFrames();
    });
    global.addEventListener("message", handleMessage);
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    dom.bar = document.getElementById("search-bar");
    dom.input = document.getElementById("search-input");
    dom.clear = document.getElementById("search-clear");
    dom.count = document.getElementById("search-count");
    dom.prev = document.getElementById("search-prev");
    dom.next = document.getElementById("search-next");
    dom.results = document.getElementById("search-results");
    if (!dom.bar || !dom.input || !dom.results) return;
    initialized = true;
    const state = StudyMap.state;
    state.search = Object.assign({ query: "", key: "", results: [], capped: {}, activeIndex: -1 }, state.search);
    wireControls();
    renderResults();
  }

  // === Public Exports ===
  StudyMap.search = {
    init: init,
    search: search,
    jumpTo: jumpTo
  };
})(window);
