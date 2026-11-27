# Results

Raw data for every run is in this folder (`phase*_*.csv` per turn, `.json` summary).
Machine: Intel Core i5-11400H, 15.7 GB RAM, RTX 3050 Laptop 4 GB, Windows 11, Python 3.11.
Method: 20 recorded questions x 10 runs = 200 turns, one warm-up turn first, localhost HTTP.

## Phase 1: server side only

These numbers cover the PC server (speech to text, language model, voice). They do NOT yet include
the doll: recording, uploading the whole file over the serial or Wi-Fi link and playing the reply.
Those are added once the firmware runs.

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

## Small model set vs PC model set

| Metric | Small (Pi-sized) | PC |
| --- | --- | --- |
| Speech-to-text model | whisper tiny.en | whisper base.en |
| Language model | qwen2.5:0.5b | qwen2.5:3b |
| Voice | Piper lessac low | Piper lessac medium |
| Language model runs on | CPU only (`LLM_NUM_GPU=0`) | GPU (RTX 3050) |
| Speech-to-text time, median (ms) | 278 | 562 |
| Model first word, median (ms) | 61 | 122 |
| Whole turn, median (ms) | 513 | 935 |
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
| Server turn time, median (s), PC profile | 0.94 | | | | | |
| Time to first sound, whole system (s) | | | | | | |
| Lost audio chunks (%) | | | | | | |
| Answer-checking accuracy (%) | | | | | | |
| Word error rate, children (%) | | | | | | |
| Sleep current (mA) | | | | | | |
| Listening current (mA) | | | | | | |
| Battery life (days) | | | | | | |
