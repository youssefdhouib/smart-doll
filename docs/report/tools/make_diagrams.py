"""Draw the report's diagrams as SVG (architecture, wiring, states, flows).

Run from the repository root:  py -3 docs/report/tools/make_diagrams.py
The content follows docs/architecture.md, docs/protocol.md, docs/wiring-esp32s3.md,
firmware/include/config.h, firmware/main/app_fsm.h and docs/privacy-and-consent.md.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "diagrams"
FONT = "Segoe UI, Arial, sans-serif"
INK = "#1d2433"
MUTED = "#5b6474"
LINE = "#8a93a6"

STYLES = {
    "doll": ("#fdeef3", "#d6336c"),
    "pc": ("#eef2fd", "#2b4cc4"),
    "app": ("#e7f5f2", "#0f8f7e"),
    "grey": ("#f4f5f8", "#b8bfcc"),
    "amber": ("#fdf3e3", "#d98e1f"),
    "white": ("#ffffff", "#b8bfcc"),
    "red": ("#fde9e9", "#c0392b"),
}


class D:
    def __init__(self, w, h):
        self.w, self.h, self.p = w, h, []

    def box(self, x, y, w, h, kind="grey", title=None, lines=(), rx=10, size=12.5, sub=11, align="middle", dash=False, title_color=None):
        fill, stroke = STYLES[kind]
        d = ' stroke-dasharray="6 4"' if dash else ""
        self.p.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"{d}/>')
        cx = x + w / 2 if align == "middle" else x + 12
        n = (1 if title else 0) + len(lines)
        lh = sub + 4
        total = (size + 4 if title else 0) + lh * len(lines)
        ty = y + h / 2 - total / 2 + size
        if title:
            self.text(cx, ty, title, size=size, weight="700", anchor=align if align != "middle" else "middle", fill=title_color or INK)
            ty += size / 2 + lh - 2
        for ln in lines:
            self.text(cx, ty, ln, size=sub, fill=MUTED, anchor="middle" if align == "middle" else "start")
            ty += lh
        return (x, y, w, h)

    def text(self, x, y, s, size=12, fill=INK, anchor="middle", weight="normal", italic=False):
        it = ' font-style="italic"' if italic else ""
        self.p.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}"{it}>{escape(s)}</text>')

    def arrow(self, pts, color=LINE, width=1.7, both=False, dash=False, label=None, lpos=None, lsize=10.5, lcolor=None):
        path = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        m = "url(#a)" if color == LINE else f"url(#a{color[1:]})"
        start = f' marker-start="{m}"' if both else ""
        d = ' stroke-dasharray="5 4"' if dash else ""
        self.p.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" marker-end="{m}"{start}{d}/>')
        self._colors.add(color)
        if label:
            lx, ly = lpos if lpos else ((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2 - 6)
            for i, part in enumerate(label.split("\n")):
                self.text(lx, ly + i * (lsize + 3), part, size=lsize, fill=lcolor or MUTED)

    def raw(self, s):
        self.p.append(s)

    _colors: set

    def save(self, name):
        OUT.mkdir(parents=True, exist_ok=True)
        defs = []
        for c in sorted(self._colors | {LINE}):
            mid = "a" if c == LINE else "a" + c[1:]
            defs.append(
                f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            )
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" font-family="{FONT}">'
            f'<defs>{"".join(defs)}</defs>\n' + "\n".join(self.p) + "\n</svg>\n"
        )
        (OUT / name).write_text(svg, encoding="utf-8")
        print("wrote", OUT / name)


def new(w, h):
    d = D(w, h)
    d._colors = set()
    return d


# ---------------------------------------------------------------------------- 1. System
def system():
    d = new(900, 430)
    d.box(15, 15, 870, 400, "white", rx=16, dash=True)
    d.text(35, 40, "Maison · réseau Wi-Fi local (WPA2) · aucune connexion à internet", size=12, fill=MUTED, anchor="start", weight="600")
    # doll
    d.box(40, 70, 220, 300, "doll", rx=14)
    d.text(150, 98, "Poupée", size=15, weight="700")
    d.text(150, 116, "ESP32-S3 N16R8", size=11.5, fill=MUTED)
    for i, (t, s) in enumerate([("Micro INMP441", "I2S, 16 kHz"), ("Mot d'éveil « Hey Jarvis »", "TinyML sur la puce"), ("Haut-parleur", "PDM → filtre RC → PAM8403"), ("Veille, Wi-Fi coupé", "LED d'état, batterie")]):
        d.box(58, 134 + i * 57, 184, 47, "white", title=t, lines=(s,), size=11.5, sub=10.5)
    # pc
    d.box(330, 70, 280, 300, "pc", rx=14)
    d.text(470, 98, "PC = nœud fog (serveur Python)", size=15, weight="700")
    d.text(470, 116, "FastAPI · tout tourne en local", size=11.5, fill=MUTED)
    items = [("Whisper", "parole → texte"), ("Tuteur", "vérifie en code, Elo"), ("Qwen 2.5", "phrases courtes"), ("Piper", "texte → voix"), ("Garde-fous", "alertes parent"), ("SQLite", "résultats, réglages")]
    for i, (t, s) in enumerate(items):
        cx = 348 + (i % 2) * 127
        cy = 134 + (i // 2) * 76
        d.box(cx, cy, 117, 64, "white", title=t, lines=(s,), size=11.5, sub=10.5)
    # phone
    d.box(680, 70, 185, 300, "app", rx=14)
    d.text(772, 98, "Téléphone du parent", size=15, weight="700")
    d.text(772, 116, "application web (navigateur)", size=11.5, fill=MUTED)
    for i, (t, s) in enumerate([("Accueil", "état de la poupée"), ("Progrès", "par matière"), ("Alertes", "mots + voix, 30 j"), ("Réglages", "matières, limite")]):
        d.box(697, 134 + i * 57, 151, 47, "white", title=t, lines=(s,), size=11.5, sub=10.5)
    d.arrow([(262, 200), (328, 200)], color="#d6336c", both=True)
    d.text(295, 178, "WebSocket", size=10.5, fill="#d6336c", weight="700")
    d.text(295, 222, "audio 16 kHz", size=10, fill=MUTED)
    d.text(295, 235, "jeton doll", size=10, fill=MUTED)
    d.arrow([(612, 200), (678, 200)], color="#0f8f7e", both=True)
    d.text(645, 178, "HTTP", size=10.5, fill="#0f8f7e", weight="700")
    d.text(645, 222, "API /api/v1", size=10, fill=MUTED)
    d.text(645, 235, "jeton par tél.", size=10, fill=MUTED)
    d.text(450, 400, "Personne A : poupée · Personne B : serveur et IA · Personne C : application parent, contenu, rapport", size=11, fill=MUTED)
    d.save("architecture-systeme.svg")


# ---------------------------------------------------------------------------- 2. One turn
def sequence():
    d = new(900, 620)
    cols = {"doll": 120, "ws": 360, "core": 560, "eng": 780}
    heads = [("doll", "Poupée (ESP32-S3)", "doll"), ("ws", "api/ws.py", "pc"), ("core", "Conversation + tuteur", "pc"), ("eng", "Whisper · Qwen · Piper", "pc")]
    for k, t, kind in heads:
        d.box(cols[k] - 90, 12, 180, 38, kind, title=t, size=12)
        d.raw(f'<line x1="{cols[k]}" y1="50" x2="{cols[k]}" y2="600" stroke="#c5cad6" stroke-width="1.4" stroke-dasharray="4 4"/>')

    def msg(y, a, b, label, color=LINE, dash=False):
        x1, x2 = cols[a], cols[b]
        off = 4 if x2 > x1 else -4
        d.arrow([(x1 + off, y), (x2 - off, y)], color=color, dash=dash)
        d.text((x1 + x2) / 2, y - 6, label, size=10.8, fill=INK if not dash else MUTED)

    def note(y, col, label, kind="amber", w=210):
        d.box(cols[col] - w / 2, y - 14, w, 26, kind, title=None, rx=6)
        d.text(cols[col], y + 4, label, size=10.5, fill=INK)

    note(73, "doll", "« Hey Jarvis » entendu → Wi-Fi", w=200)
    msg(105, "doll", "ws", '{"type":"start"}', color="#d6336c")
    msg(129, "ws", "core", "nouvelle visite")
    msg(156, "core", "ws", "salutation (« parler ou jouer ? »)", dash=True)
    msg(183, "ws", "doll", "reply_start · audio en trames de 64 ms · reply_end", color="#2b4cc4")
    note(217, "doll", "joue la voix, micro coupé", w=200)
    msg(253, "doll", "ws", "audio du micro, trames de 20 ms (640 octets)", color="#d6336c")
    note(282, "doll", "fin de phrase : 1,2 s de silence", w=210)
    msg(311, "doll", "ws", '{"type":"end"}', color="#d6336c")
    msg(336, "ws", "doll", '{"type":"thinking"}', color="#2b4cc4")
    msg(360, "ws", "core", "audio de la question")
    msg(385, "core", "eng", "1. Whisper : audio → texte")
    note(401, "core", "2. garde-fous → intention → vérif. en code", w=260)
    msg(434, "core", "eng", "3. Qwen : une phrase (mots en flux)")
    msg(461, "core", "eng", "4. Piper : chaque phrase finie → audio")
    msg(492, "ws", "doll", "reply_start · 1re phrase jouée pendant que la suivante s'écrit · reply_end", color="#2b4cc4")
    note(528, "doll", "« au revoir » ou 3 silences", w=200)
    msg(560, "ws", "doll", '{"type":"idle"} → la poupée se met en veille', color="#2b4cc4")
    d.text(450, 610, "Ping WebSocket toutes les 20 s : une poupée débranchée apparaît « hors ligne » en ~40 s. Une seule poupée connectée à la fois (code 4000).", size=10.5, fill=MUTED)
    d.save("sequence-tour.svg")


# ---------------------------------------------------------------------------- 3. Wiring
def wiring():
    d = new(900, 470)
    d.box(330, 90, 220, 300, "doll", rx=12)
    d.text(440, 118, "ESP32-S3-DevKitC-1", size=14, weight="700")
    d.text(440, 135, "N16R8 · 16 Mo flash · 8 Mo PSRAM", size=10.5, fill=MUTED)
    left_pins = [(170, "GPIO 42 · SCK"), (195, "GPIO 40 · WS"), (220, "GPIO 41 · SD"), (245, "3V3 / GND"), (330, "GPIO 1 · ADC")]
    right_pins = [(170, "GPIO 6 · PDM"), (240, "GPIO 16 · LED verte"), (265, "GPIO 15 · LED jaune"), (290, "GPIO 17 · LED rouge"), (330, "GPIO 48 · LED RGB")]
    for y, t in left_pins:
        d.text(342, y + 4, t, size=10.5, anchor="start")
    for y, t in right_pins:
        d.text(538, y + 4, t, size=10.5, anchor="end")
    d.text(440, 372, "USB-C : 5 V (alimentation + journal série)", size=10.5, fill=MUTED)
    # mic
    d.box(40, 150, 170, 115, "grey", title="Micro INMP441", lines=("I2S_NUM_1 · 3,3 V", "L/R → GND (canal gauche)"), size=12.5)
    for y in (170, 195, 220, 245):
        d.arrow([(210, y), (330, y)], color="#d6336c" if y < 245 else LINE, both=(y == 245))
    # battery
    d.box(40, 300, 170, 70, "grey", title="Pont diviseur 2 × 100 kΩ", lines=("tension batterie (prévu)",), size=11.5)
    d.arrow([(210, 330), (330, 330)])
    # speaker chain
    d.box(600, 140, 110, 60, "white", title="Filtre RC", lines=("1 kΩ + 10 nF", "fc ≈ 15,9 kHz"), size=11.5, sub=10)
    d.arrow([(550, 170), (600, 170)], color="#2b4cc4")
    d.box(740, 125, 140, 90, "amber", title="Ampli PAM8403", lines=("classe D, 5 V", "≈ 10 mA au repos", "sortie L+ / L−"), size=12, sub=10.5)
    d.arrow([(710, 170), (740, 170)], color="#2b4cc4")
    d.box(760, 30, 100, 55, "white", title="Haut-parleur", lines=("d'une ancienne poupée",), size=11, sub=9.5)
    d.arrow([(810, 125), (810, 87)], color="#2b4cc4")
    # leds
    for i, (c, lbl) in enumerate([("#2fa84f", "écoute / prête"), ("#e3b505", "réflexion / connexion"), ("#d63031", "parole / erreur")]):
        y = 240 + i * 25
        d.raw(f'<line x1="550" y1="{y}" x2="640" y2="{y}" stroke="{LINE}" stroke-width="1.5"/>')
        d.raw(f'<rect x="640" y="{y-5}" width="26" height="10" rx="2" fill="#fff" stroke="{LINE}"/>')
        d.text(653, y - 8, "220 Ω" if i == 0 else "", size=9, fill=MUTED)
        d.raw(f'<circle cx="684" cy="{y}" r="7" fill="{c}"/>')
        d.text(698, y + 4, lbl, size=10.5, anchor="start", fill=MUTED)
    d.raw(f'<line x1="550" y1="330" x2="640" y2="330" stroke="{LINE}" stroke-width="1.5"/>')
    d.text(648, 334, "LED intégrée : état détaillé (couleurs)", size=10.5, anchor="start", fill=MUTED)
    d.box(40, 405, 840, 50, "grey", rx=8)
    d.text(460, 425, "Broches à éviter sur le N16R8 : GPIO 26–37 (flash et PSRAM), 19–20 (USB), 43–44 (console série), 0, 3, 45, 46 (démarrage).", size=10.8)
    d.text(460, 443, "Ne jamais relier L− du PAM8403 à la masse (sorties en pont). Option prévue : DAC PCM5102 en I2S (non utilisé).", size=10.8, fill=MUTED)
    d.save("cablage.svg")


# ---------------------------------------------------------------------------- 4. Firmware states
def states():
    d = new(900, 400)
    S = {
        "SLEEPING": (40, 160, "Veille", "Wi-Fi coupé · mot d'éveil actif", "grey"),
        "CONNECTING": (200, 50, "Connexion", "Wi-Fi, /health, WebSocket", "amber"),
        "WAIT_GREETING": (470, 50, "Salutation", "envoie start, attend la voix", "pc"),
        "SPEAKING": (680, 160, "Parle", "joue l'audio (LED verte)", "app"),
        "STREAMING": (470, 270, "Écoute", "envoie le micro (LED rouge)", "doll"),
        "THINKING": (200, 270, "Réfléchit", "le serveur prépare (violet)", "pc"),
    }
    W, H = 180, 64
    for k, (x, y, t, s, kind) in S.items():
        d.box(x, y, W, H, kind, title=t, lines=(s, k), size=13, sub=10)
    c = lambda k, side: {
        "l": (S[k][0], S[k][1] + H / 2), "r": (S[k][0] + W, S[k][1] + H / 2),
        "t": (S[k][0] + W / 2, S[k][1]), "b": (S[k][0] + W / 2, S[k][1] + H),
    }[side]
    d.arrow([c("SLEEPING", "t"), (130, 82), c("CONNECTING", "l")], label="« Hey Jarvis »", lpos=(118, 72), lcolor=INK)
    d.arrow([c("CONNECTING", "r"), c("WAIT_GREETING", "l")], label="connecté", lpos=(425, 75))
    d.arrow([c("WAIT_GREETING", "r"), (770, 82), c("SPEAKING", "t")], label="reply_start", lpos=(745, 72))
    d.arrow([c("SPEAKING", "b"), (770, 302), c("STREAMING", "r")], label="reply_end", lpos=(752, 326))
    d.arrow([c("STREAMING", "l"), c("THINKING", "r")], label="fin de phrase", lpos=(425, 295))
    d.arrow([(290, 270), (290, 230), (690, 230), (690, 224)], label="reply_start (réponse en flux)", lpos=(490, 222))
    d.arrow([c("THINKING", "l"), (130, 302), c("SLEEPING", "b")], label="idle (au revoir,\n3 silences)", lpos=(160, 345), dash=True)
    d.text(450, 375, "Sans conversation pendant 60 s → veille. Code 4000 (autre connexion) → PARKED_REPLACED, réveil par « Hey Jarvis ».", size=10.8, fill=MUTED)
    d.text(450, 392, "Une coupure Wi-Fi ramène à « Connexion » ; la leçon en cours est gardée par le serveur.", size=10.8, fill=MUTED)
    d.save("etats-firmware.svg")


# ---------------------------------------------------------------------------- 5. Server structure
def server():
    d = new(900, 400)
    d.box(250, 95, 400, 210, "pc", rx=18)
    d.text(450, 120, "Le centre : la logique (Python pur)", size=13.5, weight="700")
    d.box(275, 135, 165, 70, "white", title="core/", lines=("tour de conversation,", "audio, phrases, fin de parole"), size=12.5, sub=10)
    d.box(460, 135, 165, 70, "white", title="tutor/", lines=("vérification, Elo, questions,", "garde-fous, alertes"), size=12.5, sub=10)
    d.box(275, 220, 165, 65, "white", title="parent/", lines=("fonctions de l'appli parent,", "appairage"), size=12.5, sub=10)
    d.box(460, 220, 165, 65, "white", title="core/interfaces.py", lines=("contrats : STT, LLM, TTS", "(les « ports »)"), size=12, sub=10)
    # left adapters
    d.box(30, 70, 175, 70, "doll", title="api/ws.py", lines=("WebSocket de la poupée",), size=12.5)
    d.box(30, 165, 175, 70, "app", title="api/parent.py", lines=("HTTP /api/v1 (jeton parent)",), size=12.5)
    d.box(30, 260, 175, 70, "app", title="web/", lines=("appli parent (HTML/JS)",), size=12.5)
    for y in (105, 200, 295):
        d.arrow([(205, y), (250, y if y != 295 else 280)])
    # right adapters
    d.box(695, 70, 175, 70, "grey", title="engines/", lines=("faster-whisper, Ollama (Qwen),", "Piper"), size=12.5, sub=10)
    d.box(695, 165, 175, 70, "grey", title="storage/", lines=("SQLite : questions, résultats,", "réglages, alertes"), size=12.5, sub=10)
    d.box(695, 260, 175, 70, "grey", title="main.py · config.py", lines=("seul endroit qui choisit", "les moteurs (profil .env)"), size=12, sub=10)
    d.arrow([(695, 105), (650, 150)])
    d.arrow([(695, 200), (650, 200)])
    d.arrow([(695, 295), (650, 260)], dash=True)
    d.text(450, 345, "Règle : le centre n'importe jamais FastAPI ni une bibliothèque de modèle.", size=11.5, weight="600")
    d.text(450, 364, "Changer de modèles (profil petit ou PC) = un réglage. Les tests unitaires remplacent les moteurs par des faux : la logique se teste en millisecondes.", size=10.8, fill=MUTED)
    d.text(450, 50, "Architecture « ports et adaptateurs » (hexagonale), version légère", size=12, fill=MUTED, weight="600")
    d.save("architecture-serveur.svg")


# ---------------------------------------------------------------------------- 6. Tutor pipeline
def tutor():
    d = new(900, 520)
    x = 30
    steps = [
        ("Son assez fort ?", "100 ms les plus forts ≥ 600", "grey"),
        ("Whisper", "orienté vers les réponses attendues", "pc"),
        ("Garde-fous", "phrases fixes, puis Qwen étiquette (≥ 5 mots)", "red"),
        ("Intention", "répéter, indice, passer, matière, au revoir…", "amber"),
        ("Vérification en code", "nombres, homophones, mots proches", "pc"),
    ]
    y = 30
    for i, (t, s, k) in enumerate(steps):
        d.box(x + 120, y + i * 78, 300, 56, k, title=t, lines=(s,), size=12.5, sub=10.5)
        if i:
            d.arrow([(x + 270, y + i * 78 - 22), (x + 270, y + i * 78)])
    d.text(x + 60, y + 34, "phrase", size=11, fill=MUTED)
    d.text(x + 60, y + 48, "de l'enfant", size=11, fill=MUTED)
    d.arrow([(x + 90, y + 28), (x + 120, y + 28)])
    # side exits
    exits = [
        (0, "« Prends ton temps. Je t'écoute. »", "rien n'est compté", "grey"),
        (2, "Réponse fixe et gentille → « parle à un adulte »", "alerte au parent (mots + voix, 30 jours) ; le jeu s'arrête", "red"),
        (3, "Réponse prévue (répéter, indice, autre matière…)", "la question passée n'est pas notée", "amber"),
    ]
    for i, t, s, k in exits:
        yy = y + i * 78
        d.arrow([(x + 420, yy + 28), (x + 470, yy + 28)], label="oui", lpos=(x + 445, yy + 22))
        d.box(x + 470, yy, 370, 56, k, title=t, lines=(s,), size=11.5, sub=10.2)
    # verdict
    yv = y + 4 * 78 + 56
    d.arrow([(x + 220, yv), (x + 140, yv + 40)], label="juste", lpos=(x + 160, yv + 18))
    d.arrow([(x + 320, yv), (x + 420, yv + 40)], label="faux", lpos=(x + 390, yv + 18))
    d.box(x, yv + 40, 330, 78, "app", title="Juste", lines=("Elo monte · félicitation (seule phrase écrite par Qwen,", "qui ne voit jamais les mots de l'enfant)", "→ question suivante près du niveau"), size=12.5, sub=10.2)
    d.box(x + 360, yv + 40, 330, 78, "doll", title="Faux", lines=("1er essai : indice prêt à l'emploi", "2e essai : réponse expliquée, Elo baisse", "la question revient 4 questions plus tard"), size=12.5, sub=10.2)
    d.box(x + 720, yv + 40, 120, 78, "grey", title="Filtre final", lines=("67 mots interdits", "sur chaque phrase", "→ Piper"), size=11.5, sub=10)
    d.arrow([(x + 690, yv + 79), (x + 720, yv + 79)])
    d.save("pipeline-tuteur.svg")


# ---------------------------------------------------------------------------- 7. Roadmap
def roadmap():
    d = new(900, 300)
    phases = [
        ("1", "Boucle|de base", "HTTP /talk, mesure de référence", "app", "fait"),
        ("2", "Streaming", "WebSocket, fin de parole auto", "app", "fait"),
        ("3", "Tuteur|intelligent", "60 questions, Elo, sécurité", "app", "fait"),
        ("4", "Éveil, veille,|batterie", "« Hey Jarvis », Wi-Fi coupé ; batterie, MPU6050, MOSFET non montés", "amber", "partiel"),
        ("5", "Application|parent", "web au lieu d'Android natif + BLE", "app", "fait (modifié)"),
        ("6", "Tests et|bancs finaux", "PC n° 2 + vraie poupée ; pas d'enfants", "amber", "partiel"),
        ("7", "Mouvement|(bonus)", "servomoteurs", "grey", "non fait"),
    ]
    w, gap = 118, 8
    for i, (n, t, s, k, status) in enumerate(phases):
        x = 15 + i * (w + gap)
        d.box(x, 40, w, 150, k, rx=12)
        d.text(x + w / 2, 72, f"Phase {n}", size=11, fill=MUTED, weight="600")
        line1, _, line2 = t.partition("|")
        d.text(x + w / 2, 94, line1, size=12.5, weight="700")
        if line2:
            d.text(x + w / 2, 110, line2, size=12.5, weight="700")
        # wrap subtitle
        cur, lines = "", []
        for wd in s.split(" "):
            if len(cur) + len(wd) > 17:
                lines.append(cur)
                cur = wd
            else:
                cur = (cur + " " + wd).strip()
        lines.append(cur)
        for j, ln in enumerate(lines[:4]):
            d.text(x + w / 2, 130 + j * 13, ln, size=9.8, fill=MUTED)
        color = {"app": "#0f8f7e", "amber": "#d98e1f", "grey": "#8a93a6"}[k]
        d.raw(f'<rect x="{x + 14}" y="200" width="{w - 28}" height="22" rx="11" fill="{color}"/>')
        d.text(x + w / 2, 215, status, size=10.5, fill="#fff", weight="700")
        if i < 6:
            d.arrow([(x + w + 1, 115), (x + w + gap - 1, 115)])
    d.text(450, 22, "Les 7 phases du plan et ce qui a été réalisé (au 06/12/2026)", size=13, weight="700")
    d.text(450, 255, "Portes du plan : après la phase 3, « tuteur parlant » obligatoire pour la démo ; phases 4 à 6 = vrai produit ; phase 7 = bonus.", size=10.8, fill=MUTED)
    d.text(450, 274, "Ajouts hors plan : mode « parler d'abord », alertes comprises par le modèle, enregistrement de la phrase d'alerte, « Essayer la poupée ».", size=10.8, fill=MUTED)
    d.save("feuille-de-route.svg")


# ---------------------------------------------------------------------------- 8. Privacy
def privacy():
    d = new(900, 330)
    d.box(20, 110, 150, 90, "doll", title="Voix de l'enfant", lines=("arrive en flux", "par le Wi-Fi local"), size=12.5)
    d.box(220, 110, 170, 90, "pc", title="Compréhension", lines=("Whisper → texte", "en mémoire seulement"), size=12.5)
    d.arrow([(170, 155), (220, 155)])
    d.box(450, 20, 420, 80, "grey", title="Jeté (jamais écrit sur disque)", lines=("voix et mots de la conversation normale et du jeu",), size=12.5)
    d.box(450, 120, 420, 80, "app", title="Gardé dans SQLite (sur le PC)", lines=("résultats du jeu (juste / faux, niveau), temps de jeu,", "prénom, réglages du parent"), size=12.5)
    d.box(450, 220, 420, 90, "red", title="Alerte seulement (30 jours max)", lines=("catégorie, heure, phrase comprise, réponse de la poupée,", "enregistrement de cette phrase (WAV, ALERT_AUDIO)", "supprimable à tout moment par le parent"), size=12.5)
    d.arrow([(390, 140), (450, 60)])
    d.arrow([(390, 155), (450, 160)])
    d.arrow([(390, 170), (450, 260)], color="#c0392b")
    d.box(20, 235, 370, 75, "white", title="Accès", lines=("poupée : jeton DOLL_TOKEN · parent : jeton par téléphone", "(code à 6 chiffres, seul un hachage SHA-256 est stocké)"), size=12, sub=10.3)
    d.save("vie-privee.svg")


if __name__ == "__main__":
    system()
    sequence()
    wiring()
    states()
    server()
    tutor()
    roadmap()
    privacy()
