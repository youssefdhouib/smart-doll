"""Build the report PDF from docs/report/src/rapport.html with Chrome (headless).

Run from the repository root:  py -3 docs/report/tools/build_pdf.py
Needs Google Chrome (or Microsoft Edge) and pdftotext (Poppler, shipped with Git for Windows).

Two passes: the first rendering gives the page of every heading (read back with pdftotext),
then the table of contents is filled in and the PDF is rendered again.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1]
SRC = REPORT / "src"
PAGE = SRC / "rapport.html"
TOC_JS = SRC / "toc-pages.js"
OUT = REPORT / "Rapport-Smart-Doll-TD1.pdf"

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def browser() -> str:
    for b in BROWSERS:
        if os.path.exists(b):
            return b
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    sys.exit("Chrome or Edge not found")


def render(target: Path) -> None:
    url = PAGE.resolve().as_uri()
    cmd = [
        browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
        "--allow-file-access-from-files", "--virtual-time-budget=4000",
        f"--print-to-pdf={target}", url,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def pages_text(pdf: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(pdf), "-"], check=True, capture_output=True)
    return out.stdout.decode("utf-8", errors="replace").split("\f")


def norm(s: str) -> str:
    s = s.replace("\u2019", "'").replace("\u00a0", " ")
    return re.sub(r"\s+", "", s).lower()


def headings() -> list[tuple[str, str]]:
    """Headings in document order (the search for each one starts at the page of the one before)."""
    src = PAGE.read_text(encoding="utf-8")
    found = []
    pat = r'<h2 class="chapter" id="([^"]+)"><span class="num">([^<]+)</span>([^<]+)</h2>|<h3 id="([^"]+)">(.*?)</h3>'
    for m in re.finditer(pat, src):
        if m.group(1):
            found.append((m.group(1), m.group(2) + m.group(3)))
        else:
            found.append((m.group(4), re.sub(r"<[^>]+>", "", m.group(5))))
    return [(i, html.unescape(t)) for i, t in found]


def main() -> None:
    TOC_JS.write_text("window.TOC_PAGES = {};\n", encoding="utf-8")
    first = REPORT / "_pass1.pdf"
    render(first)
    pages = pages_text(first)
    # the table of contents page is the one holding "Sommaire"; search headings after it
    toc_page = next(i for i, p in enumerate(pages) if "Sommaire" in p)
    result: dict[str, int] = {}
    start = toc_page + 1
    for hid, text in headings():
        key = norm(text)[:22]
        for i in range(start, len(pages)):
            if any(norm(line).startswith(key) for line in pages[i].splitlines()):
                result[hid] = i + 1
                start = i
                break
        else:
            print("not found:", hid, text)
    TOC_JS.write_text("window.TOC_PAGES = " + json.dumps(result, ensure_ascii=False) + ";\n", encoding="utf-8")
    render(OUT)
    first.unlink()
    final = pages_text(OUT)
    print(f"wrote {OUT} ({len(final) - 1} pages, {len(result)} headings in the contents)")


if __name__ == "__main__":
    main()
