import random

import pytest

from doll_server.tutor import elo
from doll_server.tutor.safety import SAFE_REPLACEMENT, is_safe, make_filter

# ---- Elo --------------------------------------------------------------------------------------


def test_equal_rating_and_difficulty_is_a_fifty_fifty_question():
    assert elo.expected_score(1000, 1000) == pytest.approx(0.5)


def test_expected_score_follows_the_gap():
    assert elo.expected_score(1400, 1000) > 0.9
    assert elo.expected_score(1000, 1400) < 0.1


def test_right_answers_raise_and_wrong_answers_lower_the_rating():
    assert elo.update(1000, 1000, 1.0, attempts=20) > 1000
    assert elo.update(1000, 1000, 0.0, attempts=20) < 1000
    assert elo.update(1000, 1000, 0.5, attempts=20) == pytest.approx(1000)


def test_a_surprising_result_moves_the_rating_more_than_an_expected_one():
    easy_miss = 1000 - elo.update(1000, 850, 0.0, attempts=20)  # wrong on an easy question
    hard_miss = 1000 - elo.update(1000, 1450, 0.0, attempts=20)  # wrong on a hard question
    assert easy_miss > 3 * hard_miss


def test_a_new_learner_moves_faster_than_an_experienced_one():
    assert elo.k_factor(0) > elo.k_factor(50)


def test_the_levels_map_to_increasing_difficulty():
    assert [elo.difficulty_for_level(n) for n in range(1, 6)] == [850, 1000, 1150, 1300, 1450]


@pytest.mark.parametrize("true_ability", [900, 1150, 1400])
def test_the_rating_converges_to_the_real_ability_of_a_simulated_child(true_ability):
    """A child of known ability answers questions chosen near the rating; the rating finds the ability."""
    rng = random.Random(7)
    rating, finals = elo.INITIAL_RATING, []
    for i in range(300):
        difficulty = rating + rng.uniform(-150, 150)  # the tutor asks questions near the rating
        right = rng.random() < elo.expected_score(true_ability, difficulty)
        rating = elo.update(rating, difficulty, 1.0 if right else 0.0, attempts=i)
        if i >= 200:
            finals.append(rating)
    assert abs(sum(finals) / len(finals) - true_ability) < 90


# ---- safety -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The sky is blue because of how sunlight scatters.",
        "Great job! Two plus three is five.",
        "A class of kids learned about the assumption of the teacher.",  # "ass" inside other words
        "Bees make honey in a hive.",
        "",
    ],
)
def test_normal_teaching_sentences_are_safe(text):
    assert is_safe(text)


@pytest.mark.parametrize(
    "text",
    [
        "That is a damn good answer.",
        "I will kill the monster.",
        "He has a gun.",
        "Drugs are everywhere.",
        "She STABBED him.",
        "you are so stupid",
        "what the hell",
        "He was drinking beer.",
        "Killing is bad.",
    ],
)
def test_unsafe_sentences_are_caught_whatever_the_case_or_ending(text):
    assert not is_safe(text)


def test_the_filter_replaces_only_the_unsafe_sentence():
    filter_sentence = make_filter()
    assert filter_sentence("Well done!") == "Well done!"
    assert filter_sentence("What the hell.") == SAFE_REPLACEMENT


def test_the_replacement_is_itself_safe():
    assert is_safe(SAFE_REPLACEMENT)
