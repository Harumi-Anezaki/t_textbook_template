(function () {
  "use strict";

  var params = new URLSearchParams(window.location.search);
  var nodeId = params.get("nodeId") || window.name || null;

  var lastWidth = null;
  var lastHeight = null;
  var rafId = null;
  var observedBody = null;
  var resizeObserver = null;
  var mutationObserver = null;

  function measureAndPost() {
    rafId = null;
    if (!document.body) {
      return;
    }

    var body = document.body;
    var rect = body.getBoundingClientRect();
    var style = window.getComputedStyle(body);
    var marginX = (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0);
    var marginY = (parseFloat(style.marginTop) || 0) + (parseFloat(style.marginBottom) || 0);
    var width = Math.max(
      Math.ceil(rect.width + marginX),
      body.scrollWidth,
      body.offsetWidth,
      1
    );
    var height = Math.max(
      Math.ceil(rect.height + marginY),
      Math.max(body.scrollHeight, body.offsetHeight) + Math.ceil(marginY),
      Math.ceil(document.documentElement.getBoundingClientRect().height),
      1
    );

    if (
      lastWidth !== null &&
      lastHeight !== null &&
      Math.abs(width - lastWidth) < 1 &&
      Math.abs(height - lastHeight) < 1
    ) {
      return;
    }

    lastWidth = width;
    lastHeight = height;

    if (window.parent && window.parent !== window) {
      window.parent.postMessage(
        {
          type: "node-resize",
          nodeId: nodeId,
          width: width,
          height: height
        },
        "*"
      );
    }
  }

  function scheduleMeasure() {
    if (rafId !== null) {
      return;
    }
    if (typeof window.requestAnimationFrame === "function") {
      rafId = window.requestAnimationFrame(measureAndPost);
    } else {
      rafId = window.setTimeout(measureAndPost, 16);
    }
  }

  function attachObservers() {
    if (!document.body || observedBody === document.body) {
      return;
    }
    observedBody = document.body;

    if (typeof ResizeObserver === "function") {
      if (resizeObserver) {
        resizeObserver.disconnect();
      }
      resizeObserver = new ResizeObserver(scheduleMeasure);
      resizeObserver.observe(document.body);
    }

    if (typeof MutationObserver === "function") {
      if (mutationObserver) {
        mutationObserver.disconnect();
      }
      mutationObserver = new MutationObserver(scheduleMeasure);
      mutationObserver.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        characterData: true
      });
    }

    scheduleMeasure();
  }

  function isEditableTarget(target) {
    if (!target || typeof target !== "object") {
      return false;
    }
    var tag = target.tagName ? String(target.tagName).toUpperCase() : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      return true;
    }
    if (target.isContentEditable) {
      return true;
    }
    if (typeof target.closest === "function") {
      return Boolean(target.closest('[contenteditable="true"], [contenteditable=""]'));
    }
    return false;
  }

  function onKeyDown(event) {
    if (isEditableTarget(event.target)) {
      return;
    }

    var key = event.key || "";
    var isEscape = key === "Escape";
    var isUnmodifiedH =
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      (key === "h" || key === "H");
    var isCmdSF =
      (event.ctrlKey || event.metaKey) &&
      !event.altKey &&
      (key === "s" || key === "S" || key === "f" || key === "F");

    if (isCmdSF) {
      event.preventDefault();
    }

    if (isEscape || isUnmodifiedH || isCmdSF) {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(
          {
            type: "viewer-shortcut",
            key: key,
            code: event.code || "",
            ctrlKey: Boolean(event.ctrlKey),
            metaKey: Boolean(event.metaKey),
            shiftKey: Boolean(event.shiftKey)
          },
          "*"
        );
      }
    }
  }

  function onInteractionTrigger() {
    scheduleMeasure();
    window.setTimeout(scheduleMeasure, 60);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", attachObservers);
  } else {
    attachObservers();
  }

  window.addEventListener("load", scheduleMeasure);
  window.addEventListener("resize", scheduleMeasure);
  document.addEventListener("click", onInteractionTrigger, true);
  document.addEventListener("toggle", onInteractionTrigger, true);
  document.addEventListener("transitionend", scheduleMeasure, true);
  document.addEventListener("keydown", onKeyDown, false);
})();
