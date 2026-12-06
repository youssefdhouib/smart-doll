"""Build the academic edition of the report from docs/report/src/rapport-academique.html.

Run from the repository root:  py -3 docs/report/tools/build_pdf_academique.py [--lang fr|en]
(French by default; --lang en builds the English edition from src/report-academic-en.html.)
Needs Google Chrome (or Microsoft Edge) and pdftotext (Poppler, shipped with Git for Windows).

1. Copy the charts and diagrams into src/academic/ with the academic palette (academic_assets.py).
2. First rendering: academic.js puts an invisible "@@id@@" marker on every chapter, section,
   figure and table; pdftotext tells on which page each marker landed.
3. The page numbers are written to src/academic-pages.js and the PDF is rendered again, without
   markers, with the table of contents and the lists of figures and tables filled in.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import academic_assets  # noqa: E402
from build_pdf import browser, pages_text  # noqa: E402

REPORT = Path(__file__).resolve().parents[1]
SRC = REPORT / "src"
EDITIONS = {
    "fr": (SRC / "rapport-academique.html", SRC / "academic-pages.js", REPORT / "Rapport-Smart-Doll-TD1-academique.pdf"),
    "en": (SRC / "report-academic-en.html", SRC / "academic-pages-en.js", REPORT / "Smart-Doll-Report-TD1-academic-EN.pdf"),
}
PAGE, PAGES_JS, OUT = EDITIONS["fr"]


def render(target: Path) -> None:
    cmd = [
        browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
        "--allow-file-access-from-files", "--virtual-time-budget=5000",
        f"--print-to-pdf={target}", PAGE.resolve().as_uri(),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def write_pages(pages: dict[str, int], pass1: bool) -> None:
    PAGES_JS.write_text(
        "window.ACAD_PASS1 = " + ("true" if pass1 else "false") + ";\n"
        "window.TOC_PAGES = " + json.dumps(pages, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )


def main() -> None:
    global PAGE, PAGES_JS, OUT
    lang = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else "fr"
    PAGE, PAGES_JS, OUT = EDITIONS[lang]
    academic_assets.main()
    first = REPORT / f"_pass1-academique-{lang}.pdf"
    write_pages({}, pass1=True)
    render(first)
    pass1_pages = pages_text(first)
    found: dict[str, int] = {}
    for i, text in enumerate(pass1_pages):
        for m in re.finditer(r"@@([A-Za-z0-9_-]+)@@", text):
            found.setdefault(m.group(1), i + 1)
    ids = re.findall(r'<(?:h2|h3)[^>]*\sid="([^"]+)"|<(?:figure|table)[^>]*\sid="([^"]+)"', PAGE.read_text(encoding="utf-8"))
    wanted = {a or b for a, b in ids}
    missing = sorted(wanted - set(found) - {"s-pcs"})
    if missing:
        print("markers not found:", ", ".join(missing))
    write_pages(found, pass1=False)
    render(OUT)
    first.unlink()
    final = pages_text(OUT)
    n1, n2 = len(pass1_pages) - 1, len(final) - 1
    note = "" if n1 == n2 else f" (first pass had {n1} pages: check the page numbers)"
    print(f"wrote {OUT} ({n2} pages, {len(found)} entries numbered){note}")


if __name__ == "__main__":
    main()
