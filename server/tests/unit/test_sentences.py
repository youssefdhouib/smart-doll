import pytest

from doll_server.core.sentences import SentenceSplitter


def run(pieces: list[str]) -> list[str]:
    splitter = SentenceSplitter()
    out = [s for p in pieces for s in splitter.feed(p)]
    if (rest := splitter.flush()) is not None:
        out.append(rest)
    return out


def test_sentences_are_released_as_soon_as_they_are_complete():
    splitter = SentenceSplitter()
    assert splitter.feed("Two plus three ") == []
    assert splitter.feed("is five. Great") == ["Two plus three is five."]  # dot + space: complete
    assert splitter.feed(" job!") == []  # "!" is the last character: we cannot know yet
    assert splitter.feed(" ") == ["Great job!"]  # a space after it confirms the end


def test_the_last_sentence_without_punctuation_comes_out_on_flush():
    assert run(["Hello there. ", "How are you"]) == ["Hello there.", "How are you"]


def test_text_split_in_tiny_pieces_gives_the_same_result():
    text = "Yes! The sky is blue. Do you like it? Me too."
    assert run(list(text)) == run([text]) == ["Yes!", "The sky is blue.", "Do you like it?", "Me too."]


def test_decimals_are_not_split():
    assert run(["It costs 2.5 euros. Nice."]) == ["It costs 2.5 euros.", "Nice."]


def test_a_bare_list_number_is_merged_with_the_next_sentence():
    assert run(["1. Add the numbers. Done."]) == ["1. Add the numbers.", "Done."]


@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_empty_input_gives_nothing(text):
    assert run([text]) == []
