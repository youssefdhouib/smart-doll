# Testing with real voices

Everything measured so far used a synthetic adult voice. The project plan (Phase 7) needs the same measurements with real people,
especially children, whose higher voices and unusual wording make speech recognition harder. This is how to do it.

## Before you record: consent

- **A child may only be recorded with the written permission of a parent**, who may listen to and delete the recordings at any time.
  If you cannot get it, use adults imitating children and say so in the report.
- Speakers are only a **code** (`child-01`, `adult-02`), never a name. The manifest holds the age group (`child` or `adult`) and nothing else about the person.
- Recordings stay on this computer: `server/tests/samples/real/` is in `.gitignore`. Never upload them to GitHub or share them.

## Recording (about 5 minutes per speaker)

1. Install nothing: it uses `ffmpeg`, which is already on the PC. Find the microphone name:
   ```powershell
   cd server
   .venv\Scripts\python.exe scripts\record_voices.py --list-devices
   ```
2. Record one speaker (a quiet room, 20 to 30 cm from the microphone). Say what is shown, naturally, as the speaker would:
   ```powershell
   .venv\Scripts\python.exe scripts\record_voices.py --speaker child-01 --age-group child --consent-given --device "Microphone Array (Realtek(R) Audio)"
   ```
   60 short prompts (half right answers, half wrong ones, all speakers get the same ones). After each: Enter = keep, `r` = again, `s` = skip, `q` = stop.
   Progress is saved after every recording: stop and resume later with the same command.
3. Aim for at least **3 children and 3 adults** (more is better). Children can read a prompt aloud or repeat after an adult.

## Measuring

```powershell
cd ..
server\.venv\Scripts\python.exe benchmarks\scripts\bench_real_voices.py
```

It tests both Whisper models, with and without the expected-answer hints, and reports for **children and adults separately**:
accuracy of the tutor's judgement, right answers rejected, wrong answers accepted, and word error rate. The numbers (not the recordings)
are saved in `benchmarks/results/real_voices_*.json`: copy them into `benchmarks/results/results.md` and the report.

## What to expect and how to report it honestly

- Children are usually recognised worse than adults: that gap is the result to report, whatever it is.
- The recordings are made with the **PC's microphone**, not the doll's INMP441 microphone and speaker box. Real use will differ (noise from the doll's body, distance,
  the doll hearing itself). Say so, and repeat the test through the doll once Person A's hardware works.
- With a small number of speakers the percentages are rough; report the number of speakers and recordings next to every percentage.
- If children's accuracy is low, the first things to try are `VAD_MIN_RMS` (a quiet microphone), the larger Whisper model, and the hints (already on).
