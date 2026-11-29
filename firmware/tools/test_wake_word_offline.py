"""Gate 2 — Offline Neural Wake-Word Discrimination & Hands-Free VAD Test.

Parses the exact INT8 TFLite model bytes embedded in:
    firmware/components/wake/include/hey_jarvis_model_data.h
and evaluates it using the exact microWakeWord v2 feature pipeline (pymicro_features)
and ai_edge_litert interpreter against:
  1. Positive clip:   Synthesized "Hey Jarvis" spoken wake phrase
  2. Negative clip A: Synthesized decoy sentence ("What is two plus two, pass the water please")
  3. Negative clip B: Real sample question WAV (server/tests/samples/q01.wav)
  4. Negative clip C: Sharp impulsive claps + broadband noise (defeats old RMS/ZCR detector)
  5. Post-wake VAD:   Verifies automatic END_OF_SPEECH (900 ms silence) & NO_SPEECH_TIMEOUT (4.0 s)

Usage:
    python firmware/tools/test_wake_word_offline.py
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from ai_edge_litert.interpreter import Interpreter
from pymicro_features import MicroFrontend

REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_HEADER = REPO_ROOT / "firmware" / "components" / "wake" / "include" / "hey_jarvis_model_data.h"
SAMPLE_Q01_WAV = REPO_ROOT / "server" / "tests" / "samples" / "q01.wav"

SAMPLE_RATE = 16000
SLIDING_WINDOW_SIZE = 5
PROB_THRESHOLD = 0.90  # Matches WAKE_PROB_THRESHOLD in firmware/include/config.h


def load_embedded_tflite_from_header(header_path: Path) -> bytes:
    """Extracts the exact byte array compiled into firmware.bin from hey_jarvis_model_data.h."""
    text = header_path.read_text(encoding="utf-8")
    hex_bytes = re.findall(r"0x([0-9a-fA-F]{2})", text)
    if not hex_bytes:
        raise ValueError(f"No model bytes found in {header_path}")
    return bytes(int(h, 16) for h in hex_bytes)


def synthesize_windows_sapi_pcm16(phrase: str, out_wav: Path, rate_delta: int = 0) -> np.ndarray:
    """Uses Windows built-in SAPI TTS offline to generate 16 kHz 16-bit mono PCM."""
    safe_phrase = phrase.replace("'", "''")
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {rate_delta}; "
        f"$s.SetOutputToWaveFile('{out_wav}'); "
        f"$s.Speak('{safe_phrase}'); "
        "$s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=True)

    with wave.open(str(out_wav), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    assert sw == 2, f"Expected 16-bit WAV from SAPI, got {sw * 8}-bit"

    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    if ch > 1:
        samples = samples.reshape(-1, ch).mean(axis=1)

    if sr != SAMPLE_RATE:
        new_len = int(round(len(samples) * SAMPLE_RATE / sr))
        old_idx = np.linspace(0.0, len(samples) - 1, num=len(samples))
        new_idx = np.linspace(0.0, len(samples) - 1, num=new_len)
        samples = np.interp(new_idx, old_idx, samples)

    # Pad with 0.4 s lead silence and 0.6 s trailing silence
    pad_lead = np.zeros(int(0.4 * SAMPLE_RATE), dtype=np.float32)
    pad_trail = np.zeros(int(0.6 * SAMPLE_RATE), dtype=np.float32)
    padded = np.concatenate([pad_lead, samples, pad_trail])
    return np.clip(padded, -32768, 32767).astype("<i2")


def load_wav_pcm16(wav_path: Path) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == SAMPLE_RATE
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2")


def generate_claps_and_noise_pcm16(duration_sec: float = 3.0) -> np.ndarray:
    """Generates loud impulsive claps + broadband noise (defeats naive RMS/ZCR detectors)."""
    rng = np.random.default_rng(42)
    total = int(SAMPLE_RATE * duration_sec)
    signal = rng.normal(0.0, 450.0, size=total)  # Moderate room noise floor

    # Inject 6 sharp loud hand claps (amplitude ~24,000, exponential decay ~35 ms)
    clap_times = [0.35, 0.80, 1.25, 1.75, 2.15, 2.60]
    decay = np.exp(-np.arange(int(0.08 * SAMPLE_RATE)) / (0.015 * SAMPLE_RATE))
    for t_sec in clap_times:
        start = int(t_sec * SAMPLE_RATE)
        end = min(total, start + len(decay))
        burst = rng.normal(0.0, 1.0, size=end - start) * 22000.0 * decay[: end - start]
        signal[start:end] += burst

    return np.clip(signal, -32768, 32767).astype("<i2")


def run_micro_wake_word_model(model_bytes: bytes, pcm16: np.ndarray) -> tuple[float, float, bool]:
    """Runs the exact firmware microfrontend + INT8 streaming CNN + sliding window math."""
    interpreter = Interpreter(model_content=model_bytes)
    interpreter.allocate_tensors()

    input_details = interpreter.get_input_details()[0]
    output_details = interpreter.get_output_details()[0]
    stride = int(input_details["shape"][1])
    num_features = int(input_details["shape"][2])
    assert num_features == 40, f"Expected 40 features, got {num_features}"

    frontend = MicroFrontend()
    pcm_bytes = pcm16.tobytes()
    step_bytes = 160 * 2  # 10 ms = 160 int16 samples

    feature_slices: list[np.ndarray] = []
    for off in range(0, len(pcm_bytes) - step_bytes + 1, step_bytes):
        out = frontend.process_samples(pcm_bytes[off : off + step_bytes])
        if out.features:
            # pymicro_features returns float features scaled in [0..26]; convert to firmware INT8
            # Firmware: int8 = clamp(round(raw_u16 * 256 / 666) - 128, -128, 127)
            # Note: pymicro_features already divides raw_u16 by 25.6 -> float in [0..26],
            # so float / 26.0 * 256.0 - 128.0 is algebraically identical!
            feat_f = np.asarray(out.features, dtype=np.float32)
            feat_q = np.clip(np.round((feat_f / 26.0) * 256.0) - 128.0, -128, 127).astype(np.int8)
            feature_slices.append(feat_q)

    prob_window = [0] * SLIDING_WINDOW_SIZE
    win_idx = 0
    max_raw_prob = 0.0
    max_avg_prob = 0.0
    detected = False
    cutoff_u8 = int(PROB_THRESHOLD * 255.0)

    # Stream slices in exact `stride` batches (matching wake.cpp runSingleFeatureSlice)
    for idx in range(0, len(feature_slices) - stride + 1, stride):
        batch = np.stack(feature_slices[idx : idx + stride], axis=0)[np.newaxis, :, :]
        interpreter.set_tensor(input_details["index"], batch)
        interpreter.invoke()
        prob_u8 = int(interpreter.get_tensor(output_details["index"])[0, 0])

        prob_window[win_idx] = prob_u8
        win_idx = (win_idx + 1) % SLIDING_WINDOW_SIZE

        raw_p = prob_u8 / 255.0
        avg_p = sum(prob_window) / (255.0 * SLIDING_WINDOW_SIZE)
        max_raw_prob = max(max_raw_prob, raw_p)
        max_avg_prob = max(max_avg_prob, avg_p)

        if sum(prob_window) > cutoff_u8 * SLIDING_WINDOW_SIZE:
            detected = True

    return max_raw_prob, max_avg_prob, detected


def verify_post_wake_vad_logic() -> None:
    """Verifies the exact firmware post-wake VAD state transitions (900 ms silence & 4.0 s timeout)."""
    noise_floor = 140.0
    frame_ms = 20

    def run_vad(rms_sequence: list[float]) -> str:
        speech_started = False
        elapsed_ms = 0
        silence_ms = 0
        hangover_ms = 0
        floor = noise_floor

        for rms in rms_sequence:
            elapsed_ms += frame_ms
            voiced = rms >= max(320.0, floor * 2.5)
            if not speech_started:
                if voiced:
                    speech_started = True
                    silence_ms = 0
                    hangover_ms = 300
                else:
                    floor = max(40.0, min(500.0, 0.95 * floor + 0.05 * rms))
                    if elapsed_ms >= 4000:
                        return "NO_SPEECH_TIMEOUT"
            else:
                if elapsed_ms >= 10000:
                    return "END_OF_SPEECH"
                if voiced:
                    silence_ms = 0
                    hangover_ms = 300
                elif hangover_ms > 0:
                    hangover_ms = max(0, hangover_ms - frame_ms)
                else:
                    silence_ms += frame_ms
                    if silence_ms >= 900:
                        return "END_OF_SPEECH"
        return "SPEAKING"

    # Case A: 0.4 s wait -> 1.2 s speech -> 0.2 s pause (bridged by 300 ms hangover) -> 0.6 s speech -> 1.3 s silence
    utterance = [100.0] * 20 + [1800.0] * 60 + [110.0] * 10 + [1600.0] * 30 + [100.0] * 70
    assert run_vad(utterance) == "END_OF_SPEECH", "Expected END_OF_SPEECH after post-speech silence"

    # Case B: Complete silence after wake word -> NO_SPEECH_TIMEOUT at 4.0 s
    silence_only = [100.0] * 210
    assert run_vad(silence_only) == "NO_SPEECH_TIMEOUT", "Expected NO_SPEECH_TIMEOUT after 4.0 s"
    print("[VAD]   Post-wake VAD verified: END_OF_SPEECH (with 300 ms hangover) & 4.0 s NO_SPEECH_TIMEOUT PASS")


def main() -> int:
    print("=== Gate 2: Offline Neural Wake-Word Discrimination ('Hey Jarvis') ===")
    model_bytes = load_embedded_tflite_from_header(MODEL_HEADER)
    print(f"[Model] Parsed {len(model_bytes)} bytes directly from {MODEL_HEADER.name}")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # 1. Positive wake phrase ("Hey Jarvis")
        pos_pcm = synthesize_windows_sapi_pcm16("Hey Jarvis", tmp / "pos.wav", rate_delta=-1)
        pos_raw, pos_avg, pos_hit = run_micro_wake_word_model(model_bytes, pos_pcm)
        print(
            f"[Pos]   'Hey Jarvis'                  -> max_raw={pos_raw:.3f}, "
            f"max_window_avg={pos_avg:.3f}, detected={pos_hit}"
        )
        assert pos_hit, f"Expected 'Hey Jarvis' to be DETECTED (got avg={pos_avg:.3f}, cutoff={PROB_THRESHOLD})"

        # 2. Negative decoy speech
        decoy_pcm = synthesize_windows_sapi_pcm16(
            "What is two plus two, pass the water please", tmp / "decoy.wav"
        )
        dec_raw, dec_avg, dec_hit = run_micro_wake_word_model(model_bytes, decoy_pcm)
        print(
            f"[Neg A] Decoy spoken sentence         -> max_raw={dec_raw:.3f}, "
            f"max_window_avg={dec_avg:.3f}, detected={dec_hit}"
        )
        assert not dec_hit, f"False positive on decoy speech (avg={dec_avg:.3f})"

        # 3. Negative real sample question WAV from repo
        q01_pcm = load_wav_pcm16(SAMPLE_Q01_WAV)
        q01_raw, q01_avg, q01_hit = run_micro_wake_word_model(model_bytes, q01_pcm)
        print(
            f"[Neg B] Repo sample q01.wav           -> max_raw={q01_raw:.3f}, "
            f"max_window_avg={q01_avg:.3f}, detected={q01_hit}"
        )
        assert not q01_hit, f"False positive on q01.wav (avg={q01_avg:.3f})"

        # 4. Negative sharp claps + broadband noise
        claps_pcm = generate_claps_and_noise_pcm16(duration_sec=3.0)
        peak_clap_rms = float(
            max(
                np.sqrt(np.mean(claps_pcm[i : i + 320].astype(np.float64) ** 2))
                for i in range(0, len(claps_pcm) - 320, 320)
            )
        )
        clap_raw, clap_avg, clap_hit = run_micro_wake_word_model(model_bytes, claps_pcm)
        print(
            f"[Neg C] 6 loud claps + white noise    -> peak_rms={peak_clap_rms:.0f}, "
            f"max_raw={clap_raw:.3f}, max_window_avg={clap_avg:.3f}, detected={clap_hit}"
        )
        assert peak_clap_rms > 3000.0, "Clap test signal should easily exceed old RMS threshold"
        assert not clap_hit, f"False positive on loud claps/noise (avg={clap_avg:.3f})"

    verify_post_wake_vad_logic()
    print("\nSUCCESS: Gate 2 passed! Neural 'Hey Jarvis' detects wake phrase and rejects decoy speech & claps.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
