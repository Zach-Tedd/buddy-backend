import asyncio
import random

import pytest
from fastapi.testclient import TestClient

import main
from auth import require_device
from conftest import FakeSupabase
from routers import firmware
from routers import practice as practice_router
from services import learners, sessions

DEVICE = {"id": "dev-1", "org_id": "school-1", "device_id": "aa:bb", "mode": "shared"}
WANJIRU = {"id": "stu-1", "org_id": "school-1", "first_name": "Wanjiru", "grade": 7,
           "class_section": "7 East", "preferred_language": "sw", "is_active": True}
CONSENT = {"id": "con-1", "store_transcripts": False, "withdrawn_at": None}


# ---------------------------------------------------------------- codes

def test_new_codes_are_valid_and_unique():
    rng = random.Random(1)
    codes = set()
    for _ in range(200):
        code = learners.new_code(codes, rng)
        assert learners.is_valid_code(code) and code[0] != "0"
        codes.add(code)
    assert len(codes) == 200


def test_check_digit_catches_a_misheard_digit():
    code = learners.new_code(rng=random.Random(5))
    wrong = code[:2] + str((int(code[2]) + 1) % 10) + code[3:]
    assert learners.is_valid_code(code) and not learners.is_valid_code(wrong)


@pytest.mark.parametrize("said, code", [
    ("482915", "482915"), ("My code is 482 915.", "482915"), ("482-915", "482915"),
    ("four eight two nine one five", "482915"), ("nne nane mbili tisa moja tano", "482915"),
    ("I want to sign in", None), ("12345", None),
])
def test_extract_code(said, code):
    assert learners.extract_code(said) == code


@pytest.mark.parametrize("said, expected", [
    ("Sign in", True), ("Nataka kuingia, namba yangu ni 482915", True), ("482915", True),
    ("What is 3/4 of 20?", False), ("Is 482915 a big number?", False),
])
def test_sign_in_requests(said, expected):
    assert learners.is_sign_in_request(said) is expected


# ---------------------------------------------------------------- sign-in rules

def _db(monkeypatch, users=(), consents=()):
    fake = FakeSupabase(data={"users": list(users), "consents": list(consents)})
    monkeypatch.setattr(learners, "supabase", fake)
    return fake


def _code():
    return learners.new_code(rng=random.Random(3))


def test_sign_in_succeeds_with_consent(monkeypatch):
    _db(monkeypatch, [WANJIRU], [CONSENT])
    learner, consent, problem = learners.sign_in(_code(), DEVICE)
    assert problem == "" and learner["first_name"] == "Wanjiru" and consent == CONSENT


@pytest.mark.parametrize("users, consents, code, problem", [
    ([WANJIRU], [CONSENT], "123456", "invalid"),
    ([], [CONSENT], None, "unknown"),
    ([{**WANJIRU, "org_id": "school-2"}], [CONSENT], None, "other_school"),
    ([{**WANJIRU, "is_active": False}], [CONSENT], None, "inactive"),
    ([WANJIRU], [], None, "no_consent"),
    ([WANJIRU], [{**CONSENT, "withdrawn_at": "2026-12-01"}], None, "no_consent"),
])
def test_sign_in_is_refused(monkeypatch, users, consents, code, problem):
    _db(monkeypatch, users, consents)
    assert learners.sign_in(code or _code(), DEVICE) == (None, None, problem)


def test_words_are_stored_only_with_both_switches(monkeypatch):
    monkeypatch.setattr(learners, "STORE_TRANSCRIPTS", True)
    assert learners.may_store_words({"store_transcripts": True})
    assert not learners.may_store_words({"store_transcripts": False})
    assert not learners.may_store_words(None)
    monkeypatch.setattr(learners, "STORE_TRANSCRIPTS", False)
    assert not learners.may_store_words({"store_transcripts": True})


def test_individual_device_signs_its_learner_in(monkeypatch):
    _db(monkeypatch, [WANJIRU], [CONSENT])
    device = {**DEVICE, "mode": "individual", "assigned_student_id": "stu-1"}
    assert learners.learner_for_device(device)[0]["id"] == "stu-1"
    assert learners.learner_for_device(DEVICE) == (None, None)


# ---------------------------------------------------------------- progress

@pytest.mark.parametrize("scores, level", [
    ([], "not_started"), ([0.1, 0.0, 0.3], "emerging"), ([0.5, 0.4], "approaching"),
    ([1.0, 0.6, 0.6], "meeting"), ([1.0] * 3, "meeting"), ([1.0] * 6, "exceeding"),
])
def test_mastery_levels(scores, level):
    assert sessions.mastery_level(scores) == level


def test_update_progress_ignores_hint_steps(monkeypatch):
    attempts = [
        {"is_correct": True, "score": 1.0, "feedback_given": "correct; hints used: 0"},
        {"is_correct": False, "score": 0, "feedback_given": "hint; hints used: 1"},
        {"is_correct": True, "score": 0.6, "feedback_given": "correct; hints used: 1"},
        {"is_correct": False, "score": 0, "feedback_given": "reveal; hints used: 2"},
    ]
    fake = FakeSupabase(data={"quiz_attempts": attempts})
    monkeypatch.setattr(sessions, "supabase", fake)
    level = sessions.update_progress(WANJIRU, "maths", 7, "1.3", "Fractions")
    row = fake.writes("student_progress", "upsert")[0]
    assert row["subject"] == "mathematics"
    assert row["quiz_attempts_count"] == 3 and row["quiz_correct_count"] == 2
    assert level == row["mastery_level"] == "approaching"  # (1.0 + 0.6 + 0) / 3


# ---------------------------------------------------------------- device flow

def _voice(monkeypatch, users=(WANJIRU,), consents=(CONSENT,)):
    _db(monkeypatch, users, consents)
    monkeypatch.setattr(sessions, "supabase", FakeSupabase())
    s = firmware.VoiceSession.__new__(firmware.VoiceSession)
    s.device, s.subject, s.practice = DEVICE, "maths", None
    s.learner = s.consent = s.db_session = None
    s.screens = False
    s.history, s.learner_note, s.setup_task = [], None, None
    s.connected_at = 0
    s.awaiting_code, s.turns, s.db_session_started = False, 0, 0
    s.background = set()
    s.spoken = []

    async def speak(text, language, display=None):
        s.spoken.append((text, language))

    s.speak = speak
    return s


def test_voice_sign_in_and_out(monkeypatch):
    s = _voice(monkeypatch)
    code = _code()

    async def run():
        await s.sign_in_turn("Sign in")
        assert s.awaiting_code
        await s.sign_in_turn(code)
        await s.sign_out_turn("sign out")

    asyncio.run(run())
    assert "six numbers" in s.spoken[0][0]
    assert s.spoken[1] == ("Karibu, Wanjiru! Tujifunze nini leo?", "sw")
    assert "Goodbye, Wanjiru" in s.spoken[2][0] and s.learner is None


def test_voice_sign_in_without_consent_stays_anonymous(monkeypatch):
    s = _voice(monkeypatch, consents=())
    asyncio.run(s.sign_in_turn(f"my code is {_code()}"))
    assert s.learner is None and "parent" in s.spoken[0][0]


# ---------------------------------------------------------------- practice API

def test_practice_api_with_a_learner_card(monkeypatch):
    _db(monkeypatch, [WANJIRU], [CONSENT])
    logged = []
    monkeypatch.setattr(practice_router, "log_practice_event", lambda **kw: logged.append(kw))
    monkeypatch.setattr(sessions, "supabase", FakeSupabase())
    main.app.dependency_overrides[require_device] = lambda: DEVICE
    try:
        client = TestClient(main.app)
        bad = client.post("/api/v1/practice/start", json={"learner_code": "123456"})
        assert bad.status_code == 403
        start = client.post("/api/v1/practice/start",
                            json={"subject": "maths", "learner_code": _code()}).json()
        client.post(f"/api/v1/practice/{start['session_id']}/answer", json={"response": "hint"})
        assert logged[0]["student_id"] == "stu-1" and logged[0]["store_words"] is False
    finally:
        main.app.dependency_overrides.clear()


def test_recent_topics_note(monkeypatch):
    rows = [{"strand_title": "Fractions", "mastery_level": "approaching"},
            {"strand_title": "Mixtures", "mastery_level": "exceeding"},
            {"strand_title": None, "mastery_level": "meeting"}]
    monkeypatch.setattr(sessions, "supabase", FakeSupabase(data={"student_progress": rows}))
    note = sessions.recent_topics_note("stu-1")
    assert "Fractions (getting there), Mixtures (very strong)" in note
    monkeypatch.setattr(sessions, "supabase", FakeSupabase())
    assert sessions.recent_topics_note("stu-1") is None
    monkeypatch.setattr(sessions, "supabase", FakeSupabase(fail=True))
    assert sessions.recent_topics_note("stu-1") is None
