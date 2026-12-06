"""Make the academic edition's copies of the charts and diagrams.

Run from the repository root, after make_charts.py and make_diagrams.py:
    py -3 docs/report/tools/academic_assets.py

The charts and diagrams are drawn once (same numbers, same drawings). This script copies them to
src/academic/ with a quieter palette (navy, burgundy, dark green, ochre, greys) and a serif font,
so the academic edition looks like one piece. Nothing in the drawings or the numbers changes.

For the English edition, the same copies go to src/academic-en/ with every French label replaced
by its English text from academic_labels_en.json (exact text between > and <).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
LABELS_EN = Path(__file__).resolve().parent / "academic_labels_en.json"

FONT_OLD = "Segoe UI, Arial, sans-serif"
FONT_NEW = "Palatino Linotype, Book Antiqua, Palatino, serif"

# lower-case hex colours, old -> new
PALETTE = {
    "#1d2433": "#141414",  # ink
    "#5b6474": "#4a4f57",  # muted text
    "#2b4cc4": "#1f3a5f",  # blue -> navy
    "#9fb3f0": "#9fb1c8",  # light blue -> light navy
    "#d6336c": "#8c2d2d",  # rose -> burgundy
    "#0f8f7e": "#2f6b4f",  # teal -> dark green
    "#e9a23b": "#b5832f",  # amber -> ochre
    "#d98e1f": "#a8762a",  # dark amber -> dark ochre
    "#b9741a": "#7d5620",
    "#c0392b": "#8c2d2d",
    "#eef2fd": "#eef1f5",  # soft fills
    "#fdeef3": "#f5eeee",
    "#e7f5f2": "#edf3ef",
    "#fdf3e3": "#f6f1e7",
    "#fde9e9": "#f5eaea",
}


def convert(text: str) -> str:
    text = text.replace(FONT_OLD, FONT_NEW)
    low = text
    for old, new in PALETTE.items():
        low = low.replace(old, new).replace(old.upper(), new)
    return low


def english_numbers(m: re.Match) -> str:
    t = m.group(0)
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)  # 93,8 -> 93.8
    t = re.sub(r"(\d)[ \u202f\u00a0](\d{3})(?!\d)", r"\1,\2", t)  # 1 000 -> 1,000
    t = re.sub(r"(\d)[ \u202f\u00a0]%", r"\1%", t)  # 70 % -> 70%
    return t


def to_english(text: str, labels: dict[str, str]) -> str:
    for fr, en in labels.items():
        text = text.replace(f">{fr}<", f">{en}<")
    return re.sub(r">[^<>]*<", english_numbers, text)


def main() -> None:
    labels = json.loads(LABELS_EN.read_text(encoding="utf-8")) if LABELS_EN.exists() else None
    for kind in ("charts", "diagrams"):
        out = SRC / "academic" / kind
        out_en = SRC / "academic-en" / kind
        out.mkdir(parents=True, exist_ok=True)
        if labels is not None:
            out_en.mkdir(parents=True, exist_ok=True)
        n = 0
        for svg in sorted((SRC / kind).glob("*.svg")):
            text = convert(svg.read_text(encoding="utf-8"))
            (out / svg.name).write_text(text, encoding="utf-8")
            if labels is not None:
                (out_en / svg.name).write_text(to_english(text, labels), encoding="utf-8")
            n += 1
        print(f"{kind}: {n} files -> {out}" + (f" and {out_en}" if labels is not None else ""))


if __name__ == "__main__":
    main()
