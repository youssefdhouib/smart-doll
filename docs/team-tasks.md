# Team tasks: who does what, what is done, what is left

Tick a box (`[x]`) in your own list when you finish a task, and write a line in [`devlog.md`](devlog.md). Start with [`quick-start.md`](quick-start.md).

| Person | Part | Folder | Status |
| --- | --- | --- | --- |
| **A** | The doll (ESP32-S3 firmware and electronics) | `firmware/` | Firmware implemented & compile-verified; awaiting hardware bench assembly & live tests |
| **B** | The PC server, the AI, the parent web app | `server/`, `ai/`, `benchmarks/` | Built and tested. Waiting on hardware and real children |
| **C** | Parent app, question content, benchmarks, report | `app/`, `server/data/`, `benchmarks/` | Web app exists. Needs real-phone testing and content |

```
Doll (A)  --Wi-Fi WebSocket-->  PC server (B)  <--Wi-Fi, HTTP-->  Parent app (C)
```

---

## Person A: the doll

**Your contract:** [`protocol.md`](protocol.md). The server is ready for you: you can test everything without hardware first with `python server/tests/test_client.py server/tests/samples/q01.wav --token <DOLL_TOKEN>`.

- [x] **1. Wi-Fi and connection.** Connect to `ws://<pc-ip>:8000/ws?token=<DOLL_TOKEN>` (the token is in `server/.env`). Reconnect by itself when the Wi-Fi drops. *(Firmware `components/net` compiled & protocol-verified via `firmware/tools/simulate_wifi_doll.py`; live Wi-Fi bench test pending hardware.)*
- [x] **2. Microphone.** Capture the INMP441 and stream 16 kHz, 16-bit, mono audio in the chunk size the protocol says. The server finds the end of the child's question by itself. *(Firmware `components/audio_in` on `I2S_NUM_1` + 256 KB OPI PSRAM ring buffer compiled.)*
- [x] **3. Speaker.** Play the server's reply audio as it arrives (it comes in small frames so your buffer cannot overflow). *(Firmware `components/audio_out` on `I2S_NUM_0` GPIO 6 One-Line PDM + optional I2S DAC + 512 KB OPI PSRAM ring buffer compiled.)*
- [x] **4. Protocol messages.** Send `start` when the child wakes the doll (the doll speaks first), send `status` with the battery level (at wake and about every 5 minutes), and handle `idle`, `ready`, the heartbeat and the close code 4000 ("replaced by a newer connection"). *(Firmware `components/protocol` + `main/app_fsm.cpp` compiled & 7/7 protocol checks passed in `firmware/tools/simulate_wifi_doll.py`.)*
- [ ] **5. Wake word and sleep.** WakeNet, the MPU6050 motion wake, deep sleep, power switch for the audio part. *(100% buttonless software implemented, compiled & offline-verified: Core-0 INT8 neural `"Hey Jarvis"` TFLite Micro wake word + hands-free post-wake VAD + Two-Stage Wi-Fi-off Acoustic Sniff Sleep `80 MHz → 240 MHz`. Live hardware mic sensitivity, optional MPU6050, and audio load switch remain for bench assembly.)*
- [x] **6. Battery.** Read the level and report it. The parent app shows it. *(Firmware `components/power` ADC1 `GPIO 1` divider + 16-sample avg + bench USB auto-detect compiled & verified via protocol simulator.)*
- [ ] **7. Electronics.** Wiring, enclosure, a safe battery (children!). Add what you buy to [`materials.md`](materials.md). *(Pinout & RC filter guide documented in [`wiring-esp32s3.md`](wiring-esp32s3.md); physical assembly/soldering pending hardware.)*
- [ ] **8. Measure on the real doll** together with Person B: time from the end of the child's speech to the first sound, and how loud and clear the microphone is. The doll's own microphone is the biggest unknown in the whole project.

**Check that it works:** the parent app's Home screen shows the doll **Awake**, with the right battery, while it is connected, and **Asleep** about 40 seconds after you unplug it.

---

## Person B: the server and the AI

**Done** (all tested, measured and written in the devlog): speech to text, tutor (answers checked in code, adaptive levels, hints), safety replies, text to speech, streaming, one-doll connection and sleep/reconnect, parent API, pairing, the parent web app (installable), start script, quick-start, 694 automated tests, benchmarks.

**Left:**
- [ ] **Integration with the doll** with Person A: fix what breaks when real audio arrives (microphone level, noise, echo from the speaker).
- [ ] **Measure through the doll:** speed and answer accuracy. Add the numbers to [`report-person-b.md`](report-person-b.md) (rows marked *to measure*).
- [ ] **Real children, with a parent's written consent** ([`real-voice-testing.md`](real-voice-testing.md)). Until then every accuracy number comes from AI voices and is optimistic.
- [ ] **Finish the report chapter** (`report-person-b.md`) with the hardware results and the limits.
- [ ] Optional: HTTPS so the phone app installs full screen; a native Android app; BLE for the doll's first Wi-Fi setup; fine-tuning the small model (LoRA). Only if there is time.

---

## Person C: the parent app, the content, the benchmarks

**You start from a working app:** `http://<pc-ip>:8000/app/` (code in `server/src/doll_server/web/`). The calls are in [`parent-api.md`](parent-api.md), live at `http://<pc-ip>:8000/docs`. Read [`app/README.md`](../app/README.md) first.

- [ ] **1. Try the app on real phones** (Android and iPhone). Write down everything a parent would not understand: wording, screens, missing information. Fix it or tell Person B.
- [ ] **2. Question content.** The bank has 60 questions (math, reading, science, levels 1 to 5). Grow it to a good size and check the answers are right for children aged 6 to 9. Add them in the app (Questions, Add a question: a quality check runs) or in `server/data/questions_seed.json`.
- [ ] **3. Decide the app type.** The plan said a native Android app with BLE; the team chose Wi-Fi and a web app. Confirm this with your teacher and keep the reason for the report. A native app is optional and would use the same calls.
- [ ] **4. Benchmarks and comparison tables.** The scripts are in `benchmarks/scripts/` and the method in `benchmarks/README.md`. Re-run them on the final setup and keep the tables in `benchmarks/results/results.md`. *(Power and battery life: done, estimated from the datasheet since there is no power meter; see "Firmware: basic version against the optimized one" in `results.md`. The rest: follow [`benchmark-guide.md`](benchmark-guide.md).)*
- [ ] **5. Report.** Assemble the final report from the three chapters and [`devlog.md`](devlog.md). Check that every number in it comes from a file in `benchmarks/results/`.

**Check that it works:** from a phone, pair with the code, set a 10-minute daily limit, and see the doll stop asking questions after 10 minutes.

---

## Together: milestones

| # | Milestone | Who | Done when |
| --- | --- | --- | --- |
| 1 | The doll connects | A + B | App Home shows the doll Awake and its battery |
| 2 | Voice loop | A + B | The child says a number, the doll answers out loud within about 2 seconds |
| 3 | A full lesson | A + B | Question, wrong answer, hint, right answer, praise, level changes |
| 4 | Parent control | B + C | A limit or subject set on the phone changes the doll's next question |
| 5 | Measurements | all | Speed and accuracy through the doll, in the results tables |
| 6 | Children's test | all | With written consent; the report says exactly how many children |
| 7 | Report and demo | all | Everything above written down with its numbers |

## Rules of the team

- Work on a branch and open a pull request; never push to `main` directly. Never commit models, `.env` files or recordings of children.
- A change to `protocol.md` or `parent-api.md` needs the agreement of everyone it affects.
- Safety first: this is a toy for children. Nothing a child says is stored, only results and alert categories. Keep it that way.
