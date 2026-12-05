import pytest

from conftest import FakeSupabase
from services import tutor


@pytest.mark.parametrize("answer, expected", [
    ("This is Sub-strand 2.1 Mixtures. Salt dissolves...", "2.1"),
    ("Hii ni Mada 1.1 Kusikiliza na Kuzungumza.", "1.1"),
    ("Strand 4.0 Force and Energy, magnets attract iron.", "4.0"),
])
def test_extract_strand_finds_labelled_strands(answer, expected):
    assert tutor.extract_strand(answer) == expected


@pytest.mark.parametrize("answer", [
    "Pure water has a pH of 7.0, and lemon juice is about 2.5.",
    "A pH of 7.5 is slightly basic.",
    "Magnets attract iron. Try this at home!",
])
def test_extract_strand_ignores_ordinary_decimals(answer):
    assert tutor.extract_strand(answer) is None


def _log(monkeypatch, store):
    fake = FakeSupabase()
    monkeypatch.setattr(tutor, "supabase", fake)
    tutor.log_interaction(
        device={"id": "dev-1", "org_id": "org-1"}, student_id=None,
        question="Why does salt dissolve?", language="en", subject="science",
        grade=7, strand_id="2.1", answer="Because...", latency_ms=900,
        session_id="sess-1", store_words=store,
    )
    inserts = [args[0] for table, method, args in fake.calls
               if table == "interactions" and method == "insert"]
    assert len(inserts) == 1
    return inserts[0]


def test_log_interaction_keeps_no_learner_words_by_default(monkeypatch):
    row = _log(monkeypatch, store=False)
    assert row["transcript"] == ""
    assert row["response_text"] == ""
    assert row["subject"] == "science" and row["strand_id"] == "2.1"
    assert row["ai_model"] == tutor.MODEL
    assert row["session_id"] == "sess-1"


def test_log_interaction_stores_words_when_allowed(monkeypatch):
    row = _log(monkeypatch, store=True)
    assert row["transcript"] == "Why does salt dissolve?"
    assert row["response_text"] == "Because..."


def test_log_interaction_never_raises(monkeypatch):
    monkeypatch.setattr(tutor, "supabase", FakeSupabase(fail=True))
    tutor.log_interaction(
        device={"id": "d", "org_id": "o"}, student_id=None, question="q",
        language="en", subject="science", grade=7, strand_id=None,
        answer="a", latency_ms=1,
    )
