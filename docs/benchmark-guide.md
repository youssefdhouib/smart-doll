# Benchmark guide: measuring the doll (for a teammate, step by step)

This guide is for whoever runs the benchmarks on their own PC. You can follow it by hand, or open the repository in
your editor (Antigravity, VS Code...) and ask its AI to follow this file. It needs no other context.

What already exists is in [`benchmarks/results/results.md`](../benchmarks/results/results.md): server speed, tutor
accuracy, safety, worry alerts, and an **estimate** of the firmware's power use (section "Firmware: basic version
against the optimized one"). This guide **measures** what was only estimated, and checks the rest on the real doll.

**Total time:** about 2 to 2.5 hours, most of it with the doll in your hands. Part 2 runs alone.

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

## Part 1: Firmware, basic version against the optimized one (about 1.5 h, with the doll)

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

If the old version does not build, open `..\fw-A-basic\firmware\platformio.ini` and change `platform = espressif32`
to `platform = espressif32@8.0.0` (in that copy only). When everything is done: `git worktree remove ..\fw-A-basic`.

Note: A is older than today's server. If it cannot hold a conversation with it, still measure its current asleep
and awake, and write "talking: not possible with today's server".

### 1.1 Current in each state (multimeter)

The doll is powered by USB from the PC, so the current is measured on the USB cable's 5 V wire.

1. Take a spare USB cable you can sacrifice. Open the outer jacket over a few cm. Cut **only the red wire** (5 V).
   Leave the other wires (ground and data) whole, so the serial log still works.
2. Strip the two red ends. Multimeter on **DC current, 10 A range** (probe in the 10 A socket), one probe on each end.
3. Read and write down:
   - **Asleep** (wait for the log line `Sleeping: Wi-Fi off...` for B/C, or the sleep line for A). This one is small:
     you may switch to the **mA range** (probe in the mA socket) for a more precise reading.
   - **Awake, waiting** (after a wake, before you speak).
   - **Talking** (while the doll speaks). The number jumps: write the lowest and highest.
     **Stay on the 10 A range here**: the speaker amplifier can pull more than the mA socket's fuse allows.
4. If the doll restarts while measuring (the meter's resistance drops the voltage), use the 10 A range only.

What you measure is the **whole doll at 5 V** (chip, microphone, PAM8403 amplifier, LEDs, USB chip). The estimate
counted the chip alone, plus about 10 mA for the PAM8403 at rest, so expect your numbers to be a bit higher.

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

`pio run -d firmware` (and `-d ..\fw-A-basic\firmware` for A) prints two lines `RAM:` and `Flash:` with the percent
and bytes used. Copy them for each version.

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

| | A, basic | B, low power | C, today's | Estimate (chip only, + amp) |
| --- | --- | --- | --- | --- |
| Asleep (mA at 5 V) | | | | A ~10.4, B 46-53, C 76-91 |
| Awake, waiting (mA) | | | | ~98-132 |
| Talking, low-high (mA) | | | | ~125-133 + speaker |
| Wake from sleep, 1 m / 3 m | button only | / | / | |
| Wake when awake, 1 m / 3 m | button only | / | / | |
| False wakes (N in M min) | n/a | | | |
| Wake to greeting, median / slowest (s) | n/a | | | C ~4.9 |
| Back after Wi-Fi loss (s) | | | | |
| RAM / Flash used | | | | |

**Reply time (1.5):** median ___ s, slowest ___ s (silence ___, Whisper ___, AI ___, voice ___).

**Parent app (Part 3):** alert delay median ___ s / slowest ___ s; Home ___ s, Progress ___ s, Alerts ___ s;
pairing first press ___ / 5.

**Battery life from your numbers** (if you want it): `days = 1258 / (mAh per day)`, where 1258 mAh is what a 2000 mAh
18650 gives at 5 V through the planned boost converter, and
`mAh per day = 0.5 h x talking + 0.05 h x waiting + 23.45 h x asleep` (30 min of talk a day, 3 sessions; for A,
which waits 120 s instead of 60 s before sleeping, use 0.1 h waiting and 23.4 h asleep).
The script `benchmarks/scripts/estimate_firmware_power.py` shows the same sums for the estimate.
