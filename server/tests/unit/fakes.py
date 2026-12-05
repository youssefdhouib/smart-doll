"""Fake engines for tests: instant, deterministic, no models needed."""

from __future__ import annotations

from collections.abc import Iterator

from doll_server.tutor.questions import Question, QuestionBank


class FakeSTT:
    def __init__(self, text: str = "what is two plus three") -> None:
        self.text = text
        self.calls: list[tuple[int, int]] = []
        self.hotwords: list[tuple[str, ...]] = []

    def transcribe(self, pcm16: bytes, sample_rate: int, hotwords=()) -> str:
        self.calls.append((len(pcm16), sample_rate))
        self.hotwords.append(tuple(hotwords))
        return self.text


class FakeLLM:
    def __init__(self, pieces: list[str] | None = None) -> None:
        self.pieces = pieces if pieces is not None else ["Two plus ", "three is ", "five."]
        self.prompts: list[tuple[str, str]] = []

    def stream(self, system_prompt: str, user_text: str) -> Iterator[str]:
        self.prompts.append((system_prompt, user_text))
        yield from self.pieces


class FakeTTS:
    sample_rate = 22_050

    def __init__(self) -> None:
        self.spoken: list[str] = []

    def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return b"\x01\x00" * 100


Q1 = Question(1, "math", 1, "number", "What is one plus one?", ("2",), "Count on one finger.", "One plus one is two.")
Q2 = Question(2, "reading", 2, "word", "What is the opposite of hot?", ("cold",), "Think of ice.", "The opposite of hot is cold.")
Q3 = Question(3, "science", 1, "word", "What do bees make?", ("honey",), "It is sweet.", "Bees make honey.")


class ScriptedBank(QuestionBank):
    """Asks a fixed list of questions in order, so lessons can be followed step by step."""

    def __init__(self, db, questions):
        super().__init__(db)
        self._script = iter(questions * 10)
        for q in questions:  # the attempts table needs the questions to exist
            db.seed_questions([{"subject": q.subject, "level": q.level, "kind": q.kind, "text": q.text,
                                "answers": list(q.answers), "hint": q.hint, "explanation": q.explanation}])
        self._by_text = {row["text"]: row["id"] for row in db.questions()}

    def next_question(self, child_id, subjects, subject_weights=None):
        q = next(self._script)
        for _ in range(10):  # the next scripted question in one of the subjects asked for
            if q.subject in subjects:
                break
            q = next(self._script)
        return Question(self._by_text[q.text], q.subject, q.level, q.kind, q.text, q.answers, q.hint, q.explanation)
