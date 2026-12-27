(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The elements that show the pasted images. A small version is on the map as long as it has all the detail
  // that fits on the screen. With many images, drawing every original would be slow and take much memory
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  // The longer side of the small version, in pixels
  const PREVIEW_SIDE = 480;
  // Images this near to the screen are ready before they come onto it, in map pixels
  const MARGIN = 240;

  let initialized = false;
  // By note. A new element would load its image again at every step of a drag
  let views = {};

  // === Choosing a Version ===
  function overlaps(rect, area) {
    return rect.x < area.right && rect.x + rect.width > area.left && rect.y < area.bottom && rect.y + rect.height > area.top;
  }

  function chooseVersion(item, image) {
    if (!image.preview) return "original";
    const side = Math.max(item.width, item.height) * StudyMap.state.viewport.scale * global.devicePixelRatio;
    if (side <= PREVIEW_SIDE) return "preview";
    const area = StudyMap.canvas.getVisibleWorldRect(MARGIN);
    return overlaps(StudyMap.annotations.getItemBounds(item), area) ? "original" : "preview";
  }

  function createElement(image, version) {
    const element = global.document.createElement("img");
    element.alt = "貼り付けた画像";
    element.decoding = "sync";
    element.src = image[version];
    return element;
  }

  // Null if the image is missing
  function getElement(item) {
    const image = StudyMap.state.images[item.data.imageId];
    if (!image) return null;
    if (!views[item.id] || views[item.id].image !== image) {
      const version = chooseVersion(item, image);
      views[item.id] = { image: image, version: version, element: createElement(image, version) };
    }
    return views[item.id].element;
  }

  // The element on the map stays until the other one can take its place at once
  function changeVersion(view, version) {
    view.version = version;
    const element = createElement(view.image, version);
    element.decode().then(function () {
      if (view.version !== version) return;
      view.element.replaceWith(element);
      view.element = element;
    });
  }

  function fitToScreen() {
    if (StudyMap.state.viewport.isAnimating) return;
    const known = views;
    views = {};
    StudyMap.state.annotations.items.forEach(function (item) {
      const view = known[item.id];
      if (!view) return;
      views[item.id] = view;
      const version = chooseVersion(item, view.image);
      if (version !== view.version) changeVersion(view, version);
    });
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    initialized = true;
    StudyMap.bus.on("viewport:changed", fitToScreen);
    StudyMap.bus.on("annotations:rendered", fitToScreen);
  }

  // === Public Exports ===
  StudyMap.imageView = {
    PREVIEW_SIDE: PREVIEW_SIDE,
    init: init,
    getElement: getElement
  };
})(window);
