"""Mechanical checks of textbook pages: quiz answer keys, links, ids, and the rules of TEXTBOOK_GUIDE.md.

Also writes the quizzes without their answers (--quiz-sheet), so that they can be solved blind,
and the answer keys alone (--answer-key) to compare with.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote

from page_numbers import get_pages_dir, list_pages

ERROR = "error"  # Certainly broken: an answer key that is not a choice, a missing file, a duplicate id
RULE = "rule"  # Breaks a rule of docs/TEXTBOOK_GUIDE.md
CHECK = "check"  # May be wrong; read it to decide

# Their content is not part of the page as shown, the same as page_text.py skips it
INERT_TAGS = {"template", "noscript"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CHOICE_TYPES = {"radio", "checkbox"}
# Created by build.py, so a page may refer to them before the first build
BUILD_ASSETS = {"assets/common.css", "assets/resize_notifier.js"}
# Hidden until answered, or not part of the question
NOT_QUESTION_CLASSES = {"quiz-feedback", "quiz-hint"}

EXTERNAL_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:)?//", re.IGNORECASE)
SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
FORBIDDEN_NAME_RE = re.compile(r"""[\\/:*?"<>|#%'\s]""")
DIALOG_RE = re.compile(r"(?:(?<![\w.$])|window\.)(alert|confirm|prompt)\s*\(")
STATED_ANSWER_RE = re.compile(r"正解は\s*[「『(（\[]?\s*([A-Za-z0-9])(?![A-Za-z0-9])")
SPACE_RE = re.compile(r"\s+")
# Numbers that --renumber does not change: "第2章" or a page number such as "02-01" written in the text
NUMBER_REF_RE = re.compile(r"第\s*[0-9０-９一二三四五六七八九十]+\s*[章節部]|(?<![\d.-])\d{2}(?:-\d{2})+(?![\d-])")
TITLE_NUMBER_RE = re.compile(r"^\s*\d{2}(?:-\d{2})*(?:[.．。:：]|\s)")
# Pages use classic scripts only and read no data from APIs
DYNAMIC_IMPORT_RE = re.compile(r"\bimport\s*\(")
DATA_READ_RE = re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b")
# Pages use no online videos, neither embedded nor linked
VIDEO_SITE_RE = re.compile(
    r"^(?:https?:)?//(?:[\w-]+\.)*(?:youtube\.com|youtu\.be|youtube-nocookie\.com|vimeo\.com|dailymotion\.com|dai\.ly"
    r"|nicovideo\.jp|nico\.ms|bilibili\.com|b23\.tv|tiktok\.com|twitch\.tv|loom\.com)(?:[/:?#]|$)",
    re.IGNORECASE,
)
VIDEO_FILE_RE = re.compile(r"\.(?:mp4|webm|ogv|mov|m4v|m3u8)(?:[?#]|$)", re.IGNORECASE)
EMBED_TAGS = {"iframe", "embed", "object"}
KIND_CLASSES = {"kind-guide", "kind-explain", "kind-compare", "kind-example", "kind-summary", "kind-glossary",
                "kind-exercise", "kind-quiz"}
# Readers should think before they look at hints and answers, so only these pages may fold them
FOLDING_KINDS = {"kind-exercise", "kind-quiz"}
BOLD_TAGS = {"strong", "b"}
# A bold line that ends a sentence is emphasis; one that does not may be a heading in disguise
SENTENCE_ENDS = ("。", "．", ".")
# A page with pictures but less text than this is hard to find by search
MIN_TEXT_WITH_IMAGES = 80


# === Parsing ===
@dataclass
class Element:
    tag: str
    attrs: dict[str, str]
    children: list[Element | str] = field(default_factory=list)

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def walk(self):
        for child in self.children:
            if isinstance(child, Element):
                yield child
                if child.tag not in INERT_TAGS:
                    yield from child.walk()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#document", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = Element(tag, {name: value or "" for name, value in attrs})
        self.stack[-1].children.append(element)
        if tag not in VOID_TAGS:
            self.stack.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Element(tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        # An end tag without a start tag is ignored; one that closes an outer element closes the inner ones too
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def parse_page(html_text: str) -> Element:
    builder = _TreeBuilder()
    builder.feed(html_text)
    builder.close()
    return builder.root


def text_of(element: Element, skip=lambda element: False) -> str:
    parts: list[str] = []

    def collect(node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag not in {"script", "style"} and not skip(child):
                collect(child)

    collect(element)
    return SPACE_RE.sub(" ", "".join(parts)).strip()


# === Quizzes ===
@dataclass
class Quiz:
    number: int
    element: Element
    answers: list[str]

    @property
    def label(self) -> str:
        quiz_id = self.element.attrs.get("id")
        return f"quiz {self.number}" + (f" (#{quiz_id})" if quiz_id else f" (<{self.element.tag}>)")

    def choices(self) -> list[Element]:
        return [el for el in self.element.walk() if el.tag == "input" and el.attrs.get("type", "").lower() in CHOICE_TYPES]


def find_quizzes(root: Element) -> list[Quiz]:
    quizzes = [el for el in root.walk() if "data-answer" in el.attrs]
    return [
        Quiz(number, el, [value.strip() for value in el.attrs["data-answer"].split(",") if value.strip()])
        for number, el in enumerate(quizzes, start=1)
    ]


def check_quiz(quiz: Quiz) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    choices = quiz.choices()
    values = [el.attrs.get("value", "") for el in choices]
    has_input = any(el.tag in {"select", "textarea"} or el.tag == "input" for el in quiz.element.walk())
    if not quiz.answers:
        findings.append((ERROR, f"{quiz.label}: data-answer is empty"))
    if choices:
        for answer in quiz.answers:
            if answer not in values:
                findings.append((ERROR, f'{quiz.label}: the answer "{answer}" is not one of the choices ({", ".join(values)})'))
        radio_names = {el.attrs.get("name", "") for el in choices if el.attrs.get("type", "").lower() == "radio"}
        if radio_names and len(quiz.answers) > 1:
            findings.append((ERROR, f"{quiz.label}: radio buttons allow one choice, but data-answer has {len(quiz.answers)}"))
        if len(radio_names) > 1:
            findings.append((CHECK, f"{quiz.label}: the radio buttons have different names, so several can be chosen"))
    elif not has_input:
        findings.append((ERROR, f"{quiz.label}: there are no choices or input fields"))
    if not any("quiz-feedback" in el.classes for el in quiz.element.walk()):
        findings.append((CHECK, f"{quiz.label}: no .quiz-feedback, so it counts as answered as soon as a choice is made"))

    stated = STATED_ANSWER_RE.findall(unicodedata.normalize("NFKC", explanation_text(quiz.element)))
    if len(quiz.answers) == 1 and stated:
        for letter in set(stated):
            if letter.lower() != unicodedata.normalize("NFKC", quiz.answers[0]).lower():
                findings.append((CHECK, f'{quiz.label}: the explanation says the answer is "{letter}", but data-answer is "{quiz.answers[0]}"'))
    return findings


def explanation_text(element: Element) -> str:
    texts = [text_of(element)]
    texts.extend(el.attrs["data-explanation"] for el in element.walk() if "data-explanation" in el.attrs)
    return " ".join(texts)


def check_radio_names(quizzes: list[Quiz]) -> list[tuple[str, str]]:
    users: dict[str, list[str]] = {}
    for quiz in quizzes:
        for name in {el.attrs.get("name", "") for el in quiz.choices() if el.attrs.get("type", "").lower() == "radio"}:
            users.setdefault(name, []).append(quiz.label)
    return [
        (ERROR, f'the radio name "{name}" is shared by {" and ".join(labels)}; choosing in one clears the other')
        for name, labels in users.items()
        if name and len(labels) > 1
    ]


# === Page Checks ===
def check_links(root: Element, pages_dir: Path) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    for el in root.walk():
        for attr in ("href", "src"):
            value = el.attrs.get(attr, "").strip()
            if not value or value.startswith("#"):
                continue
            if EXTERNAL_RE.match(value):
                # Files from the web may be loaded; a link must still not open its site inside the card
                if el.tag == "a" and el.attrs.get("target") != "_blank":
                    findings.append((RULE, f'a link to another site without target="_blank": {value}'))
                continue
            if SCHEME_RE.match(value):
                continue  # mailto:, data:, javascript: and the like
            path = unquote(value.split("#", 1)[0].split("?", 1)[0])
            normalized = os.path.normpath(path).replace("\\", "/")
            if path and normalized not in BUILD_ASSETS and not (pages_dir / path).exists():
                findings.append((ERROR, f"links to a file that does not exist: {value}"))
    return findings


def check_rules(html_text: str, root: Element, filename: str) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    if not html_text.lstrip("\ufeff \t\r\n").lower().startswith("<!doctype html"):
        findings.append((RULE, "the first line is not <!DOCTYPE html>"))
    if FORBIDDEN_NAME_RE.search(filename):
        findings.append((RULE, "the file name has a space or one of \\ / : * ? \" < > | # % '"))
    headings = Counter(el.tag for el in root.walk() if el.tag in {"h2", "h3", "h4", "h5", "h6"})
    if headings:
        listed = ", ".join(f"<{tag}> x{count}" for tag, count in sorted(headings.items()))
        findings.append((RULE, f"headings inside the page ({listed}); make each section a child page"))
    findings.extend(check_sections(root))
    title = next((el for el in root.walk() if el.tag == "title"), None)
    if title is None or not text_of(title):
        findings.append((CHECK, "no <title>; the map shows the file name instead"))
    findings.extend(check_page_face(root, title))

    styles = [text_of_raw(el) for el in root.walk() if el.tag == "style"]
    styles.extend(el.attrs["style"] for el in root.walk() if "style" in el.attrs)
    style_text = "\n".join(styles)
    if "100vh" in style_text or re.search(r"(?<![-\w])height\s*:\s*100%", style_text):
        findings.append((RULE, "uses 100vh or height: 100%, which keeps the page growing in the map"))
    if re.search(r"position\s*:\s*(fixed|sticky)", style_text):
        findings.append((RULE, "uses position: fixed or sticky, which does not stay in place in the map"))

    scripts = [el for el in root.walk() if el.tag == "script"]
    findings.extend(check_modules_and_data_reads(scripts))
    findings.extend(check_online_videos(root))
    if any(DIALOG_RE.search(text_of_raw(el)) for el in scripts):
        findings.append((RULE, "uses alert, confirm or prompt, which stops the whole map"))
    for count_id, count in Counter(el.attrs["id"] for el in root.walk() if el.attrs.get("id")).items():
        if count > 1:
            findings.append((ERROR, f'the id "{count_id}" is used {count} times; saved states and links need unique ids'))
    return findings


def check_modules_and_data_reads(scripts: list[Element]) -> list[tuple[str, str]]:
    # Whether a site allows file:// pages (CORS) cannot be known beforehand, so neither is used at all
    findings: list[tuple[str, str]] = []
    if any(el.attrs.get("type", "").lower() == "module" or DYNAMIC_IMPORT_RE.search(text_of_raw(el)) for el in scripts):
        findings.append((RULE, 'uses ES modules (<script type="module"> or import()); use classic scripts'))
    if any(DATA_READ_RE.search(text_of_raw(el)) for el in scripts):
        findings.append((RULE, "reads data with fetch or XMLHttpRequest; pages do not use external APIs"))
    return findings


def check_online_videos(root: Element) -> list[tuple[str, str]]:
    embedded: list[str] = []
    linked: list[str] = []
    for el in root.walk():
        url = (el.attrs.get("data", "") if el.tag == "object" else el.attrs.get("href" if el.tag == "a" else "src", "")).strip()
        if not EXTERNAL_RE.match(url):
            continue
        is_video = bool(VIDEO_SITE_RE.match(url) or VIDEO_FILE_RE.search(url))
        if el.tag == "a" and is_video:
            linked.append(url)
        elif (el.tag in EMBED_TAGS and is_video) or el.tag == "video" or (el.tag == "source" and VIDEO_FILE_RE.search(url)):
            embedded.append(url)
    findings: list[tuple[str, str]] = []
    if embedded:
        findings.append((RULE, f"embeds online videos ({', '.join(embedded[:3])}); pages use no online videos"))
    if linked:
        findings.append((RULE, f"links to online videos ({', '.join(linked[:3])}); pages use no online videos"))
    return findings


def check_child_list(root: Element, child_files: set[str]) -> list[tuple[str, str]]:
    # The map shows child pages right next to their parent, so a parent does not list them
    linked: list[str] = []
    for el in root.walk():
        value = el.attrs.get("href", "").strip() if el.tag == "a" else ""
        if not value or EXTERNAL_RE.match(value) or SCHEME_RE.match(value):
            continue
        name = os.path.normpath(unquote(value.split("#", 1)[0].split("?", 1)[0])).replace("\\", "/")
        if name in child_files and name not in linked:
            linked.append(name)
    if len(linked) < 2:
        return []
    return [(CHECK, f"links to {len(linked)} of its child pages ({', '.join(linked[:3])}); "
                    "the map already shows them next to this page, so a parent page does not list them")]


def check_sections(root: Element) -> list[tuple[str, str]]:
    # Ways to divide or shorten a page other than <h2>; the guide makes child pages or plain text of them too
    findings: list[tuple[str, str]] = []
    titles = sum(1 for el in root.walk() if el.tag == "h1")
    if titles > 1:
        findings.append((RULE, f"{titles} <h1> in the page; keep one as the title and make each section a child page"))
    kinds = set().union(*(el.classes & KIND_CLASSES for el in root.walk() if "lesson-kicker" in el.classes))
    folds = Counter("<details>" if el.tag == "details" else "aria-expanded" for el in root.walk()
                    if el.tag == "details" or "aria-expanded" in el.attrs)
    if folds and not kinds & FOLDING_KINDS:
        listed = ", ".join(f"{name} x{count}" for name, count in sorted(folds.items()))
        findings.append((RULE, f"folding parts outside an exercise or quiz page ({listed}); write their text in the page, "
                               "or make a section a child page"))
    lines = bold_only_lines(root)
    if lines:
        listed = ", ".join(f'"{line}"' for line in lines[:3]) + (", ..." if len(lines) > 3 else "")
        findings.append((CHECK, f"lines only in bold ({listed}); if one names a section, make that section a child page"))
    return findings


def bold_only_lines(element: Element) -> list[str]:
    lines: list[str] = []
    for child in element.children:
        # The page face and the quizzes have forms of their own, so bold there does not divide the page
        if (not isinstance(child, Element) or child.tag in INERT_TAGS or "lesson-header" in child.classes
                or "data-answer" in child.attrs):
            continue
        parts = [part for part in child.children if not isinstance(part, str) or part.strip()]
        if child.tag in {"p", "div"} and len(parts) == 1 and isinstance(parts[0], Element) and parts[0].tag in BOLD_TAGS:
            line = text_of(parts[0])
            if line and not line.endswith(SENTENCE_ENDS):
                lines.append(line)
        lines.extend(bold_only_lines(child))
    return lines


def check_page_face(root: Element, title: Element | None) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    if not any("lesson-kicker" in el.classes and el.classes & KIND_CLASSES for el in root.walk()):
        findings.append((CHECK, "no page type; add a kind-* class to .lesson-kicker"))
    titles = [text_of(el) for el in root.walk() if el.tag == "h1"] + ([text_of(title)] if title is not None else [])
    if any(TITLE_NUMBER_RE.match(text) for text in titles):
        findings.append((CHECK, "the title starts with a page number; the map shows it, and --renumber does not change it"))
    body = next((el for el in root.walk() if el.tag == "body"), root)
    body_text = text_of(body)
    # The title is checked above, so a number in it is not reported twice
    text_without_title = text_of(body, lambda element: element.tag == "h1")
    numbers = list(dict.fromkeys(match.group(0) for match in NUMBER_REF_RE.finditer(text_without_title)))
    if numbers:
        listed = ", ".join(numbers[:3]) + (", ..." if len(numbers) > 3 else "")
        findings.append((CHECK, f"numbers written in the text ({listed}); --renumber does not change them, so link to the page instead"))
    has_images = any(el.tag in {"img", "svg", "canvas"} for el in body.walk())
    if has_images and len(body_text) < MIN_TEXT_WITH_IMAGES:
        findings.append((CHECK, "mostly pictures and little text; search finds only text, so write the point in the text too"))
    return findings


def text_of_raw(element: Element) -> str:
    return "".join(child for child in element.children if isinstance(child, str))


def check_page(path: Path, child_files: set[str]) -> list[tuple[str, str]]:
    html_text = path.read_text(encoding="utf-8", errors="replace")
    root = parse_page(html_text)
    quizzes = find_quizzes(root)
    findings = check_rules(html_text, root, path.name) + check_links(root, path.parent)
    findings.extend(check_child_list(root, child_files))
    for quiz in quizzes:
        findings.extend(check_quiz(quiz))
    findings.extend(check_radio_names(quizzes))
    return findings


# === Quiz Sheet & Answer Key ===
def is_not_question(element: Element) -> bool:
    return (
        element.tag in {"button", "input", "select", "textarea", "label"}
        or "hidden" in element.attrs
        or bool(element.classes & NOT_QUESTION_CLASSES)
    )


def describe_choice(choice: Element, root: Element) -> str:
    label = next(
        (el for el in root.walk() if el.tag == "label" and (choice in list(el.walk()) or (
            choice.attrs.get("id") and el.attrs.get("for") == choice.attrs["id"]))),
        None,
    )
    return text_of(label) if label else "(no label)"


def write_quiz_sheet(pages_dir: Path, pages: list[tuple[str, str]], with_answers: bool) -> list[str]:
    lines: list[str] = []
    for _, filename in pages:
        root = parse_page((pages_dir / filename).read_text(encoding="utf-8", errors="replace"))
        quizzes = find_quizzes(root)
        if not quizzes:
            continue
        title = next((text_of(el) for el in root.walk() if el.tag == "title"), "")
        lines.append(f"== {filename} | {title}")
        for quiz in quizzes:
            if with_answers:
                lines.append(f"{quiz.label}: {', '.join(quiz.answers)}")
                continue
            lines.append(f"{quiz.label}: {text_of(quiz.element, is_not_question)}")
            choices = quiz.choices()
            lines.extend(f"  {el.attrs.get('value', '')}) {describe_choice(el, quiz.element)}" for el in choices)
            if not choices:
                lines.append("  (written answer)")
        lines.append("")
    return lines


# === Command Line ===
def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Check textbook pages for broken answer keys, links and rule violations.")
    parser.add_argument("target_dir", help="Path to the textbook folder (the one with lessons/)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--quiz-sheet", action="store_true", help="Print every quiz without its answer, then exit")
    group.add_argument("--answer-key", action="store_true", help="Print the answer of every quiz, then exit")
    args = parser.parse_args(argv)

    target_dir = Path(args.target_dir)
    pages_dir = get_pages_dir(target_dir)
    pages = list_pages(target_dir)
    if not pages:
        print(f"Error: No textbook pages (NN_name.html) in {pages_dir}", file=sys.stderr)
        return 1
    if args.quiz_sheet or args.answer_key:
        print("\n".join(write_quiz_sheet(pages_dir, pages, args.answer_key)) or "No quizzes.")
        return 0

    totals: Counter[str] = Counter()
    for number, filename in pages:
        child_files = {name for other, name in pages if other.startswith(number + "-")}
        findings = check_page(pages_dir / filename, child_files)
        if findings:
            print(filename)
            print("\n".join(f"  {level}: {message}" for level, message in findings))
        totals.update(level for level, _ in findings)
    print(
        f"{len(pages)} pages checked: {totals[ERROR]} errors, {totals[RULE]} rule violations, "
        f"{totals[CHECK]} to check"
    )
    return 1 if totals[ERROR] or totals[RULE] else 0


if __name__ == "__main__":
    sys.exit(main())
