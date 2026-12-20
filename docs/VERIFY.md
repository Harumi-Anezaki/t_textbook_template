# VERIFY.md — 動作確認・スモークテスト手順

コード・教材・ドキュメントを変更した際は、完了前に以下の手順でビルド、自動テスト、ブラウザ動作確認、秘密情報検査を実施してください。

---

## 1. 依存関係とビルド確認

### 1.1 前提パッケージの導入（未導入環境のみ）
```sh
pip install -r ./study-map-tool/requirements.txt
playwright install chromium
```

### 1.2 サンプル教材のビルド実行
```sh
python ./study-map-tool/build.py ./sample-textbook
```
（キャッシュを無視して全サムネイルを再撮影する場合は `--force` を付与します）

**期待結果**:
- 終了コード `0` で完了し、`sample-textbook/index.html` が生成されること。
- `sample-textbook/assets/common.css`・`sample-textbook/assets/resize_notifier.js` が配置され、各教材 HTML の `</body>` 直前に `<script src="./assets/resize_notifier.js"></script>` が重複なく1回だけ注入されていること。
- `sample-textbook/thumbnails/node-*.webp`（実ノード 5 件分）および `sample-textbook/.build_cache.json` が生成されること。
- 2 回目の実行で変更がない場合、差分キャッシュが効きサムネイル再撮影がスキップされること。

---

## 2. 自動テスト（pytest）

```sh
python -m pytest ./study-map-tool/tests -v
```

**確認項目**:
- `test_build.py`: CLI エラー処理、仮想親ノード `node-02` 補完、数値配列ソート、アセット保持／注入冪等性、WebP 実寸計測・差分キャッシュ、既存 `#annotation-data` 引き継ぎ（`</script>` エスケープ・破損フォールバック含む）がすべてパスすること。
- `test_viewer.py`: `file://` 読み込み時の `pageerror` / `console.error` ゼロ、3 モード切替、アコーディオン開閉時の `node-resize` 伸縮・視点アンカー補正・アノテーション追従、全 7 種 Miro ツール＋消しゴム・ロック・レイヤー・Undo/Redo・検索・ミニマップ・LOD 切替・自己複製保存・`localStorage` 自動保存復元がすべてパスすること。

---

## 3. 手動ブラウザスモークテスト

生成された `./sample-textbook/index.html` をブラウザ（Chromium 等）で直接 `file://`（またはローカル配信）として開き、以下を確認します。

1. **コンソールエラーなし**: 開発者ツール Console にエラー・未処理例外が出ていないこと。
2. **ツリー・仮想親表示**: `node-01` 系統と仮想親 `node-02` 系統が重なりなく左→右ツリー配置されていること。
3. **3モード切替**:
   - `H`（移動モード）でドラッグ移動・ホイールズームができること。
   - `I` または教材ダブルクリックで教材操作モードに入り、`01-01-01` のアコーディオン開閉でツリーが重ならず再配置され、操作中ノードの表示位置が維持されること。`Esc` / `H` /「操作を終了」ボタンで移動モードに戻ること。
   - `V` または各ツールキー（`N` 付箋、`T` テキスト、`P` ペン、蛍光、消去、`C` コメント、`S` 図形、`L` コネクタ、`F` フレーム）で作成・ダブルクリック編集・ロック・レイヤー順序変更・`Ctrl+Z` / `Ctrl+Y` が動作すること。
4. **検索・ミニマップ・LOD**: `Ctrl+F` で検索して対象へジャンプできること。右下ミニマップのクリック／ドラッグで移動でき、ズーム率 `45%` 未満で WebP サムネイル、`45%` 以上で `<iframe>` に切り替わること。
5. **保存と自動復元**: `Ctrl+S`（または「保存」ボタン）でダウンロードした `index.html` を開き直してアノテーションが復元されること。また、未保存でリロードした際に上部バナー（`#autosave-banner`）から自動保存データを復元できること。

---

## 4. シークレット・個人パス検査

秘密情報や開発PC固有のローカル絶対パスが混入していないか、以下の環境非依存コマンドで検査し、検出 **0件** を確認します。

```sh
python "$HOME/.gemini/config/scripts/check_secrets.py" --all
```

---

## 5. ドキュメント同期チェック

ユーザー可視の変更（機能・UI・操作方法・設定項目・起動手順）を行った場合、以下がすべて一致していることを確認します。

- `AGENTS.md`
- `docs/SPEC.md`
- `docs/DECISIONS.md`
- `README.md`（英語）
- `README.ja.md`（日本語）
- `README.zh-CN.md`（簡体字中国語）
