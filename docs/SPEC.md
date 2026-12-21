# SPEC.md — 機能・画面・データ仕様

本ドキュメントは `t_textbook_template`（`study-map-tool/` および `sample-textbook/`）の**現在実装されている仕様**の正本です。ユーザー可視の仕様を変更した際は、本ファイルおよび 3 言語 README（`README.md` / `README.ja.md` / `README.zh-CN.md`）を同期更新してください。

---

## 1. プロジェクト概要

- **名称**: `t_textbook_template`（Study Map 教材テンプレート＆単一HTMLビューア生成ツール）
- **種別**: `standard`（完全ローカル／オフライン完結ツール）
- **外部API利用**: なし（外部CDN・外部フォント・クラウド通信不使用）
- **技術スタック**:
  - ビルド＆テスト: Python 3（`playwright>=1.48.0`, `Pillow>=10.0.0`, `pytest>=8.0.0`）
  - ビューア: バニラ HTML / CSS / JavaScript（`file://` 互換の単一 `index.html` インライン IIFE バンドル）
- **現在の状態**: 実装完了・検証済み

---

## 2. ビルドパイプライン仕様 (`study-map-tool/build.py`)

### 2.1 CLI コマンド
```sh
python ./study-map-tool/build.py <target_dir> [--force]
```
- `<target_dir>`: 教材 HTML が格納されたディレクトリパス。存在しない場合やディレクトリでない場合は `stderr` にエラーを出力し終了コード `1` で終了する。
- `--force`: `.build_cache.json` を無視して全ページのサムネイル再計測・再撮影を強制する。

### 2.2 ファイルスキャン・ツリー構築・仮想親ノード補完
1. `<target_dir>` 直下の通常ファイルを非再帰でスキャンし、`index.html`（大文字・小文字区別なし）を除外する。
2. 正規表現 `^(\d{2}(?:-\d{2})*)_(.+)\.html$`（2桁ゼロ埋め階層番号＋`_`＋スラッグ）に一致する教材 HTML を抽出する。
   - 一致するファイルが 0 件、または同一の階層番号（例: `01_a.html` と `01_b.html`）が重複している場合は `stderr` にエラーを出力して終了コード `1` で終了する。
3. **タイトル解決**: `<title>...</title>` 内の空白正規化済みテキストを優先し、未設定または空の場合はファイル名スラッグの `_` をスペースへ変換してフォールバックする。
4. **仮想親ノード補完**: 深さ 2 以上のノード（例: `02-01`）について上位プレフィックス（例: `02`）が実在しない場合、仮想ノード（`id: "node-02"`, `title: "Section 02"`, `isVirtual: true`, `file: null`, `thumbnail: null`, `width: 280`, `height: 84`）を自動合成する。
5. **数値配列ソート**: `segments`（`[int, ...]`）の辞書順で全ノード（実ノード＋仮想ノード）をソートし、`depth`（0始まり）、`parentId`、`childrenIds`、`rootIds` を構築する。

### 2.3 共通アセット配置・スクリプト自動注入
1. `<target_dir>/assets/` を作成する。
2. `assets/common.css`: **存在しない場合のみ** `study-map-tool/default_common.css` をコピーする（ユーザーがカスタマイズした既存 `common.css` は上書きせず保持する）。`default_common.css` は `html, body { height: auto; min-height: 0; margin: 0; }` を規定し、アコーディオン縮小時に `<iframe>` が縮むようにする。
3. `assets/resize_notifier.js`: `study-map-tool/resize_notifier.js` を**常に**上書きコピーする。
4. 各教材 HTML に対し、大文字小文字を区別せず `assets/resize_notifier.js` の `<script>` タグ有無を確認し、未注入の場合のみ最後の `</body>` 直前（`</body>` がなければファイル末尾）へ `<script src="./assets/resize_notifier.js"></script>` を1回だけ追記する。

### 2.4 差分ビルドキャッシュ (`.build_cache.json`) と Playwright 実寸計測・WebP 撮影
1. `<target_dir>/.build_cache.json`（`version: 1`）に `sharedHashes`（`commonCss`, `resizeNotifierJs` の SHA-256）およびページ単位の `htmlHash`・`width`・`height`・`title`・`thumbnail` を保存する。
2. `--force` 未指定かつ `sharedHashes`・`htmlHash` が一致し、`<target_dir>/thumbnails/<nodeId>.webp` が空でなく存在し、`width > 0` かつ `height > 0` の場合はキャッシュヒットとし、Playwright 起動をスキップする。
3. キャッシュミスしたページのみ Playwright Chromium を初期プローブビューポート `960x100`（`device_scale_factor=1`）で開き、`wait_until="networkidle"`＋`500ms` 待機後、`document.body` 基準で実寸 `width`（最小 `960`）・`height`（最小 `100`）を計測する。
4. 計測サイズへビューポートを変更して `50ms` 待機後、`full_page=True` で PNG 撮影し、Pillow で RGB WebP（`quality=82, method=4`）として `<target_dir>/thumbnails/<nodeId>.webp` に保存する。
5. 削除されたページのキャッシュ項目や孤立した `thumbnails/node-*.webp` を自動整理する。

### 2.5 既存アノテーション引き継ぎと単一 `index.html` バンドル
1. 出力先に既存 `index.html` がある場合、`<script id="annotation-data" type="application/json">` から既存 JSON（`<\/` をアンエスケープ）を抽出し、スキーマ検証後に新しい `index.html` へ引き継ぐ（破損時は `stderr` 警告の上、空スキーマへフォールバック）。
2. `viewer_src/template.html` 内のプレースホルダー（`STUDY_MAP_STYLE`, `STUDY_MAP_TREE_DATA`, `STUDY_MAP_ANNOTATION_DATA`, `STUDY_MAP_SCRIPTS`）へ CSS・JSON（`</` → `<\/` エスケープ済み）・結合 JS（`core_canvas.js` → `layout_engine.js` → `annotation_engine.js` → `persistence.js`）をインライン埋め込みし、`<target_dir>/index.html` として出力する。

---

## 3. ビューア仕様 (`study-map-tool/viewer_src/`)

### 3.1 3つの操作モード
| モード | `state.mode` | 切替方法 | 挙動 |
| --- | --- | --- | --- |
| ナビゲーション（初期値） | `"nav"` | `H` / ツールバー「移動」 / 操作終了・`Esc` | 全 `iframe` とアノテーション層を `pointer-events: none` とし、ドラッグでパン・ホイールでズーム。 |
| 教材操作 | `"interact"` | `I` / ツールバー「教材操作」 / ノードカードのダブルクリック | `I` とツールバーでは対象を自動選択せず、視点も動かさない。クリックした教材だけが対象になる（別の教材をクリックすると切替、仮想ノードは対象外、ドラッグは移動）。ダブルクリックではその教材を直接対象にする。対象ノードの `iframe` のみ `pointer-events: auto` とし、ハイライト枠と `#interact-banner` を表示。教材内のアコーディオン・クイズ・テキスト選択が可能。 |
| 書き込み | `"annotate"` | `V` / ツールバー「書き込み」 / 各ツールショートカット・ボタン | 最前面のアノテーション層を有効化。中ボタンドラッグ・`Space + ドラッグ`・ホイールでキャンバス移動・ズーム可。 |

### 3.2 Miro 風アノテーション要素・機能一覧
| 種類 (`type`) | ショートカット | 主な仕様 |
| --- | --- | --- |
| 選択 (`select`) | `V` | クリック選択、ドラッグ移動（移動後に最近接ノードへ再アンカー）、右下ハンドルによるリサイズ、ダブルクリックでインライン編集（`interact` モードへ誤遷移しない）。 |
| 付箋 (`sticky`) | `N` | クリックまたはドラッグ範囲で作成。色（`#opt-sticky-color`）・文字サイズ（`#opt-font-size`）変更、ダブルクリックで本文インライン編集。 |
| テキストボックス (`text`) | `T` | 背景なしの直接テキスト配置。文字サイズ・色変更、ダブルクリックでインライン編集。 |
| ペン (`pen` -> `freehand`) | `P` | SVG パスとして保持。色（`#opt-pen-color`）・線幅（`#opt-pen-width`）変更。 |
| 蛍光ペン (`highlighter` -> `freehand`) | ツールレール「蛍光ペン」 | `isHighlighter: true`, `opacity: 0.38` の半透明太線 SVG パスとして保持。 |
| 消しゴム (`eraser`) | ツールレール「消しゴム」 | ロックされていない `freehand` ストローク上をクリックまたはドラッグして消去。1回のドラッグ消去は1件の Undo スナップショットとして記録。 |
| コメント (`comment`) | `C` | ピンアイコンを配置。クリック／ダブルクリックで `#comment-popup` を開閉し、タイトル・詳細メモ・解決済み状態を編集。 |
| 図形 (`shape`) | `S` | `rect`（四角形）・`circle`（円・楕円）・`callout`（吹き出し）を配置。枠色・塗色・線幅・内部テキストを編集可能。 |
| コネクタ／矢印 (`connector`) | `L` | ドラッグ始点・終点をノードまたは他アノテーション（`kind: "node"` / `"annotation"`、正規化相対位置 `rx, ry`）または自由座標（`kind: "point"`）へ接続。ベジェ曲線／直線切替、ダブルクリックで中央ラベル編集。接続先の移動・リサイズに自動追従。 |
| フレーム (`frame`) | `F` | ドラッグ矩形内のノードを `nodeIds` として自動取り込み（外接矩形＋`padding: 40`＋上部ヘッダ `44px` に追従）。空ドラッグ時は自由座標フレームを作成。フレーム一覧パネル（`#frame-panel`）からワンクリックでズーム移動。 |

- **作成後の入力**: 付箋・テキスト・図形・フレームは作成直後に編集欄を開き、コメントは本文欄にフォーカスする。ペン・蛍光ペン・消しゴム以外は、作成後に選択ツールへ戻る。
- **文字入力の保護**: 編集欄またはコメントを開いている間は、1 文字のショートカットを無効にする。日本語変換中の `Enter` / `Escape` では編集を終えない。コメントはどの方法で閉じても入力内容を保存する。

### 3.3 画面構成・管理機能・キーボードショートカット一覧
- **上部ツールバー (`#toolbar`)**: モード切替、戻す／やり直し、検索、レイヤー、フレーム一覧、保存。幅 `800px` 以下ではアイコンのみ表示する。
- **左側ツールレール (`#tool-rail`)**: 書き込みツール 10 種を縦に並べ、書き込みモード中だけ使用中のツールを強調する。高さ `640px` 以下ではアイコンのみ表示する。
- **ツール設定 (`#tool-options-bar`)**: 書き込みモードで、使用中のツール（選択ツールでは選択中の要素）に関係する項目だけを表示する。要素の選択中はその要素の値を示す。
- **表示倍率 (`.zoom-controls`)**: ミニマップ下の縮小／拡大／全体表示ボタンと現在の倍率。
- **ショートカット**（`<input>` / `<textarea>` / `<select>` / `[contenteditable="true"]` 編集中は `Ctrl/Cmd+S`, `Ctrl/Cmd+F`, `Escape` 以外無効）:
  - `H`: ナビゲーションモード
  - `I`: 教材操作モード（対象は未選択。クリックで選ぶ）
  - `V`: 書き込みモード（選択ツール）
  - `N`: 付箋 / `T`: テキスト / `P`: ペン / `C`: コメント / `S`: 図形 / `L`: コネクタ / `F`: フレーム
  - `Delete` / `Backspace`: ロックされていない選択中アノテーションを削除
  - `Ctrl+Z` / `Cmd+Z`: Undo（履歴上限 `100`）
  - `Ctrl+Y` / `Ctrl+Shift+Z` / `Cmd+Shift+Z`: Redo
  - `Ctrl+F` / `Cmd+F`: 検索バー（`#search-bar`）を開いてフォーカス・全選択（閉じるときは `Escape` または `#search-close`）
  - `Ctrl+S` / `Cmd+S`: 自己複製 `index.html` ダウンロード保存
  - `0`: 全体表示フィット（`#btn-fit-all`）
  - `Escape`: 描画キャンセル → 編集中確定/キャンセル → コメントポップアップ閉じ → 検索バー閉じ → 選択解除 → ナビゲーションモードへ戻る
  - `Space + ドラッグ` / 中ボタンドラッグ: どのモードでもキャンバスをパン
  - マウスホイール: カーソル位置中心でズーム（倍率 `0.1` 〜 `3.0`）
  - トラックパッドのピンチ（`Ctrl + ホイール`）: 同じくカーソル位置中心でズーム。1 回の操作で大きく変わるよう、感度を通常のホイールの約 2.7 倍にする
- **クロスフレーム・ショートカット転送**: `resize_notifier.js` が教材 `<iframe>` 内の `Escape`, 修飾なし `H`, `Ctrl/Cmd+S`, `Ctrl/Cmd+F` を `postMessage({ type: "viewer-shortcut", ... })` で親ビューアへ転送する。
- **検索 (`Ctrl+F`)**: ノードタイトル・付箋・テキスト・コメント（タイトル/本文）・図形テキスト・コネクタラベル・フレーム名を検索し、`focusWorldRect` でスムーズに移動。
- **レイヤー管理 (`#layer-panel`)**: `zIndex` 降順で全アノテーションを表示し、表示/非表示（`visible`）、ロック（`locked`）、最前面（`bringToFront`）、最背面（`sendToBack`）を HTML/SVG 混在で制御。
- **ミニマップ (`#minimap-canvas`)**: 全体ノード・エッジ・アノテーション・現在表示枠を描画し、クリック／ドラッグで視点移動。

### 3.4 動的レイアウト・アンカー補正・LOD・カリング
- **動的ツリーレイアウト (`layout_engine.js`)**:
  - 左から右への階層ツリー配置（列間 `COLUMN_GAP = 140px`、兄弟サブツリー間 `SIBLING_GAP = 80px`、開始原点 `(60, 60)`）により、ノード高さに関わらず重なりゼロを保証。
  - `resize_notifier.js` は `document.body` の `getBoundingClientRect` / `scrollWidth` / `scrollHeight` / `offsetHeight` を `ResizeObserver` と `MutationObserver` 等で監視し、`body` の外側余白を含めた寸法で `node-resize` を送信する。計測中だけ `html` / `body` の `height`・`min-height` を内容基準に置き換えるため、`100vh` / `100%` 指定や DOCTYPE なしの教材でも高さが内容に一致する。`body` 内の要素が `100vh` に依存して高さが伸び続ける場合は、内容の変化がないまま 5 回続いた時点で送信を止める。
  - `node-resize` 受信時は即座に `computeLayout()` を再計算し、トリガーとなったノードの画面上位置がズレないよう `state.viewport.panX -= (newX - oldX) * scale` / `panY -= (newY - oldY) * scale` でアンカー補正する。
- **アノテーションアンカー構造**:
  - `sticky`, `text`, `freehand`, `comment`, `shape` は配置・移動時に周囲 `40px` 以内のノード（実ノード優先）を `anchorNodeId` として紐づけ、左上からの相対座標 `(dx, dy)` で保持する。
- **LOD ＋ ビューポートカリング**:
  - 画面外ノード（可視矩形＋余白 `240px` 外）は `iframe` / `<img>` をアンマウントし `.is-culled` プレースホルダー化。
  - 可視範囲内で `scale < 0.45`（`lodThreshold`）なら `thumbnails/node-*.webp` の `<img>` を表示、`scale >= 0.45` なら実寸 `<iframe>` をマウントする。

---

## 4. データ・永続化仕様

| 種別 | キー／ID／ファイル名 | 用途 | 形式・挙動 |
| --- | --- | --- | --- |
| ツリー埋め込みJSON | `<script id="tree-data">` | `build.py` が生成するノード階層・サイズ情報 | `version: 1`, `generatedAt`, `rootIds`, `nodes` |
| アノテーション埋め込みJSON | `<script id="annotation-data">` | 書き込みデータ正本（再ビルド時・自己複製保存時に保持） | `version: 1`, `updatedAt`, `items`（`</` は `<\/` にエスケープ） |
| 差分ビルドキャッシュ | `<target_dir>/.build_cache.json` | 共通アセットハッシュとページ別計測結果・HTMLハッシュ | `version: 1`, `sharedHashes`, `pages` |
| 自己複製ダウンロード | `index.html`（ブラウザダウンロード） | `captureCleanTemplate()` で初期DOMを保持し、動的DOMを含まない純粋な `index.html` を Blob 出力 | 保存時に `ui.dirty = false` とし、`localStorage` 基準時刻も更新 |
| `localStorage` 自動保存 | `study_map_autosave_v1_<encoded_pathname>` | 不意のタブ閉じ対策の自動一時保存（`400ms` デバウンス） | `{ updatedAt, embeddedUpdatedAt, data }`。埋め込みデータより新しい差分がある起動時に `#autosave-banner` で復元通知 |

---

## 5. サンプル教材仕様 (`./sample-textbook/`)

3階層・5ファイルで構成され、仮想親ノード補完・動的アコーディオン伸縮・クイズ操作を検証できる教材一式です。

1. `01_overview.html`（階層1 / `node-01`）
2. `01-01_core_concepts.html`（階層2 / `node-01-01`）
3. `01-01-01_interactive_accordion.html`（階層3 / `node-01-01-01`: 開閉で高さが大きく伸縮するアコーディオン付き）
4. `02-01_exercises.html`（階層2 / `node-02-01`: `02_*.html` が存在しないため `node-02` を仮想親として自動補完）
5. `02-01-01_quiz.html`（階層3 / `node-02-01-01`: インタラクティブな自己チェッククイズ付き）
