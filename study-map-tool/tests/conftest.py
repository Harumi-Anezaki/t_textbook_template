from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
STUDY_MAP_TOOL_DIR = REPO_ROOT / "study-map-tool"
BUILD_SCRIPT = STUDY_MAP_TOOL_DIR / "build.py"
DEFAULT_COMMON_CSS = STUDY_MAP_TOOL_DIR / "default_common.css"
RESIZE_NOTIFIER_JS = STUDY_MAP_TOOL_DIR / "resize_notifier.js"
SAMPLE_TEXTBOOK_DIR = REPO_ROOT / "sample-textbook"
PAGES_DIR_NAME = "lessons"

# Lets tests reach failure paths that the CLI cannot trigger
sys.path.insert(0, str(STUDY_MAP_TOOL_DIR))

RESIZE_SCRIPT_TAG_RE = re.compile(
    r'\s*<script\b[^>]*\bsrc\s*=\s*["\'](?:\./)?assets/resize_notifier\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)


def pages_of(book: Path) -> Path:
    """The lessons/ folder of a textbook, created when missing."""
    folder = book / PAGES_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def copy_clean_textbook(src_dir: Path, dst_dir: Path, *, strip_notifier: bool = True) -> Path:
    """Copy the page files of a textbook (no assets, thumbnails or index.html) into an isolated directory."""
    for item in pages_of(src_dir).iterdir():
        if not item.is_file():
            continue
        if item.suffix.lower() != ".html":
            continue
        if item.name.lower() == "index.html":
            continue
        text = item.read_text(encoding="utf-8")
        if strip_notifier:
            text = RESIZE_SCRIPT_TAG_RE.sub("", text)
        (pages_of(dst_dir) / item.name).write_text(text, encoding="utf-8", newline="\n")
    return dst_dir


def remove_parent_page(book: Path) -> Path:
    """Drop the 02 page so that builds need --allow-missing-parents and get a virtual node-02."""
    (pages_of(book) / "02_practice.html").unlink()
    return book


def copy_built_textbook(src_dir: Path, dst_dir: Path) -> Path:
    """Copy a built textbook directory (HTMLs, assets, thumbnails, index.html, cache)."""
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir)
    return dst_dir


def extract_script_json(html_text: str, script_id: str) -> Any:
    """Extract and parse JSON from <script id='...' type='application/json'>."""
    pattern = re.compile(
        rf'<script\b[^>]*\bid\s*=\s*["\']{re.escape(script_id)}["\'][^>]*>([\s\S]*?)</script>',
        re.IGNORECASE,
    )
    match = pattern.search(html_text)
    assert match is not None, f"Missing <script id='{script_id}'> in HTML"
    raw = match.group(1).strip().replace("<\\/", "</")
    return json.loads(raw)


def run_build_cli(target_dir: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    """Execute build.py as a black-box CLI subprocess."""
    cmd = [sys.executable, str(BUILD_SCRIPT), str(target_dir), *extra_args]
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def build_script() -> Path:
    return BUILD_SCRIPT


@pytest.fixture(scope="session")
def sample_textbook_src() -> Path:
    return SAMPLE_TEXTBOOK_DIR


@pytest.fixture
def run_build() -> Callable[..., subprocess.CompletedProcess[str]]:
    return run_build_cli


@pytest.fixture
def fresh_sample_book(tmp_path: Path) -> Path:
    """Clean isolated copy of sample-textbook source HTML files."""
    return copy_clean_textbook(SAMPLE_TEXTBOOK_DIR, tmp_path / "book")


@pytest.fixture(scope="session")
def built_sample_book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Session-built isolated copy of sample-textbook, with a virtual node-02, for viewer tests."""
    dest = tmp_path_factory.mktemp("built_sample_book")
    remove_parent_page(copy_clean_textbook(SAMPLE_TEXTBOOK_DIR, dest))
    proc = run_build_cli(dest, "--allow-missing-parents")
    assert proc.returncode == 0, f"build.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return dest


@pytest.fixture(scope="session")
def pw_browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        # Show classic scrollbars as users on Windows see them
        browser = p.chromium.launch(headless=True, ignore_default_args=["--hide-scrollbars"])
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def viewer_context(pw_browser: Browser) -> Iterator[BrowserContext]:
    context = pw_browser.new_context(
        viewport={"width": 1280, "height": 800},
        accept_downloads=True,
    )
    try:
        yield context
    finally:
        context.close()


@pytest.fixture
def attach_error_listeners() -> Callable[[Page], dict[str, list[str]]]:
    def _attach(page: Page) -> dict[str, list[str]]:
        errors: dict[str, list[str]] = {"pageerror": [], "console_error": []}
        page.on("pageerror", lambda exc: errors["pageerror"].append(str(exc)))
        page.on(
            "console",
            lambda msg: errors["console_error"].append(msg.text)
            if msg.type == "error"
            else None,
        )
        return errors

    return _attach


@pytest.fixture
def viewer_page(
    viewer_context: BrowserContext,
    built_sample_book: Path,
    attach_error_listeners: Callable[[Page], dict[str, list[str]]],
) -> Iterator[Page]:
    """Open built sample-textbook/index.html via file:// with strict zero-error assertion."""
    page = viewer_context.new_page()
    errors = attach_error_listeners(page)
    index_url = (built_sample_book / "index.html").resolve().as_uri()
    page.goto(index_url, wait_until="load")
    page.wait_for_function("() => Boolean(window.StudyMap && window.StudyMap.state && window.StudyMap.canvas)")
    page.wait_for_timeout(150)

    yield page

    assert errors["pageerror"] == [], f"Unexpected pageerror(s): {errors['pageerror']}"
    assert errors["console_error"] == [], f"Unexpected console.error(s): {errors['console_error']}"
