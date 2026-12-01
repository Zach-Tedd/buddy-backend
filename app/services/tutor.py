"""Shared tutoring steps used by both the text API and Buddy firmware."""
import re
from datetime import datetime, timezone

from database import supabase
from services.llm import MODEL

# Buddy's subject ids that differ from the database's allowed values
# (interactions_subject_check); see db/schema.sql.
_DB_SUBJECTS = {"maths": "mathematics"}
# Practice item types -> quiz_attempts.question_type
QUESTION_TYPES = {"choice": "mcq", "number": "short_answer", "spoken": "short_answer"}


def db_subject(subject: str) -> str:
    return _DB_SUBJECTS.get(subject, subject)


def extract_strand(answer_text: str) -> str | None:
    sub_strand_match = re.search(r"[Ss]ub-?strand\s+([A-Za-z]{0,3}\.?\d+(?:\.\d+)?)", answer_text)
    if sub_strand_match:
        return sub_strand_match.group(1)

    mada_match = re.search(r"[Mm][Aa][Dd][Aa]\s+(\d+\.\d+)", answer_text)
    if mada_match:
        return mada_match.group(1)

    dash_pattern = re.search(r"[—-]\s*([A-Za-z]{0,3}\.?\d+\.\d+)\s+[A-Z]", answer_text)
    if dash_pattern:
        return dash_pattern.group(1)

    code_title_pattern = re.search(r"\b([A-Za-z]{1,3}\.\d+(?:\.\d+)?)\s+[A-Z][a-z]", answer_text)
    if code_title_pattern:
        return code_title_pattern.group(1)

    strand_match = re.search(r"([Ss]trand|[Mm]ada)\s+(\d+\.\d+)", answer_text)
    if strand_match:
        return strand_match.group(2)

    return None


def log_interaction(
    *,
    device: dict,
    student_id: str | None,
    question: str,
    language: str,
    subject: str,
    grade: int,
    strand_id: str | None,
    answer: str,
    latency_ms: int,
    ai_model: str = MODEL,
    session_id: str | None = None,
    store_words: bool = False,
) -> None:
    """Records an interaction and marks the device as seen. The learner's
    words are kept only when `store_words` is true (see
    learners.may_store_words). Never raises: a logging failure must not cost
    the student their answer."""
    try:
        supabase.table("interactions").insert({
            "session_id": session_id,
            "device_id": device["id"],
            "student_id": student_id,
            "org_id": device["org_id"],
            # Learners' words are kept only when consent allows it. The
            # columns are NOT NULL, so they get empty strings otherwise.
            "transcript": question if store_words else "",
            "language_detected": language,
            "interaction_type": "qa",
            "subject": db_subject(subject),
            "grade": grade,
            "strand_id": strand_id,
            "response_text": answer if store_words else "",
            "response_latency_ms": latency_ms,
            "ai_model": ai_model,
        }).execute()

        supabase.table("devices").update(
            {"last_seen_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", device["id"]).execute()

    except Exception as e:
        print(f"WARNING: Failed to log interaction: {e}")


def log_practice_event(
    *,
    device: dict,
    subject: str,
    grade: int,
    sub_strand_id: str,
    item_id: str,
    outcome: str,
    hints_used: int,
    response: str,
    language: str,
    student_id: str | None = None,
    session_id: str | None = None,
    store_words: bool = False,
) -> None:
    """Records one practice attempt in quiz_attempts: the item, whether it
    was right, the credit earned and how many hints were needed. The
    learner's own words are kept only when `store_words` is true. Never
    raises."""
    from services import curriculum, practice  # local: avoids an import cycle

    try:
        content = curriculum.load_sub_strand(grade, subject, sub_strand_id) or {}
        item = next((i for i in content.get("items", []) if i["id"] == item_id), {})
        correct = outcome == "correct"
        supabase.table("quiz_attempts").insert({
            "student_id": student_id,
            "session_id": session_id,
            "org_id": device["org_id"],
            "subject": db_subject(subject),
            "grade": grade,
            "strand_id": sub_strand_id,
            "question_id": item_id,
            # Buddy's question, not learner words.
            "question_text": practice.question_text(item, "en") if item else item_id,
            "question_type": QUESTION_TYPES.get(item.get("type"), "short_answer"),
            "student_answer": response if store_words else "",
            "correct_answer": practice.answer_text(item, "en") if item else "",
            "is_correct": correct,
            "score": practice.CREDIT.get(hints_used, 0.2) if correct else 0,
            "feedback_given": f"{outcome}; hints used: {hints_used}",
        }).execute()
    except Exception as e:
        print(f"WARNING: Failed to log practice attempt: {e}")
