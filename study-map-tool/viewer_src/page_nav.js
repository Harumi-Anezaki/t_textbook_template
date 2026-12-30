(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // While a page is being used, moves to the page before or after it in number order:
  // a page, then its child pages, then the next page on the same level.
  // A click on a link to another page moves to that page the same way.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const SCREEN_MARGIN = 12;
  // On the map: how far the number above a page reaches up
  const NUMBER_REACH = 32;
  const ANIMATED = { animate: true };

  const dom = {};
  let initialized = false;

  // === Page Order ===
  function getPageOrder() {
    const nodes = StudyMap.state.tree.nodes || {};
    const order = [];
    function visit(ids) {
      ids.forEach(function (id) {
        const node = nodes[id];
        if (!node) return;
        if (!node.isVirtual) order.push(id);
        visit(node.childrenIds || []);
      });
    }
    visit(StudyMap.state.tree.rootIds || []);
    return order;
  }

  function getNeighbors(nodeId) {
    const order = getPageOrder();
    const index = order.indexOf(nodeId);
    return {
      index: index,
      total: order.length,
      prev: index > 0 ? order[index - 1] : null,
      next: index >= 0 && index < order.length - 1 ? order[index + 1] : null
    };
  }

  function describe(nodeId) {
    const node = StudyMap.state.tree.nodes[nodeId];
    return node ? node.path + " " + StudyMap.layout.getPageLabel(node) : "";
  }

  // === Moving ===
  // A page that fits is centered; a taller one shows its top, with the number above it, and a wider one its left side
  function focusPage(nodeId) {
    const rect = StudyMap.layout.getNodeRect(nodeId);
    if (!rect) return;
    const viewport = StudyMap.canvas.getViewportRect();
    const vp = StudyMap.state.viewport;
    const scale = Math.max(vp.scale, vp.lodThreshold * 1.1);
    const top = SCREEN_MARGIN + NUMBER_REACH * scale;
    const availHeight = viewport.height - top - SCREEN_MARGIN;
    const height = rect.height * scale;
    const screenTop = height <= availHeight ? top + (availHeight - height) / 2 : top;
    const wy = rect.y + (viewport.height / 2 - screenTop) / scale;
    const fitsWidth = rect.width * scale <= viewport.width - SCREEN_MARGIN * 2;
    const wx = fitsWidth ? rect.x + rect.width / 2 : rect.x + (viewport.width / 2 - SCREEN_MARGIN) / scale;
    StudyMap.canvas.focusWorldPoint(wx, wy, scale, ANIMATED);
  }

  function goTo(nodeId) {
    if (!nodeId) return;
    StudyMap.canvas.setMode("interact", nodeId);
    focusPage(nodeId);
  }

  // === Rendering ===
  function setButton(button, nodeId, label) {
    button.disabled = !nodeId;
    button.title = nodeId ? label + "：" + describe(nodeId) : label + "はありません";
  }

  function render() {
    const state = StudyMap.state;
    const node = state.mode === "interact" ? state.tree.nodes[state.activeInteractNodeId] : null;
    dom.nav.classList.toggle("is-hidden", !node);
    if (!node) return;
    const around = getNeighbors(node.id);
    // The page itself shows its title, so only the number is shown here; the title is its tooltip
    dom.number.textContent = node.path;
    dom.number.title = describe(node.id);
    dom.position.textContent = around.index + 1 + " / " + around.total;
    setButton(dom.prev, around.prev, "前の教材");
    setButton(dom.next, around.next, "次の教材");
    dom.read.checked = StudyMap.records.isRead(node.id);
  }

  function step(delta) {
    const around = getNeighbors(StudyMap.state.activeInteractNodeId);
    goTo(delta < 0 ? around.prev : around.next);
  }

  // === Links Between Pages ===
  // A page in the map sends the file name its link points to, and the map moves to that page
  function findNodeByFile(file) {
    const wanted = file.normalize("NFC");
    const nodes = StudyMap.state.tree.nodes || {};
    const found = Object.keys(nodes).find(function (id) {
      const node = nodes[id];
      return !node.isVirtual && node.file && node.file.split("/").pop().normalize("NFC") === wanted;
    });
    return found || null;
  }

  function onPageMessage(event) {
    const data = event.data;
    if (!data || data.type !== "open-page" || typeof data.file !== "string") return;
    if (!StudyMap.pages.findNodeIdBySource(event.source)) return;
    const nodeId = findNodeByFile(data.file);
    if (nodeId) {
      goTo(nodeId);
    } else {
      StudyMap.annotations.showToast("リンク先の教材が地図にありません：" + data.file);
    }
  }

  // === Initialization ===
  function init() {
    if (initialized) return;
    dom.nav = document.getElementById("page-nav");
    dom.prev = document.getElementById("btn-page-prev");
    dom.next = document.getElementById("btn-page-next");
    dom.number = document.getElementById("page-nav-number");
    dom.position = document.getElementById("page-nav-position");
    dom.read = document.getElementById("page-nav-read");
    if (!dom.nav || !dom.prev || !dom.next || !dom.read) return;
    initialized = true;
    dom.prev.addEventListener("click", function () {
      step(-1);
    });
    dom.next.addEventListener("click", function () {
      step(1);
    });
    dom.read.addEventListener("change", function () {
      // A focused checkbox would keep the keyboard shortcuts from working
      dom.read.blur();
      StudyMap.records.setRead(StudyMap.state.activeInteractNodeId, dom.read.checked);
    });
    global.addEventListener("message", onPageMessage);
    StudyMap.bus.on("mode:change", render);
    StudyMap.bus.on("records:changed", render);
    render();
  }

  // === Public Exports ===
  StudyMap.pageNav = {
    init: init,
    getPageOrder: getPageOrder,
    goTo: goTo
  };
})(window);
