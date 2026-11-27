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

## Firmware

- `main/` holds the state machine: DEEP_SLEEP -> KWS_LISTEN -> STREAMING -> SPEAKING.
- Each component in `components/` does one job and never calls another component directly.

## App

- `ui/` -> `domain/` -> `data/ble/`. The `domain/` layer is plain Kotlin with no Android imports.
