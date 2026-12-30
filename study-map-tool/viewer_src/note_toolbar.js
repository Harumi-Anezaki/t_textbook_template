(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The toolbar that floats above the selected notes. For lines: how they look, their colour, a label, a copy,
  // deletion. For every note: its order among the notes that it overlaps (note_order.js).
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const NOTE_GAP = 14;
  // On the map: how far the label of a selected line reaches below it
  const LABEL_REACH = 24;
  const EDGE_GAP = 8;
  // What is changed here is also used for the next line. Its style comes from the tool panel instead
  const KEPT_OPTIONS = { color: "connectorColor", strokeWidth: "connectorWidth", dash: "connectorDash" };

  const dom = {};
  let popups = [];
  let palette = null;
  let notes = [];
  let isForLines = false;
  let shownScale = 0;
  let isAboveNotes = false;
  let isChanging = false;
  let initialized = false;

  // === Selected Notes ===
  function getSelectedNotes() {
    const state = StudyMap.state;
    if (state.mode !== "annotate" || state.tool !== "select" || state.selection.editingId) return [];
    if (StudyMap.annotations.isDragging()) return [];
    return state.annotations.items.filter(function (item) {
      return state.selection.ids.indexOf(item.id) !== -1;
    });
  }

  function isLine(item) {
    return item.type === "connector";
  }

  function change(key, value) {
    if (KEPT_OPTIONS[key]) StudyMap.state.toolOptions[KEPT_OPTIONS[key]] = value;
    isChanging = true;
    StudyMap.annotations.applyOptionToSelected(["connector"], key, value);
    isChanging = false;
  }

  function finishChange() {
    StudyMap.annotations.finishOptionChange();
    if (notes.length) showLook();
  }

  // === Place ===
  // Left of the side bar, and of the panel that is open beside it
  function getFreeArea() {
    return {
      left: EDGE_GAP,
      right: dom.rightSide.getBoundingClientRect().left - EDGE_GAP,
      top: EDGE_GAP,
      bottom: global.innerHeight - EDGE_GAP
    };
  }

  function getLineBox(line) {
    const rect = StudyMap.annotations.getItemWorldRect(line);
    const from = StudyMap.canvas.worldToScreen(rect.x, rect.y);
    const to = StudyMap.canvas.worldToScreen(rect.x + rect.width, rect.y + rect.height);
    const reach = StudyMap.annotations.getLineReach(line);
    const labelReach = line.data.label ? LABEL_REACH * StudyMap.state.viewport.scale : 0;
    return { left: from.x - reach, top: from.y - reach, right: to.x + reach, bottom: to.y + reach + labelReach };
  }

  // Around all selected notes on the screen, with the handles that stick out of them
  function getNotesBox() {
    const boxes = notes.filter(isLine).map(getLineBox);
    dom.items.querySelectorAll(
      ".ann-item.is-selected:not(.ann-connector), .ann-resize-handle, .ann-rotate-handle"
    ).forEach(function (element) {
      boxes.push(element.getBoundingClientRect());
    });
    return {
      left: Math.min.apply(null, boxes.map(function (box) { return box.left; })),
      top: Math.min.apply(null, boxes.map(function (box) { return box.top; })),
      right: Math.max.apply(null, boxes.map(function (box) { return box.right; })),
      bottom: Math.max.apply(null, boxes.map(function (box) { return box.bottom; }))
    };
  }

  // Above the visible part of the notes, or below them when there is no room. Out of sight along with them
  function place() {
    if (!notes.length) return;
    const area = getFreeArea();
    const box = getNotesBox();
    const view = StudyMap.canvas.getViewportRect();
    const isInView = box.right > 0 && box.left < view.width && box.bottom > 0 && box.top < view.height;
    dom.toolbar.classList.toggle("is-hidden", !isInView);
    if (!isInView) return;
    const width = dom.toolbar.offsetWidth;
    const height = dom.toolbar.offsetHeight;
    const middle = (Math.max(box.left, area.left) + Math.min(box.right, area.right)) / 2;
    const above = box.top - NOTE_GAP - height;
    const below = box.bottom + NOTE_GAP;
    isAboveNotes = above >= area.top;
    const top = isAboveNotes ? above : below + height <= area.bottom ? below : area.top;
    dom.toolbar.style.left = Math.max(area.left, Math.min(area.right - width, middle - width / 2)) + "px";
    dom.toolbar.style.top = top + "px";
    placePopups();
  }

  function placePopups() {
    const toolbar = dom.toolbar.getBoundingClientRect();
    popups.forEach(function (popup) {
      if (!popup.isOpen()) return;
      popup.element.style.maxHeight = "";
      const height = popup.element.offsetHeight;
      const roomAbove = toolbar.top - EDGE_GAP * 2;
      const roomBelow = global.innerHeight - toolbar.bottom - EDGE_GAP * 2;
      // The order opens on the side away from the notes, so that they are seen passing each other
      const isAbove = popup === dom.orderPopup && isAboveNotes
        ? height <= roomAbove
        : height > roomBelow && roomAbove > roomBelow;
      popup.element.classList.toggle("is-above", isAbove);
      popup.element.style.maxHeight = (isAbove ? roomAbove : roomBelow) + "px";
    });
    if (dom.orderPopup.isOpen()) centerOrderPopup(toolbar);
  }

  // Over its button, as far as the free area allows
  function centerOrderPopup(toolbar) {
    const area = getFreeArea();
    const button = dom.order.getBoundingClientRect();
    const width = dom.orderPopup.element.offsetWidth;
    const left = Math.max(area.left, Math.min(area.right, (button.left + button.right + width) / 2) - width);
    dom.orderPopup.element.style.left = left - toolbar.left - dom.toolbar.clientLeft + "px";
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
    const look = notes[0].data;
    dom.colorDot.style.backgroundColor = look.color;
    dom.width.value = String(look.strokeWidth);
    markButtons("data-line-style", look.style);
    markButtons("data-line-dash", look.dash);
    // The outline of a block arrow is always whole
    dom.dashes.classList.toggle("is-hidden", notes.every(function (line) { return line.data.isBlock; }));
    dom.label.classList.toggle("is-hidden", notes.length > 1);
    if (dom.colorPopup.isOpen()) palette.show(look.color);
  }

  // Only the ways that lead past a note can be chosen
  function showOrder() {
    const canMove = { forward: StudyMap.noteOrder.canMove(true), backward: StudyMap.noteOrder.canMove(false) };
    dom.orderSteps.forEach(function (button) {
      button.disabled = !canMove[button.getAttribute("data-order")];
    });
    dom.order.disabled = !canMove.forward && !canMove.backward;
  }

  // Lines always have something to set, other notes only while they overlap. What is done with the toolbar
  // never moves it, even when a line takes on another shape
  function sync() {
    notes = getSelectedNotes();
    isForLines = notes.every(isLine);
    shownScale = StudyMap.state.viewport.scale;
    if (notes.length) showOrder();
    if (!isForLines && dom.order.disabled) notes = [];
    dom.toolbar.classList.toggle("is-hidden", !notes.length);
    dom.toolbar.classList.toggle("is-for-lines", isForLines);
    if (!notes.length) {
      closePopups();
      return;
    }
    if (isForLines) showLook();
    if (!isChanging) place();
  }

  // Lines keep their width on the screen, so the zoom decides what they overlap
  function followView() {
    if (StudyMap.state.viewport.scale === shownScale) place();
    else sync();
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
    if (isForLines) showLook();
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
    dom.toolbar = doc.getElementById("note-toolbar");
    if (!dom.toolbar) return;
    initialized = true;
    dom.items = doc.getElementById("annotation-items-layer");
    dom.rightSide = doc.getElementById("right-side");
    dom.colorDot = doc.querySelector("#btn-line-color .look-dot");
    dom.width = doc.getElementById("line-width");
    dom.dashes = doc.getElementById("line-dashes");
    dom.label = doc.getElementById("btn-line-label");
    dom.order = doc.getElementById("btn-note-order");
    dom.orderSteps = doc.querySelectorAll("#note-order-popup [data-order]");
    dom.lookPopup = createPopup("line-look-popup");
    dom.colorPopup = createPopup("line-color-popup");
    dom.orderPopup = createPopup("note-order-popup");
    popups = [dom.lookPopup, dom.colorPopup, dom.orderPopup];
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
      StudyMap.annotations.startInlineEdit(notes[0].id);
    });
    onClick("btn-note-order", function () {
      togglePopup(dom.orderPopup);
    });
    dom.orderSteps.forEach(function (button) {
      button.addEventListener("click", function () {
        StudyMap.noteOrder.move(button.getAttribute("data-order") === "forward", button.hasAttribute("data-all-the-way"));
      });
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
    StudyMap.bus.on("viewport:changed", followView);
    sync();
  }

  // === Public Exports ===
  StudyMap.noteToolbar = {
    init: init
  };
})(window);
