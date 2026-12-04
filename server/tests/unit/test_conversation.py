import threading
import time

import numpy as np

from doll_server.core.audio import SAMPLE_RATE
from doll_server.core.conversation import NOT_HEARD, Conversation, clean_for_speech, loudest_rms

from .fakes import FakeLLM, FakeSTT, FakeTTS

PCM = b"\x00\x00" * 1600
FAKE_AUDIO_16K = 146  # FakeTTS makes 100 samples at 22.05 kHz = 73 samples at 16 kHz = 146 bytes


def make(stt=None, llm=None, tts=None):
    stt, llm, tts = stt or FakeSTT(), llm or FakeLLM(), tts or FakeTTS()
    return Conversation(stt, llm, tts), stt, llm, tts


def tone(amplitude: int, seconds: float = 1.0) -> bytes:
    """A square wave: its RMS equals the amplitude."""
    n = int(16_000 * seconds)
    return np.array([amplitude if (i // 20) % 2 else -amplitude for i in range(n)], dtype=np.int16).tobytes()


# ---- Too quiet to be speech: Whisper is not asked -------------------------------------------


def test_the_loudest_window_is_measured_not_the_average():
    quiet = tone(100, 3.0)
    one_word = quiet + tone(2000, 0.3) + quiet  # a long quiet clip with one loud word: the average is low
    assert loudest_rms(quiet, 16_000) == 100.0
    assert loudest_rms(one_word, 16_000) == 2000.0
    assert loudest_rms(b"", 16_000) == 0.0
    assert loudest_rms(tone(700, 0.01), 16_000) == 700.0  # shorter than one window


def test_a_near_silent_recording_is_not_heard_and_whisper_is_not_run():
    stt, llm = FakeSTT("Shit. This is it."), FakeLLM()
    conv = Conversation(stt, llm, FakeTTS(), min_speech_rms=600)

    result = conv.respond(tone(200, 8.0), 16_000)
    assert stt.calls == [] and llm.prompts == []
    assert result.transcript == "" and result.reply_text == NOT_HEARD

    turn = conv.stream(tone(200, 8.0), 16_000)
    assert [s.text for s in turn] == [NOT_HEARD] and turn.transcript == ""
    assert stt.calls == []


def test_speech_above_the_cutoff_is_transcribed():
    stt = FakeSTT()
    conv = Conversation(stt, FakeLLM(), FakeTTS(), min_speech_rms=600)
    assert conv.respond(tone(200, 2.0) + tone(1500, 0.5), 16_000).transcript == "what is two plus three"
    assert len(stt.calls) == 1


def test_without_a_cutoff_even_silence_is_transcribed():
    stt = FakeSTT()
    make(stt=stt)[0].respond(PCM, 16_000)  # PCM is pure silence
    assert len(stt.calls) == 1


# ---- Phase 1: respond() --------------------------------------------------------------------


def test_full_turn_runs_every_step_in_order():
    conv, _, llm, tts = make()
    result = conv.respond(PCM, 16_000)

    assert result.transcript == "what is two plus three"
    assert llm.prompts[0][1] == "what is two plus three"
    assert result.reply_text == "Two plus three is five."
    assert tts.spoken == ["Two plus three is five."]


def test_audio_always_leaves_at_the_protocol_rate():
    result = make()[0].respond(PCM, 16_000)  # the fake voice speaks at 22.05 kHz
    assert result.sample_rate == SAMPLE_RATE
    assert len(result.audio) == FAKE_AUDIO_16K


def test_timings_are_recorded_for_every_step():
    t = make()[0].respond(PCM, 16_000).timings
    assert t.total_ms >= t.stt_ms >= 0
    assert t.total_ms >= t.llm_ms >= t.llm_first_token_ms >= 0
    assert t.ttfa_ms == t.total_ms  # batch mode: nothing is heard before everything is ready
    assert set(t.as_dict()) == {
        "stt_ms", "llm_first_token_ms", "llm_ms", "tts_ms", "ttfa_ms", "total_ms",
    }  # fmt: skip


def test_empty_transcript_skips_the_language_model():
    conv, _, llm, tts = make(stt=FakeSTT(text="   "))
    result = conv.respond(PCM, 16_000)

    assert llm.prompts == []
    assert result.reply_text == NOT_HEARD
    assert tts.spoken == [NOT_HEARD]


def test_reply_is_cleaned_before_it_is_spoken():
    conv, _, _, tts = make(llm=FakeLLM(["**Great** job! \U0001f389 ", "Next: #2"]))
    result = conv.respond(PCM, 16_000)
    assert result.reply_text == "Great job! Next: 2"
    assert tts.spoken == ["Great job! Next: 2"]


def test_model_that_returns_only_symbols_gets_a_fallback_reply():
    conv, *_ = make(llm=FakeLLM(["***", " \U0001f389"]))
    assert conv.respond(PCM, 16_000).reply_text


def test_clean_for_speech():
    assert clean_for_speech("  a   b\n c ") == "a b c"
    assert clean_for_speech("`code` [x] {y}") == "code x y"
    assert clean_for_speech("***. Real one.") == "Real one."  # no stray dot left by the symbols
    assert clean_for_speech("***") == ""


# ---- Phase 2: stream() ---------------------------------------------------------------------


def test_stream_speaks_each_sentence_separately():
    conv, _, _, tts = make(llm=FakeLLM(["Two plus ", "three is five. ", "Great ", "job!"]))
    turn = conv.stream(PCM, 16_000)
    sentences = list(turn)

    assert [s.text for s in sentences] == ["Two plus three is five.", "Great job!"]
    assert tts.spoken == ["Two plus three is five.", "Great job!"]
    assert all(len(s.audio) == FAKE_AUDIO_16K for s in sentences)
    assert turn.transcript == "what is two plus three"
    assert turn.spoken_text == "Two plus three is five. Great job!"


def test_the_first_sentence_is_spoken_before_the_model_has_finished():
    seen = []

    class SlowLLM(FakeLLM):
        def stream(self, system_prompt, user_text):
            for piece in ["First one. ", "Second one."]:
                seen.append(f"model:{piece.strip()}")
                yield piece

    conv, *_ = make(llm=SlowLLM())
    for sentence in conv.stream(PCM, 16_000):
        seen.append(f"heard:{sentence.text}")
    assert seen == ["model:First one.", "heard:First one.", "model:Second one.", "heard:Second one."]


def test_stream_timings_show_time_to_first_audio():
    turn = make()[0].stream(PCM, 16_000)
    list(turn)
    t = turn.timings
    assert 0 < t.ttfa_ms <= t.total_ms
    assert t.stt_ms > 0 and t.tts_ms > 0


def test_stream_with_nothing_heard_asks_to_repeat_without_the_model():
    conv, _, llm, _ = make(stt=FakeSTT(text=""))
    assert [s.text for s in conv.stream(PCM, 16_000)] == [NOT_HEARD]
    assert llm.prompts == []


def test_stream_speaks_a_last_sentence_that_has_no_punctuation():
    conv, *_ = make(llm=FakeLLM(["Hello there. ", "Bye"]))
    assert [s.text for s in conv.stream(PCM, 16_000)] == ["Hello there.", "Bye"]


def test_stream_drops_sentences_that_are_only_symbols():
    conv, *_ = make(llm=FakeLLM(["***. ", "Real one."]))
    assert [s.text for s in conv.stream(PCM, 16_000)] == ["Real one."]


def test_stream_fallback_when_the_model_says_nothing_usable():
    conv, *_ = make(llm=FakeLLM(["***"]))
    assert len(list(conv.stream(PCM, 16_000))) == 1


# ---- the opening and the warm-up --------------------------------------------------------------


def test_free_chat_has_no_opening_the_child_speaks_first():
    conv, _, llm, tts = make()
    assert list(conv.start_session()) == []
    assert llm.prompts == [] and tts.spoken == []


def test_warm_up_runs_every_engine_once_without_speaking_to_anybody():
    conv, stt, llm, tts = make()
    conv.warm_up()
    assert len(stt.calls) == 1 and len(llm.prompts) == 1 and tts.spoken == ["Hello."]


# ---- one model, one turn at a time ----------------------------------------------------------


def test_two_turns_never_run_at_the_same_time():
    active, overlap = 0, []

    class CountingSTT(FakeSTT):
        def transcribe(self, pcm16, sample_rate, hotwords=()):
            nonlocal active
            active += 1
            overlap.append(active)
            time.sleep(0.05)
            active -= 1
            return "hello"

    conv, *_ = make(stt=CountingSTT())
    threads = [threading.Thread(target=conv.respond, args=(PCM, 16_000)) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert max(overlap) == 1


def test_an_abandoned_stream_releases_the_model():
    conv, *_ = make()
    turn = conv.stream(PCM, 16_000)
    next(iter(turn))
    turn._sentences.close()  # the client disconnected half way
    assert conv.respond(PCM, 16_000).reply_text  # would hang forever if the lock stayed held
