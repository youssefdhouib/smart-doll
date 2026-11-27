# Protocol (DRAFT, to agree between A, B and C)

This file is the contract between the three parts. Change it only when everyone affected agrees.

## 1. Audio format (doll <-> server)

- PCM, 16-bit signed, little-endian, mono, 16 000 Hz, both directions.
- One audio chunk = 20 ms = 320 samples = 640 bytes.

## 2. Phase 1: HTTP

`POST http://<pc-ip>:8000/talk`

- Request body: a WAV file in the format above. Header `Authorization: Bearer <DOLL_TOKEN>`.
- Response: a WAV file with the spoken reply, same format.
- Response header `X-Timings`: JSON with the time of each step in milliseconds.

## 3. Phase 2+: WebSocket

`ws://<pc-ip>:8000/ws?token=<DOLL_TOKEN>`

Binary frames carry audio chunks. Text frames carry JSON control messages.

Doll -> server:

| Message | Meaning |
| --- | --- |
| `{"type":"hello","device":"doll-01","fw":"0.1.0"}` | Sent once after connecting |
| `{"type":"start"}` | The child starts speaking; binary audio follows |
| `{"type":"end"}` | Optional: end of speech (the server also detects it) |

Server -> doll:

| Message | Meaning |
| --- | --- |
| `{"type":"thinking"}` | Speech received, reply being prepared (LED: thinking) |
| `{"type":"reply_start"}` | Binary reply audio follows (unmute the speaker) |
| `{"type":"reply_end"}` | Reply finished (mute, go back to listening) |
| `{"type":"error","message":"..."}` | Something failed |

## 4. BLE (server <-> parent app)

GATT service `Smart Doll` (UUIDs to be fixed by Person C):

| Characteristic | Properties | Content (JSON for now) |
| --- | --- | --- |
| Progress | Read, Notify | `{"skill":"addition","level":1240,"answers":12,"correct":9}` |
| Config | Write | `{"subjects":["math","science"],"daily_limit_min":20}` |

Pairing: LE Secure Connections with passkey; the doll speaks the 6-digit code aloud.
