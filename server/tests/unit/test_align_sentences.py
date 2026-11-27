import itertools

from doll_server.tools.split_audio import align_sentences

SENTENCES = ["five", "the sky is blue", "it is round", "twenty"]


def heard(*items):
    return [(w, s, e) for w, s, e in items]


WORDS = heard(
    ("Five.", 0.5, 0.9), ("The", 2.0, 2.2), ("sky", 2.2, 2.5), ("is", 2.5, 2.6), ("blue.", 2.6, 3.0),
    ("It", 4.0, 4.1), ("is", 4.1, 4.2), ("round.", 4.2, 4.6), ("20.", 5.5, 6.0),
)  # fmt: skip


def test_each_sentence_gets_its_own_range_with_cuts_in_the_gaps():
    ranges, missing = align_sentences(WORDS, SENTENCES, 7.0)
    assert missing == [] and ranges is not None and len(ranges) == 4
    assert ranges[0][0] <= 0.5 and ranges[0][1] < 2.0 and ranges[1][0] > 0.9 and ranges[3][1] <= 7.0
    assert all(a[1] <= b[0] + 0.5 for a, b in itertools.pairwise(ranges))


def test_a_misheard_word_inside_a_sentence_does_not_lose_the_sentence():
    words = [("The", 2.0, 2.2), ("sky", 2.2, 2.5), ("as", 2.5, 2.6), ("blue", 2.6, 3.0)]
    ranges, _ = align_sentences([("five", 0.5, 0.9), *words, ("It", 4.0, 4.1), ("is", 4.1, 4.2), ("round", 4.2, 4.6), ("twenty", 5.5, 6.0)], SENTENCES, 7.0)
    assert ranges is not None


def test_a_sentence_nobody_heard_is_refused_and_named():
    words = [w for w in WORDS if w[0] != "Five."]
    ranges, missing = align_sentences(words, SENTENCES, 7.0)
    assert ranges is None and missing == [1]


def test_numbers_are_compared_as_words():
    ranges, missing = align_sentences(WORDS, SENTENCES, 7.0)  # "20." must match "twenty"
    assert missing == [] and ranges[3][0] < 5.5


def test_nothing_heard_is_refused():
    ranges, missing = align_sentences([], SENTENCES, 7.0)
    assert ranges is None and missing == [1, 2, 3, 4]


def test_a_word_heard_as_its_sound_alike_still_gets_a_clip():
    sentences = ["five", "ate", "the sky"]
    words = [("five", 0.5, 0.9), ("eight", 2.0, 2.4), ("the", 4.0, 4.1), ("sky", 4.1, 4.5)]
    ranges, missing = align_sentences(words, sentences, 5.0)
    assert missing == [] and ranges is not None and ranges[1][0] < 2.0 < ranges[1][1] and ranges[1][1] < 4.0


def test_a_gap_with_no_words_left_over_is_still_refused():
    ranges, missing = align_sentences([("five", 0.5, 0.9), ("the", 4.0, 4.1), ("sky", 4.1, 4.5)], ["five", "ate", "the sky"], 5.0)
    assert ranges is None and missing == [2]
