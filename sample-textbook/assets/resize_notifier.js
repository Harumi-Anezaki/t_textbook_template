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

  var STATE_CAPTURE_DELAY_MS = 100;
  var LOAD_TIMEOUT_MS = 1500;
  var RESTORE_TIMEOUT_MS = 1000;
  // Passwords must never reach the saved file; the rest hold no user input worth keeping
  var SKIPPED_INPUT_TYPES = ["password", "file", "hidden", "button", "submit", "reset", "image"];

  var isEmbedded = window.parent !== window;
  var isReadySent = false;
  var isRestored = false;
  var canPostSize = false;
  var hasUserActed = false;
  var baselineState = null;
  var lastStateJson = "null";
  var captureTimer = null;

  // === Size Measurement ===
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

  // The iframe follows the content height, so a scrollbar could only come from sub-pixel
  // rounding (display scaling, browser zoom). It would also narrow the page and make it taller.
  function setScrollable(isScrollable) {
    if (!isEmbedded) {
      return;
    }
    if (isScrollable) {
      document.documentElement.style.removeProperty("overflow");
    } else {
      document.documentElement.style.setProperty("overflow", "hidden", "important");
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
    // Posting before the saved state is restored would shrink the card and grow it again
    if (!document.body || !canPostSize) {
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
        setScrollable(true);
        return;
      }
      feedbackGrowths += 1;
    }

    lastWidth = width;
    lastHeight = height;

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
    if (blockedHeight !== null) {
      blockedHeight = null;
      setScrollable(false);
    }
    scheduleMeasure();
    scheduleStateCapture();
  }

  // === Page State: Reading ===
  function getControlKind(el) {
    var tag = el.tagName.toLowerCase();
    if (tag === "details") {
      return "details";
    }
    if (tag === "select") {
      return "select";
    }
    if (tag === "textarea") {
      return "text";
    }
    if (tag === "input") {
      if (SKIPPED_INPUT_TYPES.indexOf(el.type) !== -1) {
        return null;
      }
      return el.type === "checkbox" || el.type === "radio" ? el.type : "text";
    }
    // Popup menus are not content, and clicking a real link would leave the page
    var isLink = tag === "a" && (el.getAttribute("href") || "#").charAt(0) !== "#";
    return tag === "summary" || isLink || el.hasAttribute("aria-haspopup") ? null : "toggle";
  }

  function getControlName(el, kind) {
    if (el.id) {
      return "#" + el.id;
    }
    if (kind === "details") {
      var summary = el.querySelector("summary");
      return summary ? summary.textContent.trim() : "";
    }
    if (kind === "toggle") {
      return el.getAttribute("aria-controls") || "";
    }
    return kind === "checkbox" || kind === "radio" ? el.name + "=" + el.value : el.name;
  }

  function getControls() {
    var counts = Object.create(null);
    var controls = [];
    document.querySelectorAll("details, input, textarea, select, [aria-expanded]").forEach(function (el) {
      var kind = getControlKind(el);
      if (!kind) {
        return;
      }
      var base = kind + ":" + getControlName(el, kind);
      counts[base] = (counts[base] || 0) + 1;
      controls.push({ el: el, kind: kind, key: base + ":" + counts[base] });
    });
    return controls;
  }

  function readControl(control) {
    var el = control.el;
    switch (control.kind) {
      case "details":
        return el.open;
      case "toggle":
        return el.getAttribute("aria-expanded") === "true";
      case "checkbox":
      case "radio":
        return el.checked;
      case "select":
        return Array.from(el.selectedOptions, function (option) {
          return option.value;
        });
      default:
        return el.value;
    }
  }

  // Pages with their own state fill event.detail; see docs/SPEC.md
  function readCustomState() {
    var detail = {};
    document.dispatchEvent(new CustomEvent("study-map:save-state", { detail: detail }));
    try {
      return JSON.parse(JSON.stringify(detail));
    } catch (_) {
      return {};
    }
  }

  function readPageState() {
    var controls = {};
    getControls().forEach(function (control) {
      controls[control.key] = readControl(control);
    });
    return { controls: controls, custom: readCustomState() };
  }

  // Keep only what differs from the freshly loaded page
  function getChangedState() {
    var current = readPageState();
    var changed = { controls: {} };
    Object.keys(current.controls).forEach(function (key) {
      if (JSON.stringify(current.controls[key]) !== JSON.stringify(baselineState.controls[key])) {
        changed.controls[key] = current.controls[key];
      }
    });
    if (JSON.stringify(current.custom) !== JSON.stringify(baselineState.custom)) {
      changed.custom = current.custom;
    }
    return Object.keys(changed.controls).length > 0 || changed.custom ? changed : null;
  }

  function captureState() {
    window.clearTimeout(captureTimer);
    captureTimer = null;
    var state = getChangedState();
    var json = JSON.stringify(state);
    if (json !== lastStateJson) {
      lastStateJson = json;
      window.parent.postMessage({ type: "page-state", state: state }, "*");
    }
  }

  function scheduleStateCapture() {
    if (isRestored && hasUserActed && captureTimer === null) {
      captureTimer = window.setTimeout(captureState, STATE_CAPTURE_DELAY_MS);
    }
  }

  // The viewer may save or unmount this page right after the next message
  function flushStateCapture() {
    if (captureTimer !== null) {
      captureState();
    }
  }

  function onUserInput(event) {
    if (event.isTrusted) {
      hasUserActed = true;
      scheduleStateCapture();
    }
  }

  // === Page State: Restoring ===
  function writeControl(control, value) {
    var el = control.el;
    if (JSON.stringify(readControl(control)) === JSON.stringify(value)) {
      return;
    }
    if (control.kind === "details") {
      el.open = Boolean(value);
      return;
    }
    if (control.kind === "toggle") {
      // The page's own handler shows or hides the section
      el.click();
      return;
    }
    if (control.kind === "checkbox" || control.kind === "radio") {
      el.checked = Boolean(value);
    } else if (control.kind === "select") {
      Array.from(el.options).forEach(function (option) {
        option.selected = Array.isArray(value) && value.indexOf(option.value) !== -1;
      });
    } else {
      el.value = String(value);
    }
    // Browsers report only the radio button that becomes selected
    if (control.kind !== "radio" || el.checked) {
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  function restoreState(state) {
    var saved = state.controls || {};
    getControls().forEach(function (control) {
      if (Object.prototype.hasOwnProperty.call(saved, control.key)) {
        writeControl(control, saved[control.key]);
      }
    });
    if (state.custom) {
      document.dispatchEvent(new CustomEvent("study-map:restore-state", { detail: state.custom }));
    }
  }

  function startPostingSize() {
    canPostSize = true;
    scheduleMeasure();
  }

  function onMessage(event) {
    var data = event.data;
    if (event.source !== window.parent || !data || data.type !== "page-restore" || isRestored) {
      return;
    }
    if (data.state) {
      restoreState(data.state);
      lastStateJson = JSON.stringify(getChangedState());
    }
    isRestored = true;
    startPostingSize();
  }

  function sendReady() {
    if (isReadySent) {
      return;
    }
    isReadySent = true;
    baselineState = readPageState();
    window.parent.postMessage({ type: "page-ready" }, "*");
    window.setTimeout(startPostingSize, RESTORE_TIMEOUT_MS);
  }

  // === Observers ===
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

  // === Forwarding Input to the Viewer ===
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
    var key = event.key || "";
    var isSave = (event.ctrlKey || event.metaKey) && !event.altKey && key.toLowerCase() === "s";
    if (isEditableTarget(event.target) && !isSave) {
      return;
    }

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
      flushStateCapture();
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

  // Without this a pinch (ctrl+wheel) over the page zooms the whole browser, not the map.
  // Pages that handle the pinch themselves keep it.
  function onWheel(event) {
    if (!event.ctrlKey || event.defaultPrevented) {
      return;
    }
    event.preventDefault();
    flushStateCapture();
    window.parent.postMessage(
      {
        type: "viewer-pinch",
        deltaY: event.deltaY,
        clientX: event.clientX,
        clientY: event.clientY
      },
      "*"
    );
  }

  function onInteractionTrigger() {
    onContentChange();
    window.setTimeout(scheduleMeasure, 60);
  }

  // A page opened on its own needs none of this
  if (!isEmbedded) {
    return;
  }

  setScrollable(false);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", attachObservers);
  } else {
    attachObservers();
  }

  // Page scripts are set up by the load event; a slow resource must not hold this back for long
  if (document.readyState === "complete") {
    sendReady();
  } else {
    window.addEventListener("load", sendReady);
    window.setTimeout(sendReady, LOAD_TIMEOUT_MS);
  }
  window.addEventListener("message", onMessage);
  ["click", "input", "change", "keydown"].forEach(function (type) {
    document.addEventListener(type, onUserInput, true);
  });

  window.addEventListener("load", scheduleMeasure);
  window.addEventListener("resize", scheduleMeasure);
  document.addEventListener("click", onInteractionTrigger, true);
  document.addEventListener("toggle", onInteractionTrigger, true);
  document.addEventListener("transitionend", onContentChange, true);
  document.addEventListener("animationend", onContentChange, true);
  document.addEventListener("keydown", onKeyDown, false);
  window.addEventListener("wheel", onWheel, { passive: false });
})();
