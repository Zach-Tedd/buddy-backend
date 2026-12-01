import random

import pytest

from conftest import FakeSupabase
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
