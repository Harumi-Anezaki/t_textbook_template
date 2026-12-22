(function (global) {
  "use strict";

  // === Namespace ===
  // Textbook iframes are remounted by LOD and culling, so their state is kept here
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  let initialized = false;

  // === Helpers ===
  function isPlainObject(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  // Sorted by node so that equal states always serialize to the same JSON
  function normalizePageStates(raw) {
    const result = {};
    if (!isPlainObject(raw)) return result;
    Object.keys(raw).sort().forEach(function (nodeId) {
      if (isPlainObject(raw[nodeId])) {
        result[nodeId] = JSON.parse(JSON.stringify(raw[nodeId]));
      }
    });
    return result;
  }

  // Only a mounted textbook iframe may read or change the state of its own node
  function findNodeIdBySource(source) {
    const frames = Array.from(global.document.querySelectorAll("#tree-nodes-layer iframe.node-frame"));
    const frame = frames.find(function (item) {
      return source && item.contentWindow === source;
    });
    return frame ? frame.dataset.nodeId : null;
  }

  // === Messages From Textbook Pages ===
  function handleMessage(event) {
    const data = event.data;
    if (!data || (data.type !== "page-ready" && data.type !== "page-state")) return;
    const nodeId = findNodeIdBySource(event.source);
    if (!nodeId) return;

    const pageStates = StudyMap.state.pageStates;
    if (data.type === "page-ready") {
      event.source.postMessage({ type: "page-restore", state: pageStates[nodeId] || null }, "*");
      return;
    }
    if (isPlainObject(data.state)) {
      pageStates[nodeId] = data.state;
    } else {
      delete pageStates[nodeId];
    }
    StudyMap.state.ui.dirty = true;
    StudyMap.bus.emit("pages:changed", { nodeId: nodeId });
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    initialized = true;
    global.addEventListener("message", handleMessage);
  }

  // === Public Exports ===
  StudyMap.pages = {
    init: init,
    normalizePageStates: normalizePageStates,
    findNodeIdBySource: findNodeIdBySource
  };
})(window);
