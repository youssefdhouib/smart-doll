"""Generate the 20 benchmark questions as 16 kHz mono WAV files with Piper.

They are synthetic voices, so they are repeatable (the same audio for every phase and every
model set). Real child recordings are added later in tests/samples/children/.
"""

from __future__ import annotations

from pathlib import Path

from doll_server.config import Settings
from doll_server.core.audio import SAMPLE_RATE, pcm16_to_wav, resample_pcm16
from doll_server.engines.piper_tts import PiperTTS

QUESTIONS = [
    "What is two plus three?",
    "What is seven minus four?",
    "How many legs does a dog have?",
    "What color is the sky?",
    "What sound does a cow make?",
    "Can you count to five?",
    "What comes after the letter B?",
    "What is the biggest animal in the world?",
    "How many days are in a week?",
    "What do plants need to grow?",
    "What is ten plus ten?",
    "Which is bigger, an elephant or a mouse?",
    "What is the opposite of hot?",
    "How many fingers do I have on one hand?",
    "What is the first letter of apple?",
    "What do bees make?",
    "What shape is a ball?",
    "What season comes after winter?",
    "How many wheels does a bicycle have?",
    "Where does the sun go at night?",
]


def main() -> None:
    settings = Settings(model_profile="pc")
    tts = PiperTTS(settings.models_dir / "piper" / f"{settings.tts_voice}.onnx")
    out = Path(__file__).resolve().parents[1] / "tests" / "samples"
    out.mkdir(parents=True, exist_ok=True)
    for i, question in enumerate(QUESTIONS, start=1):
        pcm = resample_pcm16(tts.synthesize(question), tts.sample_rate, SAMPLE_RATE)
        path = out / f"q{i:02d}.wav"
        path.write_bytes(pcm16_to_wav(pcm, SAMPLE_RATE))
        print(f"{path.name}: {question}")


if __name__ == "__main__":
    main()
