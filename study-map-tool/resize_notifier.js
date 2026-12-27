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
  var isSearchReady = false;
  var pendingSearch = null;
  var lastQuizJson = "";
  var lastActivityPost = 0;
  // The viewer counts study time only while the user is active, which these messages show
  var ACTIVITY_INTERVAL_MS = 15000;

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
    reportQuizResults();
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

  // === Quiz Results ===
  // Every element with data-answer is a question. It counts as answered once a choice is
  // made and the page shows its feedback, and as correct when the choice equals data-answer.
  function trimValue(value) {
    return String(value).trim();
  }

  function getChosenValues(quiz) {
    var checked = quiz.querySelectorAll('input[type="radio"]:checked, input[type="checkbox"]:checked');
    var values = Array.from(checked, function (el) {
      return trimValue(el.value);
    });
    if (values.length === 0) {
      quiz.querySelectorAll('select, input[type="text"], input:not([type])').forEach(function (el) {
        if (trimValue(el.value)) values.push(trimValue(el.value));
      });
    }
    return values;
  }

  function isShownFeedback(el) {
    return el.getClientRects().length > 0 && trimValue(el.textContent) !== "";
  }

  function readQuizResults() {
    var quizzes = document.querySelectorAll("[data-answer]");
    var result = { total: quizzes.length, answered: 0, correct: 0 };
    quizzes.forEach(function (quiz) {
      var values = getChosenValues(quiz);
      var feedback = quiz.querySelector(".quiz-feedback");
      if (values.length === 0 || (feedback && !isShownFeedback(feedback))) {
        return;
      }
      var expected = quiz.getAttribute("data-answer").split(",").map(trimValue).filter(Boolean);
      result.answered += 1;
      if (values.sort().join(",") === expected.sort().join(",")) {
        result.correct += 1;
      }
    });
    return result;
  }

  // Sent only after the user answers, so a page that does not show restored answers again
  // leaves the saved results alone
  function reportQuizResults() {
    var result = readQuizResults();
    var json = JSON.stringify(result);
    if (result.total === 0 || json === lastQuizJson) {
      return;
    }
    lastQuizJson = json;
    window.parent.postMessage({ type: "quiz-result", total: result.total, answered: result.answered, correct: result.correct }, "*");
  }

  function onActivity() {
    var now = Date.now();
    if (now - lastActivityPost >= ACTIVITY_INTERVAL_MS) {
      lastActivityPost = now;
      window.parent.postMessage({ type: "page-activity" }, "*");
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
    if (!canPostSize) {
      lastQuizJson = JSON.stringify(readQuizResults());
    }
    canPostSize = true;
    scheduleMeasure();
    isSearchReady = true;
    runPendingSearch();
  }

  function onMessage(event) {
    var data = event.data;
    if (event.source !== window.parent || !data) {
      return;
    }
    if (data.type === "search-highlight") {
      pendingSearch = data;
      runPendingSearch();
      return;
    }
    if (data.type !== "page-restore" || isRestored) {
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

  // === Search Highlighting ===
  // The build reads this file's text in the same way (whitespace runs collapsed), so the
  // n-th match the viewer lists is the n-th match found here
  var SEARCH_SKIPPED_TAGS = ["script", "style", "noscript", "template"];
  var SEARCH_HIGHLIGHT = "study-map-search";
  var SEARCH_ACTIVE_HIGHLIGHT = "study-map-search-active";
  var MAX_SEARCH_RANGES = 500;

  function isSearchableText(node) {
    for (var el = node.parentElement; el; el = el.parentElement) {
      if (SEARCH_SKIPPED_TAGS.indexOf(el.localName) !== -1) {
        return false;
      }
    }
    return true;
  }

  // Lowercased one character at a time, so every character keeps its own position
  function toSearchKey(text) {
    var key = "";
    var lastWasSpace = true;
    for (var i = 0; i < text.length; i += 1) {
      var ch = text.charAt(i);
      var isSpace = /\s/.test(ch);
      if (isSpace && lastWasSpace) {
        continue;
      }
      var lower = isSpace ? " " : ch.toLowerCase();
      key += lower.length === 1 ? lower : ch;
      lastWasSpace = isSpace;
    }
    return key.replace(/ $/, "");
  }

  function readSearchText() {
    var chars = [];
    var nodes = [];
    var offsets = [];
    var lastWasSpace = true;
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (var node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!isSearchableText(node)) {
        continue;
      }
      for (var i = 0; i < node.data.length; i += 1) {
        var ch = node.data.charAt(i);
        var isSpace = /\s/.test(ch);
        if (isSpace && lastWasSpace) {
          continue;
        }
        var lower = isSpace ? " " : ch.toLowerCase();
        chars.push(lower.length === 1 ? lower : ch);
        nodes.push(node);
        offsets.push(i);
        lastWasSpace = isSpace;
      }
    }
    return { text: chars.join(""), nodes: nodes, offsets: offsets };
  }

  function findSearchRanges(query) {
    var ranges = [];
    if (!query || !document.body) {
      return ranges;
    }
    var index = readSearchText();
    var from = 0;
    while (ranges.length < MAX_SEARCH_RANGES) {
      var at = index.text.indexOf(query, from);
      if (at === -1) {
        break;
      }
      var last = at + query.length - 1;
      var range = document.createRange();
      range.setStart(index.nodes[at], index.offsets[at]);
      range.setEnd(index.nodes[last], index.offsets[last] + 1);
      ranges.push(range);
      from = at + query.length;
    }
    return ranges;
  }

  function canHighlight() {
    return typeof Highlight === "function" && Boolean(window.CSS && window.CSS.highlights);
  }

  function ensureSearchStyle() {
    if (document.getElementById("study-map-search-style")) {
      return;
    }
    var style = document.createElement("style");
    style.id = "study-map-search-style";
    style.textContent =
      "::highlight(" + SEARCH_HIGHLIGHT + "){background-color:#fde68a;color:inherit}" +
      "::highlight(" + SEARCH_ACTIVE_HIGHLIGHT + "){background-color:#f97316;color:#ffffff}";
    (document.head || document.documentElement).appendChild(style);
  }

  function setHighlight(name, ranges) {
    if (ranges.length === 0) {
      window.CSS.highlights.delete(name);
      return;
    }
    var highlight = new Highlight();
    ranges.forEach(function (range) {
      highlight.add(range);
    });
    highlight.priority = name === SEARCH_ACTIVE_HIGHLIGHT ? 1 : 0;
    window.CSS.highlights.set(name, highlight);
  }

  // The outermost closed <details> that hides a node, if any; its own summary stays shown
  function closedDetailsAround(node) {
    var found = null;
    var child = node;
    for (var el = node.parentElement; el && el !== document.body; el = el.parentElement) {
      if (el.tagName === "DETAILS" && !el.open && child !== el.querySelector(":scope > summary")) {
        found = el;
      }
      child = el;
    }
    return found;
  }

  // Text in a closed section is not shown, so the nearest shown ancestor stands in for it.
  // A browser may still give the text of a closed <details> a box, so that case is found by name
  function locateRange(range) {
    var rect = range.getBoundingClientRect();
    var closedDetails = closedDetailsAround(range.startContainer);
    var hidden = closedDetails !== null || (rect.width === 0 && rect.height === 0);
    for (var el = closedDetails || range.startContainer.parentElement; hidden && el && el !== document.body; el = el.parentElement) {
      var box = el.getBoundingClientRect();
      if (box.width > 0 && box.height > 0) {
        rect = box;
        break;
      }
    }
    return {
      rect: { x: rect.left + window.scrollX, y: rect.top + window.scrollY, width: rect.width, height: rect.height },
      hidden: hidden
    };
  }

  // Highlights never change the page itself, so its saved state stays as it was
  function runPendingSearch() {
    if (!isSearchReady || !pendingSearch) {
      return;
    }
    var request = pendingSearch;
    pendingSearch = null;
    var ranges = findSearchRanges(toSearchKey(String(request.query || "")));
    var activeIndex = Number(request.activeIndex);
    var active = activeIndex >= 0 && ranges.length > 0 ? ranges[Math.min(activeIndex, ranges.length - 1)] : null;
    if (canHighlight()) {
      if (ranges.length > 0) {
        ensureSearchStyle();
      }
      setHighlight(SEARCH_HIGHLIGHT, ranges);
      setHighlight(SEARCH_ACTIVE_HIGHLIGHT, active ? [active] : []);
    }
    if (request.requestId) {
      var found = active ? locateRange(active) : { rect: null, hidden: false };
      window.parent.postMessage(
        { type: "search-located", requestId: request.requestId, rect: found.rect, hidden: found.hidden },
        "*"
      );
    }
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

  // An image pasted while the page is being used goes onto the map. Pages that take images themselves keep them.
  function onPaste(event) {
    if (event.defaultPrevented || !event.clipboardData) {
      return;
    }
    if (isEditableTarget(event.target) && event.clipboardData.types.indexOf("text/plain") !== -1) {
      return;
    }
    var images = Array.prototype.filter.call(event.clipboardData.files, function (file) {
      return file.type.indexOf("image/") === 0;
    });
    if (!images.length) {
      return;
    }
    event.preventDefault();
    flushStateCapture();
    window.parent.postMessage({ type: "paste-images", files: images }, "*");
  }

  function onInteractionTrigger() {
    onContentChange();
    window.setTimeout(scheduleMeasure, 60);
  }

  // === Links to Other Pages ===
  // In the map, a link to another page of the textbook moves the map to that page instead of
  // opening a new tab. A click with a modifier key keeps the browser's own way (a new tab or window).
  var PAGE_FILE_RE = /^\d{2}(?:-\d{2})*_.+\.html$/;

  // The file name of the page a link points to, when that page sits in this page's folder
  function linkedPageFile(target) {
    var element = target && target.nodeType === 1 ? target : target && target.parentElement;
    var link = element && typeof element.closest === "function" ? element.closest("a[href]") : null;
    if (!link || link.hasAttribute("download")) {
      return null;
    }
    var url;
    try {
      url = new URL(link.getAttribute("href"), document.baseURI);
    } catch (error) {
      return null;
    }
    var here = window.location;
    var folder = here.pathname.slice(0, here.pathname.lastIndexOf("/") + 1);
    if (url.protocol !== here.protocol || url.host !== here.host || url.pathname === here.pathname) {
      return null;
    }
    if (url.pathname.indexOf(folder) !== 0) {
      return null;
    }
    var name;
    try {
      name = decodeURIComponent(url.pathname.slice(folder.length));
    } catch (error) {
      return null;
    }
    return name.indexOf("/") === -1 && PAGE_FILE_RE.test(name) ? name : null;
  }

  function onLinkClick(event) {
    if (event.defaultPrevented || event.button !== 0) {
      return;
    }
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
      return;
    }
    var file = linkedPageFile(event.target);
    if (!file) {
      return;
    }
    event.preventDefault();
    flushStateCapture();
    window.parent.postMessage({ type: "open-page", file: file }, "*");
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
  // Dragging or zooming a figure can end without a click
  ["click", "input", "change", "keydown", "pointerup", "wheel"].forEach(function (type) {
    document.addEventListener(type, onUserInput, { capture: true, passive: true });
  });
  // A simulation that moves on its own tells when its state is worth keeping; see docs/SPEC.md
  document.addEventListener("study-map:state-changed", scheduleStateCapture);
  ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"].forEach(function (type) {
    document.addEventListener(type, onActivity, { capture: true, passive: true });
  });

  window.addEventListener("load", scheduleMeasure);
  window.addEventListener("resize", scheduleMeasure);
  document.addEventListener("click", onInteractionTrigger, true);
  document.addEventListener("toggle", onInteractionTrigger, true);
  document.addEventListener("transitionend", onContentChange, true);
  document.addEventListener("animationend", onContentChange, true);
  // A file from the web can arrive just as our own resize lands; its growth is content, not feedback
  ["load", "loadedmetadata"].forEach(function (type) {
    document.addEventListener(type, onContentChange, true);
  });
  if (document.fonts && typeof document.fonts.addEventListener === "function") {
    document.fonts.addEventListener("loadingdone", onContentChange);
  }
  document.addEventListener("keydown", onKeyDown, false);
  document.addEventListener("click", onLinkClick, false);
  window.addEventListener("wheel", onWheel, { passive: false });
  window.addEventListener("paste", onPaste, false);
})();
