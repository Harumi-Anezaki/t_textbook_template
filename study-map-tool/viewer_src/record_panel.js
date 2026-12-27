(function (global) {
  "use strict";

  // === Namespace ===
  // The study records panel: progress, read marks and results page by page, bookmarks, and
  // the reset of everything the file has saved.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const ANIMATED = { animate: true };
  const dom = {};
  let initialized = false;

  // === Formatting ===
  function formatTime(seconds) {
    const minutes = Math.floor(seconds / 60);
    if (minutes < 1) return seconds >= 1 ? "1分未満" : "0分";
    const hours = Math.floor(minutes / 60);
    return hours > 0 ? hours + "時間" + (minutes % 60) + "分" : minutes + "分";
  }

  function describePage(node) {
    return node.path + " " + StudyMap.layout.getPageLabel(node);
  }

  function create(tag, className, text) {
    const el = global.document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  function createButton(className, text, title, onClick) {
    const button = create("button", className, text);
    button.type = "button";
    if (title) {
      button.title = title;
      button.setAttribute("aria-label", title);
    }
    button.addEventListener("click", onClick);
    return button;
  }

  // === Summary ===
  function getTotals(order) {
    const records = StudyMap.records;
    const totals = { read: 0, seconds: 0, questions: 0, answered: 0, correct: 0 };
    order.forEach(function (id) {
      const quiz = records.getQuizResult(id);
      if (records.isRead(id)) totals.read += 1;
      totals.seconds += records.getStudyTime(id);
      totals.questions += quiz.total;
      totals.answered += quiz.answered;
      totals.correct += quiz.correct;
    });
    return totals;
  }

  function addSummaryRow(label, value, extra) {
    const row = create("div", "record-summary-row");
    row.appendChild(create("span", "record-summary-label", label));
    row.appendChild(create("span", "record-summary-value", value));
    if (extra) row.appendChild(extra);
    dom.summary.appendChild(row);
  }

  function renderSummary(order) {
    const totals = getTotals(order);
    dom.summary.replaceChildren();
    const bar = create("span", "record-progress");
    const fill = create("span", "record-progress-fill");
    fill.style.width = (order.length ? (totals.read / order.length) * 100 : 0) + "%";
    bar.appendChild(fill);
    addSummaryRow("読んだ教材", totals.read + " / " + order.length, bar);
    addSummaryRow("学習時間", formatTime(totals.seconds));
    addSummaryRow(
      "クイズ",
      totals.questions
        ? "正解 " + totals.correct + " / 解答 " + totals.answered + "（全 " + totals.questions + " 問）"
        : "クイズはありません"
    );
  }

  // === Bookmarks ===
  function addBookmark() {
    const view = StudyMap.persistence.readView();
    const node = view ? StudyMap.state.tree.nodes[view.nodeId] : null;
    if (!node) return;
    StudyMap.records.addBookmark(view, describePage(node));
    StudyMap.annotations.showToast("現在地をしおりに登録しました");
  }

  function createBookmarkRow(mark) {
    const row = create("div", "record-row bookmark-row");
    const name = create("input", "bookmark-name");
    name.type = "text";
    name.value = mark.name;
    name.maxLength = 60;
    name.setAttribute("aria-label", "しおりの名前");
    name.addEventListener("change", function () {
      StudyMap.records.renameBookmark(mark.id, name.value);
      if (!name.value.trim()) name.value = mark.name;
    });
    name.addEventListener("keydown", function (e) {
      if (e.key === "Enter") name.blur();
    });
    row.appendChild(name);
    row.appendChild(createButton("record-small-btn", "移動", "このしおりの場所へ移動", function () {
      StudyMap.persistence.applyView(mark, ANIMATED);
    }));
    row.appendChild(createButton("record-icon-btn", "×", "このしおりを削除", function () {
      StudyMap.records.removeBookmark(mark.id);
    }));
    return row;
  }

  function renderBookmarks() {
    const marks = StudyMap.records.getBookmarks();
    dom.bookmarks.replaceChildren();
    if (!marks.length) {
      dom.bookmarks.appendChild(create("p", "record-empty", "見ている場所を「現在地を登録」で残せます"));
      return;
    }
    marks.forEach(function (mark) {
      dom.bookmarks.appendChild(createBookmarkRow(mark));
    });
  }

  // === Pages ===
  function createPageRow(node) {
    const records = StudyMap.records;
    const row = create("div", "record-row record-page-row");
    row.setAttribute("data-node-id", node.id);
    const read = create("input", "record-read-toggle");
    read.type = "checkbox";
    read.checked = records.isRead(node.id);
    read.title = "済（読み終えた印）";
    read.setAttribute("aria-label", describePage(node) + " を済にする");
    read.addEventListener("change", function () {
      records.setRead(node.id, read.checked);
    });
    row.appendChild(read);

    const open = createButton("record-page-link", "", describePage(node) + " へ移動", function () {
      StudyMap.pageNav.goTo(node.id);
    });
    open.appendChild(create("span", "record-page-number", node.path));
    open.appendChild(create("span", "record-page-title", StudyMap.layout.getPageLabel(node)));
    row.appendChild(open);

    const quiz = records.getQuizResult(node.id);
    const seconds = records.getStudyTime(node.id);
    const meta = [];
    if (seconds >= 1) meta.push(formatTime(seconds));
    if (quiz.total) meta.push("クイズ " + quiz.correct + "/" + quiz.total);
    row.appendChild(create("span", "record-page-meta", meta.join(" · ")));
    return row;
  }

  // === Rendering ===
  // A rerender would take away a bookmark name that is being typed
  function isEditingName() {
    const active = global.document.activeElement;
    return Boolean(active) && active.classList.contains("bookmark-name") && dom.panel.contains(active);
  }

  function render() {
    if (!StudyMap.state.ui.recordPanelOpen || isEditingName()) return;
    const order = StudyMap.pageNav.getPageOrder();
    renderSummary(order);
    renderBookmarks();
    const scrollTop = dom.body.scrollTop;
    dom.pages.replaceChildren();
    order.forEach(function (id) {
      dom.pages.appendChild(createPageRow(StudyMap.state.tree.nodes[id]));
    });
    dom.body.scrollTop = scrollTop;
  }

  // === Opening & Closing ===
  function setOpen(open) {
    const state = StudyMap.state;
    if (Boolean(state.ui.recordPanelOpen) === open) return;
    state.ui.recordPanelOpen = open;
    dom.panel.classList.toggle("is-hidden", !open);
    dom.toggle.classList.toggle("is-active", open);
    if (open && state.ui.searchOpen) StudyMap.canvas.closeSearch();
    render();
    StudyMap.bus.emit("ui:panels", { recordPanelOpen: open });
  }

  // === Reset Dialog ===
  function openResetDialog() {
    dom.dialog.classList.remove("is-hidden");
    dom.cancel.focus();
  }

  function closeResetDialog() {
    dom.dialog.classList.add("is-hidden");
  }

  function onDialogKeyDown(e) {
    if (dom.dialog.classList.contains("is-hidden") || e.key !== "Escape") return;
    // Esc would otherwise also leave the current mode
    e.preventDefault();
    e.stopPropagation();
    closeResetDialog();
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    const doc = global.document;
    dom.panel = doc.getElementById("record-panel");
    dom.toggle = doc.getElementById("btn-toggle-records");
    dom.body = doc.getElementById("record-panel-body");
    dom.summary = doc.getElementById("record-summary");
    dom.bookmarks = doc.getElementById("bookmark-list");
    dom.pages = doc.getElementById("record-page-list");
    dom.dialog = doc.getElementById("reset-dialog");
    dom.cancel = doc.getElementById("btn-reset-cancel");
    if (!dom.panel || !dom.toggle || !dom.body || !dom.summary || !dom.bookmarks || !dom.pages || !dom.dialog) return;
    initialized = true;

    dom.toggle.addEventListener("click", function () {
      setOpen(!StudyMap.state.ui.recordPanelOpen);
    });
    doc.getElementById("record-close").addEventListener("click", function () {
      setOpen(false);
    });
    doc.getElementById("btn-add-bookmark").addEventListener("click", addBookmark);
    doc.getElementById("btn-reset-all").addEventListener("click", openResetDialog);
    dom.cancel.addEventListener("click", closeResetDialog);
    doc.getElementById("btn-reset-confirm").addEventListener("click", function () {
      closeResetDialog();
      StudyMap.persistence.resetAll();
    });
    dom.dialog.addEventListener("click", function (e) {
      if (e.target === dom.dialog) closeResetDialog();
    });
    global.addEventListener("keydown", onDialogKeyDown, true);

    StudyMap.bus.on("records:changed", render);
    StudyMap.bus.on("records:time", render);
    StudyMap.bus.on("ui:panels", function (payload) {
      if (payload && payload.searchOpen) setOpen(false);
    });
  }

  // === Public Exports ===
  StudyMap.recordPanel = {
    init: init,
    setOpen: setOpen
  };
})(window);
