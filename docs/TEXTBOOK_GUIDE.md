# TEXTBOOK_GUIDE.md — 教材 HTML の書き方

Study Map で使う教材ページ（`NN_name.html`）を書くときの規則とひな形です。人にも AI にも共通の正本とし、教材作成用のスキルもこのファイルを読みます。ビルド機能そのものの仕様は `docs/SPEC.md` を参照してください。

---

## 1. ファイルと階層

- 教材 1 つにつきフォルダを 1 つ用意し、その中の `lessons/` に全ページを置く。`lessons/` の下位フォルダの HTML は読み込まれない。ビルドすると、教材フォルダ直下に、公開用の `index.html` と自分用の `study.html` ができる。

  ```text
  my-textbook/
  ├── index.html        # ビルドで作られる地図（公開用。書き込みは入らない）
  ├── study.html        # ビルドで作られる地図（自分用。勉強するときはこれを開く）
  └── lessons/
      ├── 01_はじめに.html
      ├── 01-01_基本の考え方.html
      ├── assets/       # common.css など（自動で作られる）
      └── images/       # ページで使う画像
  ```
- ページが `index.html` と同じ階層にある古い教材は、`--move-pages` を付けて 1 回ビルドすると `lessons/` に移る（「6. 完成後の変更」）。
- ファイル名は `番号_名前.html`。番号は 2 桁ずつ `-` でつなぐ（例: `01_はじめに.html`、`01-02_繰り返し.html`、`01-02-01_確認クイズ.html`）。番号と `_` は半角にする。
- **名前は日本語にする**。そのページの題名を、教材フォルダの中で見分けられる程度に短くしたもの（20 文字程度まで）にする。地図に表示される題名は `<title>` で決まるため、名前を題名と完全に同じにする必要はない。
- 名前には次の文字を使わない。代わりに全角の記号（`：` `？` `「」` `（）`）を使うか、省く。
  - 半角の `\` `/` `:` `*` `?` `"` `<` `>` `|`（Windows のファイル名に使えない）
  - 半角の `#` `%` `'`（リンクの中で別の意味になる）
  - 空白（全角・半角とも。区切りたい所は `_` にする）
- ほかのページへのリンクは、ファイル名をそのまま書く（例: `<a href="./01-02_繰り返し.html">`）。`%E7%B9...` のように符号化して書いてもよい。どちらの書き方でも、`--renumber` で番号を変えるとリンクも書き換わる。
- **子ページを作るときは、すべての上位階層のページも作る**（`02-01_*.html` には `02_*.html` が必要）。欠けているとビルドが止まる。
- 同じ番号は 1 回だけ使う。地図では、最上位の番号（`01`・`02` …）ごとのまとまりが番号順に上から下へ積まれ、下まで来ると右の列へ続く（列の数は、地図全体が A4 横に近くなるよう自動で決まる）。まとまりの中では、子ページが右へ、兄弟ページが上から下へ、番号順に並ぶ。
- 番号は、付箋や操作状態を結び付ける目印でもある。書き込みのある教材では、手作業で変えず `--renumber` を使う（「6. 完成後の変更」）。
- `index.html`、`study.html`、`lessons/assets/resize_notifier.js`、`thumbnails/`、`.build_cache.json`、`backups/` は自動で作られる。手で書き換えない。
- 教材フォルダには、作業の記録として `_sources/`（もとにした資料の一覧とコピー）、`_review/`（点検の記録）、`_work/`（作業の進み具合）を、教材の説明として `AGENTS.md`・`docs/`・README を置いてよい。ビルドは `lessons/` だけを読むため、ほかのファイルとフォルダは無視される。
- 教材フォルダを Git で管理して公開する時は、書き込みと学習の記録が入る `study.html` と `backups/`、資料のコピーとメモ、作り直せる `.build_cache.json` を `.gitignore` で除く。公開用の `index.html` と、その地図が読み込む `thumbnails/` は Git に入れる。Git に入れるもの（ページ・`_review/`・`_work/` の進み具合・`_sources/` の資料一覧など）には、PC 固有のパス・個人情報・資料の文章や図の写しを書かない。

## 2. ページの内容

- **ページの中に見出しを書かない**。見出しはそのページの題名（`<h1>` 1 つ）だけにする。`<h2>`〜`<h6>` を付けたくなるまとまりは、それぞれ子ページにする。地図の枝分かれが内容の構成そのものになり、どこに何があるかを地図で見渡せる。そのため、階層は深くなってよい。

  例えば、見出しを 4 つ持つ内容は、親ページ 1 つと子ページ 4 つに分ける。

  | ファイル | 題名（`<title>` と `<h1>`） |
  | --- | --- |
  | `07-02-01-01_公式法変動予算とシュラッター図.html` | 公式法変動予算とシュラッター図（予算差異・操業度差異の完全攻略） |
  | `07-02-01-01-01_変動費と固定費に分ける理由.html` | ① まず「変動費」と「固定費」に分ける理由 |
  | `07-02-01-01-02_シュラッター図の描き方.html` | ② 試験本番の下書きの型：「シュラッター図」の描き方 |
  | `07-02-01-01-03_段階演習_有利差異のパターン.html` | 段階演習：有利差異になるパターン（Case B）も確認しよう |
  | `07-02-01-01-04_確認クイズ.html` | 確認クイズ（3問） |

- 子ページの題名には、元の見出しの文をそのまま使ってよい。確認クイズや演習も、見出しを付けるまとまりなら 1 ページにする。
- 親ページ（子ページを持つページ）には、そのまとまりのねらい・学ぶ順番・子ページの一覧を書く。最初の見出しより前に置く導入の文も親ページに書く。一覧は番号付きの箇条書き（`<ol>`）にし、各項目を子ページへのリンクにして、そのページで分かることを一言添える。見出しは付けない。題名だけのページにしない。
- `.card-title`・`<summary>`・クイズの問題文・表の見出しセル（`<th>`）は見出しではないため使ってよい。ただし、ページの中を節に区切るためには使わない（太字の行で区切るのも同じ）。区切りたくなったら子ページにする。
- 1 ページは幅 960px で高さ 1500px までを目安にする。超える場合も、文の途中ではなく、まとまりの切れ目で子ページに分ける。
- 例題や図など具体的なものを先に、一般的な説明を後に置く。専門用語は、初めて出たところで説明する。
- クイズには、正解だけでなく理由も書く。
- 事実・数値・引用は確かめてから書く。確かめられないものは、その旨を本文に書く。

### 教材の目的とページの型

教材は、作るときに目的を決める。目的によって使うページの型が変わる。

| 目的 | 使う型 |
| --- | --- |
| **インプット用**（標準） | 章の案内・説明・比較・例題・まとめ・用語。読んで理解することに集中するため、演習と確認クイズは作らない |
| **演習込み** | 上の型に加えて、演習・確認クイズ |

| 型 | 役割 | 書き方 | 札（`.lesson-kicker`） |
| --- | --- | --- | --- |
| 章の案内 | 子ページを持つ親ページ。ねらい・学ぶ順番・子ページへの案内 | 短くする。一覧は子ページへのリンク | `kind-guide`「章の案内」 |
| 説明 | 1 つの問いに答える | 具体例を先に、一般的な説明を後に | `kind-explain`「説明」 |
| 比較 | 似たもの・対になるものの違いを示す | 比べる対象を兄弟ページにするか、1 ページの表にする | `kind-compare`「比較」 |
| 例題 | 解き方を、数値を使って最初から最後まで見せる | 問題・解き方の手順・答えを、すべて最初から見せる。インプット用でも使う | `kind-example`「例題」 |
| まとめ | 章の内容の関係を整理する | 図や表で、子ページどうしのつながりを示す | `kind-summary`「まとめ」 |
| 用語 | 用語と定義を集める | 後から増やしやすい箇条書きや表にする | `kind-glossary`「用語」 |
| 演習（演習込みだけ） | 自分で解く | 入力欄に答えを書き、段階的に開くヒントと解答を付ける | `kind-exercise`「演習」 |
| 確認クイズ（演習込みだけ） | 理解を確かめる | 「4. クイズの成績を記録できる書き方」に従う | `kind-quiz`「確認クイズ」 |

### 1 ページ 1 つの問い

- 1 ページで扱うのは、1 つの問いか 1 つの結論にする。学習時間や読んだ印はページごとに記録されるため、ページを小さく分けるほど、どこに時間がかかったかが分かる。
- 題名は「〜について」「〜とは」より、問いか結論の形にする（例:「なぜ変動費と固定費を分けるのか」「操業度差異は固定費だけから生まれる」）。地図で題名を眺めるだけで、教材の筋が読める。
- 題名に番号（`01.`、`第2章` など）を書かない。地図のカードに番号が表示され、`--renumber` で番号を変えても題名は変わらないため。

### ページの顔（上の部分）

地図を縮小すると、ページは閉じた状態で撮影した画像で表示され、上の部分しか読めない。そこで、ページの見出し部（`.lesson-header`）を、画像だけで何のページか分かる「顔」にする。

- `.lesson-kicker` に型の札を付ける（上の表の `kind-*` と名前）。地図を引いて見たときに、型ごとの色で見分けられる。
- `<h1>` の題名のすぐ下に、`.lesson-summary` でそのページの結論か、読み終えると分かることを 1 文で書く。**必ず書く**。
- そのページを代表する式・図・表があれば、`.key-figure` に 1 つだけ置く。
- 顔の後に本文を書く。大事なことを、閉じた `<details>` の中だけに書かない。

### 兄弟ページは同じ形にする

地図では兄弟ページが横に並んで見える。比べる対象（例: 有利差異と不利差異、方法 A と方法 B）を兄弟ページにする時は、文の順番・表の列・図の形をそろえる。並べるだけで違いが分かるようにする。

### 開閉の使い方

開閉（`<details>`）の状態は保存され、開き直しても残る。

- インプット用: 式の導き方、細かい例外、補足の説明など、最初に読まなくてよい部分を開閉に入れる。本文だけを読めば流れが分かるようにする。
- 演習込み: 演習のヒントと解答を、段階ごとの開閉にする（ヒント 1 → ヒント 2 → 解答）。どこまで開いたかが残る。答えを書く入力欄も保存される。

### クイズの置き方（演習込みだけ）

- 章末にまとめず、説明のページのすぐ後に、2〜3 問ずつの確認クイズのページを置く。クイズの成績はページごとに集計されるため、どこが弱いかが「記録」パネルで分かる。
- ページの最後に、「済」を付ける目安を書く（例:「2 問とも解けたら済にしよう」）。

### 検索で見つかる書き方

- 大事な用語・式・数値は、画像にせず文字で書く。画像の中の文字は検索できない。図を画像にする時は、要点を本文にも書く。
- 用語は教材全体でそろえる。資料によって呼び方が違うものは、初めて出る所で両方を書く（例:「変動費（変動原価とも）」）。どちらで検索しても見つかる。

### 後から増えることを前提に書く

教材には、後からページや章が足される。

- ほかのページに触れる時は「第 2 章で学んだ」「02-01 で見た」と書かず、そのページへのリンクにする。リンクは `--renumber` で書き換わるが、文に書いた番号は書き換わらない。リンクの文字にも番号を書かず、題名を使う。
- 「このページで最後」「全 3 回」など、ページが増えると誤りになる書き方をしない。
- 付箋はページの左上からの距離で付くため、後から足すかもしれない内容は、ページの下のほうに置く。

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
| 型の札 | `.lesson-kicker` に `kind-guide`・`kind-explain`・`kind-compare`・`kind-example`・`kind-summary`・`kind-glossary`・`kind-exercise`・`kind-quiz` のどれかを足す |
| 顔の結論・代表の式や図 | `<p class="lesson-summary">`、`<div class="key-figure">`（どちらも `.lesson-header` の中） |
| 囲み | `.card`（`.card-title`） |
| 補足・注意 | `.callout`、`.callout.is-tip`、`.callout.is-warning` |
| 開閉 | `<details class="accordion">` の中に `<summary>` と `<div class="accordion-panel">` |
| クイズ | `.quiz`、`.quiz-question`、`.quiz-options`、`.quiz-option`、`.quiz-feedback`（表示は `.is-visible`） |
| ボタン | `.btn` |

## 4. 操作状態を保存できる書き方

開閉・入力・選択は自動で記録され（地図を保存すると `study.html` に入る）、次の書き方なら正しく復元される。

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

このまま `lessons/01_ページの題名.html` として保存すればビルドできる。

```html
<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ページの題名（問いか結論の形）</title>
  <link rel="stylesheet" href="./assets/common.css">
</head>
<body>
  <main class="lesson-container">
    <header class="lesson-header">
      <span class="lesson-kicker kind-explain">説明</span>
      <h1>ページの題名（問いか結論の形）</h1>
      <p class="lesson-summary">このページの結論か、読み終えると分かることを 1 文で書く。</p>
      <div class="key-figure">代表的な式・図・表を 1 つ（なければ書かない）</div>
    </header>

    <p>本文。見出しは書かず、見出しを付けたくなるまとまりは子ページにする。</p>
    <div class="callout is-tip">補足やコツ。</div>

    <details class="accordion" id="detail-steps">
      <summary>式の導き方を見る</summary>
      <div class="accordion-panel"><p>最初に読まなくてよい説明。</p></div>
    </details>

    <!-- ここから下のクイズと script は、演習込みの教材だけに書く -->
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

1. ブラウザで開いている地図を、教材フォルダの `study.html` に保存する（`Ctrl+S`）。保存していない書き込みは引き継がれない。公開用の `index.html` で書き込んだ場合も、保存先には最初に `study.html` が入る。
2. 現在の書き込みを確認する。

   ```sh
   python ./study-map-tool/build.py <教材フォルダ> --show-notes
   ```

3. ページを直してビルドする。`study.html` の書き込み・操作状態・学習の記録（読んだ印・学習時間・クイズの成績・しおり）は自動で引き継がれ、上書き前の `study.html` は `backups/` に残る（書き込みがある場合のみ、新しい 10 件まで）。`index.html` は書き込みなしで作り直される。`index.html` に書き込みが保存されていた場合は警告が出て、その `index.html` も `backups/` に残る。
4. **開いたままの地図は、保存せずに再読み込みする**。古い画面から保存すると、新しい `study.html` が上書きされる。

| 変更 | 引き継がれ方 |
| --- | --- |
| 本文の修正 | すべて残る。ただし付箋などはページの左上からの距離で置かれるため、途中に文を足すと、指していた箇所とずれる |
| 章の挿入・並べ替え・階層の変更 | `--renumber 旧番号=新番号` を使う。子ページ、ページ間のリンク、付箋、操作状態、学習の記録の番号がまとめて変わる |
| 開閉・入力の要素の `id` を変える | その要素の操作状態は失われる |
| ページの削除 | そのページの付箋は残るが、位置の基準がなくなる。ビルド時に警告が出る |
| ページが `index.html` と同じ階層にある古い教材 | `--move-pages` を付けてビルドすると、ページ・`assets/`・`images/` が `lessons/` に移る。番号は変わらないため、書き込みと操作状態はすべて残る。直下に残ったファイルを指すリンクがあれば一覧が出るので、`../名前` に直す |
| 公開用と自分用に分かれる前にビルドした教材（`study.html` がない） | 地図を `index.html` に保存してからビルドすると、書き込み・操作状態・学習の記録が `study.html` へ移り、元の `index.html` は `backups/` に残る。その後で `.gitignore` から `/index.html` と `/thumbnails/` を消し、`/study.html` を足す。順番を逆にすると、書き込みの入った `index.html` が Git に入る |

`--renumber` は何回でも指定でき、すべて同時に適用される。例えば第 2 章の前に新しい章を入れる場合は、先に番号を空けてから新しいページを追加する。

```sh
python ./study-map-tool/build.py <教材フォルダ> --renumber 02=03 --renumber 03=04
```

題名や本文に書いた番号（「第2章」など）は変わらないので、手で直す。

元に戻すには、`backups/` のファイルを `study.html` の名前で教材フォルダにコピーしてからビルドする。`study_` で始まるファイルは上書き前の `study.html`、`index_` で始まるファイルは書き込みが入っていた `index.html` の控え。`--renumber` より前のバックアップは古い番号のままなので、戻す場合は番号も元に戻す。

## 7. 点検

ページを作ったり直したりしたら、ビルドの後に点検する。ファイルは変更しない。

```sh
python ./study-map-tool/check_textbook.py <教材フォルダ>
```

| 表示 | 意味 | 対応 |
| --- | --- | --- |
| `error` | 確実に壊れている。`data-answer` が選択肢の `value` にない、ラジオボタンなのに正解が複数、別の問題とラジオボタンの `name` が同じ、`id` の重複、存在しないファイルへのリンクなど | 必ず直す |
| `rule` | この文書の規則に反している。見出し、外部ファイルの読み込み、`target="_blank"` のない外部リンク、`100vh`・`height: 100%`・`position: fixed / sticky`、`type="module"`、`alert` など、DOCTYPE、ファイル名の文字、結論の一文（`.lesson-summary`）がない | 直す |
| `check` | 誤りかもしれない。解説の「正解は X」と `data-answer` が違う、`.quiz-feedback` がない、`<title>` がない、型の札がない、題名が番号で始まる、本文に「第2章」「02-01」などの番号がある、画像ばかりで文字が少ない | 読んで判断する |

`error` か `rule` が 1 件でもあると、終了コードは `1` になる。

クイズの答えが正しいかどうかは、機械では分からない。答えを見ずに解き直して確かめる。

```sh
python ./study-map-tool/check_textbook.py <教材フォルダ> --quiz-sheet
python ./study-map-tool/check_textbook.py <教材フォルダ> --answer-key
```

- `--quiz-sheet` は、問題文と選択肢だけを出す。`.quiz-feedback` と `hidden` の付いた要素、ボタンは出さない。ヒントには `.quiz-hint` を付けると、問題用紙から除かれる。
- `--answer-key` は、各問題の `data-answer` だけを出す。解いた答えと比べ、違う問題を読み直す。
