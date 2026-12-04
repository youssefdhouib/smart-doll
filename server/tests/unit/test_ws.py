import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from doll_server.config import Settings
from doll_server.core import audio
from doll_server.core.conversation import NOT_HEARD, Conversation
from doll_server.main import create_app

from .fakes import FakeLLM, FakeSTT, FakeTTS

URL = "/ws?token=secret"
CHUNK = audio.CHUNK_BYTES


def noise(seconds: float, amplitude: float) -> bytes:
    rng = np.random.default_rng(0)
    return (rng.standard_normal(int(audio.SAMPLE_RATE * seconds)) * amplitude).astype("<i2").tobytes()


SPEECH_THEN_PAUSE = noise(0.3, 0) + noise(1.0, 3000) + noise(1.2, 0)  # what the doll would stream


def send_audio(ws, pcm: bytes) -> None:
    for i in range(0, len(pcm), CHUNK):
        ws.send_bytes(pcm[i : i + CHUNK])


def read_reply(ws) -> tuple[list[dict], list[bytes]]:
    """Collect messages until reply_end or error: (json messages, binary frames)."""
    events, frames = [], []
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            frames.append(message["bytes"])
            continue
        event = json.loads(message["text"])
        events.append(event)
        if event["type"] in ("reply_end", "error"):
            return events, frames


@pytest.fixture
def parts(tmp_path):
    stt, llm, tts = FakeSTT(), FakeLLM(["Two plus three is five. ", "Great job!"]), FakeTTS()
    settings = Settings(doll_token="secret", logs_dir=tmp_path, max_audio_seconds=3, vad_no_speech_ms=1000, vad_end_silence_ms=700)
    client = TestClient(create_app(settings, Conversation(stt, llm, tts)))
    return client, stt, llm, tts, tmp_path


def test_a_spoken_turn_is_answered_in_streamed_sentences(parts):
    client, _, _, tts, _ = parts
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}

        send_audio(ws, SPEECH_THEN_PAUSE)
        events, frames = read_reply(ws)

    assert [e["type"] for e in events] == ["thinking", "reply_start", "reply_end"]
    assert events[1]["sample_rate"] == audio.SAMPLE_RATE
    assert len(b"".join(frames)) == 2 * 146  # two sentences, 146 bytes of 16 kHz audio each
    assert all(len(f) <= 2048 for f in frames)  # small frames: the doll's buffer cannot overflow
    assert tts.spoken == ["Two plus three is five.", "Great job!"]


def test_the_connection_serves_several_turns_in_a_row(parts):
    client, _, llm, *_ = parts
    with client.websocket_connect(URL) as ws:
        for _ in range(3):
            send_audio(ws, SPEECH_THEN_PAUSE)
            events, _ = read_reply(ws)
            assert events[-1]["type"] == "reply_end"
    assert len(llm.prompts) == 3


def test_an_end_message_forces_the_turn_without_waiting_for_silence(parts):
    client, stt, *_ = parts
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(0.5, 3000))  # the child is still "talking": no silence yet
        ws.send_text(json.dumps({"type": "end"}))
        events, _ = read_reply(ws)
    assert events[-1]["type"] == "reply_end"
    assert stt.calls[0][0] == 16_000  # 0.5 s of 16-bit audio


def test_a_start_message_throws_away_old_audio(parts):
    client, stt, *_ = parts
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(0.4, 3000))
        ws.send_text(json.dumps({"type": "start"}))
        send_audio(ws, SPEECH_THEN_PAUSE)
        read_reply(ws)
    # 0.3 s quiet + 1.0 s speech + 0.7 s silence = 2.0 s; the 0.4 s sent before "start" is gone
    assert abs(stt.calls[0][0] - 2 * audio.SAMPLE_RATE * 2) <= CHUNK


def silent_client(tmp_path, **settings):
    stt, llm, tts = FakeSTT(text=""), FakeLLM(), FakeTTS()
    settings = Settings(doll_token="secret", logs_dir=tmp_path, vad_no_speech_ms=1000, **settings)
    return TestClient(create_app(settings, Conversation(stt, llm, tts))), llm, tts


def test_silence_only_asks_the_child_to_repeat_without_the_model(tmp_path):
    client, llm, tts = silent_client(tmp_path)
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(1.1, 0))  # one "nobody spoke" timeout, no more
        events, _ = read_reply(ws)
    assert events[-1]["type"] == "reply_end"
    assert llm.prompts == [] and tts.spoken == [NOT_HEARD]


def test_after_too_many_silent_turns_the_server_goes_idle_instead_of_nagging(tmp_path):
    client, _, tts = silent_client(tmp_path, max_silent_turns=2)
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(6.0, 0))  # 6 s of silence would be 6 more "I did not hear you"
        read_reply(ws)
        events, _ = read_reply(ws)
        assert ws.receive_json() == {"type": "idle"}
        assert events[-1]["type"] == "reply_end"
    assert len(tts.spoken) == 2  # exactly two prompts, then it stopped


def test_a_start_message_wakes_the_server_up_again(tmp_path):
    client, _, tts = silent_client(tmp_path, max_silent_turns=1)
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(1.1, 0))
        read_reply(ws)
        assert ws.receive_json() == {"type": "idle"}

        ws.send_text(json.dumps({"type": "start"}))
        send_audio(ws, noise(1.1, 0))
        read_reply(ws)
        assert ws.receive_json() == {"type": "idle"}
    assert len(tts.spoken) == 2


class ByeResponder:
    """Says goodbye (and asks to sleep) when the child says "bye"."""

    said_goodbye = False

    def reply(self, transcript):
        self.said_goodbye = "bye" in transcript.lower()
        return iter(["Goodbye! See you soon." if self.said_goodbye else "Okay."])

    def not_heard(self):
        return NOT_HEARD

    def opening(self):
        return iter(())

    def expected_answers(self):
        return ()

    def reset(self):
        pass


def test_after_the_goodbye_the_server_tells_the_doll_to_sleep(tmp_path):
    settings = Settings(doll_token="secret", logs_dir=tmp_path, vad_no_speech_ms=1000, vad_end_silence_ms=700)
    stt = FakeSTT(text="Bye bye!")
    client = TestClient(create_app(settings, Conversation(stt, None, FakeTTS(), responder=ByeResponder())))
    with client.websocket_connect(URL) as ws:
        send_audio(ws, SPEECH_THEN_PAUSE)
        events, _ = read_reply(ws)
        assert events[-1]["type"] == "reply_end"  # the goodbye is spoken first
        assert ws.receive_json() == {"type": "idle"}  # then the doll goes to sleep


def test_no_sleep_after_an_ordinary_turn(tmp_path):
    settings = Settings(doll_token="secret", logs_dir=tmp_path, vad_no_speech_ms=1000, vad_end_silence_ms=700)
    client = TestClient(create_app(settings, Conversation(FakeSTT(text="Hello"), None, FakeTTS(), responder=ByeResponder())))
    with client.websocket_connect(URL) as ws:
        send_audio(ws, SPEECH_THEN_PAUSE)
        read_reply(ws)
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}  # no "idle" came before this


def test_a_spoken_answer_resets_the_silent_turn_counter(parts):
    client, *_ = parts  # the fake STT always "hears" something
    with client.websocket_connect(URL) as ws:
        for _ in range(4):  # more than max_silent_turns, but each turn was a real one
            send_audio(ws, SPEECH_THEN_PAUSE)
            assert read_reply(ws)[0][-1]["type"] == "reply_end"


def test_continuous_talking_is_cut_at_the_maximum_length(parts):
    client, stt, *_ = parts  # max_audio_seconds=3
    with client.websocket_connect(URL) as ws:
        send_audio(ws, noise(5.0, 3000))
        read_reply(ws)
    assert stt.calls[0][0] == 3 * audio.SAMPLE_RATE * 2


@pytest.mark.parametrize("url", ["/ws", "/ws?token=wrong"])
def test_a_wrong_or_missing_token_is_refused(parts, url):
    client, stt, *_ = parts
    with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(url):
        pass
    assert refused.value.code == 1008
    assert stt.calls == []


def test_the_token_can_also_be_sent_as_a_header(parts):
    client, *_ = parts
    with client.websocket_connect("/ws", headers={"Authorization": "Bearer secret"}) as ws:
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}


def test_an_engine_failure_sends_an_error_and_the_connection_survives(tmp_path):
    class FlakyLLM(FakeLLM):
        calls = 0

        def stream(self, system_prompt, user_text):
            FlakyLLM.calls += 1
            if FlakyLLM.calls == 1:
                raise RuntimeError("ollama is down")
            yield from super().stream(system_prompt, user_text)

    settings = Settings(doll_token="secret", logs_dir=tmp_path)
    client = TestClient(create_app(settings, Conversation(FakeSTT(), FlakyLLM(), FakeTTS())))
    with client.websocket_connect(URL) as ws:
        send_audio(ws, SPEECH_THEN_PAUSE)
        events, _ = read_reply(ws)
        assert events[-1] == {"type": "error", "message": "speech engine unavailable"}
        assert "ollama" not in json.dumps(events)  # internal details stay on the server

        send_audio(ws, SPEECH_THEN_PAUSE)  # the next turn works
        assert read_reply(ws)[0][-1]["type"] == "reply_end"


def test_a_start_message_begins_a_new_lesson(tmp_path):
    class SpyResponder:
        resets = 0

        def reply(self, transcript):
            return iter(["Hello there."])

        def not_heard(self):
            return NOT_HEARD

        def opening(self):
            return iter(())

        def expected_answers(self):
            return ()

        def reset(self):
            SpyResponder.resets += 1

    settings = Settings(doll_token="secret", logs_dir=tmp_path)
    conversation = Conversation(FakeSTT(), None, FakeTTS(), responder=SpyResponder())
    client = TestClient(create_app(settings, conversation))
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}  # the start message was handled before this one
    assert SpyResponder.resets == 1


def test_start_makes_the_doll_speak_first_when_the_responder_has_an_opening(tmp_path):
    class Greeter:
        def opening(self):
            yield "Hi there. "
            yield "What is one plus one?"

        def reply(self, transcript):
            return iter(["Hello."])

        def not_heard(self):
            return NOT_HEARD

        def expected_answers(self):
            return ()

        def reset(self):
            pass

    settings = Settings(doll_token="secret", logs_dir=tmp_path)
    client = TestClient(create_app(settings, Conversation(FakeSTT(), None, FakeTTS(), responder=Greeter())))
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        events, frames = read_reply(ws)
    assert [e["type"] for e in events] == ["reply_start", "reply_end"]  # no "thinking": nobody asked anything
    assert len(b"".join(frames)) == 2 * 146  # two sentences
    line = json.loads((tmp_path / "turns.jsonl").read_text().splitlines()[-1])
    assert line["mode"] == "ws_open"


def test_start_is_silent_in_free_chat(parts):
    client, *_ = parts
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}  # nothing was sent for "start"


def test_garbage_text_messages_are_ignored(parts):
    client, *_ = parts
    with client.websocket_connect(URL) as ws:
        for junk in ["not json", "[1, 2]", '{"type": 5}', "{}"]:
            ws.send_text(junk)
        ws.send_text(json.dumps({"type": "hello"}))
        assert ws.receive_json() == {"type": "ready"}


def test_every_streamed_turn_is_logged_with_its_time_to_first_audio(parts):
    client, *_, logs = parts
    with client.websocket_connect(URL) as ws:
        send_audio(ws, SPEECH_THEN_PAUSE)
        read_reply(ws)
    line = json.loads((logs / "turns.jsonl").read_text().splitlines()[-1])
    assert line["mode"] == "ws" and 0 < line["ttfa_ms"] <= line["total_ms"]
    assert "two plus three" not in json.dumps(line)  # timings only, never what was said
