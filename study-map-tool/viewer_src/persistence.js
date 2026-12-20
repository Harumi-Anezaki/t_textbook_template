(function (global) {
  "use strict";

  // === Namespace & Constants ===
  var StudyMap = global.StudyMap = global.StudyMap || {};
  var AUTOSAVE_KEY_PREFIX = "study_map_autosave_v1_";
  var AUTOSAVE_DEBOUNCE_MS = 400;
  var ANNOTATION_SCRIPT_RE = /<script\b[^>]*\bid=["']annotation-data["'][^>]*>[\s\S]*?<\/script>/i;

  var cleanTemplateHtml = "";
  var embeddedBaseline = null;
  var pendingRestoreData = null;
  var autosaveTimer = null;
  var initialized = false;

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
    state.history = state.history || { undoStack: [], redoStack: [], maxDepth: 100 };
    state.ui = state.ui || { dirty: false };
    return state;
  }

  function cloneJson(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function normalizePayload(raw) {
    var fallbackTime = new Date(0).toISOString();
    if (!raw || typeof raw !== "object" || !Array.isArray(raw.items)) {
      return { version: 1, updatedAt: fallbackTime, items: [] };
    }
    var normalizer = StudyMap.annotations && typeof StudyMap.annotations.normalizeItem === "function"
      ? StudyMap.annotations.normalizeItem
      : null;
    var items = raw.items.map(function (it, idx) {
      return normalizer ? normalizer(it, idx + 1) : cloneJson(it);
    });
    return {
      version: 1,
      updatedAt: typeof raw.updatedAt === "string" && raw.updatedAt ? raw.updatedAt : fallbackTime,
      items: items
    };
  }

  function parseEmbeddedAnnotationScript() {
    var el = document.getElementById("annotation-data");
    if (!el) {
      return { version: 1, updatedAt: new Date(0).toISOString(), items: [] };
    }
    try {
      var rawText = (el.textContent || "").replace(/<\\\//g, "</");
      var parsed = JSON.parse(rawText);
      return normalizePayload(parsed);
    } catch (_) {
      return { version: 1, updatedAt: new Date(0).toISOString(), items: [] };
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
    if (!cleanTemplateHtml && document.documentElement) {
      cleanTemplateHtml = "<!DOCTYPE html>\n" + document.documentElement.outerHTML;
    }
    embeddedBaseline = parseEmbeddedAnnotationScript();
    var state = ensureState();
    if (state.annotations.items.length === 0 && embeddedBaseline.items.length > 0) {
      state.annotations = cloneJson(embeddedBaseline);
    }
    return cleanTemplateHtml;
  }

  function serializeAnnotations() {
    var state = ensureState();
    return {
      version: 1,
      updatedAt: typeof state.annotations.updatedAt === "string" && state.annotations.updatedAt
        ? state.annotations.updatedAt
        : new Date().toISOString(),
      items: cloneJson(state.annotations.items || [])
    };
  }

  // === Self-Replicating HTML Download ===
  function saveHtmlDownload() {
    var state = ensureState();
    var nowIso = new Date().toISOString();
    state.annotations.updatedAt = nowIso;

    var payload = serializeAnnotations();
    var safeJson = JSON.stringify(payload).replace(/<\//g, "<\\/");
    var template = cleanTemplateHtml || ("<!DOCTYPE html>\n" + document.documentElement.outerHTML);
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

    var blob = new Blob([outputHtml], { type: "text/html;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = "index.html";
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1500);

    embeddedBaseline = cloneJson(payload);
    writeAutosaveRecord(payload, embeddedBaseline.updatedAt);
    state.ui.dirty = false;
    hideAutosaveBanner();
    showToast("index.html を保存しました");
    return outputHtml;
  }

  // === localStorage Autosave & Restore ===
  function getAutosaveKey() {
    var path = (global.location && global.location.pathname) ? String(global.location.pathname) : "index.html";
    return AUTOSAVE_KEY_PREFIX + encodeURIComponent(path);
  }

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
      var savedItemsJson = JSON.stringify(normalizedSaved.items);
      var embeddedItemsJson = JSON.stringify(embeddedBaseline.items);
      if (savedItemsJson === embeddedItemsJson) return;

      var savedTs = Date.parse(record.updatedAt || normalizedSaved.updatedAt || 0) || 0;
      var embeddedTs = Date.parse(embeddedBaseline.updatedAt || 0) || 0;
      if (savedTs >= embeddedTs) {
        pendingRestoreData = normalizedSaved;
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

    state.annotations = cloneJson(dataToRestore);
    state.ui.dirty = true;
    pendingRestoreData = null;
    hideAutosaveBanner();
    if (StudyMap.annotations && typeof StudyMap.annotations.renderAnnotations === "function") {
      StudyMap.annotations.renderAnnotations();
    }
    showToast("自動保存データを復元しました");
    return true;
  }

  function dismissAutosave() {
    pendingRestoreData = null;
    hideAutosaveBanner();
    try {
      global.localStorage.removeItem(getAutosaveKey());
    } catch (_) {
      // Ignore storage errors
    }
  }

  // === Event Wiring & Initialization ===
  function wirePersistenceEvents() {
    var saveBtn = document.getElementById("btn-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        saveHtmlDownload();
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
        saveHtmlDownload();
      }
    }, false);

    if (StudyMap.bus && typeof StudyMap.bus.on === "function") {
      StudyMap.bus.on("annotations:changed", scheduleAutosave);
      StudyMap.bus.on("shortcut:save", saveHtmlDownload);
      StudyMap.bus.on("save:requested", saveHtmlDownload);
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
    }
    checkPendingAutosave();
  }

  // === Export ===
  StudyMap.persistence = {
    init: init,
    captureCleanTemplate: captureCleanTemplate,
    serializeAnnotations: serializeAnnotations,
    saveHtmlDownload: saveHtmlDownload,
    autosaveLocal: autosaveLocal,
    restoreLocal: restoreLocal,
    dismissAutosave: dismissAutosave,
    getAutosaveKey: getAutosaveKey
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
    if (sm.layout && typeof sm.layout.init === "function") {
      sm.layout.init();
    }
    if (sm.annotations && typeof sm.annotations.init === "function") {
      sm.annotations.init();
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
