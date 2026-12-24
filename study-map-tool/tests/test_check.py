from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT, STUDY_MAP_TOOL_DIR, pages_of

CHECK_SCRIPT = STUDY_MAP_TOOL_DIR / "check_textbook.py"
HEAD = '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8"><title>{title}</title>{extra}</head><body>\n'


def _run(book: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), str(book), *args],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )


FACE = '<header class="lesson-header"><span class="lesson-kicker kind-explain">説明</span></header>'


def _write(book: Path, name: str, body: str, *, title: str = "題名", extra: str = "", face: bool = True) -> None:
    html = HEAD.format(title=title, extra=extra) + (FACE if face else "") + body + "\n</body></html>\n"
    (pages_of(book) / name).write_text(html, encoding="utf-8")


def _quiz(quiz_id: str, answer: str, values: str = "a,b,c", *, kind: str = "radio", name: str | None = None,
          explanation: str = "") -> str:
    choices = "".join(
        f'<label><input type="{kind}" name="{name or quiz_id}" value="{v}"> 選択肢{v.upper()}</label>' for v in values.split(",")
    )
    return (
        f'<fieldset class="quiz-card" id="{quiz_id}" data-answer="{answer}"><legend>{quiz_id}の問題文</legend>'
        f'{choices}<button type="button">答え合わせ</button><p class="quiz-feedback" hidden>{explanation}</p></fieldset>'
    )


def test_clean_textbook_passes(tmp_path: Path) -> None:
    # Scripts and styles from the web may be loaded, so a page that uses them is clean too
    _write(tmp_path, "01_はじめに.html", '<h1>はじめに</h1><p><a href="01-01_確認クイズ.html">クイズへ</a></p>'
           '<link rel="stylesheet" href="assets/common.css"><a href="https://example.com" target="_blank">外部</a>'
           '<link rel="stylesheet" href="https://cdn.example.com/lib.css"><script src="https://cdn.example.com/lib.js"></script>')
    _write(tmp_path, "01-01_確認クイズ.html", "<h1>確認クイズ</h1>" + _quiz("q1", "b", explanation="正解は B です。"))
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout
    assert "2 pages checked: 0 errors, 0 rule violations, 0 to check" in result.stdout


def test_broken_answer_keys_are_errors(tmp_path: Path) -> None:
    body = (
        _quiz("q1", "d")  # not a choice
        + _quiz("q2", "a,b")  # two answers for radio buttons
        + _quiz("q3", "a", name="shared") + _quiz("q4", "b", name="shared")
        + _quiz("q5", "a", explanation="正解は C です。")
        + '<section class="quiz" data-answer="a"><p>選択肢がない</p></section>'
        + '<p id="dup">1</p><p id="dup">2</p>'
        + '<a href="99_ない.html">ない</a>'
    )
    _write(tmp_path, "01_クイズ.html", body)
    result = _run(tmp_path)
    assert result.returncode == 1
    out = result.stdout
    assert 'quiz 1 (#q1): the answer "d" is not one of the choices (a, b, c)' in out
    assert "quiz 2 (#q2): radio buttons allow one choice, but data-answer has 2" in out
    assert 'the radio name "shared" is shared by quiz 3 (#q3) and quiz 4 (#q4)' in out
    assert 'check: quiz 5 (#q5): the explanation says the answer is "C", but data-answer is "a"' in out
    assert "quiz 6 (<section>): there are no choices or input fields" in out
    assert 'the id "dup" is used 2 times' in out
    assert "links to a file that does not exist: 99_ない.html" in out


def test_guide_rules_are_reported(tmp_path: Path) -> None:
    body = (
        "<h1>題名</h1><h2>見出し</h2><h3>小見出し</h3>"
        '<script src="https://cdn.example.com/lib.js"></script><img src="https://cdn.example.com/a.png" alt="図">'
        '<script type="module" src="https://esm.example.com/draw.js"></script>'
        '<script>fetch("https://api.example.com/v1").then((r) => r.json());</script>'
        '<script>document.querySelector("button").onclick = () => alert("x");</script>'
        '<div style="height: 100vh"></div>'
        '<a href="https://example.com">外部</a>'
    )
    _write(tmp_path, "01_規則.html", body, extra="<style>.bar { position: sticky; top: 0; }</style>")
    _write(tmp_path, "01-01_名前 空白.html", "<p>本文</p>", title="")
    (pages_of(tmp_path) / "01-01-01_doctype.html").write_text("<html><head><title>x</title></head></html>", encoding="utf-8")
    out = _run(tmp_path).stdout
    for message in (
        "headings inside the page (<h2> x1, <h3> x1)",
        "uses ES modules",
        "reads data with fetch or XMLHttpRequest",
        "uses alert, confirm or prompt",
        "uses 100vh or height: 100%",
        "uses position: fixed or sticky",
        'a link to another site without target="_blank": https://example.com',
        "the file name has a space",
        "check: no <title>",
        "the first line is not <!DOCTYPE html>",
    ):
        assert message in out, message
    assert "cdn.example.com" not in out


def test_online_videos_and_lists_of_child_pages_are_reported(tmp_path: Path) -> None:
    videos = (
        '<iframe src="https://www.youtube.com/embed/abc"></iframe>'
        '<video controls><source src="https://cdn.example.com/clip.mp4" type="video/mp4"></video>'
        '<a href="https://youtu.be/abc" target="_blank" rel="noopener">動画</a>'
        '<a href="https://example.com/page" target="_blank" rel="noopener">記事</a>'
    )
    children = '<a href="./01-01_一.html">一</a><a href="01-02_%E4%BA%8C.html#x">二</a><a href="./01-01_一.html">また一</a>'
    _write(tmp_path, "01_章.html", "<p>ねらい</p>" + videos + children)
    _write(tmp_path, "01-01_一.html", "<p>本文</p>")
    _write(tmp_path, "01-02_二.html", "<p>本文</p>")
    # One link to a child page is a reference in the text, not a list
    _write(tmp_path, "02_別.html", '<p>ねらい。<a href="./02-01_三.html">三</a>で詳しく見る。</p>')
    _write(tmp_path, "02-01_三.html", "<p>本文</p>")
    out = _run(tmp_path).stdout
    assert "embeds online videos (https://www.youtube.com/embed/abc, https://cdn.example.com/clip.mp4)" in out
    assert "links to online videos (https://youtu.be/abc)" in out
    assert "check: links to 2 of its child pages (01-01_一.html, 01-02_二.html)" in out
    assert "example.com/page" not in out
    assert "02_別.html" not in out


def test_quiz_sheet_hides_answers_and_answer_key_lists_them(tmp_path: Path) -> None:
    hint = '<p class="quiz-hint">ヒント：Bを選ぶ</p>'
    _write(tmp_path, "01_クイズ.html", "<h1>クイズ</h1>" + _quiz("q1", "b", explanation="正解は B です。").replace("</legend>", "</legend>" + hint)
           + '<template><section data-answer="z"></section></template>', title="第1章 クイズ")
    _write(tmp_path, "01-01_本文.html", "<p>クイズなし</p>")
    sheet = _run(tmp_path, "--quiz-sheet")
    assert sheet.returncode == 0
    assert sheet.stdout.splitlines()[:5] == [
        "== 01_クイズ.html | 第1章 クイズ",
        "quiz 1 (#q1): q1の問題文",
        "  a) 選択肢A",
        "  b) 選択肢B",
        "  c) 選択肢C",
    ]
    assert "正解" not in sheet.stdout and "ヒント" not in sheet.stdout and "答え合わせ" not in sheet.stdout
    assert "01-01_本文.html" not in sheet.stdout
    key = _run(tmp_path, "--answer-key")
    assert key.stdout.splitlines()[:2] == ["== 01_クイズ.html | 第1章 クイズ", "quiz 1 (#q1): b"]


def test_page_face_and_written_numbers_are_reported(tmp_path: Path) -> None:
    _write(tmp_path, "01_顔なし.html", "<h1>顔なし</h1><p>本文</p>", face=False)
    _write(tmp_path, "01-01_番号.html", '<h1>01-01. 番号つきの題名</h1><p>第2章で学んだように、02-01 の図を見る。'
           "2026-12-23 は日付なので数えない。</p>", title="01-01. 番号つきの題名")
    _write(tmp_path, "01-02_画像だけ.html", '<h1>図</h1><img src="data:image/png;base64,AAAA" alt="">')
    out = _run(tmp_path).stdout
    assert "check: no page type; add a kind-* class to .lesson-kicker" in out
    assert "check: the title starts with a page number" in out
    assert "check: numbers written in the text (第2章, 02-01)" in out
    assert "check: mostly pictures and little text" in out
    # The one-line summary under the title is optional
    assert "lesson-summary" not in out


def test_other_ways_to_divide_a_page_are_reported(tmp_path: Path) -> None:
    folded = '<details id="more"><summary>補足</summary><p>補足の文</p></details>'
    _write(tmp_path, "01_説明.html", "<h1>題名</h1><h1>二つ目の題名</h1>" + folded
           + '<button type="button" aria-expanded="false">開く</button>'
           + "<p><strong>節の名前</strong></p><p><strong>強調した一文。</strong></p><p>本文に<strong>強調</strong>がある。</p>")
    # Exercises and quizzes may fold their hints and answers, and bold inside a quiz is part of the question
    for name, kind in (("01-01_演習.html", "kind-exercise"), ("01-02_クイズ.html", "kind-quiz")):
        quiz = _quiz("q1", "a", explanation="正解は A です。").replace("</legend>", "</legend><p><strong>条件</strong></p>")
        _write(tmp_path, name, FACE.replace("kind-explain", kind) + "<h1>題名</h1>" + folded + quiz, face=False)
    out = _run(tmp_path).stdout
    assert "rule: 2 <h1> in the page; keep one as the title" in out
    assert "rule: folding parts outside an exercise or quiz page (<details> x1, aria-expanded x1)" in out
    assert 'check: lines only in bold ("節の名前"); if one names a section' in out
    assert "強調した一文" not in out
    assert "01-01_演習.html" not in out and "01-02_クイズ.html" not in out


def test_sample_follows_the_guide() -> None:
    # The sample is a model for real textbooks, so it passes every check
    result = _run(REPO_ROOT / "sample-textbook")
    assert result.returncode == 0, result.stdout
    assert "0 errors, 0 rule violations, 0 to check" in result.stdout


def test_guide_template_passes_the_checker(tmp_path: Path) -> None:
    guide = (REPO_ROOT / "docs" / "TEXTBOOK_GUIDE.md").read_text(encoding="utf-8")
    template = guide.split("```html\n", 1)[1].split("```", 1)[0]
    (pages_of(tmp_path) / "01_ページの題名.html").write_text(template, encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout
    assert "0 errors, 0 rule violations, 0 to check" in result.stdout
