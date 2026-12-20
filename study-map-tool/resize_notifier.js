(function () {
  "use strict";

  var params = new URLSearchParams(window.location.search);
  var nodeId = params.get("nodeId") || window.name || null;

  // Consecutive growths caused only by our own iframe resize before posting stops
  var MAX_FEEDBACK_GROWTHS = 5;

  var lastWidth = null;
  var lastHeight = null;
  var rafId = null;
  var observedBody = null;
  var resizeObserver = null;
  var mutationObserver = null;
  var lastViewportHeight = null;
  var feedbackGrowths = 0;
  var blockedHeight = null;

  // Measure with viewport-dependent sizing (100vh, quirks-mode fill) neutralized.
  // Otherwise the iframe resize feeds back into the measurement and grows forever.
  function withNaturalHeight(measure) {
    var overrides = { height: "fit-content", "min-height": "0" };
    var saved = [document.documentElement, document.body].map(function (el) {
      var original = el.getAttribute("style");
      Object.keys(overrides).forEach(function (prop) {
        el.style.setProperty(prop, overrides[prop], "important");
      });
      return { el: el, style: original };
    });
    try {
      return measure();
    } finally {
      saved.forEach(function (entry) {
        if (entry.style === null) {
          entry.el.removeAttribute("style");
        } else {
          entry.el.setAttribute("style", entry.style);
        }
      });
      if (mutationObserver) {
        mutationObserver.takeRecords();
      }
    }
  }

  function measureSize() {
    var body = document.body;
    var rect = body.getBoundingClientRect();
    var style = window.getComputedStyle(body);
    var marginX = (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0);
    var marginY = (parseFloat(style.marginTop) || 0) + (parseFloat(style.marginBottom) || 0);
    // In quirks mode body.scrollHeight reports the viewport height, not the content
    var isStandards = document.compatMode === "CSS1Compat";
    return {
      width: Math.max(
        Math.ceil(rect.width + marginX),
        body.scrollWidth,
        body.offsetWidth,
        1
      ),
      height: Math.max(
        Math.ceil(rect.height + marginY),
        isStandards ? body.scrollHeight + Math.ceil(marginY) : 0,
        Math.ceil(document.documentElement.getBoundingClientRect().height),
        1
      )
    };
  }

  function measureAndPost() {
    rafId = null;
    if (!document.body) {
      return;
    }

    var size = withNaturalHeight(measureSize);
    var width = size.width;
    var height = size.height;
    var viewportChanged = lastViewportHeight !== null && window.innerHeight !== lastViewportHeight;
    lastViewportHeight = window.innerHeight;

    if (
      lastWidth !== null &&
      lastHeight !== null &&
      Math.abs(width - lastWidth) < 1 &&
      Math.abs(height - lastHeight) < 1
    ) {
      return;
    }

    if (blockedHeight !== null && Math.abs(height - blockedHeight) < 1) {
      return;
    }
    if (viewportChanged && lastHeight !== null && height > lastHeight) {
      if (feedbackGrowths >= MAX_FEEDBACK_GROWTHS) {
        // The same height is measured again by ResizeObserver, so remember it
        blockedHeight = height;
        return;
      }
      feedbackGrowths += 1;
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

  // Real content changes may grow the page again, so restart the feedback count
  function onContentChange() {
    feedbackGrowths = 0;
    blockedHeight = null;
    scheduleMeasure();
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
      mutationObserver = new MutationObserver(onContentChange);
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
    onContentChange();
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
  document.addEventListener("transitionend", onContentChange, true);
  document.addEventListener("animationend", onContentChange, true);
  document.addEventListener("keydown", onKeyDown, false);
})();
