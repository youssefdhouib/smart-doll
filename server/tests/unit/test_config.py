from doll_server.config import PROFILES, Settings


def test_profile_fills_in_the_models():
    s = Settings(model_profile="small", _env_file=None)
    assert (s.stt_model, s.llm_model, s.tts_voice) == tuple(PROFILES["small"].values())


def test_a_single_model_can_override_the_profile():
    s = Settings(model_profile="pc", llm_model="qwen2.5:1.5b", _env_file=None)
    assert s.llm_model == "qwen2.5:1.5b"
    assert s.stt_model == PROFILES["pc"]["stt_model"]


def test_the_doll_talks_first_by_default_with_all_subjects():
    s = Settings(_env_file=None)
    assert s.tutor_mode == "talk_first"
    assert s.talk_offer_after == 3
    assert s.tutor_subjects == ["math", "reading", "science"]
    assert s.tutor_llm_feedback is True


def test_default_profile_is_pc():
    assert Settings(_env_file=None).model_profile == "pc"
