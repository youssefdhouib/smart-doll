"""Understands the few things a child says that are not an answer: stop, repeat, hint, "I don't know", skip.

Done with plain word matching on SHORT sentences only, so a real answer that happens to contain
one of these words ("the stop sign is red") is not mistaken for a command.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z']+")
MAX_WORDS = 8

_STOP_WORDS = {"stop", "bye", "goodbye", "quit", "enough", "goodnight", "farewell", "ciao", "cya"}
# Ways a child says goodbye: the doll says goodbye and goes to sleep (until "Hey Jarvis").
_GOODBYE = re.compile(
    r"\b(?:see (?:you|ya)|good night|night night|i'?m off|i am off|i'?m leaving|i am leaving"
    # "I have to go (now)" ends a sentence; "do I have to go to school?" is a question, not a goodbye
    r"|(?:have to|need to|must|gotta|got to) go(?: now| home| bye| sorry)*$|talk (?:to you )?later|catch you later"
    r"|(?:go|going|time) to (?:sleep|bed)|go sleep|sleep now)\b"
)
_REPEAT = (
    "repeat", "say it again", "say that again", "again please", "say again", "pardon", "what did you say",
    "what was the question", "what's the question", "whats the question",
)
_HINT = ("hint", "clue", "help", "stuck")
_HARD = ("too hard", "that's hard", "thats hard", "it's hard", "its hard", "so hard", "too difficult", "it's difficult")
_UNKNOWN = ("i don't know", "i do not know", "don't know", "dont know", "no idea", "not sure", "dunno", "i give up")
_SKIP = ("skip", "next question", "next one", "pass")


# A goodbye at the end of a longer sentence ("Nothing, I'm going to bed. Goodbye. See you later."): only clear
# goodbye words in a short last part, so "say goodbye to my dog" or "my cat is going to sleep" are not one.
_BYE_END = re.compile(
    r"\b(?:bye|goodbye|good ?night|farewell|see (?:you|ya)(?: later| soon| tomorrow)?|talk (?:to you )?later|catch you later)\b"
)
MAX_BYE_END_WORDS = 5


def _ends_with_goodbye(transcript: str) -> bool:
    parts = [p for p in re.split(r"[.!?;]+", transcript.lower().replace("’", "'")) if p.strip()]
    if len(parts) < 2:  # one long sentence with no full stop: not a goodbye
        return False
    last = " ".join(_WORD.findall(parts[-1]))
    return 0 < len(last.split()) <= MAX_BYE_END_WORDS and bool(_BYE_END.search(last))


def detect_intent(transcript: str) -> str | None:
    """One of "stop", "repeat", "hint", "unknown", "skip", or None when it sounds like an answer."""
    words = _WORD.findall(transcript.lower().replace("’", "'"))
    if not words:
        return None
    if len(words) > MAX_WORDS:
        return "stop" if _ends_with_goodbye(transcript) else None
    text = " ".join(words)
    if _STOP_WORDS & set(words) or _GOODBYE.search(text):
        return "stop"
    if words == ["again"] or any(phrase in text for phrase in _REPEAT):
        return "repeat"
    if any(word in words for word in _HINT) or any(phrase in text for phrase in _HARD):
        return "hint"
    if any(phrase in text for phrase in _UNKNOWN):
        return "unknown"
    if any(phrase in text for phrase in _SKIP):
        return "skip"
    return None


# ---- talk-first mode: switching between free talk and the question game ---------------------------
# Whole-sentence patterns only, so "I want to play football" or "my sister talks a lot" do not switch.
_PLEASE = r"(?: please| now| again)*"
_ASK = r"(?:let's|lets|let us|can we|could we|i want to|i wanna|wanna|i'd like to)"
_GAME = r"(?: (?:a|the|another))?(?: (?:question|questions|quiz|learning))?(?: game| games)?"
_PLAY = [
    re.compile(rf"^(?:{_ASK} )?play{_GAME}{_PLEASE}$"),
    re.compile(rf"^(?:(?:a|the) )?(?:question|questions|quiz|learning) (?:game|games){_PLEASE}$"),
    re.compile(rf"^(?:(?:a|the) )?(?:game|quiz|questions){_PLEASE}$"),
    re.compile(rf"^(?:can you |please |could you )?(?:quiz me|ask me (?:a |some |another |more )?questions?){_PLEASE}$"),
    re.compile(rf"^(?:{_ASK} )?(?:learn|do (?:a|the) quiz|do questions|do some questions){_PLEASE}$"),
]
_TALK = [
    re.compile(rf"^(?:{_ASK} )?(?:just )?(?:talk|chat)(?: (?:with me|to me|together|a bit|instead))*{_PLEASE}$"),
    re.compile(rf"^(?:talking|chatting|no more questions|stop the (?:game|quiz)){_PLEASE}$"),
]
_YES = re.compile(r"^(?:yes|yeah|yep|yup|ok|okay|sure|yay|alright|all right|let's go|lets go|why not)(?: (?:yes|please|okay|ok|let's go|lets go|sure))*$")
_NO = re.compile(r"^(?:no|nope|nah|not now|no thanks|no thank you|maybe later|later)(?: (?:please|thanks|thank you))*$")


def _words(transcript: str) -> str:
    return " ".join(_WORD.findall(transcript.lower().replace("’", "'")))


# Found inside longer sentences too ("I want to play questions with you", "can you stop the question game?").
# "play" must sit next to the game words, so "I want to play football" or "I played a game" do not count.
_PLAY_IN = re.compile(
    r"\b(?:play|do)(?: the| a| some| more| another)? (?:question|questions|quiz|learning)(?: game| games)?\b"
    r"|\b(?:get|go|come) back to (?:the |our |a )?(?:question |questions |quiz |learning )?(?:game|games|quiz|questions)\b"
    r"|\b(?:continue|resume) (?:the |our )?(?:question |quiz )?(?:game|quiz|questions)\b|\bmore questions\b"
    r"|\b(?:let's|lets|let us|can we|i want to|i wanna) (?:do |have |play )?(?:a |the |some )?(?:question|quiz) games?\b"
    r"|\bplay (?:a|the) (?:question |quiz |learning )?game\b|\bquiz me\b|\bask me (?:a |some |another |more )?questions?\b"
)
_TALK_IN = re.compile(
    r"\bstop (?:the |this |our )?(?:question |quiz |learning )?(?:game|quiz|questions)\b|\bno more questions\b"
    r"|\b(?:don't|do not|dont) want to (?:play|do questions)\b|\bstop playing\b|\b(?:let's|lets|let us) (?:just )?(?:talk|chat)\b"
    r"|\bcan we (?:just )?(?:talk|chat)\b"
)
_NOT = re.compile(r"\b(?:don't|do not|dont|no|not|never|stop)\b")


def detect_mode(transcript: str) -> str | None:
    """"play" (start the question game), "talk" (free talk), "yes", "no", or None for anything else."""
    text = _words(transcript)
    if not text:
        return None
    if any(p.match(text) for p in _PLAY):
        return "play"
    if any(p.match(text) for p in _TALK) or _TALK_IN.search(text):
        return "talk"
    if _PLAY_IN.search(text) and not _NOT.search(text):
        return "play"
    if _YES.match(text):
        return "yes"
    if _NO.match(text):
        return "no"
    return None


# ---- during the game: the child asks the doll something, or is still thinking --------------------------
_ASK_PHRASE = re.compile(
    r"^(?:okay |ok |um |so |and |but |wait )*(?:can i|could i|may i|i want to|i wanna|i'd like to|let me) ask(?: you)?(?: a| one| another)?(?: question| something)?"
    r"|^(?:okay |ok |um |so |wait )*i have (?:a|one|another) question(?: for you)?"
)
_QUESTION_START = {
    "why", "what", "what's", "whats", "how", "who", "who's", "where", "where's", "when", "which",
    "is", "are", "do", "does", "did", "can", "could", "will", "would", "have", "has",
}
MIN_QUESTION_WORDS = 4  # "is it four?" is an answer; "why is the sky blue?" is a question for the doll
_THINK = re.compile(
    r"^(?:um+|uh+|hm+|hmm+|erm|wait|wait a (?:second|minute|bit)|hold on|one (?:second|minute)|just a (?:second|minute)"
    r"|let me think|i'm thinking|im thinking|i am thinking|thinking|give me a (?:second|minute)|i need to think)"
    r"(?: (?:please|um+|uh+|hm+|let me think))*$"
)
_FILLER = re.compile(
    r"^(?:(?:okay|ok|alright|thank you|thanks|ah+|oh+|eh|no|yes|yeah|wow|cool|nice|hi|hello)(?: |$))+$"
)


def detect_asking(transcript: str) -> tuple[bool, str]:
    """(True, the question that follows) when the child says "can I ask (you) a question...". The question may be empty."""
    text = _words(transcript)
    match = _ASK_PHRASE.match(text)
    if not match:
        return False, ""
    rest = text[match.end():].strip()
    return True, rest


def is_question_for_doll(transcript: str) -> bool:
    """A real question for the doll ("why is the sky blue?"), not a short answer said like a question ("is it four?")."""
    words = _words(transcript).split()
    if len(words) < MIN_QUESTION_WORDS:
        return False
    return words[0] in _QUESTION_START or (transcript.strip().endswith("?") and words[0] not in {"it", "it's", "its", "the", "a"})


_THINK_IN = re.compile(
    r"\b(?:let me think|let me see|i'm thinking|im thinking|i am thinking|i need to think|hold on"
    r"|wait a (?:second|minute|bit)|one (?:second|minute)|just a (?:second|minute)|give me a (?:second|minute))\b"
)
MAX_PAUSE_WORDS = 6  # longer sentences are answers or questions


def detect_pause(transcript: str) -> str | None:
    """"think" (um, wait, let me think), "filler" (okay, thank you, no no no, ah), or None."""
    text = _words(transcript)
    if not text:
        return None
    # Whisper hears "Hmm, let me think" as "Him, let me think!": look for the phrase, not the whole sentence.
    if _THINK.match(text) or (len(text.split()) <= MAX_PAUSE_WORDS and _THINK_IN.search(text)):
        return "think"
    if _FILLER.match(text):
        return "filler"
    return None


# ---- during the game: "let's move on", "another topic", "can we do science?" ------------------------------
SUBJECT_WORDS = {
    "math": ("math", "maths", "mathematics", "numbers", "counting", "sums"),
    "reading": ("reading", "words", "spelling", "letters", "english"),
    "science": ("science", "nature"),
}
_SUBJECT = {word: subject for subject, words in SUBJECT_WORDS.items() for word in words}
_SUBJECT_WORD = "|".join(sorted(_SUBJECT, key=len, reverse=True))
_MOVE_ON = re.compile(
    r"\bmov(?:e|ing) on\b|\b(?:another|different|other|new) (?:topic|subject|question|one|thing)\b|\bsomething else\b"
    r"|\bchange (?:the |this )?(?:topic|subject|question)\b|\bnext (?:question|one)\b|\bskip (?:it|this|that)\b"
)
# A subject counts only with words that ask for it: "I like reading books" is not a request.
_SUBJECT_ASKED = re.compile(
    rf"\b(?:{_ASK}|please|switch to|change to|go to|how about|what about|for example|try|do|some|more) "
    rf"(?:(?:a|an|the|some|more) )?(?:{_SUBJECT_WORD})\b"
    rf"|\b(?:{_SUBJECT_WORD}) (?:question|questions|quiz|game|please|now|instead)\b|^(?:{_SUBJECT_WORD})(?: please)?$"
)
_OTHER_TOPIC = re.compile(r"\b(?:another|different|other|new) (?:topic|subject)\b|\bchange (?:the |this )?(?:topic|subject)\b")
OTHER_SUBJECT = "other"
_NOT_SUBJECT = re.compile(rf"\b(?:don't|do not|dont|not|never|no more|hate)\b(?: [a-z']+){{0,3}} (?:{_SUBJECT_WORD})\b")


def detect_move_on(transcript: str) -> tuple[bool, str | None]:
    """(True, subject or None) when the child wants a different question, or names a subject to do instead.
    Works on sentences of any length ("Let's move on. Please choose another topic, for example science.")."""
    text = _words(transcript)
    if not text:
        return False, None
    moving = bool(_MOVE_ON.search(text))
    subject = None
    if (asked := _SUBJECT_ASKED.search(text)) and not _NOT_SUBJECT.search(text):  # not "I don't want to do science"
        named = [w for w in _WORD.findall(asked.group(0)) if w in _SUBJECT]
        subject = _SUBJECT[named[-1]] if named else None
    if subject is None and _OTHER_TOPIC.search(text):
        subject = OTHER_SUBJECT  # "another topic": a different subject from the one being asked
    return moving or subject is not None, subject
