"""Values the code writes must be ones the database accepts.

The allowed values are read from the CHECK constraints in db/schema.sql, so
when the database rules change, update that file and these tests follow.
"""
import os
import re

import pytest

from conftest import FakeSupabase
from services import ai, practice, tutor

SCHEMA = open(os.path.join(os.path.dirname(__file__), "..", "db", "schema.sql")).read()


def allowed(column: str) -> set[str]:
    m = re.search(rf"CHECK \(\({column} = ANY \(ARRAY\[(.*?)\]\)\)\)", SCHEMA)
    assert m, f"no CHECK constraint for {column} in db/schema.sql"
    return set(re.findall(r"'([^']+)'::text", m.group(1)))


@pytest.mark.parametrize("subject", list(ai.SUBJECT_PROMPTS))
def test_every_subject_is_stored_with_an_allowed_name(subject):
    assert tutor.db_subject(subject) in allowed("subject")


def test_practice_question_types_are_allowed():
    assert set(tutor.QUESTION_TYPES.values()) <= allowed("question_type")


def test_interaction_types_used_are_allowed():
    used = set(re.findall(r'"interaction_type": "(\w+)"', open(tutor.__file__).read()))
    assert used and used <= allowed("interaction_type")


def test_maths_interaction_is_stored_as_mathematics(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(tutor, "supabase", fake)
    tutor.log_interaction(device={"id": "d", "org_id": "o"}, student_id=None, question="q",
                          language="en", subject="maths", grade=7, strand_id="1.3",
                          answer="a", latency_ms=1)
    row = next(args[0] for table, method, args in fake.calls if method == "insert")
    assert row["subject"] == "mathematics"


def test_practice_attempt_goes_to_quiz_attempts(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(tutor, "supabase", fake)
    monkeypatch.setattr(tutor, "STORE_TRANSCRIPTS", False)
    tutor.log_practice_event(device={"id": "d", "org_id": "o"}, subject="maths", grade=7,
                             sub_strand_id="1.3", item_id="1.3.i01", outcome="correct",
                             hints_used=1, response="one quarter", language="en")
    table, method, args = next(c for c in fake.calls if c[1] == "insert")
    row = args[0]
    assert table == "quiz_attempts"
    assert row["subject"] == "mathematics" and row["question_type"] == "mcq"
    assert row["is_correct"] is True and row["score"] == practice.CREDIT[1]
    assert row["correct_answer"] == "B, 1/4"
    assert row["student_answer"] == ""          # no consent, no learner words
    assert "1/6" in row["question_text"]
