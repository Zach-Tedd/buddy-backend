import asyncio
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

import main
from auth import require_device
from routers import firmware
from routers import practice as practice_router
from services import ai, curriculum, practice
from services.mathspeech import parse_number, to_speech

ITEMS = {i["id"]: i for i in curriculum.load_sub_strand(7, "maths", "1.3")["items"]}
SCI = {i["id"]: i for i in curriculum.load_sub_strand(7, "science", "2.1")["items"]}


# ---------------------------------------------------------- numbers

@pytest.mark.parametrize("said, value", [
    ("5/6", Fraction(5, 6)), ("five sixths", Fraction(5, 6)), ("2 1/2", Fraction(5, 2)),
    ("two and a half", Fraction(5, 2)), ("2.5", Fraction(5, 2)), ("KES 150", 150),
    ("one hundred and fifty shillings", 150), ("robo tatu", Fraction(3, 4)),
    ("moja na nusu", Fraction(3, 2)), ("kumi na mbili", 12), ("mia moja na hamsini", 150),
    ("one twenty-fourth", Fraction(1, 24)), ("the answer is 12", 12), ("12 packets", 12),
])
def test_parse_number(said, value):
    assert parse_number(said) == value


@pytest.mark.parametrize("said", ["B", "banana", "", "I don't know"])
def test_parse_number_rejects_non_numbers(said):
    assert parse_number(said) is None


def test_symbols_are_spoken_as_words():
    assert to_speech("What is 3/4 of 20?") == "What is three quarters of 20?"
    assert to_speech("2 1/4 − 1 2/3") == "two and a quarter minus one and two thirds"
    assert to_speech("78 °C") == "78 degrees Celsius"
    assert to_speech("3/4 ÷ 1/2", "sw") == "robo tatu gawanya kwa nusu"


# ---------------------------------------------------------- answer checking

@pytest.mark.parametrize("item, said, verdict", [
    ("1.3.i01", "B", "correct"), ("1.3.i01", "bee", "correct"),
    ("1.3.i01", "I think it's b", "correct"), ("1.3.i01", "a quarter", "correct"),
    ("1.3.i01", "one sixth", "wrong"), ("1.3.i01", "1/6 or 1/4", "unclear"),
    ("1.3.i12", "one and a half", "correct"), ("1.3.i04", "five sixths", "correct"),
    ("1.3.i04", "2/5", "wrong"), ("1.3.i04", "B", "unclear"),
    ("1.3.i07", "one hundred and fifty shillings", "correct"),
])
def test_check_maths(item, said, verdict):
    assert practice.check(ITEMS[item], said)[0] == verdict


@pytest.mark.parametrize("item, said, verdict", [
    ("2.1.i01", "homogeneous", "correct"), ("2.1.i01", "heterogeneous", "wrong"),
    ("2.1.i05", "distillation", "correct"), ("2.1.i05", "evaporation", "wrong"),
    ("2.1.i03", "chumvi", "correct"), ("2.1.i11", "so it condenses back to liquid", "correct"),
])
def test_check_science(item, said, verdict):
    assert practice.check(SCI[item], said)[0] == verdict


# ---------------------------------------------------------- sessions

def _session(item_id, lang="en"):
    state, _ = practice.start("maths", lang, sub_strand_id="1.3", seed=1)
    state.item_ids = [item_id, "1.3.i10"]
    return state


def test_start_asks_easy_questions_first():
    state, turn = practice.start("maths", "en", seed=7)
    first = ITEMS[state.item_ids[0]]
    assert first["difficulty"] == 1
    assert len(state.item_ids) == practice.SESSION_ITEMS
    assert "/" not in turn.say          # spoken in words
    assert turn.item_id == first["id"]


def test_wrong_answer_gets_misconception_then_hints_then_answer():
    state = _session("1.3.i01")
    t1 = practice.answer(state, "A")
    assert t1.outcome == "hint" and "bigger bottom number" in t1.say
    t2 = practice.answer(state, "A")
    assert t2.outcome == "hint" and "bigger bottom number" not in t2.say
    t3 = practice.answer(state, "A")
    assert t3.result == "reveal" and "The answer is B" in t3.say
    assert t3.result_item_id == "1.3.i01" and t3.item_id == "1.3.i10"
    assert state.mastery["1.3.a"] < 0.5


def test_correct_after_a_hint_earns_less_credit():
    fresh = _session("1.3.i01")
    practice.answer(fresh, "B")
    helped = _session("1.3.i01")
    practice.answer(helped, "hint")
    practice.answer(helped, "B")
    assert fresh.mastery["1.3.a"] > helped.mastery["1.3.a"] > 0.5
    assert helped.with_hints == 1


def test_commands():
    state = _session("1.3.i01")
    assert practice.answer(state, "repeat").item_id == "1.3.i01"
    skipped = practice.answer(state, "skip")
    assert skipped.result == "skip" and skipped.item_id == "1.3.i10"
    done = practice.answer(state, "stop")
    assert done.done and "0 out of 1" in done.say


def test_session_ends_with_summary():
    state = _session("1.3.i01")
    practice.answer(state, "B")
    last = practice.answer(state, "A")    # 1.3.i10: A is correct
    assert last.done and last.result == "correct"
    assert "2 out of 2" in last.say


def test_kiswahili_session():
    state, turn = practice.start("science", "sw", seed=1)
    assert "Michanganyiko" in turn.say
    assert practice.answer(state, "sijui").outcome == "hint"


def test_no_practice_for_subjects_without_content():
    state, turn = practice.start("kiswahili", "sw")
    assert state is None and turn.done and "Hisabati" in turn.say


@pytest.mark.parametrize("said, expected", [
    ("quiz me", True), ("Can we practise fractions?", True), ("Nipe mazoezi", True),
    ("Why does salt dissolve?", False),
])
def test_practice_requests(said, expected):
    assert practice.is_practice_request(said) is expected


# ---------------------------------------------------------- tutor tag

def test_topic_tag_is_removed_before_speaking():
    assert ai.split_tag("[2.1] Salt dissolves...") == ("Salt dissolves...", "2.1")
    assert ai.split_tag("[none] That is not in Grade 7.") == ("That is not in Grade 7.", None)
    assert ai.split_tag("[AI.2] Ask me to check.") == ("Ask me to check.", "AI.2")
    assert ai.split_tag("No tag here.") == ("No tag here.", None)


def test_prompts_use_the_2024_curriculum():
    assert "[4.1] Electrical Energy" in ai.SCIENCE_PROMPT_G7
    assert "Static" not in ai.SCIENCE_PROMPT_G7
    assert "[1.3] Fractions" in ai.MATHS_PROMPT_G7
    for prompt in ai.SUBJECT_PROMPTS.values():
        assert "square brackets" in prompt


# ---------------------------------------------------------- API and device

DEVICE = {"id": "dev-1", "org_id": "org-1", "device_id": "aa:bb"}


@pytest.fixture
def api(monkeypatch):
    main.app.dependency_overrides[require_device] = lambda: DEVICE
    logged = []
    monkeypatch.setattr(practice_router, "log_practice_event", lambda **kw: logged.append(kw))
    yield TestClient(main.app), logged
    main.app.dependency_overrides.clear()


def test_practice_api(api):
    client, logged = api
    start = client.post("/api/v1/practice/start", json={"subject": "maths"}).json()
    assert start["session_id"] and not start["done"]
    r = client.post(f"/api/v1/practice/{start['session_id']}/answer", json={"response": "hint"}).json()
    assert r["outcome"] == "hint" and logged[0]["outcome"] == "hint"
    stop = client.post(f"/api/v1/practice/{start['session_id']}/answer", json={"response": "stop"}).json()
    assert stop["done"]
    assert client.post(f"/api/v1/practice/{start['session_id']}/answer",
                       json={"response": "B"}).status_code == 404


def test_device_practice_by_voice(monkeypatch):
    session = firmware.VoiceSession.__new__(firmware.VoiceSession)
    session.device, session.subject, session.practice = DEVICE, "maths", None
    session.learner = session.consent = session.db_session = None
    session.screens = False
    session.history, session.learner_note, session.setup_task = [], None, None
    session.connected_at = 0
    session.background = set()
    spoken, logged = [], []

    async def fake_speak(text, language, display=None):
        spoken.append((text, display))

    session.speak = fake_speak
    monkeypatch.setattr(firmware, "log_practice_event", lambda **kw: logged.append(kw))

    async def run():
        await session.practice_turn("quiz me")
        assert session.practice is not None
        await session.practice_turn("hint")
        await asyncio.sleep(0)            # let the logging task run
        await session.practice_turn("stop")

    asyncio.run(run())
    assert "Let's practise Fractions" in spoken[0][0]
    assert spoken[0][1] and spoken[0][1] != spoken[0][0]   # screen shows symbols
    assert logged and logged[0]["outcome"] == "hint"
    assert session.practice is None


def test_maths_subject_switch_by_voice():
    assert firmware.detect_subject_switch("Let's do maths") == "maths"
    assert firmware.detect_subject_switch("Tusome hisabati") == "maths"
