# Smart Doll

A talking educational doll for children aged 6 to 9. The child says **"Hey Jarvis"**, then talks with the doll
or plays a question game (maths, reading, science). The doll checks the answers, adapts the difficulty to the
child's level, and alerts the parent when the child says something worrying.

Everything runs **at home, without internet**: the doll is an ESP32-S3, and a PC on the same Wi-Fi does the
speech recognition, the tutoring and the voice (fog computing). The parent follows the child from a phone.

IoT project, group TD1 (ISIMS, University of Sfax, 2026-2027): Mohamed Mahdi Frikha, Youssef Dhouib, Sadak Mefteh.
Full report: [`docs/report/Smart-Doll-Report-TD1-academic-EN.pdf`](docs/report/Smart-Doll-Report-TD1-academic-EN.pdf).

## Architecture

```
  The doll (ESP32-S3)              PC, fog node (Python, FastAPI)              Parent
  ─────────────────────            ───────────────────────────────           ────────────────
  INMP441 microphone   ◄─ Wi-Fi ─► 1 Whisper      speech → text      ◄─ Wi-Fi ─► Web app on
  "Hey Jarvis" TinyML   WebSocket  2 Tutor        checks the answer,   HTTP       a phone:
  PDM audio → RC filter live audio               sets the level      REST API   status, progress,
  → PAM8403 → speaker   (token)    3 Qwen 2.5 3B  short, kind reply   (token)    alerts, settings
  Sleeps with Wi-Fi off            4 Piper        text → voice
  until "Hey Jarvis"               Guardrails     worries → parent alert
                                   SQLite         progress and settings
```

| Part | Folder | Runs on |
| --- | --- | --- |
| Doll firmware | [`firmware/`](firmware/) | ESP32-S3-DevKitC-1 N16R8 (PlatformIO, Arduino-ESP32 / ESP-IDF 5) |
| Server ("the brain") | [`server/`](server/) | Windows PC with Python 3.11+ and Ollama |
| Parent app | [`server/src/doll_server/web/`](server/src/doll_server/web/) | Any phone browser, served by the PC |

The doll and the PC talk with the messages described in [`docs/protocol.md`](docs/protocol.md).

## Hardware

| Part | Role |
| --- | --- |
| ESP32-S3-DevKitC-1 N16R8 (16 MB flash, 8 MB PSRAM) | The doll's brain: microphone, wake word, Wi-Fi, audio out |
| INMP441 I2S MEMS microphone | Hears the child (16 kHz, 16-bit, mono) |
| 1 kΩ resistor + 10 nF capacitor | RC low-pass filter (fc ≈ 15.9 kHz): turns the PDM output of GPIO 6 into an analog signal |
| PAM8403 amplifier board | Drives the speaker |
| Small speaker (from an old doll) | The doll's voice |
| Breadboard, jumper wires, USB cable | The prototype is powered by the PC's USB port |

## Wiring

| From | To |
| --- | --- |
| INMP441 VDD / GND / L/R | 3V3 / GND / GND (left channel) |
| INMP441 SCK / WS / SD | GPIO 42 / GPIO 40 / GPIO 41 |
| GPIO 6 (PDM audio out) | 1 kΩ in series → PAM8403 L IN, with 10 nF from L IN to GND |
| PAM8403 VCC / GND | 5 V (USB) / ESP32-S3 GND |
| PAM8403 L+ / L- | The two speaker wires (never connect L- to GND) |
| Status LED | On-board RGB LED, GPIO 48 (no wiring) |

```
INMP441          ESP32-S3                         PAM8403
VDD ──────────── 3V3
GND ──────────── GND ─────────────────────────── GND
L/R ──────────── GND                              VCC ── 5 V (USB)
SCK ──────────── GPIO 42
WS  ──────────── GPIO 40
SD  ──────────── GPIO 41
                 GPIO 6 ──[ 1 kΩ ]──┬──────────── L IN      L+ ──┐
                                    │                            speaker
                                 [ 10 nF ]                  L- ──┘
                                    │
                                   GND
```

Pin-by-pin details, LED colours and safety notes: [`docs/wiring-esp32s3.md`](docs/wiring-esp32s3.md).

## Installation

### 1. The server (PC)

Needs Python 3.11+, [Ollama](https://ollama.com) installed and running, and about 3 GB of disk for the models.

```powershell
cd server
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env                    # then set DOLL_TOKEN and PARENT_TOKEN to your own random values
python scripts/download_models.py pc      # Whisper, Qwen 2.5 3B (through Ollama) and the Piper voice
```

### 2. The doll (ESP32-S3)

Install [PlatformIO](https://platformio.org), then:

```powershell
copy firmware\include\wifi_secrets.example.h firmware\include\wifi_secrets.h
# edit wifi_secrets.h: Wi-Fi name and password, the PC's IP address, and the same DOLL_TOKEN as server/.env
pio run -d firmware                                   # build
pio run -d firmware -t upload --upload-port COM3      # flash (use your own COM port)
```

`server/.env` and `firmware/include/wifi_secrets.h` hold secrets: they are ignored by Git and must never be committed.

More: [`server/README.md`](server/README.md), [`firmware/README.md`](firmware/README.md), [`docs/quick-start.md`](docs/quick-start.md).

## Usage

1. **Start the server** on the PC, and allow port 8000 through the Windows Firewall the first time:
   ```powershell
   cd server
   .venv\Scripts\Activate.ps1
   uvicorn doll_server.main:create_app --factory --host 0.0.0.0 --port 8000
   ```
   The server window prints a **6-digit pairing code** for the parent app (valid 10 minutes, works once).
2. **Plug in the doll.** Its LED blinks cyan while it connects, then turns dim blue: it is ready.
3. **Say "Hey Jarvis".** The doll asks whether the child wants to talk or play a question game.
   - Talk: free conversation, one or two short kind sentences per reply.
   - Play ("let's play", "quiz me"): questions in maths, reading and science, checked in code; a hint after a
     first mistake; the level goes up or down with each answer. The child can say "repeat", "hint", "skip" or "stop".
4. **LED colours:** red = listening to the child, purple = thinking, green = speaking, off = asleep with Wi-Fi off
   (say "Hey Jarvis" to wake it).
5. **Parent app:** on a phone on the same Wi-Fi, open `http://<pc-ip>:8000/app/` and enter the pairing code.
   It shows whether the doll is on, the child's progress per subject, the alerts, and the lesson settings
   (subjects, daily time limit, questions).

## Tests

```powershell
cd server
pytest                                               # unit tests, no models needed
python tests/test_client.py tests/samples/q01.wav    # act as the doll from a WAV file
```

The firmware's offline wake-word test is `firmware/tools/test_wake_word_offline.py`. The speed and quality
benchmarks (scripts, method and results) are in [`benchmarks/`](benchmarks/).

Main results (details in the report):
- The server replies in about 1.1 s; a full turn on the real doll takes 7.27 s (median).
- The code judges 96.9% of answers correctly (the language model alone gave the answer away in 69% of its reactions).
- 0 audio frames lost in 72 replies and in 212,111 microphone frames (doll serial log).

## Security and privacy

- **No internet needed:** speech recognition, language model and voice all run on the PC at home.
- **Tokens:** the doll needs `DOLL_TOKEN` to open the WebSocket, and each parent phone gets its own token
  after pairing with the one-time code.
- **What is kept:** answers (right or wrong), levels and settings in `server/data/tutor.db`. Ordinary talk is
  not saved. An alert keeps the child's sentence and a short recording of it for up to 30 days, for the parent.
- **Safety:** worrying sentences get fixed kind words pointing to a grown-up, without asking the language model,
  and every sentence the doll speaks passes a safety filter.
- **Consent:** before a child uses the doll, read [`docs/privacy-and-consent.md`](docs/privacy-and-consent.md)
  and get the parent's signed consent.

## Repository

| Folder | Contents |
| --- | --- |
| `firmware/` | ESP32-S3 firmware (PlatformIO) |
| `server/` | PC server: speech, tutor, guardrails, parent API and web app, tests |
| `benchmarks/` | Measurement method, scripts and results |
| `docs/` | Architecture, protocol, wiring, privacy, report, development log |
