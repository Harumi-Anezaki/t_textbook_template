(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // Images copied in another place come onto the map with Ctrl+V
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const PREVIEW_QUALITY = 0.9;
  // On the map: the longer side at most, and the distance between images pasted at once
  const MAX_SIDE = 640;
  const STEP = 24;

  let initialized = false;
  // On the screen, while it is over the map
  let pointer = null;

  // === Reading an Image ===
  function findImageFiles(files) {
    return Array.from(files || []).filter(function (file) {
      return file instanceof global.Blob && file.type.indexOf("image/") === 0;
    });
  }

  async function decode(file) {
    const url = global.URL.createObjectURL(file);
    try {
      const image = new global.Image();
      image.src = url;
      await image.decode();
      return image;
    } finally {
      global.URL.revokeObjectURL(url);
    }
  }

  // A small image needs no smaller version
  function makePreview(image) {
    const share = StudyMap.imageView.PREVIEW_SIDE / Math.max(image.naturalWidth, image.naturalHeight);
    if (share >= 1) return "";
    const canvas = global.document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * share));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * share));
    const context = canvas.getContext("2d");
    context.imageSmoothingQuality = "high";
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/webp", PREVIEW_QUALITY);
  }

  function toDataUrl(blob) {
    return new Promise(function (resolve, reject) {
      const reader = new global.FileReader();
      reader.onload = function () {
        resolve(reader.result);
      };
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
  }

  // The file is kept as it is. Null for a kind of image that the browser cannot show
  async function readImage(file) {
    try {
      const image = await decode(file);
      const original = await toDataUrl(file);
      // What was cut out of the screen is as large as it was there when the map is shown at 100%
      const scale = Math.min(1 / global.devicePixelRatio, MAX_SIDE / Math.max(image.naturalWidth, image.naturalHeight));
      return {
        original: original,
        preview: makePreview(image),
        width: Math.round(image.naturalWidth * scale),
        height: Math.round(image.naturalHeight * scale)
      };
    } catch (_) {
      return null;
    }
  }

  // === Placing Images on the Map ===
  function getPlace() {
    if (pointer && StudyMap.state.mode !== "interact") return StudyMap.canvas.screenToWorld(pointer.x, pointer.y);
    const view = StudyMap.canvas.getViewportRect();
    return StudyMap.canvas.screenToWorld(view.left + view.width / 2, view.top + view.height / 2);
  }

  async function addImages(files) {
    // Reading takes a moment, in which the map or the pointer may move on
    const place = getPlace();
    const images = [];
    for (const file of files) {
      const image = await readImage(file);
      if (image) images.push(image);
    }
    if (images.length < files.length) StudyMap.annotations.showToast("読み込めない画像があります");
    if (!images.length) return;
    // Leaves the page or the field being used. What has been typed is kept
    global.document.activeElement.blur();
    const ids = images.map(function (image, index) {
      return StudyMap.annotations.createItem({
        type: "image",
        worldX: place.x - image.width / 2 + index * STEP,
        worldY: place.y - image.height / 2 + index * STEP,
        width: image.width,
        height: image.height,
        data: { imageId: StudyMap.imageStore.add(image) }
      }).id;
    });
    StudyMap.annotations.setTool("select");
    StudyMap.annotations.selectIds(ids);
  }

  // === Events ===
  function onPaste(event) {
    if (event.defaultPrevented || !event.clipboardData) return;
    const field = event.target instanceof global.Element ? event.target.closest("input, textarea") : null;
    // Cells copied from a table come as text and as an image of them
    if (field && event.clipboardData.types.indexOf("text/plain") !== -1) return;
    const files = findImageFiles(event.clipboardData.files);
    if (!files.length) {
      StudyMap.annotations.showToast("貼り付けられる画像がありません");
      return;
    }
    event.preventDefault();
    addImages(files);
  }

  function onPageMessage(event) {
    const data = event.data;
    if (!data || data.type !== "paste-images" || !StudyMap.pages.findNodeIdBySource(event.source)) return;
    addImages(findImageFiles(data.files));
  }

  // === Initialization ===
  function init() {
    const viewport = global.document.getElementById("canvas-viewport");
    if (initialized || !viewport) return;
    initialized = true;
    viewport.addEventListener("pointermove", function (e) {
      pointer = { x: e.clientX, y: e.clientY };
    });
    viewport.addEventListener("pointerleave", function () {
      pointer = null;
    });
    global.document.addEventListener("paste", onPaste);
    global.addEventListener("message", onPageMessage);
  }

  // === Public Exports ===
  StudyMap.imagePaste = {
    init: init
  };
})(window);
