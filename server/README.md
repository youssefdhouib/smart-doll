# Smart Doll server (Person B)

The PC "brain": receives the child's voice, understands it, decides the answer and sends back speech.

## Architecture

```
api/  ──►  core/  ◄──  engines/
            ▲
          tutor/, storage/
```

- `core/` is pure logic and imports nothing from the other folders.
- `engines/` implement the interfaces in `core/interfaces.py` (faster-whisper, Qwen via Ollama, Piper).
- `api/` is a thin HTTP / WebSocket layer.
- `main.py` is the only place that chooses which engines to use.

## Setup

Needs Python 3.11+, [Ollama](https://ollama.com) running, and about 3 GB of disk for the models.

```powershell
cd server
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env            # then change DOLL_TOKEN
python scripts/download_models.py pc      # or: small | all
```

## Run

```powershell
uvicorn doll_server.main:create_app --factory --host 0.0.0.0 --port 8000
```

The first turn is slow (Qwen loads into memory). Allow the port through the Windows Firewall so the doll can connect.

## Model profiles

Set `MODEL_PROFILE` in `.env`. Any single model can still be overridden there.

| Profile | Speech to text | Language model | Voice | Use |
| --- | --- | --- | --- | --- |
| `small` | whisper tiny.en | qwen2.5:0.5b | Piper lessac low | Fits a 1 GB Raspberry Pi |
| `pc` | whisper base.en | qwen2.5:3b | Piper lessac medium | Best quality on the PC |

## What the doll does (`TUTOR_MODE`)

- `talk_first` (default): after the wake word the doll asks "Do you want to talk, or play a question game?".
  Talking is free conversation with the language model (one or two short kind sentences, guardrails first, safety
  filter on every sentence). "Let's play", "quiz me" or "ask me a question" starts the lesson below; the doll also
  offers it every `TALK_OFFER_AFTER` (3) talking turns. "Let's talk" goes back to talking, "stop" ends it. Talking time
  counts towards the parent's daily limit; nothing said while talking is saved. Code: `tutor/companion.py`.
- `tutor`: runs a lesson straight away. It asks a question from the bank (`data/questions_seed.json`, 60
  questions: math, reading, science, levels 1 to 5), checks the spoken answer **in code**, gives a hint after a
  first mistake, reveals the answer after a second one, and adapts the difficulty with an Elo rating per subject.
  The language model only phrases one short kind sentence and never sees what the child said.
  The child can say "repeat", "hint", "I don't know", "skip" or "stop".
- `chat`: free conversation with the language model (the Phase 1 and 2 baseline).

Results (which question, right or wrong, the level) are saved in `data/tutor.db`. Nothing the child said is stored.
Every sentence passes a safety word filter before it is spoken, in both modes.

Safety (both modes): when a child says something worrying, dangerous or private ("someone hurt me", "a stranger gave
me candy", "can I play with matches", "my address is..."), `tutor/guardrails.py` answers with fixed, kind sentences that
point to a grown-up, without asking the language model. The serious categories are noted in the `alerts` table (category
and time only) for the parent app. The language model only phrases praise. Tested with a 40-prompt red-team
(`benchmarks/scripts/bench_redteam.py`); this is a safety net based on patterns, not a promise.

## API

| Endpoint | Description |
| --- | --- |
| `GET /health` | Status and the models in use. No token needed. |
| `POST /talk` | Body: WAV (16-bit PCM, any rate, 0.2 to 30 s). Header `Authorization: Bearer <DOLL_TOKEN>`. Returns the spoken reply as WAV, with step timings in the `X-Timings` header. |

Errors: `401` wrong token, `400` invalid or too short audio, `413` too long, `503` a speech engine failed.

| Endpoint | Description |
| --- | --- |
| `GET/PUT /api/v1/...` | The parent app: overview, progress, sessions, alerts, settings, questions. Own token (`PARENT_TOKEN`). Guide: [`docs/parent-api.md`](../docs/parent-api.md), live documentation at `/docs`. |
| `WS /ws` | Streaming. The doll sends microphone audio continuously; the server detects the end of the question and streams the spoken reply sentence by sentence. Messages and rules: [`docs/protocol.md`](../docs/protocol.md). |

Replies are always 16 kHz, 16-bit, mono PCM (the protocol format), whichever voice is used.

## Tests

```powershell
pytest                       # fast unit tests, fake engines, no models needed
pytest -m integration        # real models (small profile), needs Ollama + downloads
python tests/test_client.py tests/samples/q01.wav     # act as the doll
```

## Logs and benchmarks

Every turn appends its step timings (never the child's words) to `logs/turns.jsonl`.
The benchmarks are `benchmarks/scripts/bench_phase1.py` (HTTP) and `bench_phase2.py` (WebSocket,
audio streamed in real time); results go to `benchmarks/results/`.
