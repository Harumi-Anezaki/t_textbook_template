"""The text of a textbook page, read for the viewer's search."""

from __future__ import annotations

import re
from html.parser import HTMLParser

# Text inside these is never shown as page text, so the page itself skips it as well
SKIPPED_TAGS = {"head", "script", "style", "noscript", "template"}
SPACE_RE = re.compile(r"\s+")


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipped: list[str] = []
        self.quiz_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIPPED_TAGS:
            self.skipped.append(tag)
        elif not self.skipped and any(name == "data-answer" for name, _ in attrs):
            self.quiz_count += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.skipped:
            # A missing end tag of an inner element must not leave the outer one open
            del self.skipped[len(self.skipped) - 1 - self.skipped[::-1].index(tag) :]

    def handle_data(self, data: str) -> None:
        if not self.skipped:
            self.parts.append(data)


def _collect(html_text: str) -> _TextCollector:
    collector = _TextCollector()
    collector.feed(html_text)
    collector.close()
    return collector


def extract_page_text(html_text: str) -> str:
    """All body text in document order, closed sections included, with whitespace runs collapsed.

    resize_notifier.js reads the page in the same way, so the n-th match found in this text
    is the n-th match it highlights.
    """
    return SPACE_RE.sub(" ", "".join(_collect(html_text).parts)).strip()


def count_quizzes(html_text: str) -> int:
    """The number of questions, that is elements with a data-answer attribute, as resize_notifier.js counts them."""
    return _collect(html_text).quiz_count
