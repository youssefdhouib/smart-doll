from doll_server.core.conversation import Conversation, clean_for_speech

from .fakes import FakeLLM, FakeSTT, FakeTTS

PCM = b"\x00\x00" * 1600


def make(stt=None, llm=None, tts=None):
    stt, llm, tts = stt or FakeSTT(), llm or FakeLLM(), tts or FakeTTS()
    return Conversation(stt, llm, tts), stt, llm, tts


def test_full_turn_runs_every_step_in_order():
    conv, stt, llm, tts = make()
    result = conv.respond(PCM, 16_000)

    assert result.transcript == "what is two plus three"
    assert llm.prompts[0][1] == "what is two plus three"
    assert result.reply_text == "Two plus three is five."
    assert tts.spoken == ["Two plus three is five."]
    assert result.audio == b"\x01\x00" * 100
    assert result.sample_rate == 22_050


def test_timings_are_recorded_for_every_step():
    conv, *_ = make()
    t = conv.respond(PCM, 16_000).timings
    assert t.total_ms >= t.stt_ms >= 0
    assert t.total_ms >= t.llm_ms >= t.llm_first_token_ms >= 0
    assert set(t.as_dict()) == {"stt_ms", "llm_first_token_ms", "llm_ms", "tts_ms", "total_ms"}


def test_empty_transcript_skips_the_language_model():
    conv, _, llm, tts = make(stt=FakeSTT(text="   "))
    result = conv.respond(PCM, 16_000)

    assert llm.prompts == []
    assert "say it again" in result.reply_text
    assert tts.spoken == [result.reply_text]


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
