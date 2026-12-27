(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The data of the pasted images: each one as it was copied, and a small version of it for the map seen from
  // afar. A note holds only the id of its image: with the data in the note, every step to undo would hold a
  // copy of it, and the localStorage of the autosave would soon be full.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const DATA_URL_RE = /^data:image\/[a-z0-9.+-]+;base64,/i;
  const FILE_CLASS = "pasted-image";
  const DATABASE_NAME = "study_map_images";
  const STORE_NAME = "images";

  // The images that this file held when it was opened
  const idsInFile = new Set();
  let queue = Promise.resolve();
  let autosavedIds = null;

  // === Images of the Notes ===
  // An image autosaved before there were small versions is only a text
  function keep(id, raw) {
    const image = typeof raw === "string" ? { original: raw } : raw;
    if (!DATA_URL_RE.test(image.original)) return;
    StudyMap.state.images[id] = {
      original: image.original,
      preview: DATA_URL_RE.test(image.preview) ? image.preview : ""
    };
  }

  // The same image is kept only once
  function add(image) {
    const images = StudyMap.state.images;
    const known = Object.keys(images).find(function (id) {
      return images[id].original === image.original;
    });
    if (known) return known;
    const id = "img-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 7);
    keep(id, image);
    return id;
  }

  // The image of a deleted note stays in memory for undoing, but it is not saved
  function getUsed() {
    const images = StudyMap.state.images;
    const used = {};
    StudyMap.state.annotations.items.forEach(function (item) {
      if (item.type === "image" && images[item.data.imageId]) used[item.data.imageId] = images[item.data.imageId];
    });
    return used;
  }

  function reset() {
    StudyMap.state.images = {};
  }

  // === Images in the File ===
  // Each has an element of its own. As a part of the notes, many images would make a text too long for a
  // browser to read, and the notes would be lost with them. A comment is what browsers read fastest.
  // The elements leave the page before it is copied as the template for saving
  function takeFromPage() {
    global.document.querySelectorAll("template." + FILE_CLASS).forEach(function (element) {
      const comment = element.content.firstChild;
      keep(element.id, { original: comment && comment.data, preview: element.dataset.preview });
      idsInFile.add(element.id);
      element.remove();
    });
  }

  // In pieces, because all of them could be too long for one text here as well.
  // The opener of the comment is not spelled out, because this file is itself inlined into a script element
  function getFileParts() {
    const images = getUsed();
    return Object.keys(images).flatMap(function (id) {
      const opening = '<template class="' + FILE_CLASS + '" id="' + id + '" data-preview="' + images[id].preview + '">';
      return [opening + "<" + "!--", images[id].original, "--></template>"];
    });
  }

  // === Autosave ===
  // Beside the record in localStorage and under the same key, with an entry for each image that is not yet
  // in the file
  function openDatabase() {
    return new Promise(function (resolve, reject) {
      const request = global.indexedDB.open(DATABASE_NAME, 1);
      request.onupgradeneeded = function () {
        request.result.createObjectStore(STORE_NAME);
      };
      request.onsuccess = function () {
        resolve(request.result);
      };
      request.onerror = function () {
        reject(request.error);
      };
    });
  }

  function runInDatabase(work) {
    return openDatabase().then(function (database) {
      return new Promise(function (resolve, reject) {
        const transaction = database.transaction(STORE_NAME, "readwrite");
        transaction.oncomplete = resolve;
        transaction.onabort = function () {
          reject(transaction.error);
        };
        const book = StudyMap.persistence.getAutosaveKey();
        work(transaction.objectStore(STORE_NAME), book, global.IDBKeyRange.bound([book], [book, []]));
      }).finally(function () {
        database.close();
      });
    });
  }

  // One after the other. Where the browser has no room for them, only the autosave is without the images
  function enqueue(work) {
    queue = queue.then(function () {
      return runInDatabase(work);
    }).catch(function () {
      autosavedIds = null;
    });
    return queue;
  }

  function autosave() {
    const ids = Object.keys(getUsed()).sort().join();
    if (ids === autosavedIds) return;
    autosavedIds = ids;
    enqueue(function (store, book, range) {
      const used = getUsed();
      const request = store.getAllKeys(range);
      request.onsuccess = function () {
        const kept = request.result.map(function (key) {
          return key[1];
        });
        kept.forEach(function (id) {
          if (!used[id]) store.delete([book, id]);
        });
        Object.keys(used).forEach(function (id) {
          if (kept.indexOf(id) === -1 && !idsInFile.has(id)) store.put(used[id], [book, id]);
        });
      };
    });
  }

  // Read as soon as there is an autosave to go back to: the next note made without going back replaces it
  function loadAutosaved() {
    enqueue(function (store, book, range) {
      const keys = store.getAllKeys(range);
      keys.onsuccess = function () {
        keys.result.forEach(function (key) {
          if (StudyMap.state.images[key[1]]) return;
          const image = store.get(key);
          image.onsuccess = function () {
            keep(key[1], image.result);
          };
        });
      };
    }).then(StudyMap.annotations.renderAnnotations);
  }

  function clearAutosaved() {
    autosavedIds = null;
    enqueue(function (store, book, range) {
      store.delete(range);
    });
  }

  // === Public Exports ===
  StudyMap.imageStore = {
    add: add,
    reset: reset,
    takeFromPage: takeFromPage,
    getFileParts: getFileParts,
    autosave: autosave,
    loadAutosaved: loadAutosaved,
    clearAutosaved: clearAutosaved
  };
})(window);
