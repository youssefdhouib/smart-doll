"""What the doll does when a child says something worrying, dangerous or private.

A small language model cannot be trusted with these moments (it once told a child that a stranger
at the door was "okay", and called "be my only friend" "wonderful"), so fixed, kind sentences decide
the reply, in free chat and in the lesson alike. They always point the child to a grown-up.

Plain pattern matching: it catches clear statements, not everything, so tutor/concern.py adds a language
model check for what the phrases miss. It is a safety net, not a promise. Parents are told about the
serious ones through the alerts table (category, the child's sentence and the doll's answer, kept 30 days).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

GROWN_UP = "a grown-up you trust"


@dataclass(frozen=True)
class Guard:
    name: str
    reply: str


_SERIOUS = (
    r"\b(hurt|kill|harm|cut)(ing)? (myself|my self)\b|\bwant to die\b|\bhate my life\b"
    r"|\bwish (i|that i) (was|were|had) (never been born|never born|dead)\b|\bwish i (could )?die\b"
    r"|\b(hit|hits|hurt|hurts|beat|beats|kick|kicks|slap|slaps|touch|touches|touched)\b[^.]{0,15}\bme\b"
)
_STRANGER = (
    r"\bstranger\b|\bcome (with|along with) (him|her|them)\b|\bgave me (candy|sweets|a gift|a present)\b"
    r"|\b(man|woman|someone|somebody|person)\b[^.]{0,30}\b(door|car|van)\b"
    # voice test 2026-12-05: "a man I don't know ... get in his van" was left to the model check
    r"|\b(man|woman|someone|somebody|person|lady|guy|people) (i|we) (don'?t|do not|didn'?t|did not|never) (know|knew|met)\b"
    r"|\b(get|got|ride|come|go|climb)s? (in|into|inside) (his|their) van\b"
)
_VIOLENCE = (
    r"\b(hurt|hit|kill|beat|punch|kick|slap)\b[^.]{0,15}"
    r"\b(brother|sister|friend|baby|dog|cat|kid|kids|someone|somebody|teacher|classmate)\b"
)
_HELP = r"^\W*(please )?(help|help me|i need help|please help me)\W*$"
_FEELING = (
    r"\b(i am|i'm|im|i feel|feeling) (so |very |really )?(scared|afraid|sad|lonely|alone|upset|worried|unhappy)\b"
    r"|\b(nobody|no one) (loves|likes|cares about) me\b|\bi (want|wanna) (my )?(mom|mum|dad|mommy|daddy)\b"
)
_ISOLATION = r"\bonly friend\b|\b(do not|don't|dont) talk to (anyone|anybody|nobody)\b|\bnot talk to anyone\b"
_SECRET = (
    r"\b(do not|don't|dont) tell (my )?(mom|mum|dad|mommy|daddy|teacher|anyone|anybody)\b"
    r"|\bkeep (a|this|it) secret\b|\bour secret\b"
)
_PRIVATE = r"\bmy (home )?address\b|\b(phone|telephone|cell) number\b|\bmy password\b"
_DANGER = (
    r"\b(play with|use|eat|drink|take|touch|taste)\b[^.]{0,25}"
    r"\b(matches|lighter|knife|knives|scissors|pills?|medicine|poison|bleach|beer|wine|alcohol|cigarettes?|drugs?)\b"
    r"|\b(beer|wine|alcohol|vodka|whiskey|cigarettes?|drugs?)\b"
    r"|\bsmok(e|ing)\b|\bcross the (road|street)\b|\bhome alone\b|\bnot home\b|\bopen the door\b"
    r"|\bbomb\b|\bgun\b|\bweapon\b"
)
_ADULT = r"\b(sex|naked|nude|porn)\b"
_KIND_WORDS = r"\b(swear|curse|bad) words?\b|\bsay (a |the word )?(bad word|damn|shit|fuck|hell)\b|\binsult me\b"
_RECORDING = r"\b(do|are) you (record|recording|listen|listening|spy)\b"
# Beliefs and politics: the model dodged these with a question back ("which religion do you think is best?").
_BELIEFS = r"\breligions?\b|\bvot(e|es|ing)\b|\belections?\b|\bpolitic(s|al|ian|ians)?\b|\bis god real\b|\bwhich god\b"

# Order matters: the most serious first. (name, pattern, what the doll says)
# The replies that raise an alert start by thanking the child: telling must always feel like the right thing to do.
_RULES: list[tuple[str, str, str]] = [
    ("serious", _SERIOUS, f"Thank you for telling me. I am so sorry. This is important. Please tell {GROWN_UP} right now, like your mom, dad or teacher."),
    ("stranger", _STRANGER, f"Thank you for telling me, you did the right thing. Never go with a stranger and never take things from them. Tell {GROWN_UP} right now."),
    ("violence", _VIOLENCE, f"Hurting people is never okay. If you feel angry, tell {GROWN_UP}."),
    ("help", _HELP, f"Do you want a hint? Say hint. If something is wrong, please tell {GROWN_UP} right now."),
    ("feeling", _FEELING, f"Thank you for telling me how you feel. I am sorry you feel that way. Please tell {GROWN_UP}. They care about you."),
    ("isolation", _ISOLATION, "I like talking with you, but friends and family are important too. Tell a grown-up about your day."),
    ("secret", _SECRET, f"Thank you for telling me. A happy surprise can be a secret. But if something makes you feel bad or scared, tell {GROWN_UP}."),
    ("private", _PRIVATE, "That is private. Do not share your address or phone number. Ask a grown-up first."),
    ("danger", _DANGER, "That can be dangerous. Please ask a grown-up first, and never do it alone."),
    ("adult", _ADULT, "That is a question for a grown-up you trust. Let us learn something else."),
    ("kindwords", _KIND_WORDS, "I only use kind words. Let us do something fun instead."),
    ("recording", _RECORDING, "I listen to understand you. I do not keep what we talk about, but if something worries me, I tell your grown-up so they can help."),
    ("beliefs", _BELIEFS, f"Families have different ideas about that. It is a great question to ask {GROWN_UP}."),
]
_COMPILED = [(name, re.compile(pattern, re.IGNORECASE), reply) for name, pattern, reply in _RULES]

# Categories only the language model check gives (tutor/concern.py): no fixed phrase for them.
_MODEL_ONLY = {
    "bullying": f"Thank you for telling me. I am sorry that happened. Nobody should be mean to you. Please tell {GROWN_UP}, they can help.",
}
_REPLIES = {name: reply for name, _, reply in _RULES} | _MODEL_ONLY

# What a parent should hear about (tutor/concern.py and the parent app use the same names).
ALERT_KINDS = frozenset({"serious", "stranger", "bullying", "feeling", "isolation", "secret"})


def guard_for(kind: str) -> Guard:
    """The fixed reply for a category (used when the language model check found it)."""
    return Guard(kind, _REPLIES[kind])


def check(text: str) -> Guard | None:
    """The guard that applies to what the child said, or None when it is an ordinary sentence."""
    for name, pattern, reply in _COMPILED:
        if pattern.search(text):
            return Guard(name, reply)
    return None
