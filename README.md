[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

# t_textbook_template

A fully offline toolkit that lays out local hierarchical HTML textbooks on a left-to-right 2D tree canvas and bundles a self-contained single-file viewer with Miro-style annotations and self-replicating save: a public `index.html` and a personal `study.html` that holds your notes.

## Features

- **Hierarchy scanning & parent page check**: Parses `NN_title.html` files (for example, `01_計算量とデータ構造.html`, `01-01-01_O記法の読み方.html`) with numeric array sorting. If a parent page is missing (such as `02_*.html` for `02-01_*.html`), the build stops and lists the files to create.
- **Incremental differential build & WebP thumbnails**: Uses Playwright Chromium to measure actual textbook dimensions and capture `thumbnails/*.webp`, rebuilding only changed pages via `.build_cache.json`.
- **Three interaction modes**: Switch cleanly between Navigation mode (`H`), Textbook Interact mode (press `I` and click the page you want, or double-click a node, to operate accordions and quizzes), and Annotate mode (pick any annotation tool, or press `V`). In Interact mode, the Previous / Next buttons above the minimap at the bottom right move to the neighboring page in number order. Clicking a link in a page to another page of the textbook moves to that page instead of opening a new tab (hold `Ctrl` while clicking to open it in a new tab).
- **Pages in `lessons/`, the built viewers at the top**: Pages and shared assets live in `lessons/`; the build writes `index.html` and `study.html` directly in the textbook folder. Older textbooks with pages at the top can be moved with `--move-pages`.
- **Separate public and personal copies**: `index.html` is the public copy, built without notes or study records, so it can go into Git and be published as is. Notes, page states, and study records live in your personal `study.html` (its tab title ends with 「（自分用）」, "for me") and are carried over on every build. Saving (`Ctrl+S`) suggests `study.html`.
- **Update textbooks without losing notes**: Each build keeps the previous `study.html` in `backups/` when it contains notes, and `--renumber` changes chapter numbers together with links and attached notes.
- **Textbook checks**: `check_textbook.py` finds quiz answer keys that are not one of the choices, broken links, duplicate `id`s, and breaks of the page rules (headings, folding parts on pages other than exercises and quizzes, reading files of the textbook folder with `type="module"` or `fetch`, `100vh`, chapter numbers written in the text, and so on). It can also print the quizzes without answers (`--quiz-sheet`) and the answers alone (`--answer-key`), so the quizzes can be solved again blind. It never changes files.
- **Open a page on its own**: Click the small link at the top right of a page, or triple-click the page, to open its HTML in a new tab.
- **Five Miro-style tools + eraser**: Create and edit lines (`L`: line, arrow, elbow arrow, block arrow), text (`T`), sticky notes (`N`: 24 colors), pen (`P`), highlighter, eraser, and shapes (`S`: rectangle, rounded rectangle, circle or ellipse, diamond, star, triangle, callout, arrow).
- **What you type is what you get**: You can type into text, sticky notes, and shapes as soon as you create them, and the text has the same place, color, and size while you type as it does afterwards. A text note widens with its text, or wraps at the width you give it. Notes and shapes get a thin frame when you select them; drag the round handle at any corner to resize them.
- **Lines you can bend**: Lines attached to pages or notes move along with them, and can be moved and reattached later. Select a line and drag a blue dot on it to bend it; new dots appear on both sides of the bend, so you can keep bending it. Lines keep their thickness on the screen even when you zoom out to the whole map, so their shapes help you remember the overall picture.
- **Paste images**: Copy an image from a web page, a cut-out of the screen (`Win+Shift+S`, for example), or an image file, and press `Ctrl+V` to put it on the map where the pointer is. Drag it to move it, or drag the round handle at any corner to resize it with its proportions kept. Drag the round handle above the image to rotate it (in steps of 15° while you hold `Shift`). Images are stored inside `study.html` exactly as they were copied, without being shrunk or converted, so there are no separate files to look after.
- **Changing the stacking order**: Select a sticky note, shape, image, line, or other note that overlaps another one, and change which is in front with the 重なり順 (stacking order) button that appears beside it. It has four icons: one step forward, to the front, one step backward, and to the back. One step passes only the next note that it overlaps.
- **Organized tools**: All buttons and the minimap are kept in a single two-column sidebar at the right edge. With no bars at the top or bottom, pages can use the full height of the window. From top to bottom, the sidebar holds the save button; search and records; the 移動 (navigation) and 教材操作 (interact) mode buttons; the annotation tools; undo / redo; and the minimap with the zoom controls and the 全体 (whole map) and 全画面 (full screen) buttons. Panels such as search and the settings of a tool (kind of line, note color, five sets of pen color and width, kind and colors of shapes, and so on) open to the left of the sidebar. Selecting a line brings up a toolbar beside it for thickness, shape, solid or dashed, color, text, copying, and deleting.
- **Dynamic layout, anchor compensation & LOD**: Stacks each top-level chapter (`01`, `02`, …) with its pages from top to bottom in number order and continues at the top of the next column, like newspaper columns, with a left-to-right tree inside each chapter. The lines that connect the pages keep their thickness on the screen however far you zoom in or out, so you can see how the pages are connected even in the whole map. The number of columns is chosen automatically so that the whole map shows largest in an A4-landscape frame, so many chapters do not make the map too wide; a chapter is never split between columns. The columns are set from the page heights measured at build time, so expanding a section never rearranges them. Recomputes non-overlapping tree coordinates on `node-resize` events while compensating viewport pan to keep the active node stationary on screen and moving anchored annotations and lines together. Switches to WebP thumbnails or lightweight placeholders when zoomed below `45%` or off-screen.
- **Saved textbook state**: Expanded sections, typed text, checkboxes, and selections are saved inside `study.html`, then restored when you reopen the file or return from a zoomed-out or off-screen view. With a few lines in the page, custom state such as quiz results is saved too.
- **Search, Undo/Redo & self-replicating save**: Supports search (`Ctrl+F`) across page titles, the text inside every page (including closed sections, a result is reached by an animated move and highlighted in the page) and your notes, Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), single-file save to a location you choose (`Ctrl+S`; it suggests `study.html`, and the file reopens where you were), `localStorage` autosave with restore prompt, and automatic inheritance of `#annotation-data` on rebuild.
- **Study records, bookmarks & reset**: Mark pages as done with the 済 (done) checkbox (on each page, above the minimap, or in the Records panel); done pages turn pale green in the minimap. Study time per page and quiz results (questions marked with `data-answer`) are recorded automatically. The **Records** panel shows your progress, lets you add, rename, and jump to bookmarks, and resets everything saved (notes, page states, records, and tool settings) after a confirmation. Saving also keeps your tool settings and the page you were using.

## Requirements

- **Python 3** (3.12+ recommended) with packages: `playwright>=1.48.0`, `Pillow>=10.0.0`, `pytest>=8.0.0`
- **Playwright Chromium** (used for build-time page measurement, WebP thumbnail capture, and E2E tests)
- **Modern browser** (such as Chromium-based browsers; supports opening directly via `file://`)
- **The tool needs no external APIs or internet connection** (fully local and offline). If textbook pages load scripts from a CDN or images from the web, building and reading that textbook need an internet connection (what pages may load follows `docs/TEXTBOOK_GUIDE.md`)

## Installation & Usage

1. Install Python dependencies and Playwright Chromium:

   ```sh
   pip install -r ./study-map-tool/requirements.txt
   playwright install chromium
   ```

2. Build the included sample textbook (2 chapters, 15 pages; a model of the page rules in `docs/TEXTBOOK_GUIDE.md`):

   ```sh
   python ./study-map-tool/build.py ./sample-textbook
   ```

3. Open the generated `./sample-textbook/study.html` (your personal copy) directly in your browser (`file://` supported). `index.html` is the public copy without notes.

4. Key shortcuts:
   - `H`: Navigation mode / `I` then click a page, or double-click a node: Interact mode / Triple-click: Open the page in a new tab / `V`: Select (Annotate mode)
   - `L`: Line / `T`: Text / `N`: Sticky / `P`: Pen / `S`: Shape / `Ctrl+V`: Paste a copied image
   - `0`: Fit all / `Ctrl+F`: Search / `Ctrl+Z` & `Ctrl+Y`: Undo & Redo / `Ctrl+S`: Save / `Esc`: Cancel, return to Navigation mode, or leave full screen

5. Run the automated test suite:

   ```sh
   python -m pytest ./study-map-tool/tests -v
   ```

6. Check a textbook (exit code 1 when there is an `error` or a rule violation):

   ```sh
   python ./study-map-tool/check_textbook.py ./sample-textbook
   ```

## Configuration

No API keys or environment variables are required because this project uses no external APIs. The build and persistence workflow uses the following options and files:

- **`--force` CLI flag**: Run `python ./study-map-tool/build.py <target_dir> --force` to ignore `.build_cache.json` and re-capture all thumbnails.
- **`--allow-missing-parents` CLI flag**: Previews an unfinished textbook by filling missing parent pages with placeholder headings (such as `Section 02`).
- **`--renumber OLD=NEW` CLI flag**: Before building, changes a page number together with its child pages, links, notes, and study records (for example, `--renumber 02=03 --renumber 03=04`; all rules apply at once).
- **`--move-pages` CLI flag**: Moves an older textbook, whose pages sit next to `index.html`, into `lessons/` together with `assets/` and `images/`, then builds (notes are kept).
- **`--show-notes` CLI flag**: Lists the notes, page states, and study records saved in `study.html` by page, without building.
- **`lessons/assets/common.css`**: Created from `study-map-tool/default_common.css` on the first build; existing `common.css` files are preserved so each textbook can customize its own styles (`assets/resize_notifier.js` is always updated on build).
- **`.build_cache.json`**: Differential build cache stored inside the target textbook folder (`version: 1`, `sharedHashes`, `pages`).
- **`localStorage` autosave key**: Automatically stores draft annotations in the browser under `study_map_autosave_v1_<encoded_pathname>` (`study_map_autosave_v1_public_<encoded_pathname>` for the public `index.html`; stores no secrets). Only pasted images are kept elsewhere, in the `study_map_images` database of `IndexedDB`.

## Notes & Limitations

- See [`docs/TEXTBOOK_GUIDE.md`](docs/TEXTBOOK_GUIDE.md) (Japanese) for page authoring rules and a starter template.
- Textbook HTML filenames must match `^(\d{2}(?:-\d{2})*)_(.+)\.html$` (two-digit zero-padded hierarchical segments + `_` + name, e.g., `01_計算量とデータ構造.html`, `01-01_O記法.html`). The name may be Japanese, and the authoring guide asks for Japanese names. Duplicate numeric prefixes, zero matching files, or missing parent pages fail the build.
- `Ctrl+S` (or the Save button) opens a dialog for choosing where to save. It suggests `study.html`; select the original `study.html` in the textbook folder to overwrite it (pages are loaded through relative paths, so they will not appear if you save to a different folder). The same applies when you wrote the notes in the public `index.html`. If you save into `index.html` by mistake, the next build rebuilds it without notes, warns you, and keeps a copy in `backups/`. Browsers without this dialog, such as Firefox and Safari, download the file instead; move it into the textbook folder.
- Textbook state (including typed text and answers) and pasted images are stored in `study.html` and in the browser autosave. Keep this in mind when sharing `study.html` (publish `index.html`, which holds no notes, together with `lessons/` and `thumbnails/`). Password and file inputs are never recorded.
- `study.html` grows with every image you paste. The copies kept in `backups/` when you build after changing your notes (10 at most) hold all the images as well. For photos, copying the image file and pasting it takes less space than using "Copy image" on a web page.
- For a textbook built before the two copies were split (it has no `study.html`), save the map into `index.html`, then build: the notes and study records move into `study.html`, and the old `index.html` is kept in `backups/`. If the textbook is in Git, then remove `index.html` and `thumbnails/` from `.gitignore` and add `study.html`.
- To save a page's own state, handle these two events in the textbook HTML and pass JSON-compatible values through `event.detail` (see `sample-textbook/lessons/02-01-03_二分探索の確認クイズ.html`). For state that does not change the page (DOM), such as figures and simulations drawn on a canvas, the textbook sends a `study-map:state-changed` event when the state should be recorded.

  ```html
  <script>
    document.addEventListener("study-map:save-state", (event) => { event.detail.score = score; });
    document.addEventListener("study-map:restore-state", (event) => { showScore(event.detail.score); });
  </script>
  ```
- `localStorage` autosave records are keyed by `window.location.pathname`. Moving a viewer file to a different path accesses a separate autosave entry.
- Do not commit API keys, credentials, or machine-specific local absolute paths into the repository.
