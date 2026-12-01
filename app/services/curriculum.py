"""Buddy's curriculum: KICD maps plus teaching content per sub-strand.

Layout (see app/curriculum/README.md):

    app/curriculum/g<grade>/<subject>/curriculum.json      the KICD map
    app/curriculum/g<grade>/<subject>/<id>-<slug>.json     teaching content

`validate_sub_strand` checks a content file against its map and the format
rules. It returns a list of problems (empty when the file is fine) and is
run by the test suite on every file, so broken content can't be merged.
"""
import json
import os
import re
from functools import lru_cache

CURRICULUM_DIR = os.path.join(os.path.dirname(__file__), "..", "curriculum")

LANGS = ("en", "sw")
REVIEW_STATUSES = {"draft", "teacher_reviewed", "approved"}
SW_STATUSES = {"draft", "native_reviewed"}
ITEM_TYPES = {"choice", "number", "spoken"}
CHOICE_LABELS = ["A", "B"]          # the device has two answer buttons
MAX_EXPLAIN_WORDS = 80              # read aloud: keep explanations short
MAX_PROMPT_WORDS = 40
MIN_HINTS, MAX_HINTS = 2, 3
# Outcomes about attitudes ("appreciate", "reflect on"...) are taught through
# discussion, not practice items, so they don't need item coverage.
_AFFECTIVE = re.compile(r"^(appreciate|recognise|recognize|reflect|promote|show interest)\b", re.I)
# Fractions, degrees and symbols that text-to-speech may misread.
_NEEDS_SAY = re.compile(r"\d\s*/\s*\d|°|[×÷−]")


def _dir(grade: int, subject: str) -> str:
    return os.path.join(CURRICULUM_DIR, f"g{grade}", subject)


@lru_cache(maxsize=None)
def load_map(grade: int, subject: str) -> dict:
    with open(os.path.join(_dir(grade, subject), "curriculum.json"), encoding="utf-8") as f:
        return json.load(f)


def sub_strand_files(grade: int, subject: str) -> list[str]:
    folder = _dir(grade, subject)
    return sorted(
        os.path.join(folder, name) for name in os.listdir(folder)
        if name.endswith(".json") and name != "curriculum.json"
    )


@lru_cache(maxsize=None)
def load_sub_strand(grade: int, subject: str, sub_strand_id: str) -> dict | None:
    for path in sub_strand_files(grade, subject):
        if os.path.basename(path).split("-", 1)[0] == sub_strand_id:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    return None


def find_in_map(curriculum: dict, sub_strand_id: str) -> tuple[dict, dict] | None:
    for strand in curriculum["strands"]:
        for sub in strand["sub_strands"]:
            if sub["id"] == sub_strand_id:
                return strand, sub
    return None


def _words(text: str) -> int:
    return len(text.split())


def validate_sub_strand(data: dict, curriculum: dict) -> list[str]:
    errors: list[str] = []

    def err(where: str, msg: str):
        errors.append(f"{where}: {msg}")

    def bilingual(where: str, value, max_words: int | None = None):
        if not isinstance(value, dict) or any(not str(value.get(l, "")).strip() for l in LANGS):
            err(where, "needs non-empty 'en' and 'sw' text")
            return
        if max_words and _words(value["en"]) > max_words:
            err(where, f"English text is {_words(value['en'])} words (max {max_words})")
        if any(ch in value["en"] for ch in "*_#`"):
            err(where, "contains Markdown characters, which would be read aloud")

    if data.get("schema_version") != 1:
        err("file", "schema_version must be 1")
    for key in ("subject", "grade"):
        if data.get(key) != curriculum.get(key):
            err("file", f"{key} {data.get(key)!r} does not match the curriculum map")

    found = find_in_map(curriculum, data.get("sub_strand_id", ""))
    if not found:
        err("file", f"sub_strand_id {data.get('sub_strand_id')!r} is not in the curriculum map")
        return errors
    strand, sub = found
    if data.get("strand_id") != strand["id"]:
        err("file", f"strand_id should be {strand['id']}")
    outcome_ids = {o["id"] for o in sub["outcomes"]}

    bilingual("title", data.get("title"))

    review = data.get("review", {})
    if review.get("status") not in REVIEW_STATUSES:
        err("review", f"status must be one of {sorted(REVIEW_STATUSES)}")
    if review.get("sw_status") not in SW_STATUSES:
        err("review", f"sw_status must be one of {sorted(SW_STATUSES)}")

    seen: set[str] = set()

    def check_id(where: str, entry: dict, prefix: str):
        i = entry.get("id", "")
        if not i.startswith(prefix):
            err(where, f"id {i!r} should start with {prefix!r}")
        if i in seen:
            err(where, f"duplicate id {i!r}")
        seen.add(i)

    def check_outcomes(where: str, entry: dict):
        ids = entry.get("outcome_ids") or []
        if not ids:
            err(where, "needs at least one outcome_id")
        for o in ids:
            if o not in outcome_ids:
                err(where, f"unknown outcome_id {o!r}")

    sid = sub["id"]
    misconception_ids = set()
    for m in data.get("misconceptions", []):
        where = f"misconception {m.get('id')}"
        check_id(where, m, f"{sid}.m")
        misconception_ids.add(m.get("id"))
        if not m.get("description"):
            err(where, "needs a description")
        bilingual(f"{where} fix", m.get("fix"))

    for c in data.get("concepts", []):
        where = f"concept {c.get('id')}"
        check_id(where, c, f"{sid}.c")
        check_outcomes(where, c)
        bilingual(f"{where} title", c.get("title"))
        bilingual(f"{where} explain", c.get("explain"), MAX_EXPLAIN_WORDS)
        if "example" in c:
            bilingual(f"{where} example", c["example"], MAX_EXPLAIN_WORDS)
        check = c.get("check") or {}
        bilingual(f"{where} check.question", check.get("question"))
        bilingual(f"{where} check.answer", check.get("answer"))

    for w in data.get("worked_examples", []):
        where = f"worked example {w.get('id')}"
        check_id(where, w, f"{sid}.w")
        check_outcomes(where, w)
        bilingual(f"{where} problem", w.get("problem"))
        if not w.get("steps"):
            err(where, "needs steps")
        for n, step in enumerate(w.get("steps", []), 1):
            bilingual(f"{where} step {n}", step)
        if not str(w.get("answer", "")).strip():
            err(where, "needs an answer")

    covered: set[str] = set()
    for it in data.get("items", []):
        where = f"item {it.get('id')}"
        check_id(where, it, f"{sid}.i")
        check_outcomes(where, it)
        covered.update(it.get("outcome_ids", []))
        kind = it.get("type")
        if kind not in ITEM_TYPES:
            err(where, f"type must be one of {sorted(ITEM_TYPES)}")
        if it.get("difficulty") not in (1, 2, 3):
            err(where, "difficulty must be 1, 2 or 3")
        bilingual(f"{where} prompt", it.get("prompt"), MAX_PROMPT_WORDS)
        if "say" in it:
            bilingual(f"{where} say", it["say"], MAX_PROMPT_WORDS + 10)
        elif isinstance(it.get("prompt"), dict) and _NEEDS_SAY.search(it["prompt"].get("en", "")):
            # Fractions and symbols on screen need a spoken version too, or
            # text-to-speech may read "3/4" as a date.
            err(where, "prompt has fractions or symbols; add a 'say' version for speech")

        hints = it.get("hints", [])
        if not MIN_HINTS <= len(hints) <= MAX_HINTS:
            err(where, f"needs {MIN_HINTS}-{MAX_HINTS} hints")
        for n, h in enumerate(hints, 1):
            bilingual(f"{where} hint {n}", h)

        if kind == "choice":
            choices = it.get("choices", [])
            if [c.get("label") for c in choices] != CHOICE_LABELS:
                err(where, f"choice items need exactly {CHOICE_LABELS} (two device buttons)")
            if it.get("answer") not in CHOICE_LABELS:
                err(where, "answer must be A or B")
            for c in choices:
                text = c.get("text")
                if isinstance(text, dict):
                    bilingual(f"{where} choice {c.get('label')}", text)
                elif not str(text or "").strip():
                    err(where, f"choice {c.get('label')} needs text")
                if c.get("misconception_id") and c["misconception_id"] not in misconception_ids:
                    err(where, f"unknown misconception_id {c['misconception_id']!r}")
            correct = next((c for c in choices if c.get("label") == it.get("answer")), None)
            if correct and correct.get("misconception_id"):
                err(where, "the correct choice cannot carry a misconception")
            # Hints must not give the answer away. An answer that already
            # appears in the question (e.g. "Which is bigger: 2/3 or 3/4?")
            # can be named in a hint without revealing anything.
            if correct:
                answer_texts = correct["text"].values() if isinstance(correct["text"], dict) else [correct["text"]]
                prompt_text = " ".join(it.get("prompt", {}).values()).lower()
                answer_texts = [a for a in answer_texts if a.lower() not in prompt_text]
                for n, h in enumerate(hints, 1):
                    for lang in LANGS:
                        for a in answer_texts:
                            if len(a) >= 2 and re.search(
                                rf"(?<![\w/]){re.escape(a.lower())}(?![\w/])", h.get(lang, "").lower()
                            ):
                                err(where, f"hint {n} ({lang}) gives away the answer {a!r}")
        elif kind == "number":
            answer = str(it.get("answer", "")).strip()
            if not answer:
                err(where, "needs an answer")
            if answer not in it.get("accept", []):
                err(where, "accept must include the answer")
        elif kind == "spoken":
            bilingual(f"{where} answer", it.get("answer"))
            if not it.get("keywords"):
                err(where, "spoken items need keywords for marking")

        if it.get("misconception_id") and it["misconception_id"] not in misconception_ids:
            err(where, f"unknown misconception_id {it['misconception_id']!r}")

    for o in sub["outcomes"]:
        if o["id"] not in covered and not _AFFECTIVE.match(o["text"]):
            err("coverage", f"outcome {o['id']} ({o['text'][:50]}...) has no practice item")

    return errors


def validate_all() -> dict[str, list[str]]:
    """Validates every content file under app/curriculum. Returns
    {path: [problems]} for files with problems."""
    problems = {}
    for grade_dir in sorted(os.listdir(CURRICULUM_DIR)):
        if not grade_dir.startswith("g"):
            continue
        grade = int(grade_dir[1:])
        for subject in sorted(os.listdir(os.path.join(CURRICULUM_DIR, grade_dir))):
            folder = _dir(grade, subject)
            if not os.path.isdir(folder):
                continue
            curriculum = load_map(grade, subject)
            for path in sub_strand_files(grade, subject):
                with open(path, encoding="utf-8") as f:
                    found = validate_sub_strand(json.load(f), curriculum)
                if found:
                    problems[os.path.relpath(path, CURRICULUM_DIR)] = found
    return problems


# ------------------------------------------------------- tutor helpers

def map_summary(grade: int, subject: str) -> str:
    """The KICD map as compact text for the tutor's system prompt."""
    m = load_map(grade, subject)
    lines = []
    for strand in m["strands"]:
        lines.append(f"STRAND {strand['id']}: {strand['title']}")
        for sub in strand["sub_strands"]:
            lines.append(f"  [{sub['id']}] {sub['title']}")
            for o in sub["outcomes"]:
                if not _AFFECTIVE.match(o["text"]):
                    lines.append(f"    - {o['text']}")
    return "\n".join(lines)


def _all_content(grade: int, subject: str) -> list[dict]:
    try:
        files = sub_strand_files(grade, subject)
    except FileNotFoundError:
        return []
    out = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def tone_examples(grade: int, subject: str, limit: int = 4) -> str:
    """Reviewed explanations, shown to the tutor as examples of tone and depth."""
    examples = []
    for content in _all_content(grade, subject):
        for c in content.get("concepts", []):
            examples.append(f"Example Q: {c['check']['question']['en']}\n"
                            f"Example A: {c['explain']['en']} {c.get('example', {}).get('en', '')}".strip())
            if len(examples) >= limit:
                return "\n\n".join(examples)
    return "\n\n".join(examples)


def notes(grade: int, subject: str) -> list[dict]:
    """Concepts shaped like the old content files' Q&A pairs, so Buddy can
    answer from them when no language model is reachable."""
    strands = []
    for content in _all_content(grade, subject):
        pairs = []
        for c in content.get("concepts", []):
            answer = {lang: f"{c['explain'][lang]} {c.get('example', {}).get(lang, '')}".strip()
                      for lang in LANGS}
            for question in (c["title"], c["check"]["question"]):
                pairs.append({"q": question["en"], "a": answer["en"],
                              "q_sw": question["sw"], "a_sw": answer["sw"]})
        strands.append({"id": content["strand_id"],
                        "sub_strands": [{"id": content["sub_strand_id"], "qa_pairs": pairs}]})
    return strands
