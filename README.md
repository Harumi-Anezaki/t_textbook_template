[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

# t_textbook_template

A fully offline toolkit that lays out local hierarchical HTML textbooks on a left-to-right 2D tree canvas and bundles a self-contained `index.html` viewer with Miro-style annotations and self-replicating save.

## Features

- **Hierarchy scanning & virtual parent synthesis**: Parses `NN_title.html` files (for example, `01_overview.html`, `01-01-01_interactive_accordion.html`) with numeric array sorting and automatically synthesizes missing ancestor nodes (such as `Section 02`).
- **Incremental differential build & WebP thumbnails**: Uses Playwright Chromium to measure actual textbook dimensions and capture `thumbnails/*.webp`, rebuilding only changed pages via `.build_cache.json`.
- **Three interaction modes**: Switch cleanly between Navigation mode (`H`), Textbook Interact mode (press `I` and click the page you want, or double-click a node, to operate accordions and quizzes), and Annotate mode (`V`).
- **Seven Miro-style tools + eraser**: Create and edit sticky notes (`N`), text boxes (`T`), pen (`P`), highlighter, eraser, comment pins (`C`), shapes (`S`: rectangle, circle, callout), connectors (`L`: bezier or straight with labels; can be moved and reattached after placement), and frames (`F`).
- **Organized tools & immediate typing**: Modes and save sit at the top, annotation tools on the left, and zoom controls below the minimap. Settings appear only when they apply to the active tool or selected item, and you can type into notes and comments as soon as you create them.
- **Dynamic layout, anchor compensation & LOD**: Recomputes non-overlapping tree coordinates on `node-resize` events while compensating viewport pan to keep the active node stationary on screen and moving anchored annotations, connectors, and frames together. Switches to WebP thumbnails or lightweight placeholders when zoomed below `45%` or off-screen.
- **Saved textbook state**: Expanded sections, typed text, checkboxes, and selections are saved inside `index.html`, then restored when you reopen the file or return from a zoomed-out or off-screen view. With a few lines in the page, custom state such as quiz results is saved too.
- **Search, layers, Undo/Redo & self-replicating save**: Supports full-text search (`Ctrl+F`), layer management (visibility, lock, bring to front, send to back), Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), single-file `index.html` save to a location you choose (`Ctrl+S`), `localStorage` autosave with restore prompt, and automatic inheritance of `#annotation-data` on rebuild.

## Requirements

- **Python 3** (3.12+ recommended) with packages: `playwright>=1.48.0`, `Pillow>=10.0.0`, `pytest>=8.0.0`
- **Playwright Chromium** (used for build-time page measurement, WebP thumbnail capture, and E2E tests)
- **Modern browser** (such as Chromium-based browsers; supports opening directly via `file://`)
- **No external APIs or internet connection required** (fully local and offline)

## Installation & Usage

1. Install Python dependencies and Playwright Chromium:

   ```sh
   pip install -r ./study-map-tool/requirements.txt
   playwright install chromium
   ```

2. Build the included sample textbook (3 levels, 5 files):

   ```sh
   python ./study-map-tool/build.py ./sample-textbook
   ```

3. Open the generated `./sample-textbook/index.html` directly in your browser (`file://` supported).

4. Key shortcuts:
   - `H`: Navigation mode / `I` then click a page, or double-click a node: Interact mode / `V`: Select (Annotate mode)
   - `N`: Sticky / `T`: Text / `P`: Pen / `C`: Comment / `S`: Shape / `L`: Connector / `F`: Frame
   - `0`: Fit all / `Ctrl+F`: Search / `Ctrl+Z` & `Ctrl+Y`: Undo & Redo / `Ctrl+S`: Save / `Esc`: Cancel or return to Navigation mode

5. Run the automated test suite:

   ```sh
   python -m pytest ./study-map-tool/tests -v
   ```

## Configuration

No API keys or environment variables are required because this project uses no external APIs. The build and persistence workflow uses the following options and files:

- **`--force` CLI flag**: Run `python ./study-map-tool/build.py <target_dir> --force` to ignore `.build_cache.json` and re-capture all thumbnails.
- **`assets/common.css`**: Created from `study-map-tool/default_common.css` on the first build; existing `common.css` files are preserved so each textbook can customize its own styles (`assets/resize_notifier.js` is always updated on build).
- **`.build_cache.json`**: Differential build cache stored inside the target textbook folder (`version: 1`, `sharedHashes`, `pages`).
- **`localStorage` autosave key**: Automatically stores draft annotations in the browser under `study_map_autosave_v1_<encoded_pathname>` (stores no secrets).

## Notes & Limitations

- Textbook HTML filenames must match `^(\d{2}(?:-\d{2})*)_(.+)\.html$` (two-digit zero-padded hierarchical segments + `_` + slug, e.g., `01_overview.html`, `01-01_core_concepts.html`). Duplicate numeric prefixes or zero matching files fail the build.
- `Ctrl+S` (or the Save button) opens a dialog for choosing where to save. Select the original `index.html` in the textbook folder to overwrite it (pages are loaded through relative paths, so they will not appear if you save to a different folder). Browsers without this dialog, such as Firefox and Safari, download the file instead; move it into the textbook folder.
- Textbook state, including typed text and answers, is stored in `index.html` and in the browser autosave. Keep this in mind when sharing the file. Password and file inputs are never recorded.
- To save a page's own state, handle these two events in the textbook HTML and pass JSON-compatible values through `event.detail` (see `sample-textbook/02-01-01_quiz.html`).

  ```html
  <script>
    document.addEventListener("study-map:save-state", (event) => { event.detail.score = score; });
    document.addEventListener("study-map:restore-state", (event) => { showScore(event.detail.score); });
  </script>
  ```
- `localStorage` autosave records are keyed by `window.location.pathname`. Moving `index.html` to a different path accesses a separate autosave entry.
- Do not commit API keys, credentials, or machine-specific local absolute paths into the repository.
