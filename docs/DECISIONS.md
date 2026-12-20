# DECISIONS.md — 設計判断ログ・Non-Goals

本ドキュメントは、主要な設計判断の記録および **Non-Goals（意図的に実装しない方針・機能）** を管理します。

---

## 1. 設計判断ログ

| 日付 | 決定事項 | 理由・背景 | 影響範囲 |
| --- | --- | --- | --- |
| 2026-12-20 | 公開クリーン型ガードレール構成の採用 | Public / Private どちらのリモートにもそのまま公開でき、複数環境や他AIツールとも互換性を保つため。 | リポジトリ構成全般（`AGENTS.md` / `docs/` / 3言語README） |
| 2026-12-20 | 種別を `standard`、外部API利用を「なし（完全ローカル／オフライン完結）」に設定 | 教材テンプレートとして外部依存を最小化し、オフラインでも安定して利用できる土台にするため。 | アーキテクチャ方針、`docs/SPEC.md` |
| 2026-12-20 | **`file://` 互換の単一 `index.html` インライン IIFE バンドルを採用** | ES Module（`import`/`export`）や外部スクリプト分離は `file://` 直開き時に CORS エラーとなるため、`build.py` が CSS・JSON・4つの IIFE モジュール（`window.StudyMap` 共有）を 1 つの `index.html` に結合する方式を採用した。 | `build.py`, `viewer_src/*.js` |
| 2026-12-20 | **左→右（Left-to-Right）水平階層ツリーレイアウトを採用** | 教材カードが幅 `960px` と広いため、上下ツリーよりも左→右に階層を展開し同階層を縦積みする方が重なりゼロを保ちつつ俯瞰・読解しやすいため（`COLUMN_GAP = 140`, `SIBLING_GAP = 80`）。 | `layout_engine.js` |
| 2026-12-20 | **`document.body` 基準のサイズ計測と `html, body { height: auto; min-height: 0; }` の強制** | Chromium では `documentElement.scrollHeight` が `iframe` や初期ビューポート高さにクランプされ、アコーディオン閉鎖時に高さが縮まない問題や短ページでの余白問題が起きるため、`resize_notifier.js` と `build.py` の双方で `document.body` 基準の矩形計測を採用した。 | `default_common.css`, `resize_notifier.js`, `build.py` |
| 2026-12-20 | **相対アンカー構造＋リサイズ時パン差分補正の採用** | アコーディオン開閉でノードが再配置されても、操作中ノードの画面上位置がズレないよう `panX`/`panY` を差分補正し、付箋等は `anchorNodeId + (dx, dy)`、コネクタは正規化 `(rx, ry)`、フレームは `nodeIds` 外接矩形で追従させる設計とした。 | `layout_engine.js`, `annotation_engine.js` |
| 2026-12-20 | **Pillow WebP サムネイル（`quality=82`）＋ LOD `< 0.45` ＋ `240px` カリング＋ `.build_cache.json` 差分ビルド** | 遠景や画面外で多数の `iframe` を常駐させるとメモリ・描画負荷が高くなるため、遠景は WebP 静止画・画面外はプレースホルダーへ切り替え、ビルド時間もファイルハッシュ比較で短縮した。 | `build.py`, `layout_engine.js`, `core_canvas.js` |
| 2026-12-20 | **マウント前テンプレートスナップショットによる自己複製保存と `localStorage` 自動一時保存** | `document.documentElement.outerHTML` をそのまま保存すると動的に描画されたノードやアノテーション DOM が二重出力されるため、起動直後の純粋テンプレートを `captureCleanTemplate()` で保持し、関数リプレーサで `#annotation-data` のみを差し替えて出力する方式とした。 | `persistence.js` |
| 2026-12-21 | **高さ計測時に `html` / `body` の高さ指定を一時的に内容基準へ置き換え、連続増加に上限を設ける** | 計測した高さを `iframe` に反映すると `100vh` や DOCTYPE なしの `body` も伸び、再計測のたびに高さが増え続けるため。`body` 内の要素が `100vh` に依存する場合は置き換えだけでは防げないため、回数上限を併用する。 | `resize_notifier.js`, `build.py` |

---

## 2. Non-Goals（意図的に実装しない機能・方針）

ユーザーから明示的な方針変更の指示がない限り、以下は実装・追加しません。

- **外部API通信・外部クラウド必須機能・外部CDN参照の追加**
  - 理由: 完全ローカル／オフライン完結の運用方針を維持し、APIキー管理・CDN障害・CORS 制約による学習中断を避けるため。
- **常駐バックエンドサーバーやビルド時専用ローカルサーバーの必須化**
  - 理由: `build.py` で一度生成した `index.html` はブラウザで `file://` のまま配布・閲覧・再保存できる自己完結性を維持するため。
- **リポジトリ内 `.agents/` フォルダや開発PC固有のローカル絶対パスの配置**
  - 理由: 公開クリーン構成を維持し、どの環境・どのAIエージェントでも同じ規約（ルート `AGENTS.md`）で動作させるため。
