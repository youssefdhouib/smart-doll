import json
import random
import re
from collections import Counter
from pathlib import Path

import pytest

from doll_server.storage.db import Database
from doll_server.tutor import elo
from doll_server.tutor.checker import check_answer
from doll_server.tutor.questions import QuestionBank

SEED = Path(__file__).resolve().parents[2] / "data" / "questions_seed.json"
SEED_QUESTIONS = json.loads(SEED.read_text(encoding="utf-8"))["questions"]


@pytest.fixture
def db():
    database = Database()
    database.seed_from_file(SEED)
    yield database
    database.close()


# ---- the seed bank itself is consistent ---------------------------------------------------------


def test_the_seed_bank_covers_every_subject_and_level():
    counts = Counter((q["subject"], q["level"]) for q in SEED_QUESTIONS)
    for subject in ("math", "reading", "science"):
        for level in range(1, 6):
            assert counts[(subject, level)] >= 4, f"{subject} level {level} has too few questions"
    assert len(SEED_QUESTIONS) == 60


def test_no_hint_gives_the_answer_away():
    for q in SEED_QUESTIONS:
        hint_words = set(re.findall(r"[a-z0-9]+", q["hint"].lower()))
        leaked = [a for a in q["answers"] if len(a) > 2 and a.lower() in hint_words]
        assert not leaked, f"hint of '{q['text']}' contains the answer {leaked}"


@pytest.mark.parametrize("q", SEED_QUESTIONS, ids=lambda q: q["text"])
def test_every_accepted_answer_and_the_explanation_are_judged_correct(q):
    answers = tuple(q["answers"])
    for answer in answers:
        assert check_answer(answer, q["kind"], answers).correct, f"{answer!r} should be accepted"
    assert check_answer(q["explanation"], q["kind"], answers).correct, "the spoken explanation must contain the answer"


@pytest.mark.parametrize("q", SEED_QUESTIONS, ids=lambda q: q["text"])
def test_a_child_who_only_repeats_the_question_is_not_marked_right(q):
    assert not check_answer(q["text"], q["kind"], tuple(q["answers"])).correct


def test_number_questions_have_numeric_answers_and_words_are_lowercase():
    for q in SEED_QUESTIONS:
        if q["kind"] == "number":
            assert all(a.isdigit() for a in q["answers"])
        else:
            assert all(a == a.lower() for a in q["answers"])


# ---- storage ----------------------------------------------------------------------------------


def test_seeding_twice_does_not_duplicate_questions(db):
    assert db.seed_from_file(SEED) == (0, 0)
    assert len(db.questions()) == 60


def test_a_fixed_starter_question_reaches_an_existing_database(tmp_path):
    """A question corrected in the starter file (new answer, hint or explanation) is updated at the next start,
    without losing the child's history on it."""
    path = tmp_path / "tutor.db"
    old = dict(SEED_QUESTIONS[0], answers=["wrong"], hint="old hint", explanation="old explanation")
    first = Database(path)
    first.seed_questions([old])
    qid = first.questions()[0]["id"]
    child = first.child_id("Mia")
    first.record_attempt(child, qid, old["subject"], 1.0, 1, 1010.0)
    first.close()

    seed_file = tmp_path / "seed.json"
    seed_file.write_text(json.dumps({"questions": [SEED_QUESTIONS[0]]}), encoding="utf-8")
    again = Database(path)
    assert again.seed_from_file(seed_file) == (0, 1)
    row = again.questions()[0]
    assert row["id"] == qid
    assert json.loads(row["answers"]) == SEED_QUESTIONS[0]["answers"]
    assert (row["hint"], row["explanation"]) == (SEED_QUESTIONS[0]["hint"], SEED_QUESTIONS[0]["explanation"])
    assert again.rating(again.child_id("Mia"), old["subject"])[1] == 1
    assert again.seed_from_file(seed_file) == (0, 0)  # nothing left to change
    again.close()


def test_updating_the_starter_bank_leaves_parent_questions_alone(db):
    parent_question = {"subject": "math", "level": 1, "kind": "number", "text": "How many legs does a cat have?",
                       "answers": ["4"], "hint": "Count them.", "explanation": "A cat has 4 legs."}
    db.seed_questions([parent_question])
    assert db.seed_from_file(SEED) == (0, 0)
    assert any(q["text"] == parent_question["text"] for q in db.questions())


def test_a_new_child_starts_at_the_initial_rating(db):
    child = db.child_id("Mia")
    assert db.rating(child, "math") == (elo.INITIAL_RATING, 0)
    assert db.child_id("Mia") == child  # same name, same child


def test_recording_an_attempt_updates_the_level_and_the_history(db):
    child = db.child_id("Mia")
    q = db.questions(["math"])[0]
    db.record_attempt(child, q["id"], "math", score=1.0, tries=1, new_rating=1020.0)
    db.record_attempt(child, q["id"], "math", score=0.0, tries=2, new_rating=1005.0)

    assert db.rating(child, "math") == (1005.0, 2)
    assert db.recent_question_ids(child, 5) == [q["id"], q["id"]]
    assert db.summary(child) == [{"subject": "math", "answered": 2, "average": 0.5, "rating": 1005, "right_first": 1, "with_hint": 0, "not_yet": 1}]


def test_children_do_not_share_levels(db):
    a, b = db.child_id("A"), db.child_id("B")
    q = db.questions(["math"])[0]
    db.record_attempt(a, q["id"], "math", 1.0, 1, 1100.0)
    assert db.rating(b, "math")[0] == elo.INITIAL_RATING


def test_the_database_stores_no_text_the_child_said(db):
    child = db.child_id("Mia")
    q = db.questions(["math"])[0]
    db.record_attempt(child, q["id"], "math", 1.0, 1, 1010.0)
    columns = {row[1] for row in db._conn.execute("PRAGMA table_info(attempts)")}
    assert columns == {"id", "child_id", "question_id", "asked_at", "score", "tries", "rating_after"}


def test_the_database_survives_being_reopened(tmp_path):
    path = tmp_path / "tutor.db"
    first = Database(path)
    first.seed_from_file(SEED)
    child = first.child_id("Mia")
    first.record_attempt(child, first.questions()[0]["id"], first.questions()[0]["subject"], 1.0, 1, 1010.0)
    first.close()

    again = Database(path)
    assert len(again.questions()) == 60
    assert again.rating(again.child_id("Mia"), again.questions()[0]["subject"])[1] == 1
    again.close()


# ---- choosing the next question --------------------------------------------------------------


def levels_asked(bank, child, subjects, n=400, rating=None, db=None):
    """Ask many questions without answering them and count the levels chosen."""
    counts = Counter()
    for _ in range(n):
        counts[bank.next_question(child, subjects).level] += 1
    return counts


def test_questions_are_chosen_near_the_childs_level(db):
    child = db.child_id("Mia")
    # a child rated 1450 (level 5) in math
    db.record_attempt(child, db.questions(["math"])[0]["id"], "math", 1.0, 1, 1450.0)
    bank = QuestionBank(db, random.Random(1))
    counts = levels_asked(bank, child, ["math"])
    assert counts[5] + counts[4] > 0.7 * sum(counts.values())

    low = db.child_id("Tom")
    db.record_attempt(low, db.questions(["math"])[0]["id"], "math", 0.0, 2, 850.0)
    counts = levels_asked(QuestionBank(db, random.Random(1)), low, ["math"])
    assert counts[1] + counts[2] > 0.7 * sum(counts.values())


def test_the_same_question_is_not_asked_twice_in_a_row(db):
    child = db.child_id("Mia")
    bank = QuestionBank(db, random.Random(3))
    previous = None
    for _ in range(40):
        q = bank.next_question(child, ["math", "reading", "science"])
        assert q.id != previous
        db.record_attempt(child, q.id, q.subject, 1.0, 1, 1000.0)
        previous = q.id


def test_a_wrongly_answered_question_comes_back_later(db):
    child = db.child_id("Mia")
    bank = QuestionBank(db, random.Random(5))
    failed = bank.next_question(child, ["math"])
    db.record_attempt(child, failed.id, "math", 0.0, 2, 990.0)
    gap = None
    for step in range(1, 120):
        q = bank.next_question(child, ["math"])
        if q.id == failed.id:
            gap = step
            break
        db.record_attempt(child, q.id, "math", 1.0, 1, 1000.0)
    assert gap is not None and gap > 4  # not straight away, but it does come back


def test_only_the_requested_subjects_are_used(db):
    child = db.child_id("Mia")
    bank = QuestionBank(db, random.Random(2))
    assert {bank.next_question(child, ["science"]).subject for _ in range(30)} == {"science"}


def test_asking_for_a_subject_with_no_questions_is_an_error(db):
    with pytest.raises(LookupError):
        QuestionBank(db).next_question(db.child_id("Mia"), ["history"])


def test_a_tiny_bank_repeats_instead_of_failing():
    database = Database()
    database.seed_questions([SEED_QUESTIONS[0]])
    child = database.child_id("Mia")
    bank = QuestionBank(database, random.Random(0))
    first = bank.next_question(child, ["math"])
    database.record_attempt(child, first.id, "math", 1.0, 1, 1000.0)
    assert bank.next_question(child, ["math"]).id == first.id
