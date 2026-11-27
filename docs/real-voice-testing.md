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

---

# Synthetic child voices with your own ElevenLabs account

If you cannot record children, a voice AI can imitate them. These are **synthetic voices, not children**: they are cleaner and more regular than real
children, so results are optimistic. Report them as "synthetic child voices (ElevenLabs)", next to the child-like stress test.

## Keep your key safe

- **Never paste the API key into a chat, a file or a command line.** Anyone who sees it can spend your credits. A command line is also saved in the history.
- In the ElevenLabs website, create a **separate key** for this: only the *Text to Speech* permission and a small monthly *credit limit*. Delete it when you are done.
- The script reads the key from your own PowerShell window, nowhere else. It never prints it, never writes it to a file and never puts it in an error message (this is tested).

## Steps

1. On the ElevenLabs website, open the **Voice Library**, search for children's voices and **add 2 or 3 to "My Voices"**: for example *Piku - Expressive Kid Character* and
   *Gudiya - Innocent Kid Narrator* (both have an Indian-English accent, which makes them harder), plus one American voice. Copy each **voice id** (about 20 letters and digits).
2. Set the key in your window (it is asked for without showing it and not saved in the history):
   ```powershell
   $k = Read-Host "ElevenLabs API key" -AsSecureString
   $env:ELEVENLABS_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k))
   ```
3. For each voice (the 60 sentences are only about 430 characters, so roughly 430 credits per voice on most plans):
   ```powershell
   cd server
   .venv\Scripts\python.exe scripts\generate_voices_elevenlabs.py --voice-id <VOICE_ID> --label piku
   ```
   It shows the number of characters and **asks before sending anything**. Clips already made are kept and never sent again, so a stopped run can be repeated safely.
4. Measure (children's voices and the normal voice side by side, one group per voice):
   ```powershell
   cd ..
   server\.venv\Scripts\python.exe benchmarks\scripts\bench_real_voices.py --samples server\tests\samples\synthetic
   ```
5. Close the window (the key disappears with it) and delete the key on the ElevenLabs website.

The audio is saved in `server/tests/samples/synthetic/` and is never committed. Check the licence of your ElevenLabs plan before using the audio outside this project.

## If it stops

| Message | What to do |
| --- | --- |
| "No API key found" | The key is not set in this window: repeat step 2 |
| "rejected the API key" | Wrong or expired key, or it lacks the Text to Speech permission |
| "does not know this voice id" | Add the voice to *My Voices* first (step 1) |
| "too many requests" | Wait a minute and run the same command again: finished clips are kept |
| "above the limit" | You asked for more text than `--max-characters` (default 2000): check `--count` |

## Synthetic voices through the ElevenLabs website (no API key)

1. `server\.venv\Scripts\python.exe server\scripts\make_sentence_file.py` writes `server\tests\samples\synthetic\sentences.txt`.
2. On elevenlabs.io: Text to Speech, choose the voice from My Voices, model **Multilingual v2** (it understands the pause tags), paste the whole file, generate, download the audio.
3. `server\.venv\Scripts\python.exe server\scripts\split_voice_export.py --audio <downloaded file> --label piku` cuts it into 60 clips (refuses if the count is not exactly 60).
4. Measure: `server\.venv\Scripts\python.exe benchmarks\scripts\bench_real_voices.py --samples server\tests\samples\synthetic`.
