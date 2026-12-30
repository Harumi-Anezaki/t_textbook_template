(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The colour chooser and the popup shared by the tool panel and the toolbar of the selected notes
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const COLORS = [
    ["#fbf6be", "淡い黄"], ["#f4dc67", "黄"], ["#a37f2c", "金"], ["#ffffff", "白"], ["#eed4b4", "ベージュ"],
    ["#e9a35e", "オレンジ"], ["#8b4e1e", "茶"], ["#e7e7e7", "淡い灰"], ["#f1c8c7", "淡い赤"], ["#e36e69", "赤"],
    ["#a5261c", "濃い赤"], ["#b0b0b0", "灰"], ["#c0eeca", "淡い緑"], ["#6fc369", "緑"], ["#3b7234", "濃い緑"],
    ["#595959", "濃い灰"], ["#cddcfc", "淡い青"], ["#7b9deb", "青"], ["#445ba5", "濃い青"], ["#1a1a1a", "黒"],
    ["#dedbfc", "淡い紫"], ["#8f81e6", "紫"], ["#6239ce", "濃い紫"]
  ];
  // With the add button, two rows
  const MAX_CUSTOM_COLORS = 9;
  const DARK_BELOW = 128;

  // === Swatches ===
  function isDark(color) {
    if (!/^#[0-9a-f]{6}$/i.test(color)) return false;
    const value = parseInt(color.slice(1), 16);
    const red = value >> 16;
    const green = (value >> 8) & 255;
    const blue = value & 255;
    return (red * 299 + green * 587 + blue * 114) / 1000 < DARK_BELOW;
  }

  function createSwatch(color, name, onPick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "color-swatch" + (isDark(color) ? " is-dark" : "");
    button.style.backgroundColor = color;
    button.setAttribute("data-color", color);
    button.title = name;
    button.setAttribute("aria-label", name);
    button.addEventListener("click", function () {
      onPick(color);
    });
    return button;
  }

  function markSwatch(container, color) {
    container.querySelectorAll(".color-swatch").forEach(function (swatch) {
      const isActive = swatch.getAttribute("data-color") === String(color).toLowerCase();
      swatch.classList.toggle("is-active", isActive);
      swatch.setAttribute("aria-pressed", String(isActive));
    });
  }

  // === Palette ===
  function createSection(title, grid) {
    const section = document.createElement("details");
    section.className = "palette-section";
    section.open = true;
    const heading = document.createElement("summary");
    heading.textContent = title;
    section.append(heading, grid);
    return section;
  }

  function createGrid() {
    const grid = document.createElement("div");
    grid.className = "color-grid";
    return grid;
  }

  function isListed(color, list) {
    return list.indexOf(color.toLowerCase()) !== -1;
  }

  function addCustomColor(color) {
    const options = StudyMap.state.toolOptions;
    if (isListed(color, COLORS.map(function (entry) { return entry[0]; })) || isListed(color, options.customColors)) {
      return;
    }
    options.customColors = options.customColors.concat([color.toLowerCase()]).slice(-MAX_CUSTOM_COLORS);
  }

  // onColor(color) also runs for every colour passed over in the browser's own picker, onDone() once at the end
  function createPalette(onColor, onDone) {
    function pick(color) {
      onColor(color);
      onDone();
    }

    const defaults = createGrid();
    COLORS.forEach(function (entry) {
      defaults.appendChild(createSwatch(entry[0], entry[1], pick));
    });

    const customs = createGrid();
    // Only the swatches are drawn again: the picker would close if its input were taken out of the page
    const customSwatches = document.createElement("span");
    customSwatches.className = "custom-swatches";
    const adder = document.createElement("label");
    adder.className = "color-add";
    adder.title = "色を作る";
    const input = document.createElement("input");
    input.type = "color";
    input.setAttribute("aria-label", "色を作る");
    input.addEventListener("input", function () {
      onColor(input.value);
    });
    input.addEventListener("change", function () {
      addCustomColor(input.value);
      onDone();
      // A focused input would keep the keyboard shortcuts from working
      input.blur();
    });
    adder.appendChild(input);
    customs.append(customSwatches, adder);

    const element = document.createElement("div");
    element.className = "color-palette";
    element.append(createSection("既定の色", defaults), createSection("カスタムの色", customs));

    return {
      element: element,
      // A colour from neither list, such as one from an older file, is shown among the custom ones
      show: function (color) {
        const kept = StudyMap.state.toolOptions.customColors;
        const known = COLORS.map(function (entry) { return entry[0]; }).concat(kept);
        const shown = isListed(color, known) ? kept : kept.concat([color.toLowerCase()]);
        customSwatches.replaceChildren.apply(customSwatches, shown.map(function (custom) {
          return createSwatch(custom, custom, pick);
        }));
        markSwatch(element, color);
        input.value = color;
      }
    };
  }

  // === Popups ===
  // Closes on a press outside `host`, which holds the popup and its opener, and on Escape
  function createPopup(host, element) {
    let isOpen = false;
    function setOpen(next) {
      isOpen = next;
      element.classList.toggle("is-hidden", !next);
    }
    global.addEventListener("pointerdown", function (e) {
      if (isOpen && !host.contains(e.target)) setOpen(false);
    }, true);
    global.addEventListener("keydown", function (e) {
      if (!isOpen || e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    }, true);
    return {
      element: element,
      isOpen: function () {
        return isOpen;
      },
      open: function () {
        setOpen(true);
      },
      close: function () {
        setOpen(false);
      }
    };
  }

  // === Public Exports ===
  StudyMap.palette = {
    isDark: isDark,
    createSwatch: createSwatch,
    markSwatch: markSwatch,
    createPalette: createPalette,
    createPopup: createPopup
  };
})(window);
