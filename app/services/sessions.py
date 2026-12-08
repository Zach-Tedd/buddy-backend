"""Device sessions and learner progress in the database.

A session row (device_sessions) is opened when a device connects and closed
when it disconnects; interactions and practice attempts point to it. After
practice, the learner's row in student_progress for that sub-strand is
recalculated from their quiz_attempts. Nothing here raises: a database
problem must never interrupt a learner.
"""
from datetime import datetime, timezone

from database import supabase
from services.tutor import db_subject

# Average credit over recent attempts -> CBE-style level (student_progress
# mastery_level). "exceeding" also needs enough attempts to be believable.
LEVELS = [(0.85, "exceeding"), (0.6, "meeting"), (0.4, "approaching"), (0.0, "emerging")]
RECENT_ATTEMPTS = 10
MIN_ATTEMPTS_FOR_EXCEEDING = 5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def start(device: dict, firmware_version: str | None = None) -> str | None:
    try:
        row = {"device_id": device["id"], "org_id": device.get("org_id")}
        if firmware_version:
            row["app_version"] = firmware_version
        result = supabase.table("device_sessions").insert(row).execute()
        return result.data[0]["id"] if result.data else None
    except Exception as e:
        print(f"WARNING: could not open device session: {e}")
        return None


def attach_student(session_id: str | None, student_id: str | None) -> None:
    if not session_id:
        return
    try:
        supabase.table("device_sessions").update({"student_id": student_id}) \
            .eq("id", session_id).execute()
        if student_id:
            supabase.table("users").update({"last_active_at": _now()}) \
                .eq("id", student_id).execute()
    except Exception as e:
        print(f"WARNING: could not attach learner to session: {e}")


def end(session_id: str | None, duration_seconds: int, interaction_count: int) -> None:
    if not session_id:
        return
    try:
        supabase.table("device_sessions").update({
            "ended_at": _now(),
            "duration_seconds": duration_seconds,
            "interaction_count": interaction_count,
        }).eq("id", session_id).execute()
    except Exception as e:
        print(f"WARNING: could not close device session: {e}")


def mastery_level(scores_newest_first: list[float]) -> str:
    if not scores_newest_first:
        return "not_started"
    recent = scores_newest_first[:RECENT_ATTEMPTS]
    average = sum(recent) / len(recent)
    for threshold, level in LEVELS:
        if average >= threshold:
            if level == "exceeding" and len(scores_newest_first) < MIN_ATTEMPTS_FOR_EXCEEDING:
                return "meeting"
            return level
    return "emerging"


def update_progress(student: dict, subject: str, grade: int, strand_id: str,
                    strand_title: str | None = None) -> str | None:
    """Recalculates the learner's progress on one sub-strand from their
    practice attempts. Returns the new mastery level."""
    try:
        attempts = supabase.table("quiz_attempts") \
            .select("is_correct, score, feedback_given, created_at") \
            .eq("student_id", student["id"]) \
            .eq("subject", db_subject(subject)) \
            .eq("grade", grade) \
            .eq("strand_id", strand_id) \
            .order("created_at", desc=True) \
            .execute().data or []
        # One attempt per question: hint rows are steps within a question.
        finished = [a for a in attempts if not str(a.get("feedback_given", "")).startswith("hint")]
        total = len(finished)
        correct = sum(1 for a in finished if a.get("is_correct"))
        level = mastery_level([float(a.get("score") or 0) for a in finished])
        supabase.table("student_progress").upsert({
            "student_id": student["id"],
            "org_id": student.get("org_id"),
            "subject": db_subject(subject),
            "grade": grade,
            "strand_id": strand_id,
            "strand_title": strand_title,
            "quiz_attempts_count": total,
            "quiz_correct_count": correct,
            "quiz_accuracy": round(correct / total, 3) if total else None,
            "last_interaction_at": _now(),
            "mastery_level": level,
            "updated_at": _now(),
        }, on_conflict="student_id,subject,grade,strand_id").execute()
        return level
    except Exception as e:
        print(f"WARNING: could not update progress: {e}")
        return None


_LEVEL_WORDS = {
    "emerging": "just starting",
    "approaching": "getting there",
    "meeting": "doing well",
    "exceeding": "very strong",
}


def recent_topics_note(student_id: str, limit: int = 3) -> str | None:
    """A line for the tutor about what this learner practised recently, so it
    can build on it across sessions. None when there is nothing yet or the
    database can't be reached."""
    try:
        rows = (supabase.table("student_progress")
                .select("strand_title, mastery_level")
                .eq("student_id", student_id)
                .order("last_interaction_at", desc=True)
                .limit(limit).execute().data) or []
    except Exception as e:
        print(f"Buddy sessions: could not read recent topics: {e!r}")
        return None
    topics = [f"{r['strand_title']} ({_LEVEL_WORDS[r['mastery_level']]})"
              for r in rows if r.get("strand_title") and r.get("mastery_level") in _LEVEL_WORDS]
    if not topics:
        return None
    return "This learner recently practised: " + ", ".join(topics) + \
        ". Connect to these topics when it helps, but answer what they ask."
