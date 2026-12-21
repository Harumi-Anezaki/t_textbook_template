[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

# t_textbook_template

ローカルの階層型教材 HTML を左から右の 2D 樹形図へ配置し、Miro 風アノテーションと自己複製保存を備えた単一 `index.html` ビューアを生成する完全オフライン対応ツールキットです。

## 主な機能

- **階層スキャンと仮想親ノード補完**：`NN_title.html`（例: `01_overview.html`, `01-01-01_interactive_accordion.html`）を数値配列順で解析し、欠損している上位階層は仮想親ノード（例: `Section 02`）として自動補完します。
- **差分ビルドと自動 WebP サムネイル生成**：Playwright Chromium で教材の実寸サイズ計測と `thumbnails/*.webp` 撮影を行い、`.build_cache.json` で変更ページのみを再ビルドします。
- **3つの操作モード**：ナビゲーションモード（`H`）、教材操作モード（`I` を押して操作したい教材をクリック、または教材をダブルクリックしてアコーディオン／クイズを操作）、書き込みモード（`V`）を切り替えられます。
- **7種の Miro 風ツール＋消しゴム**：付箋（`N`）、テキストボックス（`T`）、ペン（`P`）・蛍光ペン・消しゴム、コメントピン（`C`）、図形（`S`：四角／円／吹き出し）、コネクタ（`L`：ベジェ／直線＋ラベル、配置後の移動とつなぎ替えに対応）、フレーム（`F`）を作成・編集できます。
- **整理されたツール配置とすぐ始められる入力**：モード切替と保存は上部、書き込みツールは左側、拡大縮小はミニマップの下に配置します。設定は使用中のツールや選択中の要素に関係する項目だけを表示し、付箋やコメントは作成直後から文字を入力できます。
- **動的レイアウト・視点アンカー補正・LOD**：教材内のアコーディオン開閉（`node-resize`）に応じてツリーを重なりなく再配置し、操作中ノードの表示位置を維持したまま関連付箋・コネクタ・フレームを追従させます。ズーム率 `45%` 未満または画面外では WebP サムネイル／プレースホルダーへ切り替えて軽量化します。
- **教材の操作状態の保存と復元**：セクションの開閉、入力欄の文字、チェックや選択を `index.html` に一緒に保存します。開き直したときや、縮小・画面外から戻したときに復元します。クイズの採点結果など教材独自の状態も、教材側に数行加えると保存できます。
- **検索・レイヤー・Undo/Redo・自己複製保存**：全文検索（`Ctrl+F`）、レイヤー管理（表示／ロック／最前面／最背面）、Undo/Redo（`Ctrl+Z` / `Ctrl+Y`）、保存先を選べる単一 `index.html` 保存（`Ctrl+S`）、`localStorage` 自動一時保存＆復元通知、再ビルド時の既存 `#annotation-data` 自動引き継ぎに対応します。

## 動作環境・前提条件

- **Python 3**（3.12 以降推奨）およびパッケージ：`playwright>=1.48.0`, `Pillow>=10.0.0`, `pytest>=8.0.0`
- **Playwright Chromium**（ビルド時の実寸計測・サムネイル撮影および E2E テスト用）
- **モダンブラウザ**（Chromium 系など：`file://` での直接閲覧に対応）
- **外部 API・ネットワーク接続は不要**（完全ローカル／オフライン完結）

## セットアップ／起動方法

1. 依存パッケージと Playwright Chromium を導入します。

   ```sh
   pip install -r ./study-map-tool/requirements.txt
   playwright install chromium
   ```

2. 同梱のサンプル教材（3階層・5ファイル）をビルドします。

   ```sh
   python ./study-map-tool/build.py ./sample-textbook
   ```

3. 生成された `./sample-textbook/index.html` をブラウザで直接開きます（`file://` 可）。

4. 主なショートカット：
   - `H`：移動モード / `I` の後に教材をクリック、またはノードをダブルクリック：教材操作モード / `V`：選択（書込モード）
   - `N`：付箋 / `T`：テキスト / `P`：ペン / `C`：コメント / `S`：図形 / `L`：接続線 / `F`：フレーム
   - `0`：全体表示 / `Ctrl+F`：検索 / `Ctrl+Z`・`Ctrl+Y`：戻す・やり直し / `Ctrl+S`：保存 / `Esc`：キャンセル・移動モードへ戻る

5. 自動テストを実行する場合は次を実行します。

   ```sh
   python -m pytest ./study-map-tool/tests -v
   ```

## 設定項目・環境変数

外部 API を利用しないため、API キーや環境変数の設定は不要です。ビルドと保存では次の設定・ファイルを使用します。

- **`--force` CLI フラグ**：`python ./study-map-tool/build.py <target_dir> --force` で `.build_cache.json` を無視し、全ページのサムネイルを再撮影します。
- **`assets/common.css`**：初回ビルド時に `study-map-tool/default_common.css` から生成されます。既存ファイルがある場合は上書きされないため、教材ごとにスタイルをカスタマイズできます（`assets/resize_notifier.js` はビルドごとに最新へ更新されます）。
- **`.build_cache.json`**：対象教材フォルダ直下に生成される差分キャッシュ（`version: 1`, `sharedHashes`, `pages`）です。
- **`localStorage` 自動保存キー**：`study_map_autosave_v1_<encoded_pathname>` 形式でブラウザ内に下書きを自動保存します（秘密情報は保存しません）。

## 注意事項・制限事項

- 教材ファイル名は `^(\d{2}(?:-\d{2})*)_(.+)\.html$`（2桁ゼロ埋め階層番号＋`_`＋名前、例: `01_overview.html`, `01-01_core_concepts.html`）に従う必要があります。階層番号の重複や一致ファイル 0 件の場合はビルドエラーになります。
- `Ctrl+S`（「保存」ボタン）を押すと保存先を選ぶ画面が開きます。元の教材フォルダの `index.html` を選んで上書きしてください（教材ページを相対パスで読み込むため、別のフォルダに保存すると教材が表示されません）。Firefox や Safari など、この画面に対応していないブラウザではダウンロードになるため、ファイルを教材フォルダへ移動してください。
- 教材の操作状態は、入力した文字や解答も含めて `index.html` とブラウザの自動保存に記録されます。ファイルを他の人に渡すときは注意してください。パスワード欄とファイル選択欄は記録しません。
- 教材独自の状態を保存するには、教材の HTML で次の 2 つのイベントを受け取り、JSON にできる値を `event.detail` で受け渡します（実例: `sample-textbook/02-01-01_quiz.html`）。

  ```html
  <script>
    document.addEventListener("study-map:save-state", (event) => { event.detail.score = score; });
    document.addEventListener("study-map:restore-state", (event) => { showScore(event.detail.score); });
  </script>
  ```
- `localStorage` の自動一時保存は `window.location.pathname` ごとに紐づきます。`index.html` を別パスへ移動した場合は新しいパス側のストレージが参照されます。
- API キー、認証情報、ローカル PC 固有の絶対パスはリポジトリ内に記載しないでください。
