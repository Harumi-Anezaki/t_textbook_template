(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The toolbar that floats above a selected line: how the line looks, its colour, its label, a copy, deletion
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const LINE_GAP = 14;
  // On the map: how far the label of a selected line reaches below it
  const LABEL_REACH = 24;
  const EDGE_GAP = 8;
  // What is changed here is also used for the next line. Its style comes from the tool panel instead
  const KEPT_OPTIONS = { color: "connectorColor", strokeWidth: "connectorWidth", dash: "connectorDash" };

  const dom = {};
  let popups = [];
  let palette = null;
  let lines = [];
  let isChanging = false;
  let initialized = false;

  // === Selected Lines ===
  function getSelectedLines() {
    const state = StudyMap.state;
    if (state.mode !== "annotate" || state.tool !== "select" || state.selection.editingId) return [];
    if (StudyMap.annotations.isDragging()) return [];
    const selected = state.annotations.items.filter(function (item) {
      return item.visible && state.selection.ids.indexOf(item.id) !== -1;
    });
    const isLinesOnly = selected.every(function (item) {
      return item.type === "connector" && !item.locked;
    });
    return isLinesOnly ? selected : [];
  }

  function change(key, value) {
    if (KEPT_OPTIONS[key]) StudyMap.state.toolOptions[KEPT_OPTIONS[key]] = value;
    isChanging = true;
    StudyMap.annotations.applyOptionToSelected(["connector"], key, value);
    isChanging = false;
  }

  function finishChange() {
    StudyMap.annotations.finishOptionChange();
    if (lines.length) showLook();
  }

  // === Place ===
  // The part of the window that no bar or open panel covers
  function getFreeArea() {
    function edge(id, side, fallback) {
      const element = global.document.getElementById(id);
      return element.classList.contains("is-hidden") ? fallback : element.getBoundingClientRect()[side];
    }
    return {
      left: Math.max(edge("tool-rail", "right", 0), edge("layer-panel", "right", 0)) + EDGE_GAP,
      right: Math.min(edge("search-bar", "left", global.innerWidth), edge("record-panel", "left", global.innerWidth)) -
        EDGE_GAP,
      top: edge("toolbar", "bottom", 0) + EDGE_GAP,
      bottom: global.innerHeight - EDGE_GAP
    };
  }

  function getLinesBox() {
    const rects = lines.map(StudyMap.annotations.getItemWorldRect);
    const from = StudyMap.canvas.worldToScreen(
      Math.min.apply(null, rects.map(function (rect) { return rect.x; })),
      Math.min.apply(null, rects.map(function (rect) { return rect.y; }))
    );
    const to = StudyMap.canvas.worldToScreen(
      Math.max.apply(null, rects.map(function (rect) { return rect.x + rect.width; })),
      Math.max.apply(null, rects.map(function (rect) { return rect.y + rect.height; }))
    );
    const hasLabel = lines.some(function (line) { return line.data.label; });
    const labelReach = hasLabel ? LABEL_REACH * StudyMap.state.viewport.scale : 0;
    return { left: from.x, top: from.y, right: to.x, bottom: to.y + labelReach };
  }

  // Above the visible part of the line, or below it when there is no room. Out of sight along with the line
  function place() {
    if (!lines.length) return;
    const area = getFreeArea();
    const box = getLinesBox();
    const isInView = box.right > area.left && box.left < area.right && box.bottom > area.top && box.top < area.bottom;
    dom.toolbar.classList.toggle("is-hidden", !isInView);
    if (!isInView) return;
    const width = dom.toolbar.offsetWidth;
    const height = dom.toolbar.offsetHeight;
    const gap = LINE_GAP + Math.max.apply(null, lines.map(StudyMap.annotations.getLineReach));
    const middle = (Math.max(box.left, area.left) + Math.min(box.right, area.right)) / 2;
    const above = box.top - gap - height;
    const below = box.bottom + gap;
    const top = above >= area.top ? above : below + height <= area.bottom ? below : area.top;
    dom.toolbar.style.left = Math.max(area.left, Math.min(area.right - width, middle - width / 2)) + "px";
    dom.toolbar.style.top = top + "px";
    placePopups();
  }

  function placePopups() {
    const toolbar = dom.toolbar.getBoundingClientRect();
    popups.forEach(function (popup) {
      if (!popup.isOpen()) return;
      popup.element.style.maxHeight = "";
      const roomAbove = toolbar.top - EDGE_GAP * 2;
      const roomBelow = global.innerHeight - toolbar.bottom - EDGE_GAP * 2;
      const isAbove = popup.element.offsetHeight > roomBelow && roomAbove > roomBelow;
      popup.element.classList.toggle("is-above", isAbove);
      popup.element.style.maxHeight = (isAbove ? roomAbove : roomBelow) + "px";
    });
  }

  // === Rendering ===
  function markButtons(attribute, value) {
    dom.toolbar.querySelectorAll("[" + attribute + "]").forEach(function (button) {
      const isActive = button.getAttribute(attribute) === value;
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-pressed", String(isActive));
    });
  }

  function showLook() {
    const look = lines[0].data;
    dom.colorDot.style.backgroundColor = look.color;
    dom.width.value = String(look.strokeWidth);
    markButtons("data-line-style", look.style);
    markButtons("data-line-dash", look.dash);
    // The outline of a block arrow is always whole
    dom.dashes.classList.toggle("is-hidden", lines.every(function (line) { return line.data.isBlock; }));
    dom.label.classList.toggle("is-hidden", lines.length > 1);
    if (dom.colorPopup.isOpen()) palette.show(look.color);
  }

  // What is done with the toolbar never moves it, even when the line takes on another shape
  function sync() {
    lines = getSelectedLines();
    dom.toolbar.classList.toggle("is-hidden", !lines.length);
    if (!lines.length) {
      closePopups();
      return;
    }
    showLook();
    if (!isChanging) place();
  }

  function closePopups() {
    popups.forEach(function (popup) {
      popup.close();
    });
  }

  function togglePopup(popup) {
    const wasOpen = popup.isOpen();
    closePopups();
    if (wasOpen) return;
    popup.open();
    showLook();
    placePopups();
  }

  // === Initialization ===
  function createPopup(id) {
    return StudyMap.palette.createPopup(dom.toolbar, global.document.getElementById(id));
  }

  function onClick(id, handler) {
    global.document.getElementById(id).addEventListener("click", handler);
  }

  function init() {
    if (initialized) return;
    const doc = global.document;
    dom.toolbar = doc.getElementById("line-toolbar");
    if (!dom.toolbar) return;
    initialized = true;
    dom.colorDot = doc.querySelector("#btn-line-color .look-dot");
    dom.width = doc.getElementById("line-width");
    dom.dashes = doc.getElementById("line-dashes");
    dom.label = doc.getElementById("btn-line-label");
    dom.lookPopup = createPopup("line-look-popup");
    dom.colorPopup = createPopup("line-color-popup");
    popups = [dom.lookPopup, dom.colorPopup];
    palette = StudyMap.palette.createPalette(function (color) {
      change("color", color);
    }, finishChange);
    dom.colorPopup.element.appendChild(palette.element);

    onClick("btn-line-look", function () {
      togglePopup(dom.lookPopup);
    });
    onClick("btn-line-color", function () {
      togglePopup(dom.colorPopup);
    });
    onClick("btn-line-label", function () {
      StudyMap.annotations.startInlineEdit(lines[0].id);
    });
    onClick("btn-line-copy", StudyMap.annotations.duplicateSelectedLines);
    onClick("btn-line-delete", StudyMap.annotations.deleteSelected);
    dom.width.addEventListener("input", function () {
      change("strokeWidth", Number(dom.width.value));
    });
    dom.width.addEventListener("change", finishChange);
    // A focused slider would keep the keyboard shortcuts from working
    dom.width.addEventListener("pointerup", function () {
      dom.width.blur();
    });
    dom.toolbar.querySelectorAll("[data-line-style], [data-line-dash]").forEach(function (button) {
      button.addEventListener("click", function () {
        const style = button.getAttribute("data-line-style");
        if (style) change("style", style);
        else change("dash", button.getAttribute("data-line-dash"));
        finishChange();
      });
    });

    ["annotations:rendered", "tool:change", "mode:change", "ui:panels"].forEach(function (event) {
      StudyMap.bus.on(event, sync);
    });
    StudyMap.bus.on("viewport:changed", place);
    sync();
  }

  // === Public Exports ===
  StudyMap.lineToolbar = {
    init: init
  };
})(window);
