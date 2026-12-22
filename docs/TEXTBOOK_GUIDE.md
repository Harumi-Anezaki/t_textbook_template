# TEXTBOOK_GUIDE.md — 教材 HTML の書き方

Study Map で使う教材ページ（`NN_name.html`）を書くときの規則とひな形です。人にも AI にも共通の正本とし、教材作成用のスキルもこのファイルを読みます。ビルド機能そのものの仕様は `docs/SPEC.md` を参照してください。

---

## 1. ファイルと階層

- 教材 1 つにつきフォルダを 1 つ用意し、その中の `lessons/` に全ページを置く。`lessons/` の下位フォルダの HTML は読み込まれない。ビルドすると、教材フォルダ直下に `index.html` ができる。

  ```text
  my-textbook/
  ├── index.html        # ビルドで作られる地図（これを開く）
  └── lessons/
      ├── 01_overview.html
      ├── 01-01_basics.html
      ├── assets/       # common.css など（自動で作られる）
      └── images/       # ページで使う画像
  ```
- ページが `index.html` と同じ階層にある古い教材は、`--move-pages` を付けて 1 回ビルドすると `lessons/` に移る（「6. 完成後の変更」）。
- ファイル名は `番号_名前.html`。番号は 2 桁ずつ `-` でつなぐ（例: `01_overview.html`、`01-02_loops.html`、`01-02-01_quiz.html`）。
- 名前は半角の英小文字・数字・`_` にする。表示される題名は `<title>` で決まる。
- **子ページを作るときは、すべての上位階層のページも作る**（`02-01_*.html` には `02_*.html` が必要）。欠けているとビルドが止まる。
- 同じ番号は 1 回だけ使う。番号順に、左から右、上から下へ並ぶ。
- 番号は、付箋や操作状態を結び付ける目印でもある。書き込みのある教材では、手作業で変えず `--renumber` を使う（「6. 完成後の変更」）。
- `index.html`、`lessons/assets/resize_notifier.js`、`thumbnails/`、`.build_cache.json`、`backups/` は自動で作られる。手で書き換えない。

## 2. ページの内容

- 1 ページに 1 テーマ。長くなったら子ページに分ける。目安は、幅 960px で高さ 600〜1500px。
- 親ページには、その章のねらい・学ぶ順番・子ページの一覧を書く。見出しだけのページにしない。
- 例題や図など具体的なものを先に、一般的な説明を後に置く。専門用語は、初めて出たところで説明する。
- クイズには、正解だけでなく理由も書く。
- 事実・数値・引用は確かめてから書く。確かめられないものは、その旨を本文に書く。

## 3. 表示のきまり

| きまり | 理由 |
| --- | --- |
| 1 行目に `<!DOCTYPE html>` を書く | ないと高さが正しく測れない |
| 高さに `100vh` や `height: 100%` を使わない | カードの高さは内容に合わせて決まるため、際限なく伸びる原因になる |
| `position: fixed` / `sticky` を使わない | ページ内ではスクロールしないため、意図した位置に出ない |
| 幅 960px で横にはみ出さない | カードの標準の幅が 960px のため。長いコードは `<pre>` の中で横スクロールする |
| CDN・Web フォント・外部画像・外部 API を使わない | オフラインで動かすため。画像は `lessons/images/` に置き、`./images/名前.png` で参照する |
| ES Module（`type="module"` で外部ファイルを読む書き方）を使わない | `file://` で開くと読み込めないため |
| 別ページや外部サイトへのリンクには `target="_blank" rel="noopener"` を付ける | 付けないと、カードの中の表示が別のページに置き換わる |
| `alert` / `confirm` / `prompt` を使わない | 地図全体の操作が止まるため |

色・余白・文字は `lessons/assets/common.css` が整える（最初のビルドで自動作成）。教材全体の見た目は `common.css` を直して変え、1 ページだけの調整はそのページの `<style>` に書く。

ビューアの検索は、HTML に書かれた本文を対象にする。閉じた `<details>` や `hidden` の中も検索できる。読み込み後に JavaScript で作る文字は検索に出ないため、学ぶ内容は HTML に直接書く。

### 用意されている部品（`common.css` のクラス）

| 用途 | 書き方 |
| --- | --- |
| ページの外枠・見出し部 | `<main class="lesson-container">`、`<header class="lesson-header">`、`<span class="lesson-kicker">` |
| 囲み | `.card`（`.card-title`） |
| 補足・注意 | `.callout`、`.callout.is-tip`、`.callout.is-warning` |
| 開閉 | `<details class="accordion">` の中に `<summary>` と `<div class="accordion-panel">` |
| クイズ | `.quiz`、`.quiz-question`、`.quiz-options`、`.quiz-option`、`.quiz-feedback`（表示は `.is-visible`） |
| ボタン | `.btn` |

## 4. 操作状態を保存できる書き方

開閉・入力・選択は自動で `index.html` に保存され、次の書き方なら正しく復元される。

- 開閉は `<details>` を使う。ボタンで作る場合は `aria-expanded` を付け、クリックで切り替える。
- 入力欄・チェックボックス・ラジオボタン・`<select>` は標準の要素を使う。
- **開閉と入力の要素には、ページ内で重複しない `id` を付け、後から変えない**。`id` を目印に復元するため、文を直したり順番を入れ替えたりしても状態が残る。
- 採点結果や点数など、ページの JavaScript が持つ状態は、次の 2 つのイベントで受け渡す。
  - `study-map:save-state`: `event.detail` に JSON にできる値を書き込む。操作のたびに呼ばれるため、画面を変える処理は書かない。
  - `study-map:restore-state`: `event.detail` から値を読み、画面に反映する。開閉・入力・選択の復元が終わった後に呼ばれる。
- パスワードやファイル選択の欄、`contenteditable` は保存されない。

### クイズの成績を記録できる書き方

ビューアの「記録」パネルは、クイズの問題数・解答数・正解数を教材ごとに集計する。次の書き方なら自動で数えられる（ひな形はこの形になっている）。

- 1 問ごとの外側の要素に `data-answer` を付け、正解の選択肢の `value` を書く。正解が複数ある場合は `,` で区切る（例: `data-answer="a,c"`）。
- 選択肢は `type="radio"` または `type="checkbox"` の `<input>` にし、`value` を付ける。
- 答え合わせは、その問題の中の `.quiz-feedback` に文字を入れて表示する（`common.css` では `.is-visible` を付ける）。表示された時点で「解答済み」になる。`.quiz-feedback` がない問題は、選んだ時点で解答済みになる。
- 答え合わせの前に選び直しても、表示されていなければ数えない。リセットで `.quiz-feedback` を隠すと、解答済みから外れる。

## 5. ひな形

このまま `lessons/01_example.html` として保存すればビルドできる。

```html
<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>01. ページの題名</title>
  <link rel="stylesheet" href="./assets/common.css">
</head>
<body>
  <main class="lesson-container">
    <header class="lesson-header">
      <span class="lesson-kicker">第1章</span>
      <h1>ページの題名</h1>
      <p>このページでできるようになることを 1〜2 文で書く。</p>
    </header>

    <h2>具体例</h2>
    <p>本文。</p>
    <div class="callout is-tip">補足やコツ。</div>

    <details class="accordion" id="detail-steps">
      <summary>くわしい手順を見る</summary>
      <div class="accordion-panel"><p>手順の説明。</p></div>
    </details>

    <section class="quiz" id="quiz-1" data-answer="b">
      <p class="quiz-question">Q1. 問題文</p>
      <div class="quiz-options">
        <label class="quiz-option"><input type="radio" name="quiz-1" id="quiz-1-a" value="a"> 選択肢 A</label>
        <label class="quiz-option"><input type="radio" name="quiz-1" id="quiz-1-b" value="b"> 選択肢 B</label>
      </div>
      <button type="button" class="btn">答えを確認</button>
      <p class="quiz-feedback" data-explanation="正解は B です。理由を書く。"></p>
    </section>
  </main>

  <script>
    (function () {
      const quizzes = Array.from(document.querySelectorAll(".quiz"));

      function showResult(quiz) {
        const selected = quiz.querySelector("input:checked");
        const feedback = quiz.querySelector(".quiz-feedback");
        const isCorrect = Boolean(selected) && selected.value === quiz.dataset.answer;
        const result = isCorrect ? "正解！ " : "不正解。 ";
        feedback.textContent = selected ? result + feedback.dataset.explanation : "選択肢を選んでください。";
        feedback.classList.add("is-visible");
      }

      quizzes.forEach((quiz) => {
        quiz.querySelector(".btn").addEventListener("click", () => showResult(quiz));
      });

      // 答え合わせ済みの問題を保存・復元する
      document.addEventListener("study-map:save-state", (event) => {
        event.detail.checked = quizzes
          .filter((quiz) => quiz.querySelector(".quiz-feedback").classList.contains("is-visible"))
          .map((quiz) => quiz.id);
      });
      document.addEventListener("study-map:restore-state", (event) => {
        const checked = event.detail.checked || [];
        quizzes.filter((quiz) => checked.includes(quiz.id)).forEach(showResult);
      });
    })();
  </script>
</body>
</html>
```

`resize_notifier.js` の `<script>` は、ビルド時に自動で追加される。書いておく必要はない。

## 6. 完成後の変更

書き込みのある教材を直すときは、次の順番で行う。

1. ブラウザで開いている地図を、教材フォルダの `index.html` に保存する（`Ctrl+S`）。保存していない書き込みは引き継がれない。
2. 現在の書き込みを確認する。

   ```sh
   python ./study-map-tool/build.py <教材フォルダ> --show-notes
   ```

3. ページを直してビルドする。`index.html` の書き込み・操作状態・学習の記録（読んだ印・学習時間・クイズの成績・しおり）は自動で引き継がれ、上書き前の `index.html` は `backups/` に残る（書き込みがある場合のみ、新しい 10 件まで）。
4. **開いたままの地図は、保存せずに再読み込みする**。古い画面から保存すると、新しい `index.html` が上書きされる。

| 変更 | 引き継がれ方 |
| --- | --- |
| 本文の修正 | すべて残る。ただし付箋などはページの左上からの距離で置かれるため、途中に文を足すと、指していた箇所とずれる |
| 章の挿入・並べ替え・階層の変更 | `--renumber 旧番号=新番号` を使う。子ページ、ページ間のリンク、付箋、操作状態、学習の記録の番号がまとめて変わる |
| 開閉・入力の要素の `id` を変える | その要素の操作状態は失われる |
| ページの削除 | そのページの付箋は残るが、位置の基準がなくなる。ビルド時に警告が出る |
| ページが `index.html` と同じ階層にある古い教材 | `--move-pages` を付けてビルドすると、ページ・`assets/`・`images/` が `lessons/` に移る。番号は変わらないため、書き込みと操作状態はすべて残る。直下に残ったファイルを指すリンクがあれば一覧が出るので、`../名前` に直す |

`--renumber` は何回でも指定でき、すべて同時に適用される。例えば第 2 章の前に新しい章を入れる場合は、先に番号を空けてから新しいページを追加する。

```sh
python ./study-map-tool/build.py <教材フォルダ> --renumber 02=03 --renumber 03=04
```

題名や本文に書いた番号（「第2章」など）は変わらないので、手で直す。

元に戻すには、`backups/` のファイルを `index.html` の名前で教材フォルダにコピーする。`--renumber` より前のバックアップは古い番号のままなので、戻す場合は番号も元に戻す。
