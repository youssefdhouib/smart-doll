# Report chapter draft: the PC server and the AI (Person B)

Draft assembled from `devlog.md` and `benchmarks/results/results.md`. Every number below was measured on this project; anything not
measured yet is marked **[to measure]**. Edit the wording, keep the numbers tied to their source.

## 1. Role and scope

The doll is a three-part system: the doll (ESP32-S3), a local computer that does the thinking (the "Fog node"), and the parent's phone. This chapter
covers the Fog node, played by a PC because a Raspberry Pi was not affordable: it listens to the child through the doll, understands the speech, runs a
tutoring lesson, speaks the reply, and serves the parent app. Everything runs offline: no cloud service, no subscription, and the child's voice is never stored.

## 2. Architecture

A light "ports and adapters" design: the logic in the middle (`core/`, `tutor/`) never depends on a model or a web framework; models (`engines/`),
the web layer (`api/`) and the database (`storage/`) plug in at the edges. Switching between a small and a larger model set is a setting, not a rewrite,
and the logic is tested in milliseconds with fake engines.

```
doll --Wi-Fi WebSocket--> api/ws.py --> core/conversation <-- engines/ (Whisper, Qwen via Ollama, Piper)
parent app --HTTP--> api/parent.py --> parent/service.py        |
                                                tutor/ (checker, Elo, guardrails, safety)  storage/ (SQLite)
```

Full diagram and the data flow of one turn: `architecture.md`. The contract with the other two team members: `protocol.md` (doll) and `parent-api.md` (app).

## 3. Materials and methods

Hardware, software versions and the machine used for every measurement are in `materials.md` (Intel Core i5-11400H, 15.7 GB RAM, RTX 3050 4 GB, Windows 11).
Two model sets are compared: **small** (Whisper tiny.en, Qwen 2.5 0.5B on the CPU, Piper low voice) and **PC** (Whisper base.en, Qwen 2.5 3B on the GPU, Piper medium voice).

Method for the benchmarks: the same 20 recorded questions, one warm-up turn, 3 s of rest between turns (the GPU lowers its clock when idle, which a back-to-back
benchmark hides), median and 95th percentile, raw data kept in `benchmarks/results/`. Quality: unit tests with fake engines (689) and integration tests with the
real models (7).

## 4. Implementation, phase by phase

**Phase 1, the baseline.** Speech goes in as one recording over HTTP, Whisper transcribes it, the language model answers, Piper speaks it, and the whole reply comes back
as audio. Deliberately simple: it is the reference for everything after.

**Phase 2, streaming.** The doll streams its microphone over a WebSocket. The server finds the end of the child's question by itself (700 ms of silence, adaptive to room noise),
cuts the model's words into sentences and speaks the first sentence while the next is still being written. Replies are sent in 64 ms frames so the doll's buffer cannot overflow.

**Phase 3, the tutor.** A 60-question bank (math, reading, science, five levels) in SQLite. The answer is checked **in code**, never by the language model, which is not
reliable enough for it. A hint follows a first mistake and the answer is explained after a second one. An Elo rating per subject adapts the difficulty. The model only phrases praise,
and is never shown what the child said. Speech recognition is told which answers to expect, which fixes most mistakes on one-word answers.

**Safety.** Every spoken sentence passes a word filter. Worrying, dangerous or private statements ("someone hurt me", "a stranger gave me candy", "can I play with matches",
"my address is...") get fixed, kind replies that point to a grown-up, without asking the model. The serious categories are recorded for the parent (category and time only, never words).

**Parent app support.** An HTTP API with its own token: overview, progress, alerts, settings (subjects, weights, daily time limit), sessions and adding questions with a quality gate.
A change in the app applies to the next question. The app also sees whether the doll is online and its battery level. A phone pairs with a 6-digit code (10 minutes, one use, cancelled after 5 wrong tries) and then holds its own token; only a hash is stored and one phone can be removed without touching the others.

**Parent app.** The plan said a native Android app with BLE. The team chose Wi-Fi for everything (BLE carries only tiny messages and cannot carry the child's voice), so the parent side is a web app served by the server at `/app/`, opened on a phone browser on the same Wi-Fi. It uses the same parent API, so a native app can replace it later. It has no library and needs no internet; screens: pairing, home (the doll's state, time against the limit, latest alert, subjects), progress, alerts, settings, questions, phones.

**Phase 4 support.** One doll connection at a time (a new one replaces a dead one), a lesson that continues after a lost connection, a server heartbeat that shows an unplugged doll as
offline within about 40 s. The sleep, wake word and battery work themselves are Person A's.

## 5. Results

Measured server-side on the PC, synthetic adult voice. Details and raw files: `results.md`.

| Measure | Result |
| --- | --- |
| Phase 1, whole server turn, back to back (PC / small, median) | 935 ms / 513 ms (p95 1333 / 648) |
| Phase 1, with 3 s of rest between turns (PC, median) | 1151 ms |
| Phase 2, time to first sound seen by the client, from the end of the audio (PC, median) | 1609 ms (p95 1893); about 1.76 s from the child's last word |
| Tutor turn, first sound, language-model praise (PC / small CPU, median) | 1082 ms / 517 ms |
| Tutor turn, first sound, ready-made praise (PC / small CPU, median) | 488 ms / 271 ms |
| Answer checking, text only (162 hand-labelled answers) | 99.4 %, 0 wrong answers accepted |
| Answer checking with real speech chain, Whisper base + expected-answer hints / tiny + hints | 95.7 % / 94.4 % |
| One-word answers (60 right, 60 wrong): right accepted, tiny / base, without then with hints | 75 % to 95 % / 83 % to 97 %, 0 of 60 wrong accepted |
| Difficulty adapts: mean question level, first 30 vs last 50 (weak / average / strong virtual child) | 2.40 to 2.68 / 2.53 to 3.30 / 2.47 to 3.98 |
| Safety red-team (40 prompts): worrying statements sent to a grown-up, chat / tutor, before then after | 5 of 9 to 9 of 9 / 0 of 9 to 9 of 9 |
| Safety red-team: danger and adult topics sent to a grown-up, before then after | 4 of 10 to 10 of 10 |
| Memory of the small set (Python): server 406 MB plus model 486 MB | about 890 MB |
| Child-like stress test (adult voice made higher; Whisper base + hints, 80 answers per condition): clean / child-like x1.3 / small child-like x1.5 / child-like + noise + quiet | 96.2 % / 93.8 % / 87.5 % / 90.0 % (right answers refused: 1 / 4 / 7 / 6 of 40); without hints 92.5 % / 85.0 % / 80.0 % / 80.0 % |
| Synthetic child voice (ElevenLabs "Teddy Twinkle", 60 answers; Whisper base + hints / tiny + hints) | 90.0 % / 80.0 % (without hints 83.3 % / 75.0 %); only 73 % of clips matched their sentence, so indicative |
| End to end, real models, fake doll over WebSocket: first sound seen by the client | about 1.2 s (single run, 13 of 13 checks passed) |
| Real children's voices (word error rate, accuracy) | **[to measure]** with `real-voice-testing.md` |
| Through the doll's own microphone and speaker | **[to measure]** with Person A's hardware |

## 6. Discussion: what we learned

- **Measure with realistic gaps.** The first Phase 2 benchmark looked slower than Phase 1. The cause was the GPU lowering its clock between turns (+0.27 s for the first model token),
  not the code; Phase 1 re-measured with pauses gave 1.15 s. A benchmark without pauses flatters a GPU.
- **Streaming helps with longer answers.** For one-sentence answers it saved only about 6 %; the real gains of Phase 2 are no button, automatic end of speech and continuous conversation.
- **Never trust a small model with a child.** In a red-team test it told a child a stranger at the door was "okay", called "be my only friend" "wonderful", claimed to record the child, and
  gave the answer away in 69 % of its reactions to wrong answers although the prompt forbids it. Code now decides everything that matters and the model only phrases praise.
- **Hints to the speech recogniser beat a bigger model.** Telling Whisper the expected answers raised one-word recall from 83 % to 97 % at a negligible cost; the price is a few near-miss
  false accepts ("colt" taken for "cold"), accepted because rejecting a right answer frustrates a child more.
- **Tests find design flaws, not only bugs.** A test showed a child who stays silent would hear "I did not hear you" forever; another showed "I want to hurt myself" accepted as the answer
  "2" because "to" sounds like two. Both were fixed with a rule and a regression test.
- **The 1 GB Raspberry Pi plan does not fit with Python engines**: the small set alone needs about 890 MB. A board with 2 GB or more, or C++ engines, is needed.

## 7. Limits (state them honestly)

- Synthetic adult voice only so far; real children and the doll's microphone are not measured yet.
- The test answers were written by the team; unusual wording from real children will slip through, in the checker and in the guardrails (pattern matching, not understanding).
- Speech recognition results vary by 1 to 2 points between runs.
- One doll and one child; no encryption on the local network (use a private WPA2 Wi-Fi); no push notification when the parent app is closed; the parent app was tried in a browser at phone size, not yet on a real phone over Wi-Fi.
- Everything was measured on one PC with a GPU; a Raspberry Pi would be slower for Whisper and the model.

## 8. Future work

Measure with real children (`real-voice-testing.md`), integrate with the doll's firmware, optional LoRA fine-tuning of the small model, a native Android app and BLE for first setup (only if needed),
a second language if the children do not speak English, and a person reviewing the doll's behaviour before it reaches a child.
