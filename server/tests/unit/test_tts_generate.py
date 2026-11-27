import json

import httpx
import pytest

from doll_server.core import audio
from doll_server.tools.tts_generate import (
    API,
    KEY_VARIABLE,
    GenerationError,
    characters_needed,
    check_voice_id,
    generate_clips,
    make_caller,
    read_key,
)
from doll_server.tools.voices import Prompt, read_manifest

KEY = "sk_THIS_IS_A_SECRET_KEY_12345"
VOICE = "EeQEodFZVtBkjtgK3HBc"
PCM = b"\x10\x00" * 8000  # half a second of 16 kHz audio


def caller(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return make_caller(KEY, VOICE, client=client, wait=lambda seconds: None, **kwargs)


# ---- the key ---------------------------------------------------------------------------------------


def test_the_key_is_read_from_the_environment_only():
    assert read_key({KEY_VARIABLE: f"  {KEY}  "}) == KEY


@pytest.mark.parametrize("environment", [{}, {KEY_VARIABLE: ""}, {KEY_VARIABLE: "   "}])
def test_a_missing_key_gives_instructions_and_never_asks_for_it_in_a_chat(environment):
    with pytest.raises(GenerationError) as error:
        read_key(environment)
    assert KEY_VARIABLE in str(error.value) and "never paste it into a chat" in str(error.value)


# ---- voice ids go into a web address ------------------------------------------------------------------


@pytest.mark.parametrize("good", [VOICE, "21m00Tcm4TlvDq8ikWAM", "a" * 20])
def test_real_looking_voice_ids_are_accepted(good):
    assert check_voice_id(good) == good


@pytest.mark.parametrize("bad", ["", "short", "../../v1/user", "abc/def/ghi/jkl/mno/pqr", "voice id with spaces!!", "a" * 80, "x?y=1&z=2aaaaaaaaaa"])
def test_anything_that_could_change_the_web_address_is_refused(bad):
    with pytest.raises(GenerationError, match="voice id"):
        check_voice_id(bad)
    with pytest.raises(GenerationError):
        make_caller(KEY, bad)


# ---- the request ------------------------------------------------------------------------------------------


def test_the_request_is_built_for_16_khz_pcm_with_the_key_only_in_the_header():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("xi-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=PCM)

    assert caller(handler)("five") == PCM
    assert seen["url"].startswith(f"{API}/{VOICE}") and "output_format=pcm_16000" in seen["url"]
    assert KEY not in seen["url"]  # the key is never part of the address
    assert seen["key"] == KEY and seen["body"] == {"text": "five", "model_id": "eleven_multilingual_v2"}


def test_another_model_can_be_chosen():
    seen = {}
    caller(lambda r: seen.setdefault("m", json.loads(r.content)["model_id"]) and httpx.Response(200, content=PCM), model="eleven_turbo_v2_5")("hi")
    assert seen["m"] == "eleven_turbo_v2_5"


# ---- errors: clear, and the key never appears ----------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 402, 403, 404, 422, 418])
def test_a_refusal_is_explained_and_the_key_is_not_in_the_message(status):
    with pytest.raises(GenerationError) as error:
        caller(lambda r: httpx.Response(status, json={"detail": f"bad key {KEY}"}))("five")
    assert KEY not in str(error.value) and "ElevenLabs" in str(error.value)


def test_a_network_failure_is_reported_without_the_request_details():
    def handler(request):
        raise httpx.ConnectError(f"cannot connect with header {KEY}", request=request)

    with pytest.raises(GenerationError) as error:
        caller(handler)("five")
    assert KEY not in str(error.value) and "ConnectError" in str(error.value)
    assert error.value.__cause__ is None  # the original error (which carries the key) is not chained


def test_too_many_requests_is_retried_and_then_succeeds():
    answers = iter([httpx.Response(429), httpx.Response(503), httpx.Response(200, content=PCM)])
    waits = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: next(answers)))
    assert make_caller(KEY, VOICE, client=client, wait=waits.append)("five") == PCM
    assert waits == [2.0, 4.0]  # it waited longer each time


def test_it_gives_up_after_a_few_attempts():
    calls = []
    with pytest.raises(GenerationError, match="too many requests"):
        caller(lambda r: calls.append(1) or httpx.Response(429))("five")
    assert len(calls) == 4


def test_a_wrong_key_is_not_retried():
    calls = []
    with pytest.raises(GenerationError):
        caller(lambda r: calls.append(1) or httpx.Response(401))("five")
    assert len(calls) == 1  # retrying a rejected key would only waste time


# ---- making the clips --------------------------------------------------------------------------------------


def prompts(n=3):
    return [Prompt(i, "w" if i % 2 else "n", "blue" if i % 2 else "5", ["blue", "five", "red"][i - 1], i % 2) for i in range(1, n + 1)]


def test_one_wav_per_prompt_in_the_projects_format_and_a_manifest(tmp_path):
    entries = generate_clips(prompts(), lambda text: PCM, tmp_path, "piku")
    assert len(entries) == 3
    pcm, rate = audio.wav_to_pcm16((tmp_path / "02.wav").read_bytes())
    assert (pcm, rate) == (PCM, 16_000)
    manifest = read_manifest(tmp_path / "manifest.csv")
    assert [m["said"] for m in manifest] == ["blue", "five", "red"]
    assert {m["speaker"] for m in manifest} == {"piku"} and {m["age_group"] for m in manifest} == {"piku"}


def test_the_text_that_is_sent_is_exactly_the_prompt(tmp_path):
    sent = []
    generate_clips(prompts(), lambda text: sent.append(text) or PCM, tmp_path, "v")
    assert sent == ["blue", "five", "red"]


def test_clips_already_made_are_not_made_again_so_no_credits_are_wasted(tmp_path):
    first = []
    generate_clips(prompts(2), lambda text: first.append(text) or PCM, tmp_path, "piku")
    again = []
    entries = generate_clips(prompts(3), lambda text: again.append(text) or PCM, tmp_path, "piku")
    assert first == ["blue", "five"] and again == ["red"] and len(entries) == 3


def test_an_error_stops_the_run_and_keeps_the_clips_that_exist(tmp_path):
    def flaky(text):
        if text == "five":
            raise GenerationError("ElevenLabs says too many requests")
        return PCM

    with pytest.raises(GenerationError):
        generate_clips(prompts(), flaky, tmp_path, "piku")
    assert [m["said"] for m in read_manifest(tmp_path / "manifest.csv")] == ["blue"]
    assert (tmp_path / "01.wav").exists() and not (tmp_path / "02.wav").exists()


def test_a_run_that_would_send_too_much_text_is_refused_before_anything_is_sent(tmp_path):
    sent = []
    big = [Prompt(1, "w", "blue", "x" * 100, 1)]
    with pytest.raises(GenerationError, match="above the limit"):
        generate_clips(big, lambda text: sent.append(text) or PCM, tmp_path, "v", max_characters=50)
    assert sent == []
    assert characters_needed(big) == 100


@pytest.mark.parametrize("bad_audio", [b"", b"\x01"])
def test_unusable_audio_is_an_error_not_a_silent_file(tmp_path, bad_audio):
    with pytest.raises(GenerationError, match="unusable audio"):
        generate_clips(prompts(1), lambda text: bad_audio, tmp_path, "v")
    assert not (tmp_path / "01.wav").exists()
