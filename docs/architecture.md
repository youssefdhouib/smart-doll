# Architecture

## System

```
+---------------------+   Wi-Fi WebSocket   +----------------------+    BLE    +--------------+
|  Doll (ESP32-S3)    | <-----------------> |  PC server (Python)  | <-------> |  Parent app  |
|  mic, speaker, IMU, |   audio in / out    |  STT, tutor, LLM,    |  settings |  (Android)   |
|  wake word, sleep   |                     |  TTS, SQLite         |  progress |              |
+---------------------+                     +----------------------+           +--------------+
```

## One rule everywhere

Logic sits in the middle; hardware, models, network and UI sit at the edges.
The middle never depends on the edges.

## Server (ports and adapters)

```
api/ (HTTP, WebSocket)  -->  core/ (conversation, audio, interfaces)  <--  engines/ (whisper, Qwen, Piper)
                                   ^
                          tutor/ (questions, checker, Elo, safety)   storage/ (SQLite)
```

- `core/` imports nothing outside `core/`.
- Every engine implements an interface from `core/interfaces.py`, so models are swapped by changing `.env`.
- `main.py` is the only file that chooses the concrete engines.
- Unit tests use fake engines and need no models.

### One conversation turn (Phase 2, streaming)

```
doll microphone --binary frames--> api/ws.py --> EndOfSpeechDetector (700 ms of silence = the question is over)
                                          |
                                          v
                              Conversation.stream()   (holds the model lock)
                                1. engines/whisper_stt     audio -> text
                                2. engines/ollama_llm      text -> words, one by one
                                3. SentenceSplitter        words -> complete sentences
                                4. engines/piper_tts       each sentence -> 16 kHz audio
                                          |
doll speaker <--frames of 64 ms-- api/ws.py   (the first sentence is heard while the next is still being written)
```

Phase 1 (`POST /talk`) runs the same steps but returns only when the whole reply is ready; it is kept
as the baseline of the benchmarks. Both modes share the engines and one lock (one doll, one model).

## Firmware

- `main/` holds the state machine: DEEP_SLEEP -> KWS_LISTEN -> STREAMING -> SPEAKING.
- Each component in `components/` does one job and never calls another component directly.

## App

- `ui/` -> `domain/` -> `data/ble/`. The `domain/` layer is plain Kotlin with no Android imports.
