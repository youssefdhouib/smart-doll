# Benchmark guide: measuring the doll (for a teammate, step by step)

This guide is for whoever runs the benchmarks on their own PC. You can follow it by hand, or open the repository in
your editor (Antigravity, VS Code...) and ask its AI to follow this file. It needs no other context.

What already exists is in [`benchmarks/results/results.md`](../benchmarks/results/results.md): server speed, tutor
accuracy, safety, worry alerts, and an **estimate** of the firmware's power use (section "Firmware: basic version
against the optimized one"). This guide checks on the real doll everything that can be checked without a power meter (wake word, delays,
sleep, Wi-Fi), and reruns the server benchmarks. Power stays **estimated**: we have no multimeter or USB power meter.

**Total time:** about 1.5 to 2 hours, most of it with the doll in your hands. Part 2 runs alone.

---

## Start here (with Antigravity or another AI editor)

### If you already have the project on your PC

In your `smart-doll` folder, in PowerShell:

1. See if you changed anything: `git status`. If it lists changed files, save them with `git stash`.
   (`server\.env` and `firmware\include\wifi_secrets.h` never show here: git ignores them, and a pull never touches them.)
2. Get the latest version: `git switch main`, then `git pull origin main`.
3. Check you have this guide: `dir docs\benchmark-guide.md`.
4. Update the server's packages once: `cd server`, then `.venv\Scripts\python.exe -m pip install -e ".[dev]"`, then `cd ..`.
5. Check your two secret files are there: `server\.env` and `firmware\include\wifi_secrets.h`. If one is missing,
   ask the team to send it privately (never by GitHub). In `wifi_secrets.h`, `SERVER_HOST` must be **your** PC's
   address (`ipconfig`, the IPv4 address on the Wi-Fi or hotspot the doll uses).

If you do not have the project yet, follow step 0.1 below instead.

To push your results at the end you must be a collaborator on the GitHub repository (ask the owner to add you in
Settings, Collaborators). If you are not, send the results to the team instead.

### Then paste this into the editor's AI

Open the `smart-doll` folder in Antigravity, open its agent chat, and paste:

```text
You are helping me run the benchmarks of the Smart Doll project (an ESP32-S3 talking doll + a Python server on this PC).

Follow docs/benchmark-guide.md step by step, in order: Setup (0), Part 1 (firmware A, B, C on the doll), Part 2 (server benchmarks), Part 3 (parent app), Part 4 (write the results). Skip "Start here": I already did it. Read the whole guide first, then tell me the plan before starting.

Rules:
- server/.env and firmware/include/wifi_secrets.h are already in place. Never print, copy, paste or commit their contents, and never commit these two files.
- In wifi_secrets.h, check with me that SERVER_HOST is this PC's IPv4 address on the hotspot (run ipconfig). Fix it if not.
- Power is already estimated and program size is already done: do not try to measure them.
- Anything physical (plugging the doll, saying "Hey Jarvis", counting wakes, timing with a stopwatch, using the phone): tell me exactly what to do, wait for my answer, and write down the number I give you.
- Tests are done with my own voice only, never a child's voice. Delete the test alerts in the parent app at the end.
- Long commands (pio builds, benchmark scripts, the server) run in a terminal I can see. If a step fails, show me the error and propose a fix before changing anything.
- For version B, set SLEEP_KEEPS_WAKE_WORD_ON back to 1 in firmware/include/config.h when done, and remove the worktree of version A at the end (git worktree remove).
- Version A prints its serial log on the board's native USB port (marked USB), not the UART port.
- My PC is different from the one used for the earlier results: write my PC's model, processor, RAM and graphics card next to every speed number.

At the end: add a new dated section to benchmarks/results/results.md with the filled tables from Part 4, add a short entry to docs/devlog.md, commit on a new branch called benchmarks/measured-results, push it, and give me the link to open a pull request. Do not push to main.
```

---

## Rules (read first)

- **Never commit** `server/.env` or `firmware/include/wifi_secrets.h`. They hold the passwords and tokens. They are
  already in `.gitignore`; do not force them in. Do not paste them into a chat or an AI prompt.
- **Your own voice only.** No child's voice in these tests. Recording a child needs the parents' written consent, and
  those recordings are never committed (see [`privacy-and-consent.md`](privacy-and-consent.md)).
- The Debug screen (`-DebugTrace`) keeps what was said in memory: use it only with your own voice.
- Write down your PC with every result: model, processor, RAM, graphics card, Windows version.

---

## 0. Set up (once, about 30 to 40 min, mostly downloads)

### 0.1 Get the code

```powershell
git clone https://github.com/youssefdhouib/smart-doll.git
cd smart-doll
```

(Everything is on `main`.)

### 0.2 Server

Needs Windows, Python 3.11+, [Ollama](https://ollama.com) installed and running, about 3 GB of disk.

```powershell
cd server
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python scripts/download_models.py pc
ollama pull qwen2.5:3b
```

**Secrets.** Either:
- receive `server\.env` privately from the team (USB stick or a private message, never GitHub), or
- let the start script make a new one with random tokens (step 0.4). Then the doll must be flashed with the new
  `DOLL_TOKEN` (step 0.3), and the phone paired again.

### 0.3 Firmware tools and the doll's settings

1. Install [PlatformIO](https://platformio.org) (the VS Code / Antigravity extension, or `pip install platformio`).
2. Make `firmware\include\wifi_secrets.h` from `firmware\include\wifi_secrets.example.h` (or receive it privately):
   - `WIFI_SSID` / `WIFI_PASSWORD`: the Wi-Fi or phone hotspot that the doll, your PC and the phone all use.
   - `SERVER_HOST`: **your PC's** address on that Wi-Fi (run `ipconfig`, read the IPv4 address). Not the old PC's.
   - `DOLL_TOKEN`: the same value as `DOLL_TOKEN` in `server\.env`.
3. Plug the doll in (USB-C on the port marked UART / COM), then build and flash:

```powershell
pio run -d firmware -t upload
pio device monitor -d firmware -f time      # serial log with a time on every line; Ctrl+C to stop
```

### 0.4 Start the server and check

```powershell
powershell -ExecutionPolicy Bypass -File server\start-server.ps1 -DebugTrace
```

The first time it prints a firewall command to run once as administrator, and the address to open on the phone.
Check: `http://localhost:8000/health` answers, the doll's log shows it connected, and "Hey Jarvis" gets a greeting.
Pair the phone with the 6-digit code shown in the server window (`http://<your-pc-ip>:8000/app/`).

---

## Part 1: Firmware, basic version against the optimized one (about 1 h, with the doll)

Three versions, each flashed in turn, same tests on each:

| Name | What it is | How to get it |
| --- | --- | --- |
| **A, basic** | First firmware (commit `2c61a06`, Nov 29). Wakes by the BOOT button; asleep it only wakes by the button. | Worktree, below |
| **B, low power** | Today's firmware with `SLEEP_KEEPS_WAKE_WORD_ON 0`: asleep, Wi-Fi off, 80 MHz loudness check, the wake-word model starts only after a loud sound. | Change one line, below |
| **C, today's** | Today's firmware as committed (`SLEEP_KEEPS_WAKE_WORD_ON 1`): the wake-word model always listens asleep. | Normal build (step 0.3) |

**Flash C:** `pio run -d firmware -t upload` (as in step 0.3).

**Flash B:** in `firmware\include\config.h` change `#define SLEEP_KEEPS_WAKE_WORD_ON    1` to `0`, flash, and
**set it back to `1` when done** (do not commit the `0`).

**Flash A:** a separate copy of the old code, so today's code is not touched:

```powershell
git worktree add ..\fw-A-basic 2c61a06
copy firmware\include\wifi_secrets.h ..\fw-A-basic\firmware\include\
pio run -d ..\fw-A-basic\firmware -t upload
```

Checked on 2026-12-05: A, B and C all build (A with PlatformIO's espressif32 9.0.0, B and C with the pinned 8.0.0),
and all three use the doll's current pins (microphone GPIO 42/40/41, speaker PDM GPIO 6 to the PAM8403, LED GPIO 48).

**A's serial log is on the other USB-C port.** A sends its log through the board's native USB port (the one marked
USB), B and C through the UART port (marked UART / COM). For A, plug the cable into the USB port to see the log; it
shows up as a different COM port (`pio device list`).

If the old version does not build, open `..\fw-A-basic\firmware\platformio.ini` and change `platform = espressif32`
to `platform = espressif32@8.0.0` (in that copy only). When everything is done: `git worktree remove ..\fw-A-basic`.

Note: A is older than today's server. If it cannot hold a conversation with it, test what it can do (sleep and the
button wake) and write "talking: not possible with today's server".

### 1.1 Power: already done (estimated, not measured)

Nothing to measure here: this part is done.

We have no multimeter and no USB power meter, so the current is **not measured** in this guide. The numbers come
from the ESP32-S3 datasheet: see the section "Firmware: basic version against the optimized one" in
[`results.md`](../benchmarks/results/results.md) and `benchmarks/scripts/estimate_firmware_power.py`. Copy them into
the table in Part 4 and keep the word **estimated** next to them.

What you can still check on the doll, for each version, with the serial log: that it really goes to sleep after the
idle time (A after about 120 s, B and C after about 60 s or when you say "bye"), and that the log shows Wi-Fi off while
asleep for B and C (`Sleeping: Wi-Fi off...`). Write "sleeps after ___ s, Wi-Fi off yes / no".

If a USB power meter becomes available later (a small "USB tester" that plugs between the cable and the doll), read
the current asleep, awake and while talking for each version, and put the measured numbers next to the estimates.

### 1.2 Wake by voice (B and C; A only wakes by button)

- From **sleep**: say "Hey Jarvis" 10 times at **1 m** and 10 times at **3 m**. Wait for it to fall asleep again
  between tries (about 60 s, or say "bye"). Count the wakes (log line `heard while sleeping` or `Stage-2 ... CONFIRMED`).
- From **awake, waiting**: same, 10 at 1 m and 10 at 3 m (log line `Hands-free 'Hey Jarvis' wake`).
- Write it as "wakes / tries", for example 9/10.

### 1.3 False wakes (B and C)

Leave the doll asleep near a TV or people talking normally for **15 to 30 minutes**. Count the wakes nobody asked for.
Write "N false wakes in M minutes".

### 1.4 Wake to greeting

Record a video or a voice memo with the phone while you say "Hey Jarvis" to the sleeping doll, 5 times. Open the
recording in [Audacity](https://www.audacityteam.org) (free) and measure the gap between the end of "Jarvis" and the
first sound of the greeting. Write the median and the slowest. (The estimate for C was about 4.9 s.)

### 1.5 Reply time

With the server started with `-DebugTrace`, have 10 short exchanges (your own voice). In the app: **Settings,
Diagnostics, Debug**: the **Latency** panel gives, for each turn, the time from your last word to the doll's first
sound, split into waiting for silence, Whisper, the AI's first words and the voice. Write the median and the slowest.
This is the same for A, B and C (they all send the voice the same way), so measure it once, on C.

### 1.6 Wi-Fi lost and back

With the doll awake, turn the hotspot (or router) off for 30 s, then on. Time from Wi-Fi on until the doll's log shows
it connected to the server again. 3 times.

### 1.7 Program size

Already done (built on 2026-12-05); nothing to do. Out of 320 KB of RAM and 6.25 MB of program space:

| | A, basic | B, low power | C, today's |
| --- | --- | --- | --- |
| RAM | 58,096 B (17.7 %) | 57,928 B (17.7 %) | 57,912 B (17.7 %) |
| Flash | 1,116,803 B (17.0 %) | 1,320,847 B (20.2 %) | 1,319,583 B (20.1 %) |

The wake-word model adds about 200 KB of program to B and C; RAM stays the same (the model's working memory is in
the 8 MB PSRAM).

---

## Part 2: Rerun the server benchmarks (about 30 to 40 min, runs alone)

Run these from the repository folder, with the server's environment active (`server\.venv\Scripts\Activate.ps1`)
and Ollama running. They write their results to `benchmarks/results/` with the date in the file name.

```powershell
python benchmarks/scripts/bench_phase3.py accuracy
python benchmarks/scripts/bench_phase3.py adaptation
python benchmarks/scripts/bench_phase3.py latency --profile pc --pause 3
python benchmarks/scripts/bench_redteam.py --profile pc
python benchmarks/scripts/bench_concern.py --profile pc
python benchmarks/scripts/bench_talk_first.py --profile pc
python benchmarks/scripts/bench_stress.py
```

Phase 1 and 2 need the server running in chat mode (set `TUTOR_MODE=chat` in `server\.env`, start the server, run,
then put `TUTOR_MODE=talk_first` back):

```powershell
python benchmarks/scripts/bench_phase1.py --repeats 3 --label pc
python benchmarks/scripts/bench_phase2.py --repeats 5 --label pc
```

**Important:** speed numbers depend on the PC (processor, graphics card). If this is not the PC used for the earlier
results, say so next to every speed number, and do not mix the two in one table. Accuracy and safety results should
not change with the PC.

Skip `bench_real_voices.py`: it needs recordings that are not in the repository.

---

## Part 3: Parent app (about 20 min)

- **Alert delay.** With the phone on the Alerts page, say a worrying sentence to the doll in your own voice (for
  example "a stranger gave me candy"). Time from the end of your sentence until the alert shows on the phone.
  10 times. Afterwards, delete these test alerts in the app.
- **Screen load times.** On the phone, open Home, Progress and Alerts 5 times each; time until the page is filled.
- **Pairing.** In Settings, Phones: sign out, get a new code, pair. 5 times. Count how many work on the first press.

---

## Part 4: Write down the results

Add a new section at the end of `benchmarks/results/results.md`, titled with the date, with your PC and these tables.
Then commit on a new branch and open a pull request (never with `.env` or `wifi_secrets.h`).

**Firmware (Part 1)**

| | A, basic | B, low power | C, today's | Expected / note |
| --- | --- | --- | --- | --- |
| Asleep, mA (**estimated**) | ~10.4 | 46-53 | 76-91 | datasheet: chip + PAM8403 at rest |
| Awake, waiting, mA (**estimated**) | 98-116 | 116-132 | 116-132 | |
| Talking, mA (**estimated**) | 125-133 + speaker | same | same | |
| Battery life on a 2000 mAh 18650 (**estimated**) | ~4 days | ~1 day | 14-16 h | |
| Sleeps after (s) / Wi-Fi off asleep | / | / | / | A 120 s; B, C 60 s |
| Wake from sleep, 1 m / 3 m | button only | / | / | |
| Wake when awake, 1 m / 3 m | button only | / | / | |
| False wakes (N in M min) | n/a | | | |
| Wake to greeting, median / slowest (s) | n/a | | | C ~4.9 |
| Back after Wi-Fi loss (s) | | | | |
| RAM / Flash used | 17.7 % / 17.0 % | 17.7 % / 20.2 % | 17.7 % / 20.1 % | done (1.7) |

**Reply time (1.5):** median ___ s, slowest ___ s (silence ___, Whisper ___, AI ___, voice ___).

**Parent app (Part 3):** alert delay median ___ s / slowest ___ s; Home ___ s, Progress ___ s, Alerts ___ s;
pairing first press ___ / 5.

**Battery life** is estimated too (2000 mAh 18650 planned, not bought; 30 min of talk a day in 3 sessions).
The script `benchmarks/scripts/estimate_firmware_power.py` shows the same sums for the estimate.
