"""Checked answers to the big "why" questions children ask, said instead of asking the language model.

The 3B model told a child the sky is blue "because of tiny water droplets" (voice test, 2026-12-04). For the
classic questions a fixed, true, simple answer is better, and instant. Anything not in this list still goes to
the model. Each answer is short, true and in words a 6 to 9 year old knows.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z']+")

# (pattern on the child's words, answer). The pattern must find the question, not a sentence that only
# mentions the thing ("my sky blue shirt").
_FACTS: list[tuple[str, str]] = [
    (r"\bwhy\b.*\bsky\b.*\bblue\b|\bwhat makes the sky blue\b",
     "Sunlight has all the colors in it. The air bounces the blue light all around the sky, so the sky looks blue."),
    (r"\bwhy\b.*\b(sunset|sky)\b.*\b(red|orange|pink)\b",
     "In the evening, sunlight goes through lots more air. The blue light gets bounced away, so we see red and orange."),
    ((r"\bhow (?:do|does|are|is) (?:a )?rainbows? (?:form|made|happen|appear)|\bwhy (?:are there|do we see|is there) (?:a )?rainbows?\b"
      r"|\bwhat makes (?:a )?rainbows?\b"),
     "A rainbow happens when sunlight shines through raindrops. The drops split the light into all its colors."),
    (r"\bwhy\b.*\b(grass|leaves|plants?)\b.*\bgreen\b",
     "Plants have something green inside called chlorophyll. It helps them make food from sunlight."),
    (r"\bwhy\b.*\bleaves\b.*\b(fall|change|turn|orange|yellow|red|brown)\b",
     "In autumn, trees stop making the green in their leaves. Then the yellow and orange show, and the leaves fall off."),
    (r"\bwhy (?:is it|does it get) dark\b|\bwhy (?:is there|do we have|are there) (?:day and )?nights?\b|\bwhere does the sun go\b",
     "The Earth spins around like a top. When our side faces the sun it is day, and when it turns away it is night."),
    (r"\bwhy\b.*\bmoon\b.*\b(change|shape|different)\b",
     "The moon does not change. The sun lights up half of it, and as it goes around the Earth we see a different part."),
    (r"\bwhy\b.*\bstars?\b.*\btwinkle\b",
     "Stars twinkle because their light wiggles as it passes through the moving air above us."),
    (r"\bwhy\b.*\b(sea|ocean)\b.*\bsalty\b",
     "Rain washes tiny bits of salt from rocks into rivers, and the rivers carry it to the sea, a little at a time."),
    (r"\bwhy\b.*\bdoes it rain\b|\bwhy\b.*\bit rains\b|\bwhere does rain come from\b",
     "Clouds are made of tiny drops of water. When the drops join together and get heavy, they fall as rain."),
    (r"\bwhat\b.*\bclouds?\b.*\bmade of\b|\bwhat are clouds\b",
     "Clouds are made of billions of tiny drops of water, or tiny bits of ice, floating in the air."),
    (r"\bwhat\b.*\b(makes|causes|is)\b.*\bthunder\b|\bwhy\b.*\bthunder\b",
     "Lightning makes the air very hot very fast. The air bursts out with a big boom, and that boom is thunder."),
    (r"\bhow many planets\b",
     "There are eight planets going around our sun, and we live on one of them, the Earth."),
    (r"\bwhat happened to the dinosaurs\b|\bwhy\b.*\bdinosaurs\b.*\b(die|dead|gone|extinct)\b|\bwhere did the dinosaurs go\b",
     "A very long time ago, a giant rock from space hit the Earth and changed the weather. Many dinosaurs died, but birds come from dinosaurs!"),
    (r"\bwhy do (?:we|people|i|you|kids|children) (?:need to |have to )?sleep\b",
     "Sleep helps your body grow and rest, and it helps your brain remember what you learned today."),
    (r"\bwhy\b.*\bice\b.*\bmelt\b",
     "Ice is frozen water. When it gets warmer than freezing, it turns back into water."),
    (r"\bhow\b.*\bbees\b.*\bhoney\b|\bwhy\b.*\bbees\b.*\bhoney\b",
     "Bees drink sweet juice from flowers called nectar. Back in the hive they turn it into honey, their food for winter."),
    (r"\bwhy\b.*\bsun\b.*\bhot\b|\bwhat is the sun\b",
     "The sun is a star, a giant ball of very hot gas. It is so big that a million Earths could fit inside it."),
]
_COMPILED = [(re.compile(pattern), answer) for pattern, answer in _FACTS]


def known_answer(question: str) -> str | None:
    """The checked answer to one of the classic questions, or None (then the model answers)."""
    text = " ".join(_WORD.findall(question.lower().replace("’", "'")))
    for pattern, answer in _COMPILED:
        if pattern.search(text):
            return answer
    return None
