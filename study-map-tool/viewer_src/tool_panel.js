(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The bar beside the tool rail, for what the tool in use or the selected note can be set to.
  // A selected line is set with the toolbar above it instead (note_toolbar.js).
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const STICKY_COLORS = [
    ["#f9f0ad", "淡い黄"], ["#fef08a", "黄"], ["#f3d1ae", "淡いオレンジ"], ["#edb880", "オレンジ"],
    ["#efbfbb", "淡い赤"], ["#e8928f", "赤"], ["#f1c4ed", "淡いピンク"], ["#e9a0e3", "ピンク"],
    ["#d2cdfa", "淡い紫"], ["#b7aef5", "紫"], ["#cadafb", "淡い青"], ["#acc4f6", "青"],
    ["#d0eefd", "淡い水色"], ["#b4e4fc", "水色"], ["#c6efeb", "淡い青緑"], ["#a4e4de", "青緑"],
    ["#b8eec1", "淡い緑"], ["#93dd95", "緑"], ["#d4ecaa", "淡い黄緑"], ["#bfe474", "黄緑"],
    ["#f9f9f5", "白"], ["#dadad6", "淡い灰"], ["#ababa3", "灰"], ["#1d1d1d", "黒"]
  ];

  const dom = {};
  let popup = null;
  let palette = null;
  let openLook = null;
  let shownGroups = "";
  let initialized = false;

  // === Settings & Selected Notes ===
  function getOptions() {
    return StudyMap.state.toolOptions;
  }

  function isSelecting() {
    return StudyMap.state.tool === "select";
  }

  function getSelected(type) {
    const state = StudyMap.state;
    return isSelecting() && state.annotations.items.find(function (item) {
      return item.type === type && state.selection.ids.indexOf(item.id) !== -1;
    });
  }

  // The choice is kept for the next note. It changes notes only while they are selected with the select
  // tool: the note made last stays selected when its tool is taken up again
  function choose(option, types, key, value) {
    if (option) getOptions()[option] = value;
    if (isSelecting()) StudyMap.annotations.applyOptionToSelected(types, key, value);
    sync();
  }

  function finishChange() {
    StudyMap.annotations.finishOptionChange();
    sync();
    // Back to the text, when it is being typed
    StudyMap.annotations.focusEditor();
  }

  function getPresetKeys() {
    return StudyMap.state.tool === "highlighter"
      ? { list: "highlighterPresets", index: "highlighterPreset" }
      : { list: "penPresets", index: "penPreset" };
  }

  function changePreset(patch) {
    const keys = getPresetKeys();
    const options = getOptions();
    options[keys.list] = options[keys.list].map(function (preset, index) {
      return index === options[keys.index] ? Object.assign({}, preset, patch) : preset;
    });
    sync();
  }

  // === What the Popup Changes ===
  // `read` gives a colour, with a width where there is one, or nothing when it is out of use
  const LOOKS = {
    preset: {
      read: function () {
        const keys = getPresetKeys();
        return getOptions()[keys.list][getOptions()[keys.index]];
      },
      setColor: function (color) {
        changePreset({ color: color });
      },
      setWidth: function (width) {
        changePreset({ width: width });
      }
    },
    stroke: {
      read: function () {
        const stroke = getSelected("freehand");
        return stroke && { color: stroke.data.color, width: stroke.data.strokeWidth };
      },
      setColor: function (color) {
        choose(null, ["freehand"], "color", color);
      },
      setWidth: function (width) {
        choose(null, ["freehand"], "strokeWidth", width);
      }
    },
    text: {
      read: function () {
        const text = getSelected("text");
        return text && { color: text.data.color };
      },
      setColor: function (color) {
        choose(null, ["text"], "color", color);
      }
    },
    shapeStroke: createShapeLook("shapeStroke", "strokeColor"),
    shapeFill: createShapeLook("shapeFill", "fillColor")
  };

  function createShapeLook(option, key) {
    return {
      read: function () {
        const shape = getSelected("shape");
        return { color: shape ? shape.data[key] : getOptions()[option] };
      },
      setColor: function (color) {
        choose(option, ["shape"], key, color);
      }
    };
  }

  function toggleLook(name) {
    if (popup.isOpen() && openLook === name) {
      popup.close();
      return;
    }
    openLook = name;
    popup.open();
    syncPopup();
  }

  // === Rendering ===
  function setActive(button, isActive) {
    button.classList.toggle("is-active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  }

  function syncGroups() {
    const state = StudyMap.state;
    const selectedTypes = ["sticky", "text", "freehand", "shape"].filter(getSelected);
    let shown = "";
    dom.groups.forEach(function (group) {
      const users = (isSelecting() ? group.dataset.types : group.dataset.tools).split(" ");
      const isShown = state.mode === "annotate" && (isSelecting()
        ? selectedTypes.some(function (type) { return users.indexOf(type) !== -1; })
        : users.indexOf(state.tool) !== -1);
      group.classList.toggle("is-hidden", !isShown);
      if (isShown) shown += group.dataset.types + "/" + group.dataset.tools + ";";
    });
    if (shown === shownGroups) return;
    shownGroups = shown;
    dom.panel.classList.toggle("is-hidden", !shown);
    popup.close();
  }

  function syncDots() {
    dom.panel.querySelectorAll("[data-look]").forEach(function (button) {
      const look = LOOKS[button.dataset.look].read();
      if (look) paintDot(button, look);
    });
    const keys = getPresetKeys();
    getOptions()[keys.list].forEach(function (preset, index) {
      const button = dom.presets.children[index];
      const isActive = index === getOptions()[keys.index];
      paintDot(button, preset);
      setActive(button, isActive);
      button.title = "太さ " + preset.width + (isActive ? "（もう一度押すと、色と太さを変えられます）" : "");
    });
  }

  // A wider pen has a larger dot, but the colour of the thinnest can still be told and the widest still fits
  function paintDot(button, look) {
    const dot = button.querySelector(".look-dot");
    dot.style.backgroundColor = look.color;
    if (!look.width) return;
    const size = Math.round(4 + 3.4 * Math.sqrt(look.width)) + "px";
    dot.style.width = size;
    dot.style.height = size;
  }

  function syncPopup() {
    if (!popup.isOpen()) return;
    const look = LOOKS[openLook].read();
    if (!look) {
      popup.close();
      return;
    }
    palette.show(look.color);
    dom.widthField.classList.toggle("is-hidden", !look.width);
    if (look.width) {
      dom.width.value = String(look.width);
      dom.widthValue.textContent = String(look.width);
    }
  }

  function showFontSize() {
    const sized = getSelected("sticky") || getSelected("text");
    dom.fontSize.value = String(sized ? sized.data.fontSize : getOptions().fontSize);
  }

  function sync() {
    syncGroups();
    if (!shownGroups) return;
    const options = getOptions();
    const sticky = getSelected("sticky");
    const shape = getSelected("shape");
    StudyMap.palette.markSwatch(dom.stickyColors, sticky ? sticky.data.color : options.stickyColor);
    dom.lineKinds.forEach(function (button) {
      setActive(button, button.dataset.lineKind === options.connectorKind);
    });
    dom.shapes.forEach(function (button) {
      setActive(button, button.dataset.shape === (shape ? shape.data.shapeType : options.shapeType));
    });
    if (global.document.activeElement !== dom.fontSize) showFontSize();
    syncDots();
    syncPopup();
  }

  // === Initialization ===
  function buildPresets() {
    getOptions().penPresets.forEach(function (_, index) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "look-btn";
      button.setAttribute("aria-label", "色と太さ " + (index + 1));
      const dot = document.createElement("span");
      dot.className = "look-dot";
      button.appendChild(dot);
      button.addEventListener("click", function () {
        const options = getOptions();
        const key = getPresetKeys().index;
        if (options[key] === index) {
          toggleLook("preset");
        } else {
          options[key] = index;
          sync();
        }
      });
      dom.presets.appendChild(button);
    });
  }

  function buildPopup() {
    const element = global.document.getElementById("tool-panel-popup");
    popup = StudyMap.palette.createPopup(dom.panel, element);
    palette = StudyMap.palette.createPalette(function (color) {
      LOOKS[openLook].setColor(color);
    }, finishChange);
    element.appendChild(palette.element);
    dom.width.addEventListener("input", function () {
      LOOKS[openLook].setWidth(Number(dom.width.value));
    });
    dom.width.addEventListener("change", finishChange);
    // A focused slider would keep the keyboard shortcuts from working
    dom.width.addEventListener("pointerup", function () {
      dom.width.blur();
    });
  }

  function bindFontSize() {
    dom.fontSize.addEventListener("input", function () {
      const size = Math.max(10, Math.min(72, Number(dom.fontSize.value) || 15));
      choose("fontSize", ["sticky", "text"], "fontSize", size);
    });
    dom.fontSize.addEventListener("change", function () {
      finishChange();
      // The size in use, where the typed one was out of range
      showFontSize();
    });
  }

  // Gives up the popup and the field in use. Tells whether there was one
  function leave() {
    const isInUse = popup.isOpen() || dom.panel.contains(global.document.activeElement);
    popup.close();
    return isInUse;
  }

  function init() {
    if (initialized) return;
    const doc = global.document;
    dom.panel = doc.getElementById("tool-panel");
    if (!dom.panel) return;
    initialized = true;
    dom.groups = Array.from(dom.panel.querySelectorAll("[data-tools]"));
    dom.lineKinds = Array.from(dom.panel.querySelectorAll("[data-line-kind]"));
    dom.shapes = Array.from(dom.panel.querySelectorAll("[data-shape]"));
    dom.stickyColors = doc.getElementById("sticky-colors");
    dom.presets = doc.getElementById("pen-presets");
    dom.fontSize = doc.getElementById("opt-font-size");
    dom.widthField = doc.getElementById("look-width-field");
    dom.width = doc.getElementById("look-width");
    dom.widthValue = doc.getElementById("look-width-value");

    STICKY_COLORS.forEach(function (entry) {
      dom.stickyColors.appendChild(StudyMap.palette.createSwatch(entry[0], entry[1], function (color) {
        choose("stickyColor", ["sticky"], "color", color);
        finishChange();
      }));
    });
    buildPresets();
    buildPopup();
    bindFontSize();
    dom.lineKinds.forEach(function (button) {
      button.addEventListener("click", function () {
        getOptions().connectorKind = button.dataset.lineKind;
        sync();
      });
    });
    dom.shapes.forEach(function (button) {
      button.addEventListener("click", function () {
        choose("shapeType", ["shape"], "shapeType", button.dataset.shape);
        finishChange();
      });
    });
    dom.panel.querySelectorAll("[data-look]").forEach(function (button) {
      button.addEventListener("click", function () {
        toggleLook(button.dataset.look);
      });
    });

    // Only a field takes the keyboard away from the text that is being typed
    dom.panel.addEventListener("mousedown", function (e) {
      if (StudyMap.state.selection.editingId && e.target.tagName !== "INPUT") e.preventDefault();
    });

    ["annotations:rendered", "tool:change", "tool:options", "mode:change"].forEach(function (event) {
      StudyMap.bus.on(event, sync);
    });
    sync();
  }

  // === Public Exports ===
  StudyMap.toolPanel = {
    init: init,
    leave: leave
  };
})(window);
