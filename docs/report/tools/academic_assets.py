"""Make the academic edition's copies of the charts and diagrams.

Run from the repository root, after make_charts.py and make_diagrams.py:
    py -3 docs/report/tools/academic_assets.py

The charts and diagrams are drawn once (same numbers, same drawings). This script copies them to
src/academic/ with a quieter palette (navy, burgundy, dark green, ochre, greys) and a serif font,
so the academic edition looks like one piece. Nothing in the drawings or the numbers changes.
"""

from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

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


def main() -> None:
    for kind in ("charts", "diagrams"):
        out = SRC / "academic" / kind
        out.mkdir(parents=True, exist_ok=True)
        n = 0
        for svg in sorted((SRC / kind).glob("*.svg")):
            (out / svg.name).write_text(convert(svg.read_text(encoding="utf-8")), encoding="utf-8")
            n += 1
        print(f"{kind}: {n} files -> {out}")


if __name__ == "__main__":
    main()
