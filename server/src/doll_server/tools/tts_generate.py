"""Generate the test answers with a cloud text-to-speech voice (ElevenLabs), on the USER'S OWN account.

The API key is read from the environment variable ELEVENLABS_API_KEY of the person who runs the script. It is never
written to a file, never printed, never put in an error message, and never sent anywhere except the ElevenLabs API.

The audio is requested as raw 16 kHz, 16-bit mono PCM (the project's format) and wrapped in a WAV file.
These are SYNTHETIC voices: call them "synthetic child voices" in a report, never "children".
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx

from ..core.audio import SAMPLE_RATE, pcm16_to_wav
from .voices import MANIFEST_FIELDS, Prompt, read_manifest, write_manifest

API = "https://api.elevenlabs.io/v1/text-to-speech"
KEY_VARIABLE = "ELEVENLABS_API_KEY"
DEFAULT_MODEL = "eleven_multilingual_v2"
_VOICE_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")
MAX_ATTEMPTS = 4


class GenerationError(RuntimeError):
    """Something went wrong; the message is safe to show (it never contains the key)."""


def read_key(environ: dict[str, str] | None = None) -> str:
    key = (environ if environ is not None else os.environ).get(KEY_VARIABLE, "").strip()
    if not key:
        raise GenerationError(
            f"No API key found. Set {KEY_VARIABLE} in YOUR OWN PowerShell window (see docs/real-voice-testing.md); never paste it into a chat."
        )
    return key


def check_voice_id(voice_id: str) -> str:
    """A voice id goes into a web address, so only plain letters and digits are accepted."""
    if not _VOICE_ID.match(voice_id):
        raise GenerationError(f"'{voice_id}' does not look like an ElevenLabs voice id (about 20 letters and digits)")
    return voice_id


def make_caller(
    key: str, voice_id: str, model: str = DEFAULT_MODEL, client: httpx.Client | None = None, wait: Callable[[float], None] = time.sleep
) -> Callable[[str], bytes]:
    """A function text -> raw 16 kHz PCM. Retries on 'too many requests' and temporary server errors."""
    check_voice_id(voice_id)
    http = client or httpx.Client(timeout=60)

    def call(text: str) -> bytes:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = http.post(
                    f"{API}/{voice_id}",
                    params={"output_format": "pcm_16000"},
                    headers={"xi-api-key": key, "Content-Type": "application/json"},
                    json={"text": text, "model_id": model},
                )
            except httpx.HTTPError as error:  # network trouble: say what kind, never print the request (it holds the key)
                if attempt == MAX_ATTEMPTS:
                    raise GenerationError(f"could not reach ElevenLabs ({type(error).__name__})") from None
                wait(2.0 * attempt)
                continue
            if response.status_code == 200:
                return response.content
            if response.status_code in (429, 500, 502, 503) and attempt < MAX_ATTEMPTS:
                wait(2.0 * attempt)
                continue
            raise GenerationError(_explain(response.status_code))
        raise GenerationError("too many attempts")  # unreachable, keeps the type checker calm

    return call


def _explain(status: int) -> str:
    return {
        401: "ElevenLabs rejected the API key (wrong, expired or without permission for text to speech)",
        402: "ElevenLabs says the plan or credits do not allow this request",
        403: "ElevenLabs refused: the key may lack permission, or this voice is not available to your account",
        404: "ElevenLabs does not know this voice id (add the voice to 'My Voices' in your account first)",
        422: "ElevenLabs could not accept the request (voice id, model or text)",
        429: "ElevenLabs says too many requests: wait a minute and run again (finished clips are kept)",
    }.get(status, f"ElevenLabs answered with error {status}")


def characters_needed(prompts: Sequence[Prompt]) -> int:
    return sum(len(p.said) for p in prompts)


def generate_clips(
    prompts: Sequence[Prompt], call: Callable[[str], bytes], out_dir: Path, label: str, max_characters: int = 2000
) -> list[dict[str, Any]]:
    """Make one WAV per prompt (skipping the ones already made) and keep a manifest. Stops at the first error, keeping what exists."""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.csv"
    entries = [{k: v for k, v in e.items() if k in MANIFEST_FIELDS} for e in read_manifest(manifest_path)] if manifest_path.exists() else []
    done = {e["file"] for e in entries}

    todo = [p for p in prompts if f"{p.index:02d}.wav" not in done]
    if characters_needed(todo) > max_characters:
        raise GenerationError(
            f"this would send {characters_needed(todo)} characters, above the limit of {max_characters}: raise --max-characters if you really mean it"
        )

    for p in todo:
        pcm = call(p.said)
        if not pcm or len(pcm) % 2:
            raise GenerationError(f"ElevenLabs returned unusable audio for prompt {p.index}")
        name = f"{p.index:02d}.wav"
        (out_dir / name).write_bytes(pcm16_to_wav(pcm, SAMPLE_RATE))
        entries.append({"file": name, "speaker": label, "age_group": label, "kind": p.kind, "accepted": p.accepted, "said": p.said, "label": p.label})
        write_manifest(manifest_path, entries)  # after every clip: nothing is lost if it stops
    return entries
