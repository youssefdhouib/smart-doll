from doll_server.engines.piper_tts import Pronounce


class RecordingTTS:
    sample_rate = 22050

    def __init__(self):
        self.said = []

    def synthesize(self, text: str) -> bytes:
        self.said.append(text)
        return b"\0\0"


def test_the_name_is_said_with_its_spoken_spelling():
    inner = RecordingTTS()
    tts = Pronounce(inner, {"Doudi": "Doodee"})
    tts.synthesize("Well done, Doudi! Hi doudi.")
    assert inner.said == ["Well done, Doodee! Hi Doodee."]
    assert tts.sample_rate == 22050


def test_only_the_whole_word_changes():
    inner = RecordingTTS()
    Pronounce(inner, {"Doudi": "Doodee"}).synthesize("Doudis and Doudi.")
    assert inner.said == ["Doudis and Doodee."]


def test_an_empty_spelling_changes_nothing():
    inner = RecordingTTS()
    Pronounce(inner, {"Doudi": ""}).synthesize("Hi Doudi!")
    assert inner.said == ["Hi Doudi!"]
