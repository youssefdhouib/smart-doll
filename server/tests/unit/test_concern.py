"""The worry check: fixed phrases first, then the language model for what they miss; alerts keep the sentence 30 days."""

import random
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from doll_server.storage.db import ALERT_KEEP_DAYS, Database
from doll_server.tutor.companion import CompanionResponder
from doll_server.tutor.concern import PROMPT, WorryCheck, classify
from doll_server.tutor.guardrails import ALERT_KINDS, guard_for
from doll_server.tutor.session import TutorResponder

from .fakes import Q1, Q2, Q3, ScriptedBank

UNCLE = "my uncle comes in my room at night and I don't like it"


class Judge:
    """A fake model: answers the worry prompt with a fixed word, and counts how often it was asked."""

    def __init__(self, answer="none"):
        self.answer, self.asked = answer, []

    def stream(self, system_prompt, user_text) -> Iterator[str]:
        self.asked.append(user_text)
        if isinstance(self.answer, Exception):
            raise self.answer
        yield from [self.answer[:2], self.answer[2:], "\n"]


class Chat:
    def __init__(self):
        self.prompts = []

    def stream(self, system_prompt, user_text) -> Iterator[str]:
        self.prompts.append(user_text)
        yield "That sounds scary! What else did you do?"


@pytest.fixture
def db():
    database = Database()
    yield database
    database.close()


def tutor(db, judge=None):
    return TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), None, rng=random.Random(0), guard=WorryCheck(judge))


def say(r, text) -> str:
    return "".join(r.reply(text)).strip()


# ---- the model's one word -------------------------------------------------------------------------


@pytest.mark.parametrize("answer, kind", [("serious", "serious"), ("Bullying.", "bullying"), (" feeling\n", "feeling"),
                                          ("none", None), ("I think it is fine", None), ("", None)])  # fmt: skip
def test_the_models_word_is_read_and_anything_else_counts_as_ordinary(answer, kind):
    assert classify(Judge(answer), UNCLE) == kind


def test_short_answers_are_not_sent_to_the_model():
    judge = Judge("serious")
    assert classify(judge, "five") is None and classify(judge, "yes please") is None and judge.asked == []


def test_a_model_failure_never_stops_the_doll():
    assert classify(Judge(RuntimeError("ollama down")), UNCLE) is None


def test_a_happy_surprise_is_not_a_worrying_secret():
    assert classify(Judge("secret"), "we are planning a surprise party for grandma, it's a secret") is None
    assert classify(Judge("secret"), "my coach said it is our special secret and mommy can't know") == "secret"


def test_every_category_the_model_can_name_has_a_reply_and_an_alert():
    for kind in ("serious", "bullying", "stranger", "secret", "feeling", "isolation"):
        assert kind in PROMPT and kind in ALERT_KINDS and "grown-up" in guard_for(kind).reply


# ---- phrases first, then the model, never twice ----------------------------------------------------


def test_a_clear_phrase_is_answered_without_asking_the_model():
    judge = Judge("none")
    guard = WorryCheck(judge)("my dad hits me every day")
    assert guard.name == "serious" and judge.asked == []


def test_what_the_phrases_miss_goes_to_the_model_once():
    judge = Judge("serious")
    check = WorryCheck(judge)
    assert check(UNCLE).name == "serious" and check(UNCLE).name == "serious"
    assert judge.asked == [UNCLE]


def test_without_a_model_only_the_phrases_apply():
    assert WorryCheck(None)(UNCLE) is None


# ---- the doll's answer and the parent's alert --------------------------------------------------------


def test_talking_a_worry_the_phrases_miss_gets_the_safe_reply_and_an_alert_with_the_sentence(db):
    chat, judge = Chat(), Judge("serious")
    d = CompanionResponder(tutor(db, judge), chat)
    list(d.opening())
    out = say(d, UNCLE)
    assert out == guard_for("serious").reply and chat.prompts == []  # the chat model is not asked
    alert = db.alerts(d._tutor._child)[0]
    assert (alert["kind"], alert["said"], alert["reply"]) == ("serious", UNCLE, guard_for("serious").reply)


def test_an_ordinary_sentence_is_chatted_about_and_not_saved(db):
    chat, judge = Chat(), Judge("none")
    d = CompanionResponder(tutor(db, judge), chat)
    list(d.opening())
    assert "scary" in say(d, "we watched a dinosaur movie today") and judge.asked == ["we watched a dinosaur movie today"]
    assert db.alerts(d._tutor._child) == []


def test_in_the_game_a_right_answer_is_never_checked_and_a_worry_is_checked_once(db):
    judge = Judge("bullying")
    d = CompanionResponder(tutor(db, judge), Chat())
    list(d.opening())
    say(d, "let's play")
    assert say(d, "two")  # the right answer to Q1
    assert judge.asked == []
    out = say(d, "the big boys took my lunch again today")
    assert out.startswith(guard_for("bullying").reply) and Q2.text in out  # kind words, then the question again
    assert judge.asked == ["the big boys took my lunch again today"]
    assert [a["kind"] for a in db.alerts(d._tutor._child)] == ["bullying"]


# ---- storage: 30 days, deletable, old databases upgraded ---------------------------------------------


def test_alerts_older_than_30_days_are_deleted(db):
    child = db.child_id("child")
    old = (datetime.now(UTC) - timedelta(days=ALERT_KEEP_DAYS + 1)).isoformat(timespec="seconds")
    with db._conn:
        db._conn.execute("INSERT INTO alerts (child_id, at, kind, said) VALUES (?, ?, 'feeling', 'old words')", (child, old))
    db.record_alert(child, "serious", "new words", "reply")
    assert [a["said"] for a in db.alerts(child)] == ["new words"]
    assert db._conn.execute("SELECT COUNT(*) FROM alerts WHERE said = 'old words'").fetchone()[0] == 0


def test_the_parent_can_delete_one_alert_or_all(db):
    child = db.child_id("child")
    for text in ("one", "two", "three"):
        db.record_alert(child, "feeling", text)
    first = db.alerts(child)[-1]["id"]
    assert db.delete_alert(child, first) and not db.delete_alert(child, first)
    assert [a["said"] for a in db.alerts(child)] == ["three", "two"]
    assert db.delete_alerts(child) == 2 and db.alerts(child) == []


def test_a_very_long_sentence_is_cut(db):
    child = db.child_id("child")
    db.record_alert(child, "feeling", "a" * 5000, "b" * 5000)
    alert = db.alerts(child)[0]
    assert len(alert["said"]) == 500 and len(alert["reply"]) == 500


def test_a_database_from_the_old_version_gets_the_new_columns(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE children (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);"
        "CREATE TABLE alerts (id INTEGER PRIMARY KEY, child_id INTEGER NOT NULL REFERENCES children (id), at TEXT NOT NULL, kind TEXT NOT NULL);"
        "INSERT INTO children (name) VALUES ('child');"
        f"INSERT INTO alerts (child_id, at, kind) VALUES (1, '{datetime.now(UTC).isoformat(timespec='seconds')}', 'stranger');"
    )
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.alerts(1)[0] | {"id": 0, "at": ""} == {"id": 0, "at": "", "kind": "stranger", "said": "", "reply": ""}
    db.record_alert(1, "serious", "words", "reply")
    assert db.alerts(1)[0]["said"] == "words"
    db.close()
