# Smart Doll server (Person B)

The PC "brain": receives the child's voice, understands it, decides the tutor's answer and sends back speech.

## Architecture

```
api/  ──►  core/  ◄──  engines/
            ▲
          tutor/, storage/
```

- `core/` is pure logic and imports nothing from the other folders.
- `engines/` implement the interfaces in `core/interfaces.py` (whisper, Qwen via Ollama, Piper).
- `api/` is a thin HTTP / WebSocket layer.
- `main.py` is the only place that chooses which engines to use.

## Setup

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
python scripts/download_models.py
uvicorn doll_server.main:app --reload
```
