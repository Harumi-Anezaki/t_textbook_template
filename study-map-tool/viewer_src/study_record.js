(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // Study records kept in the saved file: pages the user marked as read, time spent on each
  // page, quiz results reported by the pages, and bookmarks to places on the map.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const TICK_MS = 1000;
  // Time spent away from the computer is not study time
  const IDLE_LIMIT_MS = 3 * 60 * 1000;
  // Study time does not mark the file as changed; it reaches the browser autosave this often
  const TIME_REPORT_SECONDS = 10;
  const MAX_BOOKMARK_NAME = 60;

  let initialized = false;
  let lastTick = 0;
  let lastActivity = 0;
  let unreportedSeconds = 0;

  // === Normalization ===
  function isPlainObject(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  function toCount(value) {
    const number = Math.floor(Number(value));
    return Number.isFinite(number) && number > 0 ? number : 0;
  }

  function normalizeBookmark(raw) {
    if (!isPlainObject(raw) || typeof raw.nodeId !== "string" || !raw.nodeId) return null;
    const dx = Number(raw.dx);
    const dy = Number(raw.dy);
    const scale = Number(raw.scale);
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || !Number.isFinite(scale) || scale <= 0) return null;
    return {
      id: typeof raw.id === "string" && raw.id ? raw.id : "bm-" + Math.random().toString(36).slice(2, 10),
      name: String(raw.name || "").slice(0, MAX_BOOKMARK_NAME),
      nodeId: raw.nodeId,
      dx: dx,
      dy: dy,
      scale: scale
    };
  }

  // Keys are sorted so that equal records always serialize to the same JSON
  function normalizeRecords(raw) {
    const source = isPlainObject(raw) ? raw : {};
    const records = { readPages: [], studyTime: {}, quizResults: {}, bookmarks: [] };
    if (Array.isArray(source.readPages)) {
      records.readPages = Array.from(new Set(source.readPages.filter(function (id) {
        return typeof id === "string" && id;
      }))).sort();
    }
    if (isPlainObject(source.studyTime)) {
      Object.keys(source.studyTime).sort().forEach(function (id) {
        const seconds = Number(source.studyTime[id]);
        if (Number.isFinite(seconds) && seconds > 0) records.studyTime[id] = seconds;
      });
    }
    if (isPlainObject(source.quizResults)) {
      Object.keys(source.quizResults).sort().forEach(function (id) {
        const result = source.quizResults[id];
        if (!isPlainObject(result)) return;
        const answered = toCount(result.answered);
        if (answered > 0) {
          records.quizResults[id] = {
            total: Math.max(toCount(result.total), answered),
            answered: answered,
            correct: Math.min(toCount(result.correct), answered)
          };
        }
      });
    }
    if (Array.isArray(source.bookmarks)) {
      records.bookmarks = source.bookmarks.map(normalizeBookmark).filter(Boolean);
    }
    return records;
  }

  function getRecords() {
    const state = StudyMap.state;
    if (!state.records) state.records = normalizeRecords(null);
    return state.records;
  }

  // What the saved file holds: whole seconds, and no empty lists
  function serializeRecords() {
    const records = getRecords();
    const result = {};
    const studyTime = {};
    Object.keys(records.studyTime).sort().forEach(function (id) {
      const seconds = Math.round(records.studyTime[id]);
      if (seconds > 0) studyTime[id] = seconds;
    });
    if (records.readPages.length) result.readPages = records.readPages.slice();
    if (Object.keys(studyTime).length) result.studyTime = studyTime;
    if (Object.keys(records.quizResults).length) result.quizResults = JSON.parse(JSON.stringify(records.quizResults));
    if (records.bookmarks.length) result.bookmarks = JSON.parse(JSON.stringify(records.bookmarks));
    return Object.keys(result).length ? result : null;
  }

  // Study time grows while the file is open, so it alone does not count as an unsaved change
  function getContentRecords(raw) {
    const records = normalizeRecords(raw);
    return [records.readPages, records.quizResults, records.bookmarks];
  }

  function markChanged(kind) {
    StudyMap.state.ui.dirty = true;
    StudyMap.bus.emit("records:changed", { kind: kind });
  }

  // === Read Marks ===
  function isPage(nodeId) {
    const node = StudyMap.state.tree.nodes[nodeId];
    return Boolean(node) && !node.isVirtual;
  }

  function isRead(nodeId) {
    return getRecords().readPages.indexOf(nodeId) !== -1;
  }

  function setRead(nodeId, read) {
    if (!isPage(nodeId) || isRead(nodeId) === Boolean(read)) return;
    const records = getRecords();
    records.readPages = read
      ? records.readPages.concat(nodeId).sort()
      : records.readPages.filter(function (id) { return id !== nodeId; });
    syncCards();
    markChanged("read");
  }

  // Cards are created when they first come into view, so they read the mark themselves
  function syncCards() {
    global.document.querySelectorAll(".node-card[data-node-id]").forEach(function (card) {
      const read = isRead(card.getAttribute("data-node-id"));
      card.classList.toggle("is-read", read);
      const toggle = card.querySelector(".node-read-toggle");
      if (toggle) toggle.checked = read;
    });
  }

  // === Quiz Results ===
  function getQuizResult(nodeId) {
    const node = StudyMap.state.tree.nodes[nodeId];
    const saved = getRecords().quizResults[nodeId];
    const total = Math.max(node ? toCount(node.quizCount) : 0, saved ? saved.total : 0);
    return {
      total: total,
      answered: saved ? saved.answered : 0,
      correct: saved ? saved.correct : 0
    };
  }

  function setQuizResult(nodeId, data) {
    const records = getRecords();
    const answered = toCount(data.answered);
    const next = answered > 0
      ? { total: Math.max(toCount(data.total), answered), answered: answered, correct: Math.min(toCount(data.correct), answered) }
      : null;
    if (JSON.stringify(records.quizResults[nodeId] || null) === JSON.stringify(next)) return;
    const changed = Object.assign({}, records.quizResults);
    if (next) changed[nodeId] = next;
    else delete changed[nodeId];
    records.quizResults = normalizeRecords({ quizResults: changed }).quizResults;
    markChanged("quiz");
  }

  // === Study Time ===
  function getStudyTime(nodeId) {
    return getRecords().studyTime[nodeId] || 0;
  }

  // The page being used, or else the page at the center of the screen while it can be read
  function getStudyTarget() {
    const state = StudyMap.state;
    if (state.mode === "interact") {
      return isPage(state.activeInteractNodeId) ? state.activeInteractNodeId : null;
    }
    if (state.viewport.scale < state.viewport.lodThreshold) return null;
    const screen = StudyMap.canvas.getViewportRect();
    const center = StudyMap.canvas.screenToWorld(screen.left + screen.width / 2, screen.top + (screen.height + 40) / 2);
    return Object.keys(state.tree.nodes).find(function (id) {
      const rect = isPage(id) ? StudyMap.layout.getNodeRect(id) : null;
      return Boolean(rect) && center.x >= rect.x && center.x <= rect.x + rect.width &&
        center.y >= rect.y && center.y <= rect.y + rect.height;
    }) || null;
  }

  function noteActivity() {
    lastActivity = Date.now();
  }

  function tick() {
    const now = Date.now();
    const elapsed = Math.min(now - lastTick, TICK_MS * 2);
    lastTick = now;
    if (elapsed <= 0 || global.document.visibilityState !== "visible" || now - lastActivity > IDLE_LIMIT_MS) return;
    const nodeId = getStudyTarget();
    if (!nodeId) return;
    const records = getRecords();
    records.studyTime[nodeId] = getStudyTime(nodeId) + elapsed / 1000;
    unreportedSeconds += elapsed / 1000;
    if (unreportedSeconds >= TIME_REPORT_SECONDS) {
      unreportedSeconds = 0;
      StudyMap.bus.emit("records:time", { nodeId: nodeId });
    }
  }

  // === Bookmarks ===
  function getBookmarks() {
    return getRecords().bookmarks.filter(function (mark) {
      return Boolean(StudyMap.state.tree.nodes[mark.nodeId]);
    });
  }

  function addBookmark(view, name) {
    const mark = normalizeBookmark(Object.assign({}, view, {
      id: "bm-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6),
      name: name
    }));
    if (!mark) return null;
    getRecords().bookmarks.push(mark);
    markChanged("bookmark");
    return mark;
  }

  function renameBookmark(id, name) {
    const mark = getRecords().bookmarks.find(function (item) { return item.id === id; });
    const nextName = String(name || "").trim().slice(0, MAX_BOOKMARK_NAME);
    if (!mark || !nextName || mark.name === nextName) return;
    mark.name = nextName;
    markChanged("bookmark");
  }

  function removeBookmark(id) {
    const records = getRecords();
    const next = records.bookmarks.filter(function (item) { return item.id !== id; });
    if (next.length === records.bookmarks.length) return;
    records.bookmarks = next;
    markChanged("bookmark");
  }

  // === Replacing All Records ===
  function applyRecords(raw) {
    StudyMap.state.records = normalizeRecords(raw);
    unreportedSeconds = 0;
    syncCards();
    StudyMap.bus.emit("records:changed", { kind: "all" });
  }

  // === Messages From Textbook Pages ===
  function handleMessage(event) {
    const data = event.data;
    if (!data || (data.type !== "quiz-result" && data.type !== "page-activity")) return;
    const nodeId = StudyMap.pages.findNodeIdBySource(event.source);
    if (!nodeId) return;
    noteActivity();
    if (data.type === "quiz-result") setQuizResult(nodeId, data);
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    initialized = true;
    getRecords();
    lastTick = Date.now();
    noteActivity();
    ["pointerdown", "pointermove", "keydown", "wheel"].forEach(function (type) {
      global.addEventListener(type, noteActivity, { capture: true, passive: true });
    });
    global.addEventListener("message", handleMessage);
    global.setInterval(tick, TICK_MS);
    syncCards();
  }

  // === Public Exports ===
  StudyMap.records = {
    init: init,
    normalize: normalizeRecords,
    serialize: serializeRecords,
    getContentRecords: getContentRecords,
    apply: applyRecords,
    isRead: isRead,
    setRead: setRead,
    syncCards: syncCards,
    getQuizResult: getQuizResult,
    getStudyTime: getStudyTime,
    getBookmarks: getBookmarks,
    addBookmark: addBookmark,
    renameBookmark: renameBookmark,
    removeBookmark: removeBookmark
  };
})(window);
