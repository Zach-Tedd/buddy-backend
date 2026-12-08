"""What the device's screen shows: the `buddy` messages of the device
protocol (docs/device-protocol.md).

Only devices whose `hello` declares `buddy_protocol` 2 or higher get these
messages; older firmware never sees them.
"""
import json
import os
import re

from config import DEVICE_MENU
from services import curriculum, learners, practice

PROTOCOL_VERSION = 2

# Everything that can appear on the home screen. The device has an icon for
# each id; the server decides which ones are shown and in what order.
MENU_ITEMS = {
    "maths":       {"kind": "subject", "title": {"en": "Maths", "sw": "Hisabati"}},
    "science":     {"kind": "subject", "title": {"en": "Science", "sw": "Sayansi"}},
    "kiswahili":   {"kind": "subject", "title": {"en": "Kiswahili", "sw": "Kiswahili"}},
    "english":     {"kind": "subject", "title": {"en": "English", "sw": "Kiingereza"}},
    "ai_literacy": {"kind": "subject", "title": {"en": "About AI", "sw": "Akili bandia"}},
    "quiz":        {"kind": "action", "title": {"en": "Quiz me", "sw": "Nipe mazoezi"}},
    "camera":      {"kind": "action", "title": {"en": "Camera", "sw": "Kamera"}},
}


def menu(subjects: set[str], ids: list[str] = DEVICE_MENU) -> list[dict]:
    """The home screen. Subjects without a tutor are left out, so a subject
    listed before its content exists never appears."""
    items = []
    for item_id in ids:
        item = MENU_ITEMS.get(item_id)
        if item is None or (item["kind"] == "subject" and item_id not in subjects):
            continue
        items.append({"id": item_id, **item})
    return items


def is_supported(hello: dict) -> bool:
    try:
        return int(hello.get("buddy_protocol") or 0) >= PROTOCOL_VERSION
    except (TypeError, ValueError):
        return False


def state(learner: dict | None, subject: str, menu_items: list[dict]) -> dict:
    """Who is signed in, the current subject and the home screen."""
    who = None
    if learner:
        who = {
            "first_name": learner.get("first_name"),
            "language": learner.get("preferred_language")
            if learner.get("preferred_language") in ("en", "sw") else None,
            "prefs": learners.clean_prefs(learner.get("ui_prefs")),
            "tour_needed": not learner.get("tour_completed_at"),
        }
    return {"type": "buddy", "event": "state", "learner": who,
            "subject": subject, "menu": menu_items}


# ------------------------------------------------------------- answers

_VISUALS_PATH = os.path.join(os.path.dirname(__file__), "..", "curriculum", "g7", "visuals.json")


def _load_visuals() -> dict:
    try:
        with open(_VISUALS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


VISUALS = _load_visuals()

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def short_text(text: str, limit: int = 160) -> str:
    """The first sentence or two, for the screen; Buddy speaks the rest."""
    sentences = [s for s in _SENTENCE_END.split(" ".join(text.split())) if s]
    if not sentences:
        return ""
    out = sentences[0]
    for s in sentences[1:]:
        if len(out) + 1 + len(s) > limit:
            break
        out += " " + s
    if len(out) > limit:
        out = out[:limit - 1].rsplit(" ", 1)[0] + "…"
    return out


def key_idea(text: str, limit: int = 70) -> str:
    """The answer's first sentence, shown large; the device answers are asked
    to open with the key idea in a few words."""
    first = _SENTENCE_END.split(" ".join(text.split()), 1)[0]
    return short_text(first, limit)


def topic(subject: str, strand_id: str | None, language: str = "en",
          grade: int = 7) -> dict | None:
    """The sub-strand an answer belongs to, from the curriculum map."""
    if not strand_id:
        return None
    try:
        found = curriculum.find_in_map(curriculum.load_map(grade, subject), strand_id)
    except (OSError, ValueError, KeyError):
        return None
    if not found:
        return None
    return {"id": strand_id, "title": practice._pick(found[1]["title"], language)}


def visual(subject: str, strand_id: str | None) -> dict | None:
    if not strand_id:
        return None
    return VISUALS.get(subject, {}).get(strand_id)


def answer(subject: str, strand_id: str | None, text: str, language: str = "en") -> dict:
    """The screen for an answer to a question."""
    about = topic(subject, strand_id, language)
    return {
        "type": "buddy", "event": "show", "screen": "answer",
        "subject": subject, "topic": about,
        "title": about["title"] if about else None,
        "key_idea": key_idea(text),
        "text": short_text(text),
        "visual": visual(subject, strand_id),
    }


# ------------------------------------------------------------- quizzes

def quiz(state: "practice.PracticeState", turn: "practice.Turn",
         level: str | None = None) -> dict:
    """The screen for a quiz question, with feedback on the last answer, or
    the end-of-quiz summary."""
    about = {"id": state.sub_strand_id, "title": state.title}
    if turn.done:
        return {"type": "buddy", "event": "show", "screen": "quiz_done",
                "subject": state.subject, "topic": about,
                "correct": state.correct, "total": state.answered, "level": level}

    lang = state.language
    item = practice._item(state)
    message = None
    if turn.outcome in ("hint", "unclear"):
        message = turn.show
    elif turn.outcome == "reveal" and turn.result_item_id:
        previous = next((i for i in practice._content(state)["items"]
                         if i["id"] == turn.result_item_id), None)
        if previous:
            message = practice.answer_text(previous, lang)
    return {
        "type": "buddy", "event": "show", "screen": "quiz",
        "subject": state.subject, "topic": about,
        "index": state.index + 1, "total": len(state.item_ids),
        "question": practice._pick(item["prompt"], lang),
        "options": [{"key": c["label"], "text": practice._pick(c["text"], lang)}
                    for c in item.get("choices", [])],
        "feedback": turn.outcome if turn.outcome in ("hint", "correct", "reveal", "unclear") else None,
        "message": message,
    }
