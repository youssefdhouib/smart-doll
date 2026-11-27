# Results

Raw data for every run is in this folder (`phase*_*.csv` per turn, `.json` summary).
Machine: Intel Core i5-11400H, 15.7 GB RAM, RTX 3050 Laptop 4 GB, Windows 11, Python 3.11.
Questions: 20 synthetic spoken questions (Piper voice), localhost, one warm-up turn before measuring.
Only the PC server is measured so far: nothing here includes the doll (microphone, Wi-Fi, ESP32, speaker).

## Phase 1: whole reply at once (HTTP)

200 turns per profile (20 questions x 10 runs), turns back to back.

| Step (ms) | PC profile, median | PC profile, p95 | Small, CPU only, median | Small, CPU only, p95 |
| --- | --- | --- | --- | --- |
| Speech to text | 562 | 688 | 278 | 305 |
| Language model, first token | 122 | 129 | 61 | 75 |
| Language model, full reply | 269 | 492 | 167 | 270 |
| Voice (text to speech) | 82 | 249 | 61 | 116 |
| **Whole turn, server** | **935** | **1333** | **513** | **648** |
| Round trip seen by the client | 957 | 1363 | 534 | 677 |

First turn after start (cold, the language model loads into memory): PC profile 5.9 s, small profile 6.5 s.
The doll should play a "thinking" sound while the server starts, or the server should be warmed up at boot.

### The PC is faster when it never rests (important for fair comparisons)

The GPU lowers its clock when idle. A real child leaves gaps between questions, so the back-to-back numbers
above are optimistic for the PC profile. Same benchmark, same server, with 3 s of rest between turns:

| Phase 1, PC profile, median (ms) | Back to back | 3 s rest between turns | Difference |
| --- | --- | --- | --- |
| Language model, first token | 120 | 384 | +264 |
| Language model, full reply | 268 | 546 | +278 |
| **Whole turn, server** | **881** (recheck, 60 turns) | **1151** (20 turns) | **+270** |

The language model on the GPU pays about 0.27 s after every pause. The small profile runs on the CPU and does not.
**Use the "3 s rest" column when comparing phases**, because Phase 2 is measured with realistic gaps.

## Phase 2: streaming over a WebSocket

100 turns (20 questions x 5 runs). The audio is streamed in real time in 20 ms chunks, like the doll's
microphone, followed by silence. The server decides by itself when the child has finished (700 ms of silence).

| Measure (ms) | Median | p95 |
| --- | --- | --- |
| Time to first sound, seen by the client | 1609 | 1893 |
| Time to first sound, inside the server (speech to text + first sentence + voice) | 1084 | 1381 |
| End of the whole reply, seen by the client | 1633 | 1896 |

- The client time is measured from the end of the audio file. The synthetic questions end with about 150 ms of
  silence (median), so from the child's **last word** the time is about **1.76 s median**. Target was under 3 s: met.
- Server breakdown of the median turn: speech to text 499, model first token 336, model until the first sentence
  is complete about 510, voice 73.
- The end-of-speech wait (700 ms) is the price of removing the button. It can be lowered with `VAD_END_SILENCE_MS`
  at the risk of cutting children who pause while thinking.
- Sentence streaming did not shorten the first sound much (1084 ms inside the server against 1151 ms for Phase 1
  with the same pauses, about 6 % less) because these answers are a single sentence. It pays off with longer
  answers (Phase 3: feedback, then the next question). The real gains of Phase 2 are no button, automatic end of
  speech, continuous conversation and safe buffering.

### Things tried that did not help (kept for the report)

| Idea | Result | Decision |
| --- | --- | --- |
| More CPU threads for Whisper (4, 6, 8, 12) | 500 to 571 ms, the default (4) is best | Keep the default |
| Wake the GPU with a dummy model request while the child speaks | First token 385 to 202 ms with a 1.5 s lead, but 337 ms with a 3 s lead (the GPU rests again) | Dropped: unreliable, GPU only |
| Whisper on the GPU | Not tested (needs about 1 GB of CUDA libraries, PC only, no use on a Raspberry Pi) | Possible later optimisation |

## Small model set vs PC model set

| Metric | Small (Pi-sized) | PC |
| --- | --- | --- |
| Speech-to-text model | whisper tiny.en | whisper base.en |
| Language model | qwen2.5:0.5b | qwen2.5:3b |
| Voice | Piper lessac low | Piper lessac medium |
| Language model runs on | CPU only (`LLM_NUM_GPU=0`) | GPU (RTX 3050) |
| Speech-to-text time, median (ms) | 278 | 562 |
| Model first word, median (ms) | 61 | 122 |
| Whole turn, median (ms), back to back | 513 | 935 |
| Server process RAM (MB) | 406 | 558 |
| Language model size in memory (MB) | 486 | 2200 (in GPU memory) |
| Total RAM, small set (MB) | about 890 | n/a |
| Answer-checking accuracy (%) | to measure in Phase 3 | to measure in Phase 3 |

The small set needs about 890 MB for the models alone, which is more than the 1 GB spec budget
leaves once the operating system (about 120 MB) is added. A Raspberry Pi 3B+ or 4 with 1 GB would be
very tight. Use 2 GB or more, or drop the Python overhead (for example the C++ whisper.cpp).

## Phase by phase (to fill in as phases finish)

| Metric | Phase 1 | Phase 2 | Phase 3 | Phase 4 | Phase 5 | Phase 6 |
| --- | --- | --- | --- | --- | --- | --- |
| Server time before the first sound, median (s), PC profile, with pauses | 1.15 | 1.08 | | | | |
| Time to first sound seen by the client, from the last word (s) | no button: needs the doll | 1.76 | | | | |
| Lost audio chunks (%) | | | | | | |
| Answer-checking accuracy (%) | | | | | | |
| Word error rate, children (%) | | | | | | |
| Sleep current (mA) | | | | | | |
| Listening current (mA) | | | | | | |
| Battery life (days) | | | | | | |
