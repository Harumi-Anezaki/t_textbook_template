(function (global) {
  "use strict";

  // === Namespace & Constants ===
  var StudyMap = global.StudyMap = global.StudyMap || {};
  var AUTOSAVE_KEY_PREFIX = "study_map_autosave_v1_";
  // The public copy keeps its autosave apart from the notes kept under index.html before the split
  var PUBLIC_AUTOSAVE_TAG = "public_";
  var AUTOSAVE_DEBOUNCE_MS = 400;
  // Notes go to the personal copy, also when they were written in the public copy
  var SAVE_FILE_NAME = "study.html";
  var STUDY_TITLE_MARK = "（自分用）";
  var ANNOTATION_SCRIPT_RE = /<script\b[^>]*\bid=["']annotation-data["'][^>]*>[\s\S]*?<\/script>/i;

  var cleanTemplateHtml = "";
  var embeddedBaseline = null;
  var pendingRestoreData = null;
  var autosaveTimer = null;
  var initialized = false;
  var isSaving = false;

  // === Helpers & Parsing ===
  function ensureState() {
    var state = StudyMap.state = StudyMap.state || {};
    state.annotations = state.annotations || {
      version: 1,
      updatedAt: new Date().toISOString(),
      items: []
    };
    if (!Array.isArray(state.annotations.items)) {
      state.annotations.items = [];
    }
    state.pageStates = state.pageStates || {};
    state.history = state.history || { undoStack: [], redoStack: [], maxDepth: 100 };
    state.ui = state.ui || { dirty: false };
    return state;
  }

  function cloneJson(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function emptyPayload() {
    return { version: 1, updatedAt: new Date(0).toISOString(), items: [], pageStates: {} };
  }

  function normalizePayload(raw) {
    if (!raw || typeof raw !== "object" || !Array.isArray(raw.items)) {
      return emptyPayload();
    }
    var items = StudyMap.annotations && typeof StudyMap.annotations.normalizeSavedItems === "function"
      ? StudyMap.annotations.normalizeSavedItems(raw.items)
      : cloneJson(raw.items);
    var payload = {
      version: 1,
      updatedAt: typeof raw.updatedAt === "string" && raw.updatedAt ? raw.updatedAt : new Date(0).toISOString(),
      items: items,
      pageStates: StudyMap.pages.normalizePageStates(raw.pageStates)
    };
    var view = normalizeView(raw.view);
    if (view) payload.view = view;
    var records = normalizeRecordsForFile(raw.records);
    if (records) payload.records = records;
    var settings = normalizeSettings(raw.settings);
    if (settings) payload.settings = settings;
    return payload;
  }

  function normalizeRecordsForFile(raw) {
    var records = StudyMap.records.normalize(raw);
    var isEmpty = !records.readPages.length && !records.bookmarks.length &&
      !Object.keys(records.studyTime).length && !Object.keys(records.quizResults).length;
    return isEmpty ? null : records;
  }

  // === Saved View ===
  // The place shown when the file was saved. It is kept relative to the page nearest to the
  // center of the screen, so it still points to the same place after pages are added.
  function normalizeView(raw) {
    if (!raw || typeof raw !== "object" || typeof raw.nodeId !== "string" || !raw.nodeId) return null;
    var dx = Number(raw.dx);
    var dy = Number(raw.dy);
    var scale = Number(raw.scale);
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || !Number.isFinite(scale) || scale <= 0) return null;
    return { nodeId: raw.nodeId, dx: dx, dy: dy, scale: scale };
  }

  function getDistanceToRect(x, y, rect) {
    var dx = Math.max(rect.x - x, 0, x - (rect.x + rect.width));
    var dy = Math.max(rect.y - y, 0, y - (rect.y + rect.height));
    return Math.hypot(dx, dy);
  }

  function readView() {
    var state = ensureState();
    var canvas = StudyMap.canvas;
    if (!canvas || !state.tree || !state.viewport) return null;
    var screen = canvas.getViewportRect();
    var center = canvas.screenToWorld(screen.left + screen.width / 2, screen.top + screen.height / 2);
    var best = null;
    var bestDistance = Infinity;
    Object.keys(state.tree.nodes || {}).sort().forEach(function (nodeId) {
      var rect = StudyMap.layout.getNodeRect(nodeId);
      var distance = rect ? getDistanceToRect(center.x, center.y, rect) : Infinity;
      if (distance < bestDistance) {
        bestDistance = distance;
        best = rect;
      }
    });
    if (!best) return null;
    return {
      nodeId: best.id,
      dx: Math.round((center.x - best.x) * 10) / 10,
      dy: Math.round((center.y - best.y) * 10) / 10,
      scale: Math.round(state.viewport.scale * 10000) / 10000
    };
  }

  function applyView(view, options) {
    var rect = view ? StudyMap.layout.getNodeRect(view.nodeId) : null;
    if (!rect) return false;
    StudyMap.canvas.focusWorldPoint(rect.x + view.dx, rect.y + view.dy, view.scale, options);
    return true;
  }

  // === Saved Settings ===
  // Like the view, these are written only when the file is saved: the tool settings and the
  // page that was being used.
  function normalizeSettings(raw) {
    if (!raw || typeof raw !== "object") return null;
    var settings = {};
    if (raw.toolOptions && typeof raw.toolOptions === "object" && !Array.isArray(raw.toolOptions)) {
      settings.toolOptions = cloneJson(raw.toolOptions);
    }
    if (typeof raw.interactNodeId === "string" && raw.interactNodeId) {
      settings.interactNodeId = raw.interactNodeId;
    }
    return Object.keys(settings).length ? settings : null;
  }

  function readSettings() {
    var state = ensureState();
    var settings = { toolOptions: cloneJson(state.toolOptions || {}) };
    if (state.mode === "interact" && state.activeInteractNodeId) {
      settings.interactNodeId = state.activeInteractNodeId;
    }
    return settings;
  }

  function applySettings(settings) {
    if (!settings) return;
    StudyMap.annotations.applyToolOptions(settings.toolOptions);
    var state = ensureState();
    var node = settings.interactNodeId ? state.tree.nodes[settings.interactNodeId] : null;
    // Starting to use a page zooms in to it, which would undo the saved view
    if (node && !node.isVirtual && state.viewport.scale >= state.viewport.lodThreshold) {
      StudyMap.canvas.setMode("interact", node.id);
    }
  }

  function applyPayload(payload) {
    var state = ensureState();
    var data = cloneJson(payload);
    state.annotations = { version: data.version, updatedAt: data.updatedAt, items: data.items };
    state.pageStates = data.pageStates;
    state.records = StudyMap.records.normalize(data.records);
  }

  function getContentJson(payload) {
    return JSON.stringify([payload.items, payload.pageStates, StudyMap.records.getContentRecords(payload.records)]);
  }

  function parseEmbeddedAnnotationScript() {
    var el = document.getElementById("annotation-data");
    if (!el) {
      return emptyPayload();
    }
    try {
      var rawText = (el.textContent || "").replace(/<\\\//g, "</");
      var parsed = JSON.parse(rawText);
      return normalizePayload(parsed);
    } catch (_) {
      return emptyPayload();
    }
  }

  function showToast(msg) {
    if (StudyMap.annotations && typeof StudyMap.annotations.showToast === "function") {
      StudyMap.annotations.showToast(msg);
      return;
    }
    var container = document.getElementById("toast-container");
    if (!container) return;
    var toast = document.createElement("div");
    toast.className = "toast";
    toast.textContent = String(msg || "");
    container.appendChild(toast);
    setTimeout(function () {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 2600);
  }

  // === Template Snapshot & Serialization ===
  function captureCleanTemplate() {
    StudyMap.imageStore.takeFromPage();
    if (!cleanTemplateHtml && document.documentElement) {
      cleanTemplateHtml = "<!DOCTYPE html>\n" + document.documentElement.outerHTML;
    }
    embeddedBaseline = parseEmbeddedAnnotationScript();
    if (ensureState().annotations.items.length === 0) {
      applyPayload(embeddedBaseline);
    }
    return cleanTemplateHtml;
  }

  function serializeAnnotations() {
    var state = ensureState();
    var payload = {
      version: 1,
      updatedAt: typeof state.annotations.updatedAt === "string" && state.annotations.updatedAt
        ? state.annotations.updatedAt
        : new Date().toISOString(),
      items: cloneJson(state.annotations.items || []),
      pageStates: StudyMap.pages.normalizePageStates(state.pageStates)
    };
    var records = StudyMap.records.serialize();
    if (records) payload.records = records;
    return payload;
  }

  // === Self-Replicating HTML Save ===
  // index.html is built as the public copy. study.html and files saved before the split are personal copies
  function isPublicEdition() {
    return document.documentElement.getAttribute("data-edition") === "public";
  }

  // A saved file holds one person's notes, so it is always marked as a personal copy
  function toStudyEdition(html) {
    var marked = html.replace(/(<html\b[^>]*\bdata-edition=")public"/i, '$1study"');
    if (marked.indexOf(STUDY_TITLE_MARK + "</title>") !== -1) return marked;
    return marked.replace(/<\/title>/i, function () {
      return STUDY_TITLE_MARK + "</title>";
    });
  }

  function buildOutput() {
    ensureState().annotations.updatedAt = new Date().toISOString();

    var payload = serializeAnnotations();
    var view = readView();
    if (view) payload.view = view;
    payload.settings = readSettings();
    // An HTML comment opener in the data could keep the closing script tag from being recognized.
    // It is not spelled out here because this file is itself inlined into a script element.
    var safeJson = JSON.stringify(payload).replace(/<\//g, "<\\/").replace(/<(?=!--)/g, "\\u003c");
    var template = toStudyEdition(cleanTemplateHtml || ("<!DOCTYPE html>\n" + document.documentElement.outerHTML));
    var scriptTag = '<script id="annotation-data" type="application/json">\n' + safeJson + '\n<' + '/script>';

    var outputHtml;
    if (ANNOTATION_SCRIPT_RE.test(template)) {
      outputHtml = template.replace(ANNOTATION_SCRIPT_RE, function () {
        return scriptTag;
      });
    } else if (/<\/body>/i.test(template)) {
      outputHtml = template.replace(/<\/body>/i, function () {
        return scriptTag + "\n</body>";
      });
    } else {
      outputHtml = template + "\n" + scriptTag + "\n";
    }

    var imagesAt = outputHtml.indexOf(scriptTag) + scriptTag.length;
    var parts = [outputHtml.slice(0, imagesAt)].concat(StudyMap.imageStore.getFileParts(), outputHtml.slice(imagesAt));
    return { payload: payload, blob: new Blob(parts, { type: "text/html;charset=utf-8" }) };
  }

  function downloadBlob(blob) {
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = SAVE_FILE_NAME;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1500);
  }

  function markSaved(payload, message) {
    embeddedBaseline = cloneJson(payload);
    writeAutosaveRecord(payload, embeddedBaseline.updatedAt);
    ensureState().ui.dirty = false;
    hideAutosaveBanner();
    showToast(message);
  }

  // Resolves to a file handle, "cancelled", or null when the browser has no usable save dialog
  async function pickSaveFile() {
    if (typeof global.showSaveFilePicker !== "function") return null;
    try {
      return await global.showSaveFilePicker({
        id: "study-map-save",
        suggestedName: SAVE_FILE_NAME,
        types: [{ description: "HTML", accept: { "text/html": [".html"] } }]
      });
    } catch (err) {
      return err && err.name === "AbortError" ? "cancelled" : null;
    }
  }

  async function saveHtml() {
    if (isSaving) return;
    isSaving = true;
    StudyMap.annotations.finishInlineEdit(false);
    try {
      var handle = await pickSaveFile();
      if (handle === "cancelled") return;

      var output = buildOutput();
      if (!handle) {
        downloadBlob(output.blob);
        markSaved(output.payload, "ダウンロードフォルダに保存しました");
        return;
      }
      var writable = await handle.createWritable();
      await writable.write(output.blob);
      await writable.close();
      markSaved(output.payload, handle.name + " を保存しました");
    } catch (_) {
      showToast("保存できませんでした。別の場所を選んでください");
    } finally {
      isSaving = false;
    }
  }

  // === localStorage Autosave & Restore ===
  function getAutosaveKey() {
    var path = (global.location && global.location.pathname) ? String(global.location.pathname) : "index.html";
    return AUTOSAVE_KEY_PREFIX + (isPublicEdition() ? PUBLIC_AUTOSAVE_TAG : "") + encodeURIComponent(path);
  }

  // localStorage is too small for images. They are kept by image_store.js
  function writeAutosaveRecord(payload, baselineUpdatedAt) {
    try {
      var record = {
        updatedAt: payload.updatedAt || new Date().toISOString(),
        embeddedUpdatedAt: baselineUpdatedAt || (embeddedBaseline ? embeddedBaseline.updatedAt : ""),
        data: payload
      };
      global.localStorage.setItem(getAutosaveKey(), JSON.stringify(record));
      return true;
    } catch (_) {
      return false;
    }
  }

  function autosaveLocal() {
    if (autosaveTimer) {
      clearTimeout(autosaveTimer);
      autosaveTimer = null;
    }
    var payload = serializeAnnotations();
    StudyMap.imageStore.autosave();
    return writeAutosaveRecord(payload, embeddedBaseline ? embeddedBaseline.updatedAt : "");
  }

  function scheduleAutosave() {
    if (autosaveTimer) clearTimeout(autosaveTimer);
    autosaveTimer = setTimeout(function () {
      autosaveTimer = null;
      autosaveLocal();
    }, AUTOSAVE_DEBOUNCE_MS);
  }

  function showAutosaveBanner() {
    var banner = document.getElementById("autosave-banner");
    if (banner) banner.classList.remove("is-hidden");
  }

  function hideAutosaveBanner() {
    var banner = document.getElementById("autosave-banner");
    if (banner) banner.classList.add("is-hidden");
  }

  function checkPendingAutosave() {
    if (!embeddedBaseline) {
      embeddedBaseline = parseEmbeddedAnnotationScript();
    }
    try {
      var raw = global.localStorage.getItem(getAutosaveKey());
      if (!raw) return;
      var record = JSON.parse(raw);
      if (!record || !record.data || !Array.isArray(record.data.items)) return;

      var normalizedSaved = normalizePayload(record.data);
      if (getContentJson(normalizedSaved) === getContentJson(embeddedBaseline)) return;

      var savedTs = Date.parse(record.updatedAt || normalizedSaved.updatedAt || 0) || 0;
      var embeddedTs = Date.parse(embeddedBaseline.updatedAt || 0) || 0;
      if (savedTs >= embeddedTs) {
        pendingRestoreData = normalizedSaved;
        StudyMap.imageStore.loadAutosaved();
        showAutosaveBanner();
      }
    } catch (_) {
      // Ignore unavailable or malformed localStorage
    }
  }

  function restoreLocal() {
    var state = ensureState();
    var dataToRestore = pendingRestoreData;
    if (!dataToRestore) {
      try {
        var raw = global.localStorage.getItem(getAutosaveKey());
        if (raw) {
          var parsed = JSON.parse(raw);
          if (parsed && parsed.data && Array.isArray(parsed.data.items)) {
            dataToRestore = normalizePayload(parsed.data);
          }
        }
      } catch (_) {
        dataToRestore = null;
      }
    }
    if (!dataToRestore) {
      hideAutosaveBanner();
      return false;
    }

    if (state.history && Array.isArray(state.history.undoStack)) {
      state.history.undoStack.push(JSON.stringify(state.annotations.items));
      while (state.history.undoStack.length > (state.history.maxDepth || 100)) {
        state.history.undoStack.shift();
      }
      state.history.redoStack = [];
    }

    applyPayload(dataToRestore);
    state.ui.dirty = true;
    pendingRestoreData = null;
    hideAutosaveBanner();
    StudyMap.records.apply(state.records);
    if (StudyMap.annotations && typeof StudyMap.annotations.renderAnnotations === "function") {
      StudyMap.annotations.renderAnnotations();
    }
    StudyMap.layout.reloadPages();
    showToast("自動保存データを復元しました");
    return true;
  }

  function dismissAutosave() {
    pendingRestoreData = null;
    hideAutosaveBanner();
    StudyMap.imageStore.clearAutosaved();
    try {
      global.localStorage.removeItem(getAutosaveKey());
    } catch (_) {
      // Ignore storage errors
    }
  }

  // === Reset ===
  // Back to the textbook as it was built. The file itself changes only when it is saved.
  function resetAll() {
    var state = ensureState();
    pendingRestoreData = null;
    hideAutosaveBanner();
    StudyMap.canvas.setMode("nav");
    StudyMap.annotations.clearAll();
    state.pageStates = {};
    StudyMap.records.apply(null);
    state.ui.dirty = true;
    StudyMap.layout.reloadPages();
    StudyMap.bus.emit("pages:changed", { nodeId: null });
    showToast("保存した情報をすべてリセットしました。保存するまでファイルは変わりません");
  }

  // === Event Wiring & Initialization ===
  function wirePersistenceEvents() {
    var saveBtn = document.getElementById("btn-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        saveHtml();
      });
    }

    var restoreBtn = document.getElementById("btn-restore-autosave");
    if (restoreBtn) {
      restoreBtn.addEventListener("click", function () {
        restoreLocal();
      });
    }

    var dismissBtn = document.getElementById("btn-dismiss-autosave");
    if (dismissBtn) {
      dismissBtn.addEventListener("click", function () {
        dismissAutosave();
      });
    }

    global.addEventListener("keydown", function (e) {
      if (e.defaultPrevented) return;
      if ((e.ctrlKey || e.metaKey) && (e.key || "").toLowerCase() === "s") {
        e.preventDefault();
        saveHtml();
      }
    }, false);

    if (StudyMap.bus && typeof StudyMap.bus.on === "function") {
      StudyMap.bus.on("annotations:changed", scheduleAutosave);
      StudyMap.bus.on("pages:changed", scheduleAutosave);
      StudyMap.bus.on("records:changed", scheduleAutosave);
      StudyMap.bus.on("records:time", scheduleAutosave);
      StudyMap.bus.on("shortcut:save", saveHtml);
      StudyMap.bus.on("save:requested", saveHtml);
    }
  }

  function init() {
    ensureState();
    if (!embeddedBaseline) {
      embeddedBaseline = parseEmbeddedAnnotationScript();
    }
    if (!initialized) {
      initialized = true;
      wirePersistenceEvents();
      applyView(embeddedBaseline.view);
      applySettings(embeddedBaseline.settings);
    }
    checkPendingAutosave();
  }

  // === Export ===
  StudyMap.persistence = {
    init: init,
    captureCleanTemplate: captureCleanTemplate,
    serializeAnnotations: serializeAnnotations,
    saveHtml: saveHtml,
    autosaveLocal: autosaveLocal,
    restoreLocal: restoreLocal,
    dismissAutosave: dismissAutosave,
    getAutosaveKey: getAutosaveKey,
    readView: readView,
    applyView: applyView,
    resetAll: resetAll
  };

  // === Single Deterministic Boot Entrypoint ===
  function bootStudyMap() {
    var sm = global.StudyMap;
    if (!sm) return;
    if (sm.persistence && typeof sm.persistence.captureCleanTemplate === "function") {
      sm.persistence.captureCleanTemplate();
    }
    if (sm.canvas && typeof sm.canvas.init === "function") {
      sm.canvas.init();
    }
    if (sm.pages && typeof sm.pages.init === "function") {
      sm.pages.init();
    }
    if (sm.layout && typeof sm.layout.init === "function") {
      sm.layout.init();
    }
    if (sm.annotations && typeof sm.annotations.init === "function") {
      sm.annotations.init();
    }
    if (sm.toolPanel && typeof sm.toolPanel.init === "function") {
      sm.toolPanel.init();
    }
    if (sm.noteToolbar && typeof sm.noteToolbar.init === "function") {
      sm.noteToolbar.init();
    }
    if (sm.imageView && typeof sm.imageView.init === "function") {
      sm.imageView.init();
    }
    if (sm.imagePaste && typeof sm.imagePaste.init === "function") {
      sm.imagePaste.init();
    }
    if (sm.search && typeof sm.search.init === "function") {
      sm.search.init();
    }
    if (sm.pageNav && typeof sm.pageNav.init === "function") {
      sm.pageNav.init();
    }
    if (sm.records && typeof sm.records.init === "function") {
      sm.records.init();
    }
    if (sm.recordPanel && typeof sm.recordPanel.init === "function") {
      sm.recordPanel.init();
    }
    if (sm.persistence && typeof sm.persistence.init === "function") {
      sm.persistence.init();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootStudyMap, { once: true });
  } else {
    bootStudyMap();
  }
})(window);
