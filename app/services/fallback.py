"""Answers Buddy can give when no language model is reachable.

Buddy looks for the closest question in its own curriculum notes (the
reviewed Q&A pairs in app/content/) and reads that answer. If nothing is
close enough, it says so honestly in the learner's language. This keeps the
device useful during an outage instead of going silent.
"""
import re

_WORD = re.compile(r"[a-zA-Z']+")
_STOPWORDS = {
    # English
    "the", "and", "for", "are", "what", "why", "how", "does", "did", "was",
    "you", "your", "can", "with", "this", "that", "from", "about", "into",
    "when", "where", "which", "who", "is", "a", "an", "of", "to", "in", "it",
    "do", "be", "on", "or", "we", "i", "me", "my", "tell", "explain", "please",
    # Kiswahili
    "nini", "kwa", "gani", "je", "ni", "na", "wa", "ya", "za", "la", "cha",
    "vya", "kwenye", "hii", "hiyo", "kuhusu", "eleza", "elezea", "tafadhali",
    "nieleze", "vipi", "namna", "kama",
}
MIN_SCORE = 0.34

OFFLINE_NOTE = {
    "en": "I can't reach my full brain right now, so here is what my notes say. ",
    "sw": "Siwezi kufikia akili yangu kamili sasa hivi, kwa hivyo haya ni maelezo yangu. ",
}
NO_MATCH = {
    "en": ("I can't think properly right now because my connection is down. "
           "Please ask me again in a little while, or ask your teacher."),
    "sw": ("Siwezi kufikiri vizuri sasa hivi kwa sababu mtandao umekatika. "
           "Tafadhali niulize tena baada ya muda mfupi, au muulize mwalimu wako."),
}


def _stem(word: str) -> str:
    # "reciprocals" matches "reciprocal", "mixtures" matches "mixture".
    return word[:-1] if len(word) > 4 and word.endswith("s") else word


def _words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOPWORDS}


def _pairs(strands: list[dict]):
    for strand in strands:
        for sub in strand.get("sub_strands", []):
            for qa in sub.get("qa_pairs", []):
                yield qa


def best_match(question: str, strands: list[dict], language: str) -> str | None:
    """Returns the stored answer whose question best matches, in the
    learner's language where the notes have it, or None."""
    asked = _words(question)
    if not asked:
        return None
    best, best_score = None, 0.0
    for qa in _pairs(strands):
        for q_key, a_key in (("q", "a"), ("q_sw", "a_sw")):
            q = qa.get(q_key)
            if not q:
                continue
            known = _words(q)
            if not known:
                continue
            score = len(asked & known) / len(asked | known)
            if score > best_score:
                # Prefer the answer in the learner's language if the pair has both.
                if language == "sw" and qa.get("a_sw"):
                    answer = qa["a_sw"]
                elif language != "sw" and a_key == "a_sw" and qa.get("a"):
                    answer = qa["a"]
                else:
                    answer = qa.get(a_key) or qa.get("a")
                best, best_score = answer, score
    return best if best_score >= MIN_SCORE else None


def offline_answer(question: str, strands: list[dict], language: str) -> str:
    lang = "sw" if language == "sw" else "en"
    match = best_match(question, strands, lang)
    if match:
        return OFFLINE_NOTE[lang] + match
    return NO_MATCH[lang]
