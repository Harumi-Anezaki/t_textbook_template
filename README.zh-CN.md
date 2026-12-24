[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

# t_textbook_template

一款完全离线运行的工具集，可将本地层级结构教材 HTML 排列为从左到右的 2D 树状图，并打包生成带有类 Miro 批注与自复制保存功能的单文件查看器（公开用的 `index.html` 与保存个人批注的 `study.html`）。

## 主要功能

- **层级扫描与父页面检查**：按数值数组顺序解析 `NN_title.html`（例如 `01_計算量とデータ構造.html`、`01-01-01_O記法の読み方.html`）。若缺少父页面（例如 `02-01_*.html` 对应的 `02_*.html`），构建会停止并列出需要创建的文件。
- **增量构建与自动 WebP 缩略图生成**：通过 Playwright Chromium 测量教材实际尺寸并截取 `thumbnails/*.webp`，借助 `.build_cache.json` 仅重新构建发生变更的页面。
- **三种操作模式**：可在导航模式（`H`）、教材交互模式（按 `I` 后单击要操作的教材，或双击节点，以操作折叠面板与测验）和批注模式（`V`）之间清晰切换。在教材交互模式下，可通过顶部的“上一页”“下一页”按钮按编号顺序切换到前后教材。单击教材中指向其他教材的链接时，不会打开新标签页，而是移动到该教材（按住 `Ctrl` 单击则在新标签页中打开）。
- **页面放在 `lessons/`，生成的查看器位于教材文件夹根目录**：页面与公共资源放在 `lessons/` 中，构建后会在教材文件夹根目录生成 `index.html` 与 `study.html`。页面位于根目录的旧教材可使用 `--move-pages` 迁移。
- **分别输出公开用与个人用文件**：`index.html` 是不含批注和学习记录的公开版本，可直接纳入 Git 并公开。批注、操作状态和学习记录保存在个人用的 `study.html` 中（标签页标题末尾带有“（自分用）”，即“个人用”），每次构建都会继承。保存（`Ctrl+S`）时默认文件名为 `study.html`。
- **更新教材时保留批注**：若已有批注，每次构建都会把覆盖前的 `study.html` 保存到 `backups/`；使用 `--renumber` 更改章节编号时，链接和批注的关联也会一并更改。
- **教材检查**：使用 `check_textbook.py` 找出不在选项中的测验答案值、失效链接、重复的 `id`，以及违反编写规则（标题、练习和测验以外页面中的折叠部分、用 `type="module"` 或 `fetch` 读取教材文件夹内的文件、`100vh`、正文中写死的章节编号等）的地方。还可以输出去掉答案的题目（`--quiz-sheet`）和只有答案的列表（`--answer-key`），以便不看答案重新作答来核对。不会修改文件。
- **单独打开教材页面**：点击教材右上角的小链接，或三击教材，即可在新标签页中打开该 HTML。
- **7 种类 Miro 工具＋橡皮擦**：支持创建与编辑便签（`N`）、文本框（`T`）、画笔（`P`）、荧光笔、橡皮擦、评论图钉（`C`）、图形（`S`：矩形／圆形／标注气泡）、连接线（`L`：贝塞尔曲线／直线及标签，放置后可移动和重新连接）以及画框（`F`）。
- **清晰的工具布局与即时输入**：模式切换与保存位于顶部，批注工具位于左侧，缩放控件位于小地图下方。设置项仅在与当前工具或所选元素相关时显示，便签和评论创建后即可直接输入文字。
- **动态布局、视口锚点补偿与 LOD**：像报纸分栏一样，将每个顶层章节（`01`、`02` …）及其页面按编号从上到下堆叠，到达列底后从右侧下一列的顶部继续，每个章节内部为从左到右的树状图。列数会自动选择，使整张地图放入 A4 横向框时显示得最大，因此章节很多时地图也不会过宽；一个章节不会被拆到两列。分栏方式根据构建时测得的页面高度确定，展开折叠面板也不会重新分栏。当教材内折叠面板展开或收起触发 `node-resize` 时，即时重新计算不重叠的树状坐标并补偿平移量以保持当前操作节点在屏幕上的位置不变，同时带动已锚定的批注、连接线与画框同步移动；缩放低于 `45%` 或移出视口时自动切换为 WebP 缩略图或轻量占位符。
- **教材操作状态的保存与恢复**：章节的展开／收起、输入框文字、勾选与选择会一并保存到 `study.html`，并在重新打开文件、或从缩小／移出屏幕的状态返回时恢复。只需在教材中添加几行代码，也能保存测验评分等教材自身的状态。
- **搜索、图层、撤销/重做与自复制保存**：支持搜索教材标题、正文（包括折叠部分，选择结果后会以动画移动到该处并在教材中高亮显示）与笔记（`Ctrl+F`）、图层管理（显示／锁定／置顶／置底）、撤销与重做（`Ctrl+Z` / `Ctrl+Y`）、可选择保存位置的单文件保存（`Ctrl+S`，默认文件名为 `study.html`，再次打开时回到保存时的位置）、`localStorage` 自动草稿保存与恢复提示，以及重新构建时自动继承 `#annotation-data`。
- **学习记录、书签与重置**：可以用“済”（已完成）复选框标记已读的教材（在教材标题、上一页／下一页栏或“记录”面板中均可），已标记的教材在右下角的小地图中显示为浅绿色。每个教材的学习时间和测验（带有 `data-answer` 的题目）成绩会自动记录。在“记录”面板中可以查看学习进度、添加书签、重命名书签并跳转，并可在确认后重置所有已保存的信息（批注、操作状态、记录和工具设置）。保存时也会保留批注工具的设置和正在操作的教材。

## 运行环境与前提条件

- **Python 3**（推荐 3.12 及以上）及依赖包：`playwright>=1.48.0`、`Pillow>=10.0.0`、`pytest>=8.0.0`
- **Playwright Chromium**（用于构建时页面尺寸测量、WebP 缩略图截取及端到端测试）
- **现代浏览器**（如基于 Chromium 的浏览器，支持通过 `file://` 直接打开）
- **工具本身无需外部 API 或网络连接**（完全本地／离线运行）。如果教材页面从 CDN 加载脚本或从网络加载图片，构建和阅读该教材时需要联网（教材可以加载哪些内容，以 `docs/TEXTBOOK_GUIDE.md` 为准）

## 安装与使用方法

1. 安装 Python 依赖与 Playwright Chromium：

   ```sh
   pip install -r ./study-map-tool/requirements.txt
   playwright install chromium
   ```

2. 构建随附的示例教材（2 章、15 页，是按照 `docs/TEXTBOOK_GUIDE.md` 写法编写的范例）：

   ```sh
   python ./study-map-tool/build.py ./sample-textbook
   ```

3. 使用浏览器直接打开生成的 `./sample-textbook/study.html`（个人用，支持 `file://`）。`index.html` 是不含批注的公开版本。

4. 常用快捷键：
   - `H`：导航模式 / 按 `I` 后单击教材，或双击节点：教材交互模式 / 三击：在新标签页中打开教材 / `V`：选择（批注模式）
   - `N`：便签 / `T`：文本 / `P`：画笔 / `C`：评论 / `S`：图形 / `L`：连接线 / `F`：画框
   - `0`：适应全图 / `Ctrl+F`：搜索 / `Ctrl+Z`・`Ctrl+Y`：撤销与重做 / `Ctrl+S`：保存 / `Esc`：取消或返回导航模式

5. 运行自动化测试套件：

   ```sh
   python -m pytest ./study-map-tool/tests -v
   ```

6. 检查教材时运行以下命令（存在 `error` 或违反规则时退出码为 1）：

   ```sh
   python ./study-map-tool/check_textbook.py ./sample-textbook
   ```

## 配置项与环境变量

本项目不使用外部 API，因此无需配置任何 API 密钥或环境变量。构建与持久化流程使用以下参数和文件：

- **`--force` 命令行参数**：执行 `python ./study-map-tool/build.py <target_dir> --force` 可忽略 `.build_cache.json` 并强制重新截取所有页面缩略图。
- **`--allow-missing-parents` 命令行参数**：预览未完成的教材时使用，会用占位标题（例如 `Section 02`）补全缺失的父页面。
- **`--renumber 旧编号=新编号` 命令行参数**：构建前更改页面编号，并同步更改子页面、链接、批注和学习记录（例如 `--renumber 02=03 --renumber 03=04`，所有规则同时生效）。
- **`--move-pages` 命令行参数**：将页面与 `index.html` 位于同一层的旧教材，连同 `assets/` 与 `images/` 一起移入 `lessons/` 后再构建（批注会保留）。
- **`--show-notes` 命令行参数**：不进行构建，仅按页面列出 `study.html` 中已保存的批注、操作状态和学习记录。
- **`lessons/assets/common.css`**：首次构建时从 `study-map-tool/default_common.css` 复制生成；若目标目录已存在该文件则会保留不覆盖，便于各教材自定义样式（`assets/resize_notifier.js` 会在每次构建时更新为最新版本）。
- **`.build_cache.json`**：生成于目标教材目录根下的增量构建缓存（`version: 1`、`sharedHashes`、`pages`）。
- **`localStorage` 自动保存键**：在浏览器中以 `study_map_autosave_v1_<encoded_pathname>` 为键（公开用的 `index.html` 为 `study_map_autosave_v1_public_<encoded_pathname>`）自动暂存批注草稿（不保存任何敏感信息）。

## 注意事项与限制

- 教材页面的编写规则与模板请参阅 [`docs/TEXTBOOK_GUIDE.md`](docs/TEXTBOOK_GUIDE.md)（日语）。
- 教材 HTML 文件名必须符合 `^(\d{2}(?:-\d{2})*)_(.+)\.html$`（两位补零层级编号＋`_`＋名称，例如 `01_計算量とデータ構造.html`、`01-01_O記法.html`）。名称可以使用日文，教材编写指南要求名称使用日文。若存在重复编号、无匹配文件或缺少父页面，构建将报错退出。
- 按 `Ctrl+S`（或“保存”按钮）会打开选择保存位置的对话框。默认文件名为 `study.html`，请选择原教材目录中的 `study.html` 进行覆盖（教材页面通过相对路径加载，保存到其他目录将无法显示）。在公开用的 `index.html` 中书写批注时也一样。即使误存到 `index.html`，下次构建时也会重新生成不含批注的版本，同时发出警告并在 `backups/` 中保留副本。Firefox、Safari 等不支持该对话框的浏览器会改为下载文件，请将其移动到教材目录。
- 教材操作状态（包括输入的文字和答案）会记录在 `study.html` 和浏览器自动保存中，向他人分享 `study.html` 时请注意（公开时请使用不含批注的 `index.html` 以及 `lessons/`、`thumbnails/`）。密码框和文件选择框不会被记录。
- 对于在分为公开用与个人用之前构建的教材（没有 `study.html`），先将地图保存到 `index.html` 再构建，批注和学习记录就会移入 `study.html`，原来的 `index.html` 保留在 `backups/` 中。若教材使用 Git 管理，之后请从 `.gitignore` 中删除 `index.html` 和 `thumbnails/`，并添加 `study.html`。
- 若要保存教材自身的状态，请在教材 HTML 中处理以下两个事件，并通过 `event.detail` 传递可转换为 JSON 的值（示例：`sample-textbook/lessons/02-01-03_二分探索の確認クイズ.html`）。对于不会改变页面显示（DOM）的状态，例如绘制在 canvas 上的图形和模拟，请在需要记录时由教材发送 `study-map:state-changed` 事件。

  ```html
  <script>
    document.addEventListener("study-map:save-state", (event) => { event.detail.score = score; });
    document.addEventListener("study-map:restore-state", (event) => { showScore(event.detail.score); });
  </script>
  ```
- `localStorage` 自动保存按 `window.location.pathname` 区分存储位置；将查看器文件移动到其他路径后将对应新的存储键。
- 请勿在仓库中写入 API 密钥、凭据或开发机本地绝对路径。
