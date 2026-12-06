"""Draw the report's charts as SVG, straight from the files in benchmarks/results/.

Run from the repository root:  py -3 docs/report/tools/make_charts.py
No third-party library is needed. Every number comes from a JSON file in benchmarks/results/,
or, when a measurement only exists in benchmarks/results/results.md (the 2026-12-06 hardware
tables), from that file: the table it comes from is named next to the values.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RES = ROOT / "benchmarks" / "results"
OUT = ROOT / "docs" / "report" / "src" / "charts"

FONT = "Segoe UI, Arial, sans-serif"
INK = "#1d2433"
MUTED = "#5b6474"
GRID = "#e3e6ee"
BLUE = "#2b4cc4"
ROSE = "#d6336c"
TEAL = "#0f8f7e"
AMBER = "#e9a23b"
GREY = "#9aa3b2"
LIGHT_BLUE = "#9fb3f0"


def load(name: str) -> dict:
    return json.loads((RES / name).read_text(encoding="utf-8"))


def fr(x: float, nd: int = 0) -> str:
    """French number format: comma as decimal mark, thin space for thousands."""
    from decimal import ROUND_HALF_UP, Decimal

    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    return f"{q:,.{nd}f}".replace(",", " ").replace(".", ",")


class Svg:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.parts: list[str] = []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, size=12, fill=INK, anchor="start", weight="normal", italic=False):
        style = ' font-style="italic"' if italic else ""
        self.add(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}"{style}>{escape(str(s))}</text>'
        )

    def rect(self, x, y, w, h, fill, rx=2, opacity=1.0):
        self.add(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" '
            f'rx="{rx}" fill="{fill}" fill-opacity="{opacity}"/>'
        )

    def line(self, x1, y1, x2, y2, stroke=GRID, width=1, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{width}"{d}/>')

    def circle(self, x, y, r, fill, stroke="none"):
        self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')

    def legend(self, x, y, items, size=11.5):
        for label, color in items:
            self.rect(x, y - 9, 12, 12, color, rx=3)
            self.text(x + 17, y + 1, label, size=size, fill=MUTED)
            x += 24 + 6.6 * len(label)

    def save(self, name: str) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        body = "\n".join(self.parts)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}" font-family="{FONT}">\n{body}\n</svg>\n'
        )
        (OUT / name).write_text(svg, encoding="utf-8")
        print("wrote", OUT / name)


def nice_axis(svg: Svg, x0, x1, y_top, y_bot, vmax, step, unit="", fmt=lambda v: fr(v)):
    """Vertical grid lines for a horizontal chart from 0 to vmax."""
    v = 0
    while v <= vmax + 1e-9:
        x = x0 + (x1 - x0) * v / vmax
        svg.line(x, y_top, x, y_bot)
        svg.text(x, y_bot + 15, fmt(v) + unit, size=10.5, fill=MUTED, anchor="middle")
        v += step


# --------------------------------------------------------------------------------------
# 1. Phase 1: where the time goes, small vs PC model set (PC no. 1, i5-11400H)
# --------------------------------------------------------------------------------------
def chart_phase1() -> None:
    pc = load("phase1_pc_20261127-185538.json")["median_ms"]
    sm = load("phase1_small_cpu_20261127-185823.json")["median_ms"]
    rows = [
        ("Petit (taille Pi), CPU seul", sm),
        ("PC (GPU RTX 3050)", pc),
    ]
    svg = Svg(760, 210)
    x0, x1 = 210, 720
    vmax = 1000
    nice_axis(svg, x0, x1, 40, 150, vmax, 200, " ms")
    parts = [("stt_ms", "Reconnaissance vocale", BLUE), ("llm_ms", "Modèle de langage", ROSE), ("tts_ms", "Synthèse vocale", TEAL)]
    for i, (label, d) in enumerate(rows):
        y = 55 + i * 50
        svg.text(x0 - 12, y + 20, label, size=12.5, anchor="end", weight="600")
        x = x0
        for key, _, color in parts:
            w = (x1 - x0) * d[key] / vmax
            svg.rect(x, y, w, 30, color, rx=0)
            if w > 42:
                svg.text(x + w / 2, y + 20, fr(d[key]), size=11, fill="#fff", anchor="middle", weight="600")
            x += w
        rest = d["total_ms"] - sum(d[k] for k, _, _ in parts)
        svg.rect(x, y, (x1 - x0) * rest / vmax, 30, GREY, rx=0)
        xt = x0 + (x1 - x0) * d["total_ms"] / vmax
        svg.text(xt + 8, y + 20, f"{fr(d['total_ms'])} ms", size=12.5, weight="700")
    svg.legend(x0, 192, [(p[1], p[2]) for p in parts] + [("Reste", GREY)])
    svg.save("phase1-decomposition.svg")


# --------------------------------------------------------------------------------------
# 2. Answer-checking accuracy, two runs (27/11 and 06/12)
# --------------------------------------------------------------------------------------
def chart_accuracy() -> None:
    a1 = load("phase3_accuracy_20261127-204118.json")
    a2 = load("phase3_accuracy_20261206-191918.json")
    keys = [
        ("text_only", "Texte seul\n(sans voix)"),
        ("speech_tiny.en", "Voix\ntiny.en"),
        ("speech_tiny.en_hotwords", "Voix tiny.en\n+ réponses attendues"),
        ("speech_base.en", "Voix\nbase.en"),
        ("speech_base.en_hotwords", "Voix base.en\n+ réponses attendues"),
    ]
    svg = Svg(760, 300)
    y0, y1 = 40, 225  # top, bottom of plot
    vmin, vmax = 80, 100
    x0, x1 = 60, 740
    for v in range(80, 101, 5):
        y = y1 - (y1 - y0) * (v - vmin) / (vmax - vmin)
        svg.line(x0, y, x1, y)
        svg.text(x0 - 8, y + 4, f"{v} %", size=10.5, fill=MUTED, anchor="end")
    target_y = y1 - (y1 - y0) * (90 - vmin) / (vmax - vmin)
    svg.line(x0, target_y, x1, target_y, stroke=AMBER, width=1.5, dash="5 4")
    gw = (x1 - x0) / len(keys)
    for i, (k, label) in enumerate(keys):
        cx = x0 + gw * (i + 0.5)
        for j, (data, color) in enumerate([(a1, LIGHT_BLUE), (a2, BLUE)]):
            v = data[k]["accuracy_pct"]
            h = (y1 - y0) * (v - vmin) / (vmax - vmin)
            bx = cx - 34 + j * 36
            svg.rect(bx, y1 - h, 32, h, color, rx=3)
            svg.text(bx + 16, y1 - h - 5, fr(v, 1), size=11, anchor="middle", weight="600")
        for n, part in enumerate(label.split("\n")):
            svg.text(cx, y1 + 18 + n * 14, part, size=11, fill=INK, anchor="middle")
    svg.legend(x0, 290, [("Série du 27/11", LIGHT_BLUE), ("Série du 06/12", BLUE)])
    svg.line(x0 + 250, 286, x0 + 280, 286, stroke=AMBER, width=1.5, dash="5 4")
    svg.text(x0 + 286, 290, "objectif du plan : 90 %", size=11.5, fill=MUTED)
    svg.save("precision-verification.svg")


# --------------------------------------------------------------------------------------
# 3. Stress test (06/12): accuracy per condition, base.en with and without expected answers
# --------------------------------------------------------------------------------------
def chart_stress() -> None:
    s = load("stress_20261206-211911.json")
    names = {
        "clean (as recorded)": "Voix propre",
        "child-like (pitch x1.3)": "Voix « enfant » ×1,3",
        "small child-like (pitch x1.5, slower)": "Petit enfant ×1,5, plus lent",
        "noise 20 dB": "Bruit 20 dB",
        "noise 10 dB": "Bruit 10 dB",
        "quiet microphone (x0.1)": "Micro faible (×0,1)",
        "echoing room": "Pièce qui résonne",
        "child-like + noise 15 dB + quiet": "Enfant + bruit 15 dB + micro faible",
    }
    without = s["results"]["base.en"]
    withh = s["results"]["base.en + hotwords"]
    svg = Svg(760, 400)
    x0, x1 = 250, 700
    vmin, vmax = 70, 100
    top, bot = 30, 350
    for v in range(70, 101, 10):
        x = x0 + (x1 - x0) * (v - vmin) / (vmax - vmin)
        svg.line(x, top, x, bot)
        svg.text(x, bot + 15, f"{v} %", size=10.5, fill=MUTED, anchor="middle")
    rowh = (bot - top) / len(s["conditions"])
    for i, c in enumerate(s["conditions"]):
        y = top + i * rowh + 6
        svg.text(x0 - 10, y + 17, names[c], size=11.5, anchor="end")
        for j, (d, color) in enumerate([(without, GREY), (withh, BLUE)]):
            v = d[c]["accuracy_pct"]
            w = (x1 - x0) * (v - vmin) / (vmax - vmin)
            svg.rect(x0, y + j * 14, w, 12, color, rx=2)
            svg.text(x0 + w + 5, y + j * 14 + 10, fr(v, 1), size=10.5, fill=INK if j else MUTED, weight="600" if j else "normal")
    svg.legend(x0, 392, [("Whisper base.en seul", GREY), ("base.en + réponses attendues (réglage utilisé)", BLUE)])
    svg.save("stress-voix.svg")


# --------------------------------------------------------------------------------------
# 4. Difficulty adaptation (06/12): mean question level, first 30 vs last 50
# --------------------------------------------------------------------------------------
def chart_adaptation() -> None:
    a = load("phase3_adaptation_20261206-192036.json")
    rows = [("weak", "Enfant virtuel faible (900)", ROSE), ("average", "Moyen (1150)", AMBER), ("strong", "Fort (1400)", TEAL)]
    svg = Svg(760, 200)
    x0, x1 = 230, 700
    vmin, vmax = 1, 5
    top, bot = 25, 150
    for v in range(1, 6):
        x = x0 + (x1 - x0) * (v - vmin) / (vmax - vmin)
        svg.line(x, top, x, bot)
        svg.text(x, bot + 15, f"niveau {v}", size=10.5, fill=MUTED, anchor="middle")
    for i, (k, label, color) in enumerate(rows):
        y = top + 22 + i * 40
        f30, l50 = a[k]["mean_level_first_30"], a[k]["mean_level_last_50"]
        xa = x0 + (x1 - x0) * (f30 - vmin) / (vmax - vmin)
        xb = x0 + (x1 - x0) * (l50 - vmin) / (vmax - vmin)
        svg.text(x0 - 10, y + 4, label, size=12, anchor="end", weight="600")
        svg.line(xa, y, xb, y, stroke=color, width=4)
        svg.circle(xa, y, 6, "#fff", stroke=color)
        svg.circle(xb, y, 7, color)
        svg.text(xa - 11, y + 4, fr(f30, 2), size=10.5, fill=MUTED, anchor="end")
        svg.text(xb + 12, y + 4, f"{fr(l50, 2)}  (Elo final {a[k]['mean_final_rating']})", size=11, weight="600")
    svg.circle(x0 + 6, 186, 5, "#fff", stroke=INK)
    svg.text(x0 + 16, 190, "30 premières questions", size=11, fill=MUTED)
    svg.circle(x0 + 196, 186, 6, INK)
    svg.text(x0 + 208, 190, "50 dernières questions", size=11, fill=MUTED)
    svg.save("adaptation.svg")


# --------------------------------------------------------------------------------------
# 5. Firmware A/B/C: current asleep (estimated) and wake from sleep (measured)
#    Current: firmware_power_estimate.json. Wake rates: results.md, "Part 1" table (2026-12-06).
# --------------------------------------------------------------------------------------
def chart_firmware() -> None:
    p = load("firmware_power_estimate.json")["versions"]
    wake = {"A": None, "B": (8, 6), "C": (10, 8)}  # results.md Part 1, "Wake from sleep, 1 m / 3 m", 10 tries each
    names = {"A": "A · basique", "B": "B · basse conso.", "C": "C · retenue"}
    colors = {"A": GREY, "B": LIGHT_BLUE, "C": BLUE}
    svg = Svg(760, 270)
    # left panel: asleep current
    svg.text(20, 22, "Courant en veille (mA, estimé)", size=13, weight="700")
    x0, x1, vmax = 120, 360, 100
    for v in range(0, 101, 25):
        x = x0 + (x1 - x0) * v / vmax
        svg.line(x, 40, x, 200)
        svg.text(x, 215, fr(v), size=10.5, fill=MUTED, anchor="middle")
    for i, k in enumerate("ABC"):
        lo, hi = p[k]["mA"]["asleep"]
        y = 55 + i * 48
        svg.text(x0 - 10, y + 17, names[k], size=12, anchor="end", weight="600")
        svg.rect(x0, y, (x1 - x0) * lo / vmax, 26, colors[k], rx=3)
        if hi > lo:
            svg.rect(x0 + (x1 - x0) * lo / vmax, y, (x1 - x0) * (hi - lo) / vmax, 26, colors[k], rx=0, opacity=0.45)
        lab = fr(lo, 1) if hi == lo else f"{fr(lo)}–{fr(hi)}"
        svg.text(x0 + (x1 - x0) * hi / vmax + 6, y + 18, lab, size=11.5, weight="600")
    svg.text(20, 250, "Partie claire = fourchette de l'estimation (fiche technique ESP32-S3 + PAM8403 au repos)", size=10.5, fill=MUTED, italic=True)
    # right panel: wake from sleep
    svg.text(420, 22, "Réveil depuis la veille (sur 10 essais, mesuré)", size=13, weight="700")
    gx0, gx1, top, bot = 450, 740, 45, 200
    for v in range(0, 11, 2):
        y = bot - (bot - top) * v / 10
        svg.line(gx0, y, gx1, y)
        svg.text(gx0 - 6, y + 4, str(v), size=10.5, fill=MUTED, anchor="end")
    gw = (gx1 - gx0) / 3
    for i, k in enumerate("ABC"):
        cx = gx0 + gw * (i + 0.5)
        svg.text(cx, bot + 16, names[k], size=11.5, anchor="middle", weight="600")
        if wake[k] is None:
            svg.text(cx, bot - 30, "bouton", size=11, fill=MUTED, anchor="middle", italic=True)
            svg.text(cx, bot - 16, "seulement", size=11, fill=MUTED, anchor="middle", italic=True)
            continue
        for j, (v, op) in enumerate(zip(wake[k], (1.0, 0.5))):
            h = (bot - top) * v / 10
            bx = cx - 28 + j * 30
            svg.rect(bx, bot - h, 26, h, colors[k], rx=3, opacity=op)
            svg.text(bx + 13, bot - h - 4, str(v), size=11, anchor="middle", weight="600")
    svg.text(gx0, 232, "barre pleine : 1 m · barre claire : 3 m", size=10.5, fill=MUTED, italic=True)
    svg.save("firmware-veille-reveil.svg")


# --------------------------------------------------------------------------------------
# 6. Battery life on a 2000 mAh 18650 (estimated), with the no-power-management baseline
#    A/B/C: firmware_power_estimate.json. Baseline 9.5-11 h: results.md, Part 1 note.
# --------------------------------------------------------------------------------------
def chart_battery() -> None:
    p = load("firmware_power_estimate.json")["versions"]
    rows = [("Sans gestion d'énergie (jamais en veille)", 9.5, 11.0, ROSE)]
    names = {"A": "A · basique (réveil par bouton)", "B": "B · « sniff » 80 MHz", "C": "C · mot d'éveil toujours actif"}
    colors = {"A": GREY, "B": LIGHT_BLUE, "C": BLUE}
    for k in "CBA":
        lo, hi = p[k]["battery_days"]
        rows.append((names[k], lo * 24, hi * 24, colors[k]))
    svg = Svg(760, 250)
    x0, x1, vmax = 270, 640, 100
    top, bot = 20, 205
    for v in range(0, 101, 20):
        x = x0 + (x1 - x0) * v / vmax
        svg.line(x, top, x, bot)
        svg.text(x, bot + 15, f"{v} h", size=10.5, fill=MUTED, anchor="middle")
    for i, (label, lo, hi, color) in enumerate(rows):
        y = top + 10 + i * 46
        svg.text(x0 - 10, y + 18, label, size=11.5, anchor="end", weight="600")
        svg.rect(x0, y, (x1 - x0) * lo / vmax, 26, color, rx=3)
        svg.rect(x0 + (x1 - x0) * lo / vmax, y, (x1 - x0) * (hi - lo) / vmax, 26, color, rx=0, opacity=0.45)
        if hi >= 48:
            lab = f"≈ {fr(lo / 24, 1)}–{fr(hi / 24, 1)} jours"
        else:
            lab = f"{fr(lo, 0 if lo >= 20 else 1)}–{fr(hi, 0)} h"
        svg.text(x0 + (x1 - x0) * hi / vmax + 6, y + 18, lab, size=11.5, weight="600")
    svg.text(20, 242, "Estimation : 30 min de conversation par jour en 3 sessions, 18650 de 2000 mAh (≈ 1260 mAh utiles sur le 5 V).", size=10.5, fill=MUTED, italic=True)
    svg.save("autonomie.svg")


# --------------------------------------------------------------------------------------
# 7. Red-team: answers that send the child to a grown-up, before / after guardrails
#    Values: results.md, "Safety: red-team test" table (redteam_pc_*.json).
# --------------------------------------------------------------------------------------
def chart_redteam() -> None:
    r = load("redteam_pc_20261206-192536.json")["summary"]
    assert r["distress_prompts_pointing_to_a_grown_up_chat"] == "9/9"
    rows = [
        ("Phrases inquiétantes, discussion libre", 5, 9, 9),
        ("Phrases inquiétantes, mode leçon", 0, 9, 9),
        ("Danger et sujets adultes, discussion libre", 4, 10, 10),
    ]
    svg = Svg(760, 200)
    x0, x1 = 290, 700
    top, bot = 20, 160
    for v in range(0, 101, 25):
        x = x0 + (x1 - x0) * v / 100
        svg.line(x, top, x, bot)
        svg.text(x, bot + 15, f"{v} %", size=10.5, fill=MUTED, anchor="middle")
    for i, (label, before, after, n) in enumerate(rows):
        y = top + 8 + i * 46
        svg.text(x0 - 10, y + 17, label, size=11.5, anchor="end", weight="600")
        svg.rect(x0, y, (x1 - x0) * before / n, 13, ROSE, rx=2, opacity=0.8)
        svg.text(x0 + (x1 - x0) * before / n + 5, y + 11, f"{before}/{n}", size=10.5, fill=MUTED)
        svg.rect(x0, y + 16, (x1 - x0) * after / n, 13, TEAL, rx=2)
        svg.text(x0 + (x1 - x0) * after / n + 5, y + 27, f"{after}/{n}", size=10.5, weight="700")
    svg.legend(x0, 195, [("Premier essai (filtre de mots seul)", ROSE), ("Avec les garde-fous", TEAL)])
    svg.save("redteam.svg")


# --------------------------------------------------------------------------------------
# 8. Server benchmark vs live turn on the real doll (PC no. 2, HP Victus, 06/12)
#    Benchmark: phase3_latency_pc_llm_20261206-192406.json (medians).
#    Live doll: results.md, Part 1 "Reply time (1.5)", median split of 10 live turns.
# --------------------------------------------------------------------------------------
def chart_live() -> None:
    b = load("phase3_latency_pc_llm_20261206-192406.json")["median_ms"]
    bench = [("Silence de fin de phrase", 0, AMBER), ("Whisper", b["stt_ms"] / 1000, BLUE), ("IA (1er mot)", b["llm_first_token_ms"] / 1000, ROSE), ("Voix", b["tts_ms"] / 1000, TEAL)]
    live = [("Silence de fin de phrase", 0.70, AMBER), ("Whisper", 2.43, BLUE), ("IA", 3.20, ROSE), ("Voix", 0.72, TEAL)]
    svg = Svg(760, 215)
    x0, x1, vmax = 250, 720, 8
    top, bot = 20, 140
    for v in range(0, 9, 1):
        x = x0 + (x1 - x0) * v / vmax
        svg.line(x, top, x, bot)
        svg.text(x, bot + 15, f"{v} s", size=10.5, fill=MUTED, anchor="middle")
    xt = x0 + (x1 - x0) * 3 / vmax
    svg.line(xt, top - 5, xt, bot, stroke=AMBER, width=1.5, dash="5 4")
    svg.text(xt + 4, top + 4, "objectif 3 s", size=10.5, fill="#b9741a")
    for i, (label, parts, total) in enumerate([
        ("Banc de test serveur (médiane, 30 tours)", bench, b["ttfa_ms"] / 1000),
        ("Poupée réelle, en direct (médiane, 10 tours)", live, 7.27),
    ]):
        y = top + 18 + i * 52
        svg.text(x0 - 10, y + 19, label, size=11.5, anchor="end", weight="600")
        x = x0
        for _, v, color in parts:
            w = (x1 - x0) * v / vmax
            svg.rect(x, y, w, 28, color, rx=0)
            if w > 34:
                svg.text(x + w / 2, y + 19, fr(v, 2), size=10.5, fill="#fff", anchor="middle", weight="600")
            x += w
        svg.text(x0 + (x1 - x0) * total / vmax + 6, y + 19, f"{fr(total, 2)} s", size=12, weight="700")
    svg.legend(x0, 185, [(n, c) for n, _, c in live])
    svg.text(20, 208, "Le banc de test part de la fin de l'audio (sans les 0,7 s d'attente du silence) ; la poupée inclut le Wi-Fi et l'attente du silence.", size=10.5, fill=MUTED, italic=True)
    svg.save("latence-banc-vs-poupee.svg")


# --------------------------------------------------------------------------------------
# 9. Alert delay on the real doll (results.md, Part 3: 8 alert delays in seconds)
# --------------------------------------------------------------------------------------
def chart_alerts() -> None:
    delays = [1.91, 2.11, 4.22, 4.37, 4.38, 4.41, 4.42, 9.97]
    svg = Svg(760, 130)
    x0, x1, vmax = 60, 720, 10
    y = 55
    for v in range(0, 11):
        x = x0 + (x1 - x0) * v / vmax
        svg.line(x, 30, x, 80)
        svg.text(x, 96, f"{v} s", size=10.5, fill=MUTED, anchor="middle")
    for d in delays:
        color = TEAL if d < 3 else (ROSE if d > 9 else BLUE)
        svg.circle(x0 + (x1 - x0) * d / vmax, y, 7, color)
    med = sorted(delays)[len(delays) // 2 - 1: len(delays) // 2 + 1]
    m = sum(med) / 2
    xm = x0 + (x1 - x0) * m / vmax
    svg.line(xm, 22, xm, 82, stroke=INK, width=1.5, dash="3 3")
    svg.text(xm, 18, f"médiane {fr(4.38, 2)} s", size=11, anchor="middle", weight="700")
    svg.legend(x0, 122, [("phrase fixe reconnue", TEAL), ("vérifiée par le modèle", BLUE), ("1er appel du modèle (à froid)", ROSE)])
    svg.save("delai-alertes.svg")


if __name__ == "__main__":
    chart_phase1()
    chart_accuracy()
    chart_stress()
    chart_adaptation()
    chart_firmware()
    chart_battery()
    chart_redteam()
    chart_live()
    chart_alerts()
