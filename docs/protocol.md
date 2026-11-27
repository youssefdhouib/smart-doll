# Protocol (DRAFT v0.2, to agree between A, B and C)

This file is the contract between the three parts. Change it only when everyone affected agrees.
Sections 1 to 3 are implemented and tested on the server (Person B). Section 4 is still a proposal.

## 1. Audio format (doll <-> server)

- PCM, 16-bit signed, little-endian, mono, **16 000 Hz**, both directions. The server always
  sends replies at 16 kHz, whatever voice it uses internally.
- Recommended chunk: 20 ms = 320 samples = 640 bytes. Any size that is a whole number of
  samples (even number of bytes) is accepted.
- Microphone note for Person A: the INMP441 gives 24-bit samples in 32-bit slots. Shift them
  down to 16-bit before sending. If speech is too quiet, the server's `VAD_MIN_RMS` (default 300)
  can be lowered; tell Person B what loudness the real microphone produces.

## 2. Phase 1: HTTP (one whole recording per request)

`POST http://<pc-ip>:8000/talk`

- Header `Authorization: Bearer <DOLL_TOKEN>`.
- Request body: a WAV file (16-bit PCM). Other sample rates and stereo are converted. Length from
  0.2 s to 30 s.
- Response `200`: a WAV file with the spoken reply (16 kHz, 16-bit, mono) and header `X-Timings`
  (JSON, milliseconds per step).
- Errors: `401` wrong token, `400` invalid or too short audio, `413` too long, `503` a speech
  engine failed (the doll should play a canned "sorry" sound).

`GET /health` (no token) returns the active models.

## 3. Phase 2: WebSocket (streaming)

`ws://<pc-ip>:8000/ws` with header `Authorization: Bearer <DOLL_TOKEN>`
(or `?token=<DOLL_TOKEN>` in the URL). A wrong token closes the connection with code 1008.

Binary frames carry audio. Text frames carry JSON control messages.

### Doll -> server

| Message | Meaning |
| --- | --- |
| `{"type":"hello"}` | Optional. The server answers `ready`. |
| `{"type":"start"}` | A new conversation starts: forget any audio not yet answered, leave `idle`, and **begin a new lesson**. The server answers at once with `reply_start`, the greeting and the first question as audio, then `reply_end` (no `thinking`, nobody asked anything). In free-chat mode it sends nothing. Send it when the doll wakes up (wake word or shake), then play the reply, then stream the microphone. |
| `{"type":"end"}` | Optional: the doll forces the end of the question (for example a button release). |
| `{"type":"status","battery":87}` | Optional: the battery level, a whole number 0 to 100 (anything else is ignored). Send it when the doll wakes and about every 5 minutes. The parent app shows it. |
| binary PCM | The microphone, streamed continuously. **The server decides when the child has finished** (700 ms of silence), so the doll does not need to. |

### Server -> doll

| Message | Meaning |
| --- | --- |
| `{"type":"ready"}` | Answer to `hello`. |
| `{"type":"thinking"}` | The question was received, the reply is being prepared (LED: thinking). |
| `{"type":"reply_start","sample_rate":16000}` | Binary reply audio follows. Unmute the amplifier. |
| binary PCM | The spoken reply, in frames of at most 2048 bytes (64 ms). Play them as they arrive. |
| `{"type":"reply_end"}` | The reply is finished. Mute the amplifier, go back to listening. |
| `{"type":"idle"}` | Nobody spoke twice in a row. The server ignores audio until `start`. The doll may go to sleep. |
| `{"type":"error","message":"..."}` | A speech engine failed. Treat as the end of the reply and keep the connection. |

### Rules for the doll (Person A)

1. **Stop streaming the microphone while the reply plays** (or the doll will hear itself). Resume
   after `reply_end`.
2. Frames can arrive faster than they play: keep a ring buffer of at least 0.5 s (16 000 bytes) and
   read from the socket only when there is room; TCP flow control does the rest.
3. After `idle`, send `start` before streaming again. `start` makes the doll speak first (greeting and a
   question), so the child never has to say a magic word to begin.
4. The server needs a few seconds at startup to load its models. Connect only after `GET /health` answers.
5. One connection can carry many turns. **Reconnect with the same token if it drops** (Wi-Fi lost, server restarted). The server keeps the
   lesson, so a doll that reconnects and just keeps streaming continues the same question; a doll that wakes up from sleep sends `start`
   for a new lesson. A lesson in progress is lost only if the server itself restarts.
6. **Only one doll connection at a time.** A new connection replaces an old one (which may be dead without the server knowing yet): the
   old one is closed with close code **4000**. If the doll receives 4000 it must NOT reconnect straight away (another connection took
   over), or two connections would keep kicking each other out.
7. **Heartbeat:** the server sends a WebSocket ping every 20 seconds and drops the connection if no pong comes back within 20 seconds.
   The ESP32 WebSocket client must answer pings (most libraries, including the ESP-IDF `esp_websocket_client`, do it by default).
   A doll that loses Wi-Fi or whose battery dies therefore shows as offline in the parent app within about 40 seconds.
8. Never rely on the text of `error`; show a generic failure.

### Example turn

```
doll   -> {"type":"hello"}
server -> {"type":"ready"}
doll   -> [binary frames: the child asks "What color is the sky?" then 0.7 s of silence]
server -> {"type":"thinking"}
server -> {"type":"reply_start","sample_rate":16000}
server -> [binary frames: "The sky is usually blue."]
server -> [binary frames: "It can look orange at sunset."]
server -> {"type":"reply_end"}
```

## 4. Parent app (server <-> phone): HTTP implemented, BLE later

**Implemented and tested:** the parent app talks to the server over HTTP on the local Wi-Fi, with its own `PARENT_TOKEN`.
The full guide with every call and JSON example is [`parent-api.md`](parent-api.md) (also live at `http://<pc-ip>:8000/docs`).

The BLE description below is the original proposal. If Person C builds a BLE adapter, it should expose the same functions
(`server/src/doll_server/parent/service.py`) with the same JSON as the HTTP calls.

### BLE proposal (not built)

GATT service `Smart Doll` (UUIDs to be fixed by Person C):

| Characteristic | Properties | Content (JSON for now) |
| --- | --- | --- |
| Progress | Read, Notify | `{"skill":"addition","level":1240,"answers":12,"correct":9}` |
| Config | Write | `{"subjects":["math","science"],"daily_limit_min":20}` |

Pairing: LE Secure Connections with passkey; the doll speaks the 6-digit code aloud.

Alerts are available now over HTTP (`GET /api/v1/alerts`, see `parent-api.md`): category, readable message and time, never what the child said.
