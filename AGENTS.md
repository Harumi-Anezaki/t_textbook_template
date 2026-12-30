# AGENTS.md — プロジェクト地図・規約

このドキュメントは `t_textbook_template` を編集・拡張する開発者および AI エージェント向けの最上位規約です。
作業前に必ず本ファイルおよび `docs/SPEC.md`、`docs/DECISIONS.md` を確認してください。

---

## 1. Project Core（地図と絶対制約）

### プロジェクト概要・種別
- **プロジェクト名**: `t_textbook_template`（教材テンプレート ＋ Study Map ツール）
- **種別**: `standard`（通常アプリ・教材テンプレート／ローカル静的ビューア生成ツール）
- **外部API利用**: なし（ツールとビューアは完全ローカル／オフライン完結・外部CDN不使用。教材のページは `docs/TEXTBOOK_GUIDE.md` に従い、外部の読み込みを使ってよい）
- **技術スタック**:
  - **ビルドツール・テスト**: Python 3（Playwright for Python, Pillow, pytest）
  - **ビューア・教材ランタイム**: バニラ HTML / CSS / JavaScript（`file://` 互換の単一 HTML インライン IIFE バンドル。公開用 `index.html` と自分用 `study.html`）
- **現在の状態**: 実装完了（`study-map-tool/` 共通ビルドツール＆単一HTMLビューア、`sample-textbook/` 2章15ページの見本教材、`study-map-tool/tests/` 自動テスト）

### ディレクトリ構成図

```text
.
├── .gitignore                          # 環境変数・ビルド生成物・キャッシュ・IDE設定の除外
├── AGENTS.md                           # プロジェクト地図・絶対制約・実装規約（本ファイル）
├── README.md                           # 英語 README（国際標準ルート）
├── README.ja.md                        # 日本語 README
├── README.zh-CN.md                     # 簡体字中国語 README
├── docs/
│   ├── SPEC.md                         # 実装済み機能・ビルド・ビューア仕様・データスキーマの正本
│   ├── DECISIONS.md                    # 設計判断ログ・Non-Goals（意図的に実装しない方針）
│   ├── TEXTBOOK_GUIDE.md               # 教材HTMLの書き方の正本・ひな形（教材を作る・直す時に読む）
│   └── VERIFY.md                       # ビルド・pytest・ブラウザ動作確認・秘密情報検査手順
├── study-map-tool/                     # 共通ビルドツール・ビューアソース・自動テスト一式
│   ├── requirements.txt                # playwright, Pillow, pytest
│   ├── build.py                        # 教材スキャン・計測撮影・差分キャッシュ・公開用と自分用の単一HTMLバンドラ
│   ├── annotation_data.py              # study.html 内の書き込み・学習の記録の読み取り・バックアップ・一覧表示
│   ├── page_numbers.py                 # ページ番号の規則・検査と `--renumber`、ページを置く `lessons/`
│   ├── page_folder.py                  # `lessons/` の確認と、古い構成を移す `--move-pages`
│   ├── page_text.py                    # 検索用の本文と、クイズの問題数を教材から読み取る
│   ├── check_textbook.py               # 教材の点検（正解の値・リンク・id・書き方の規則）と、答えを除いたクイズの出力
│   ├── default_common.css              # 教材用デフォルト共通CSS（オフライン完結）
│   ├── resize_notifier.js              # 教材iframe側の通知（リサイズ／ショートカット／ピンチ／別の教材へのリンク／画像の貼り付け）と操作状態の読み書き
│   ├── viewer_src/
│   │   ├── template.html               # ビューアベースHTML（右端のサイドバー・パネル等）
│   │   ├── style.css                   # ビューアUI・ノードカード・アノテーションCSS
│   │   ├── core_canvas.js              # 無限キャンバス操作・モード管理・ミニマップ・全画面表示・ショートカット
│   │   ├── layout_engine.js            # 最上位ページのまとまりの段組み（A4横に合わせた列数）・左→右ツリー座標計算・LOD/カリング・アンカー視点補正
│   │   ├── connector_geometry.js       # 線の形の計算（直線・折れ線・曲線と、曲げた所）
│   │   ├── shape_outline.js            # 図形の輪郭と、中の文字を置く範囲の計算
│   │   ├── rotation.js                 # 回転した画像の角度と位置の計算
│   │   ├── image_store.js              # 貼り付けた画像のデータの保持（ファイルの中の要素と、IndexedDB の自動保存）
│   │   ├── image_view.js               # 貼り付けた画像の表示（元の画像と小さい版の使い分け）
│   │   ├── annotation_engine.js        # 5種Miro風ツール＋消去・Undo/Redo
│   │   ├── color_palette.js            # 色を選ぶ画面（既定の色・カスタムの色）
│   │   ├── tool_panel.js               # 副サイドバー（使用中のツールや、選択中の書き込みの設定）
│   │   ├── note_order.js               # 書き込みどうしの重なりの判定と、重なっている所での前後の入れ替え
│   │   ├── note_toolbar.js             # 選択した書き込みのそばに出るツールバー（線の設定・重なり順）
│   │   ├── image_paste.js              # コピーした画像の貼り付け（読み込み・小さい版の作成・地図への配置）
│   │   ├── search_panel.js             # 教材の本文・タイトル・書き込みの検索と、教材内の強調
│   │   ├── page_nav.js                 # 教材操作モードで、番号順に前後の教材や、リンク先の教材へ移る
│   │   ├── page_state.js               # 教材ごとの操作状態（開閉・入力・選択）の保持と受け渡し
│   │   ├── study_record.js             # 学習の記録（読んだ印・学習時間・クイズの成績・しおり）
│   │   ├── record_panel.js             # 「記録」パネル・しおりの操作・保存情報のリセット
│   │   └── persistence.js              # 単一ブート入口・自己複製保存・localStorage自動保存
│   └── tests/
│       ├── conftest.py                 # pytest フィクスチャ・分離コピー・Playwright設定・ビューアテスト共通の補助関数・外部サイトの代わりのローカルサーバー
│       ├── test_build.py               # build.py のCLI・ツリー・キャッシュ・引き継ぎテスト
│       ├── test_notes.py               # 公開用と自分用の分離・書き込みの引き継ぎ・バックアップ・番号変更のテスト
│       ├── test_check.py               # check_textbook.py の点検と問題用紙のテスト
│       ├── test_viewer_map.py          # ビューアE2E：地図の表示・操作モード・LOD・ページの高さ
│       ├── test_viewer_annotations.py  # ビューアE2E：書き込みのツール・線のつなぎ替えと大きさ・入力中のショートカット
│       ├── test_viewer_tools.py        # ビューアE2E：副サイドバー・図形・線を曲げる操作・線のツールバー
│       ├── test_viewer_order.py        # ビューアE2E：書き込みどうしの重なりの判定と、重なり順の変更
│       ├── test_viewer_typing.py       # ビューアE2E：文字の入力（見た目・大きさ・Undo・カーソル）と、選択中の枠・四隅のハンドル
│       ├── test_viewer_images.py       # ビューアE2E：画像の貼り付け・大きさ・回転・表示の切り替え・保存と自動保存
│       ├── test_viewer_search.py       # ビューアE2E：検索・番号順やリンクでのページ移動・クリックでページを開く
│       ├── test_viewer_save.py         # ビューアE2E：自己複製保存・自動保存・操作状態・外から読み込むページ
│       └── test_viewer_records.py      # ビューアE2E：学習の記録・設定・リセット
└── sample-textbook/                    # サンプル教材（2章・15ページ＋生成物。docs/TEXTBOOK_GUIDE.md の見本）
    ├── index.html                      # 生成された自己完結型 Study Map ビューア（公開用。書き込みは入らない）
    ├── study.html                      # 同じビューアの自分用（書き込みと学習の記録が入る。Git には入れない）
    ├── lessons/                        # 教材ページ（演習込みの教材で使うページの型を一通り含む）
    │   ├── 01_計算量とデータ構造.html  # 第1章の案内
    │   ├── 01-*.html                   # 第1章：O記法（説明・例題・確認クイズ）、配列と連結リストの比較、用語
    │   ├── 02_探索.html  # 第2章の案内（ビューアのテストでは外して仮の親ノードにする）
    │   ├── 02-*.html                   # 第2章：二分探索（説明・演習・確認クイズ）、ハッシュ表、まとめ
    │   └── assets/                     # build.py が配置する共通アセット
    │       ├── common.css              # default_common.css と同じ内容
    │       └── resize_notifier.js
    ├── thumbnails/                     # build.py が撮影する WebP サムネイル
    │   └── node-*.webp
    └── .build_cache.json               # 差分ビルドキャッシュ
```

### 詳細ドキュメント参照・同期ルール
- **編集前**: 本ファイル、`docs/SPEC.md`、`docs/DECISIONS.md` を確認し、既存仕様と Non-Goals を把握する。
- **教材の規則を変えた時**: `docs/TEXTBOOK_GUIDE.md` を更新する。グローバルスキル `textbook`（作業ごとの手順書 `workflows/` と、共通の手順・規則 `common/` を含む）もこのファイルと `build.py`・`check_textbook.py` の引数に依存するため、ファイル名や引数を変える場合はスキル側も直す。教材フォルダの構成（`backups/` などの名前や、Git に入れないもの）を変える場合は、グローバルスキル `project_guardrails` の教材のひな形（`.gitignore`・`AGENTS.md`）も直す。
- **変更後**: `docs/VERIFY.md` の手順に沿ってビルド・`pytest`・動作確認・秘密情報検査を実施する。
- **完了前（同期義務）**: 機能・UI・操作方法・設定項目などのユーザー可視仕様を変更した場合は、`docs/SPEC.md` および `README.md` / `README.ja.md` / `README.zh-CN.md` の3言語を必ず同期更新する。

### 絶対禁止事項
1. **シークレット直書き禁止**: APIキー・トークン・パスワード等の秘密情報をソースコード・設定ファイル・ドキュメントに記載しない。
2. **個人パス直書き禁止**: 開発PC固有のローカル絶対パスをリポジトリ内ファイルに記載しない。
3. **Non-Goals の無断再実装禁止**: `docs/DECISIONS.md` に記載された「意図的に実装しない方針（Non-Goals）」は、明示的な指示がない限り実装しない。
4. **公開クリーン原則**: リポジトリ内に `.agents/` フォルダ等のローカル固有エージェント設定ファイルを作成しない（ルート `AGENTS.md` に集約する）。

---

## 2. Coding & UI Conventions（実装規約）

### 命名規則
- **ファイル名**
  - **ツール／ビューアモジュール (`study-map-tool/`)**: Python・JavaScript モジュールおよび共通CSSは `snake_case` に統一する（例: `build.py`, `resize_notifier.js`, `default_common.css`, `core_canvas.js`, `layout_engine.js`, `annotation_engine.js`, `persistence.js`）。
  - **教材HTMLファイル（例: `sample-textbook/lessons/` 配下）**: `^(\d{2}(?:-\d{2})*)_(.+)\.html$`（2桁ゼロ埋め階層番号＋`_`＋名前）に従う。名前は日本語でページの題名を短くしたものにし、使えない文字は `docs/TEXTBOOK_GUIDE.md` に従う（例: `01_はじめに.html`, `01-01-01_確認クイズ.html`）。子ページを作るときは、すべての上位階層のページも必ず作る（例: `02-01_*.html` には `02_*.html` が必要）。完成した教材のビルドに `--allow-missing-parents` を使わない。
  - **新規追加コンテンツ・一般アセット**: 新規教材テンプレートや追加UIアセットを新設する場合は、既存ディレクトリ規約（`snake_case` または一般Webアセットでの `kebab-case`）をディレクトリ単位で統一し、大文字小文字や区切り文字を混在させない。
- **関数・変数・クラス・定数**
  - **JavaScript**: 関数・変数は `camelCase`、定数は `UPPER_SNAKE_CASE`、公開名前空間は `window.StudyMap` とする。ES Module（`import`/`export`）は `file://` 互換性維持のため使用せず、IIFE 形式で記述する。
  - **Python**: 関数・変数は `snake_case`、定数は `UPPER_SNAKE_CASE`、型ヒントを付与する。
- **CSS クラス**
  - `kebab-case` とし、状態フラグには `.is-*` プレフィックス（例: `.is-active`, `.is-hidden`, `.is-culled`, `.is-interacting`）を使用する。
- **永続化キー**
  - `localStorage` のキーは `study_map_autosave_v1_` プレフィックス定数（`AUTOSAVE_KEY_PREFIX`）に正規化済み `window.location.pathname` を連結した `study_map_autosave_v1_<encoded_pathname>` 形式（公開用の `index.html` は `study_map_autosave_v1_public_<encoded_pathname>`）で `persistence.js` に集約する。生文字列キーを他ファイルへ散在させない。
  - 貼り付けた画像の自動保存だけは、`IndexedDB` のデータベース `study_map_images` に、上のキーと画像の ID の組をキーにして入れる（`image_store.js`）。

### 状態管理の正本
- ビューア全体の状態は `window.StudyMap.state` を単一正本として管理し、モジュール間通知は `window.StudyMap.bus` を通じて行う。
- DOM 要素や SVG 属性を状態の正本にせず、**状態更新 → 描画反映**の単方向フローを守る。
- ユーザー入力文字列や教材タイトル等の描画には `textContent` / SVG テキストノードを使用し、未エスケープの `innerHTML` を使用しない。

### UI トーン基準
- 配色・余白・フォントサイズは CSS カスタムプロパティ（`:root` 変数）に集約する（ビューア側は `style.css`、教材側は `default_common.css` の `--tm-*` トークン）。
- 装飾を抑え、教材コンテンツとアノテーションの可読性・視認性を最優先したシンプルかつミニマルな UI を維持する。
- 外部フォント・外部アイコン・外部CDNは一切使用せず、インライン SVG とシステムフォントのみで完結させる。

### ファイル分割・コード衛生
- **分割と論理セクション見出し**: 通常ファイルは **300行目安** を基準とするが、単一ファイル IIFE バンドルの都合上 1 モジュールが 300 行を超える場合（例: `annotation_engine.js`, `core_canvas.js`, `build.py`）は、ファイル内に明確な論理セクション見出しコメント（JS: `// === Section Name ===`、CSS: `/* === Section Name === */`）を設けて責務境界を保つ。
- **残骸禁止**: 試行錯誤のコメントアウト、不要なデバッグ出力（`console.log` / `print`）、未使用ファイル・未使用コードを残したまま完了しない。
