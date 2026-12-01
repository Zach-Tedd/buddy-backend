from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_admin
from database import supabase
from services import learners

router = APIRouter(dependencies=[Depends(require_admin)])

# Services a consent form must name, because learners' questions are sent
# to them. Keep in step with the deployment (LLM, speech-to-text, voices).
KNOWN_PROVIDERS = {"deepseek", "groq", "openai", "google", "azure", "microsoft"}


class StudentCreate(BaseModel):
    org_id: str
    first_name: str
    last_name: str
    grade: int
    class_section: str | None = None
    preferred_language: str = "en"


class StudentResponse(BaseModel):
    id: str
    first_name: str
    last_name: str
    grade: int
    class_section: str | None = None
    learner_code: str


class ConsentCreate(BaseModel):
    guardian_name: str = Field(min_length=2)
    guardian_relationship: str | None = None
    guardian_phone: str | None = None
    form_version: str = Field(min_length=1)
    providers: list[str] = Field(min_length=1)
    store_transcripts: bool = False
    recorded_by: str | None = None


def _taken_codes() -> set[str]:
    rows = supabase.table("users").select("learner_code").execute().data or []
    return {r["learner_code"] for r in rows if r.get("learner_code")}


@router.post("/students", response_model=StudentResponse)
def create_student(student: StudentCreate):
    if student.grade not in (7, 8, 9):
        raise HTTPException(status_code=400, detail="Grade must be 7, 8, or 9")
    if student.preferred_language not in ("en", "sw", "en-sw"):
        raise HTTPException(status_code=400, detail="preferred_language must be en, sw or en-sw")

    result = supabase.table("users").insert({
        "org_id": student.org_id,
        "role": "student",
        "first_name": student.first_name.strip(),
        "last_name": student.last_name.strip(),
        "grade": student.grade,
        "class_section": student.class_section,
        "preferred_language": student.preferred_language,
        "learner_code": learners.new_code(_taken_codes()),
    }).execute()

    row = result.data[0]
    return StudentResponse(**{k: row.get(k) for k in StudentResponse.model_fields})


@router.get("/students")
def list_students(org_id: str, class_section: str | None = None):
    query = supabase.table("users") \
        .select("id, first_name, last_name, grade, class_section, learner_code, is_active") \
        .eq("org_id", org_id) \
        .eq("role", "student")
    if class_section:
        query = query.eq("class_section", class_section)
    students = query.execute().data or []

    ids = [s["id"] for s in students]
    active = set()
    if ids:
        consents = supabase.table("consents").select("student_id, withdrawn_at") \
            .in_("student_id", ids).execute().data or []
        active = {c["student_id"] for c in consents if not c.get("withdrawn_at")}
    for s in students:
        s["has_consent"] = s["id"] in active
    return students


@router.post("/students/{student_id}/consent")
def record_consent(student_id: str, consent: ConsentCreate):
    """Records a parent's or guardian's signed consent form."""
    providers = sorted({p.strip().lower() for p in consent.providers})
    unknown = [p for p in providers if p not in KNOWN_PROVIDERS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown providers: {', '.join(unknown)}")

    student = learners.find_by_id(student_id)
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")

    result = supabase.table("consents").insert({
        "student_id": student_id,
        "org_id": student.get("org_id"),
        "guardian_name": consent.guardian_name.strip(),
        "guardian_relationship": consent.guardian_relationship,
        "guardian_phone": consent.guardian_phone,
        "form_version": consent.form_version,
        "providers": providers,
        "store_transcripts": consent.store_transcripts,
        "recorded_by": consent.recorded_by,
    }).execute()
    return result.data[0]


@router.post("/students/{student_id}/consent/withdraw")
def withdraw_consent(student_id: str):
    """Withdraws consent: the learner can no longer sign in, and nothing new
    is linked to them. Deleting data already stored is a separate request."""
    supabase.table("consents") \
        .update({"withdrawn_at": datetime.now(timezone.utc).isoformat()}) \
        .eq("student_id", student_id) \
        .is_("withdrawn_at", "null") \
        .execute()
    return {"student_id": student_id, "consent": "withdrawn"}
