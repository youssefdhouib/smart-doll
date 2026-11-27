"""Download the models of a profile into server/models/ (they are never stored in git).

Usage:  python scripts/download_models.py [small|pc|all]
"""

from __future__ import annotations

import subprocess
import sys

from doll_server.config import PROFILES, Settings


def download(profile: str) -> None:
    settings = Settings(model_profile=profile)
    print(f"\n== Profile '{profile}': {PROFILES[profile]}")

    from faster_whisper import download_model

    print(f"-> whisper {settings.stt_model}")
    download_model(settings.stt_model, cache_dir=str(settings.models_dir / "whisper"))

    print(f"-> piper voice {settings.tts_voice}")
    voices = settings.models_dir / "piper"
    voices.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "piper.download_voices", "--download-dir", str(voices), settings.tts_voice],
        check=True,
    )

    print(f"-> ollama {settings.llm_model}")
    import ollama

    for status in ollama.Client(host=settings.ollama_host).pull(settings.llm_model, stream=True):
        if status.status and not status.total:
            print("  ", status.status)


if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "pc"
    for name in PROFILES if choice == "all" else [choice]:
        download(name)
    print("\nDone.")
