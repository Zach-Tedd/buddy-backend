"""Practice sessions: questions, hints before answers, and mastery.

A session takes a few items from one sub-strand, easiest first. For each
item Buddy asks, checks the learner's answer without calling a language
model, and on a wrong answer gives the hints one at a time (correcting a
known misconception first). Only when the hints run out does Buddy give
the answer. Mastery per learning outcome goes up more when fewer hints
were needed.

Everything here is plain Python with no I/O, so it can run on the device
pipeline, the text API and in tests alike.
"""
import random
import re
from dataclasses import dataclass, field

from services import curriculum
from services.mathspeech import parse_number, to_speech

SESSION_ITEMS = 5
# Mastery credit by hints used before a correct answer; 0 once revealed.
CREDIT = {0: 1.0, 1: 0.6, 2: 0.35, 3: 0.2}
MASTERY_WEIGHT = 0.3   # how much one answer moves the mastery estimate
SUBJECTS_WITH_PRACTICE = ("maths", "science")

_COMMANDS = {
    "stop": ("stop", "finish", "end", "exit", "quit", "acha", "maliza", "simama", "basi"),
    "skip": ("skip", "next question", "ruka", "nyingine", "swali lingine"),
    "repeat": ("repeat", "again", "say that again", "rudia", "sema tena"),
    "hint": ("hint", "help", "i don't know", "i dont know", "i do not know", "not sure",
             "nisaidie", "sijui", "dokezo"),
}

_TEXT = {
    "start": {"en": "Let's practise {title}. I'll ask {n} questions. Say hint if you need help.",
              "sw": "Tufanye mazoezi ya {title}. Nitauliza maswali {n}. Sema nisaidie ukihitaji msaada."},
    "correct": {"en": ["Correct!", "Well done!", "That's right!", "Yes, good work!"],
                "sw": ["Sahihi!", "Hongera!", "Ndiyo, vizuri sana!", "Umepata!"]},
    "not_yet": {"en": "Not yet.", "sw": "Bado."},
    "hint": {"en": "Here's a hint. ", "sw": "Dokezo: "},
    "reveal": {"en": "The answer is {answer}.", "sw": "Jibu ni {answer}."},
    "unclear": {"en": "Sorry, I didn't catch your answer. {how}",
                "sw": "Samahani, sikusikia jibu lako. {how}"},
    "how_choice": {"en": "Press A or B, or say A or B.", "sw": "Bonyeza A au B, au sema A au B."},
    "how_other": {"en": "Please say your answer again.", "sw": "Tafadhali sema jibu lako tena."},
    "next": {"en": "Next question.", "sw": "Swali linalofuata."},
    "skipped": {"en": "Okay, let's skip that one.", "sw": "Sawa, tuliruke hilo."},
    "summary": {"en": "Practice done! You got {correct} out of {total} right{hints}. {encourage}",
                "sw": "Mazoezi yamekwisha! Umepata {correct} kati ya {total}{hints}. {encourage}"},
    "with_hints": {"en": ", {n} of them with hints", "sw": ", {n} kwa msaada wa dokezo"},
    "encourage_high": {"en": "You're getting strong at this.", "sw": "Unaimarika katika hili."},
    "encourage_mid": {"en": "Good effort. A little more practice will help.",
                      "sw": "Juhudi nzuri. Mazoezi zaidi yatakusaidia."},
    "encourage_low": {"en": "That was tricky. Let's practise it again soon.",
                      "sw": "Hilo lilikuwa gumu. Tutafanya mazoezi tena karibuni."},
    "no_content": {"en": "Practice is ready for Maths and Science so far.",
                   "sw": "Mazoezi yapo kwa Hisabati na Sayansi kwa sasa."},
}


@dataclass
class Turn:
    """What Buddy does next: `say` is spoken, `show` goes on the screen."""
    say: str
    show: str
    outcome: str = "ask"          # ask | correct | hint | reveal | unclear | skip | done
    done: bool = False
    item_id: str | None = None
    hints_used: int = 0
    # What happened to the item the learner just answered, for logging:
    # correct | hint | reveal | skip, with that item's id.
    result: str | None = None
    result_item_id: str | None = None


@dataclass
class PracticeState:
    subject: str
    grade: int
    sub_strand_id: str
    title: str
    language: str
    item_ids: list[str]
    index: int = 0
    hint_level: int = 0
    misconception_shown: bool = False
    correct: int = 0
    with_hints: int = 0
    answered: int = 0
    mastery: dict[str, float] = field(default_factory=dict)


def _t(key: str, lang: str, **kw) -> str:
    return _TEXT[key][lang].format(**kw)


def _pick(value, lang: str) -> str:
    """Bilingual {'en','sw'} values or plain strings."""
    if isinstance(value, dict):
        return value.get(lang) or value.get("en", "")
    return str(value)


def _content(state: PracticeState) -> dict:
    return curriculum.load_sub_strand(state.grade, state.subject, state.sub_strand_id)


def _item(state: PracticeState) -> dict:
    items = {i["id"]: i for i in _content(state)["items"]}
    return items[state.item_ids[state.index]]


def available_sub_strands(subject: str, grade: int = 7) -> list[str]:
    try:
        curriculum.load_map(grade, subject)
    except FileNotFoundError:
        return []
    ids = []
    for path in curriculum.sub_strand_files(grade, subject):
        ids.append(path.replace("\\", "/").rsplit("/", 1)[-1].split("-", 1)[0])
    return ids


def start(subject: str, language: str = "en", sub_strand_id: str | None = None,
          grade: int = 7, seed: int | None = None, n_items: int = SESSION_ITEMS
          ) -> tuple[PracticeState | None, Turn]:
    """Starts a session. Returns (None, message) if there is no content."""
    lang = "sw" if language == "sw" else "en"
    options = available_sub_strands(subject, grade)
    if sub_strand_id not in options:
        sub_strand_id = options[0] if options else None
    if not sub_strand_id:
        msg = _t("no_content", lang)
        return None, Turn(say=msg, show=msg, outcome="done", done=True)

    content = curriculum.load_sub_strand(grade, subject, sub_strand_id)
    # Choice and number items work by button or short answer, so they come
    # first; within each difficulty level the order is shuffled.
    rng = random.Random(seed)
    items = content["items"]
    order = []
    for level in (1, 2, 3):
        group = [i for i in items if i["difficulty"] == level]
        rng.shuffle(group)
        order += group
    picked = [i["id"] for i in order[:n_items]]

    state = PracticeState(subject=subject, grade=grade, sub_strand_id=sub_strand_id,
                          title=_pick(content["title"], lang), language=lang, item_ids=picked)
    intro = _t("start", lang, title=state.title, n=len(picked))
    first = ask(state)
    return state, Turn(say=f"{intro} {first.say}", show=first.show, item_id=first.item_id)


def ask(state: PracticeState) -> Turn:
    """The current question."""
    item, lang = _item(state), state.language
    show = _pick(item["prompt"], lang)
    say = _pick(item.get("say", item["prompt"]), lang)
    if item["type"] == "choice":
        options = [(c["label"], _pick(c["text"], lang)) for c in item["choices"]]
        show += "\n" + "\n".join(f"{label}: {text}" for label, text in options)
        say += " " + " ".join(f"{label}: {to_speech(text, lang)}." for label, text in options)
    return Turn(say=to_speech(say, lang), show=show, item_id=item["id"],
                hints_used=state.hint_level)


# ------------------------------------------------------------- checking

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s/.]", " ", text.lower())).strip()


_LETTER = {"a": "A", "ay": "A", "eh": "A", "b": "B", "bee": "B", "be": "B", "bi": "B"}
_LEAD_INS = {"option", "letter", "answer", "jibu", "herufi", "it", "s", "is", "its", "i", "think",
             "choose", "pick", "press", "ni", "nachagua", "chagua"}
_GENERIC = {"mixture", "mixtures", "method", "methods", "the", "and", "with", "into", "from"}


def _words_of(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) >= 4 and w not in _GENERIC}


def _choice_by_content(item: dict, response: str) -> str | None:
    """Matches what the learner said against each option's value or its
    distinctive words. Returns a label, "both", or None."""
    said = _norm(response)
    said_words = set(said.split())
    said_value = parse_number(response)
    texts = {c["label"]: (list(c["text"].values()) if isinstance(c["text"], dict) else [c["text"]])
             for c in item["choices"]}
    matches = set()
    for label, options in texts.items():
        others = set().union(*(_words_of(t) for l2, ts in texts.items() if l2 != label for t in ts))
        for t in options:
            value = parse_number(t)
            if value is not None and said_value == value:
                matches.add(label)
            distinctive = _words_of(t) - others
            if any(w in said_words or any(sw.startswith(w[:6]) for sw in said_words) for w in distinctive):
                matches.add(label)
    if len(matches) == 1:
        return matches.pop()
    return "both" if len(matches) > 1 else None


def _choice_by_letter(text: str) -> str | None:
    """'B', 'bee', 'option a', 'I think it's b' -> label. A lone 'a' only
    counts when nothing else is said, so 'a quarter' is not read as A."""
    words = text.split()
    if not words:
        return None
    if words[-1] in _LETTER and all(w in _LEAD_INS for w in words[:-1]):
        return _LETTER[words[-1]]
    return None


def check(item: dict, response: str, lang: str = "en") -> tuple[str, str | None]:
    """Returns (verdict, chosen_label). Verdict is correct | wrong | unclear."""
    text = _norm(response)
    if not text:
        return "unclear", None

    if item["type"] == "choice":
        chosen = _choice_by_content(item, response) or _choice_by_letter(text)
        if chosen == "both":
            return "unclear", None
        if not chosen:
            return "unclear", None
        return ("correct" if chosen == item["answer"] else "wrong"), chosen

    if item["type"] == "number":
        given = parse_number(response)
        if given is None:
            return "unclear", None
        accepted = {parse_number(a) for a in item.get("accept", [])} | {parse_number(item["answer"])}
        return ("correct" if given in accepted - {None} else "wrong"), None

    # spoken: any keyword counts (marked generously; the teacher sees the data)
    keywords = [k.lower() for k in item.get("keywords", [])]
    if any(re.search(rf"\b{re.escape(k)}", text) for k in keywords):
        return "correct", None
    return "wrong", None


def question_text(item: dict, lang: str = "en") -> str:
    """The question as shown on screen, with its options."""
    text = _pick(item["prompt"], lang)
    if item.get("type") == "choice":
        text += " " + " ".join(f"{c['label']}: {_pick(c['text'], lang)}" for c in item["choices"])
    return text


def answer_text(item: dict, lang: str = "en") -> str:
    return _answer_text(item, lang)


def _answer_text(item: dict, lang: str) -> str:
    if item["type"] == "choice":
        c = next(c for c in item["choices"] if c["label"] == item["answer"])
        return f"{c['label']}, {_pick(c['text'], lang)}"
    return _pick(item["answer"], lang)


def _command(response: str) -> str | None:
    text = _norm(response)
    if len(text.split()) > 5:
        return None
    for cmd, phrases in _COMMANDS.items():
        if any(re.search(rf"\b{re.escape(p)}\b", text) for p in phrases):
            return cmd
    return None


def _update_mastery(state: PracticeState, item: dict, credit: float):
    for outcome in item["outcome_ids"]:
        old = state.mastery.get(outcome, 0.5)
        state.mastery[outcome] = round(old + MASTERY_WEIGHT * (credit - old), 3)


def _advance(state: PracticeState, prefix: str) -> Turn:
    """Moves to the next item, or ends with a summary."""
    state.index += 1
    state.hint_level = 0
    state.misconception_shown = False
    lang = state.language
    if state.index >= len(state.item_ids):
        return finish(state, prefix)
    nxt = ask(state)
    say = f"{prefix} {_t('next', lang)} {nxt.say}".strip()
    return Turn(say=say, show=nxt.show, outcome="ask", item_id=nxt.item_id)


def finish(state: PracticeState, prefix: str = "") -> Turn:
    lang = state.language
    total = state.answered or 1
    ratio = state.correct / total
    encourage = _t("encourage_high" if ratio >= 0.8 else "encourage_mid" if ratio >= 0.5
                   else "encourage_low", lang)
    hints = _t("with_hints", lang, n=state.with_hints) if state.with_hints else ""
    summary = _t("summary", lang, correct=state.correct, total=state.answered,
                 hints=hints, encourage=encourage)
    say = f"{prefix} {summary}".strip()
    return Turn(say=to_speech(say, lang), show=summary, outcome="done", done=True)


def answer(state: PracticeState, response: str) -> Turn:
    """Handles what the learner said or pressed for the current item."""
    lang = state.language
    item = _item(state)

    cmd = _command(response)
    if cmd == "stop":
        return finish(state)
    if cmd == "repeat":
        return ask(state)
    if cmd == "skip":
        state.answered += 1
        _update_mastery(state, item, 0.0)
        turn = _advance(state, _t("skipped", lang))
        turn.outcome = "skip" if not turn.done else "done"
        turn.result, turn.result_item_id = "skip", item["id"]
        return turn

    if cmd == "hint":
        verdict, chosen = "wrong", None
    else:
        verdict, chosen = check(item, response, lang)

    if verdict == "unclear":
        how = _t("how_choice" if item["type"] == "choice" else "how_other", lang)
        msg = _t("unclear", lang, how=how)
        return Turn(say=msg, show=msg, outcome="unclear", item_id=item["id"],
                    hints_used=state.hint_level)

    if verdict == "correct":
        used = state.hint_level
        state.answered += 1
        state.correct += 1
        state.with_hints += 1 if used else 0
        _update_mastery(state, item, CREDIT.get(used, 0.2))
        praise = random.choice(_TEXT["correct"][lang])
        turn = _advance(state, praise)
        if not turn.done:
            turn.outcome = "correct"
        turn.hints_used = used
        turn.result, turn.result_item_id = "correct", item["id"]
        return turn

    # Wrong (or asked for help): correct a known misconception once, then
    # the next hint; when the hints run out, give the answer and move on.
    hints = item.get("hints", [])
    parts = [] if cmd == "hint" else [_t("not_yet", lang)]
    misconception_id = None
    if chosen:
        misconception_id = next((c.get("misconception_id") for c in item["choices"]
                                 if c["label"] == chosen), None)
    misconception_id = misconception_id or (item.get("misconception_id") if cmd != "hint" else None)
    if misconception_id and not state.misconception_shown:
        m = next((m for m in _content(state).get("misconceptions", []) if m["id"] == misconception_id), None)
        if m:
            parts.append(_pick(m["fix"], lang))
            state.misconception_shown = True

    if state.hint_level < len(hints):
        hint = _pick(hints[state.hint_level], lang)
        state.hint_level += 1
        parts.append(_t("hint", lang) + hint)
        text = " ".join(parts)
        return Turn(say=to_speech(text, lang), show=text, outcome="hint",
                    item_id=item["id"], hints_used=state.hint_level,
                    result="hint", result_item_id=item["id"])

    state.answered += 1
    _update_mastery(state, item, 0.0)
    parts.append(_t("reveal", lang, answer=_answer_text(item, lang)))
    used = state.hint_level
    turn = _advance(state, " ".join(parts))
    if not turn.done:
        turn.outcome = "reveal"
    turn.say = to_speech(turn.say, lang)
    turn.hints_used = used
    turn.result, turn.result_item_id = "reveal", item["id"]
    return turn


# ------------------------------------------------------------- requests

_PRACTICE_REQUEST = re.compile(
    r"\b(quiz me|test me|practi[cs]e|ask me (some )?questions|give me (a )?questions?|"
    r"nipe maswali|niulize maswali|nipe mazoezi|tufanye mazoezi|mazoezi|nijaribu|jaribio)\b")


def is_practice_request(text: str) -> bool:
    return bool(_PRACTICE_REQUEST.search(text.lower()))
