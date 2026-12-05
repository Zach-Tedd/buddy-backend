from fastapi.testclient import TestClient

import main
from conftest import FakeSupabase
from routers import students
from services import learners

WANJIRU = {"id": "stu-1", "org_id": "school-1", "first_name": "Wanjiru", "grade": 7,
           "is_active": True}


ADMIN = {"x-admin-key": "test-admin-key"}


def test_create_student_gets_a_learner_code(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(students, "supabase", fake)
    r = TestClient(main.app).post("/api/v1/students", headers=ADMIN, json={
        "org_id": "school-1", "first_name": "Wanjiru", "last_name": "Kamau", "grade": 7})
    assert r.status_code == 200
    assert learners.is_valid_code(r.json()["learner_code"])


def test_consent_must_name_known_providers(monkeypatch):
    monkeypatch.setattr(learners, "supabase", FakeSupabase(data={"users": [WANJIRU]}))
    monkeypatch.setattr(students, "supabase", FakeSupabase())
    body = {"guardian_name": "Mary Kamau", "form_version": "2027-01",
            "providers": ["deepseek", "somewhere"]}
    r = TestClient(main.app).post("/api/v1/students/stu-1/consent", headers=ADMIN, json=body)
    assert r.status_code == 400 and "somewhere" in r.json()["detail"]
    body["providers"] = ["DeepSeek", "groq", "azure"]
    r = TestClient(main.app).post("/api/v1/students/stu-1/consent", headers=ADMIN, json=body)
    assert r.status_code == 200 and r.json()["providers"] == ["azure", "deepseek", "groq"]


def test_student_list_shows_consent(monkeypatch):
    fake = FakeSupabase(data={
        "users": [{"id": "stu-1", "first_name": "Wanjiru"}, {"id": "stu-2", "first_name": "Otieno"}],
        "consents": [{"student_id": "stu-1", "withdrawn_at": None}],
    })
    monkeypatch.setattr(students, "supabase", fake)
    rows = TestClient(main.app).get("/api/v1/students", headers=ADMIN,
                                    params={"org_id": "school-1"}).json()
    assert {r["first_name"]: r["has_consent"] for r in rows} == {"Wanjiru": True, "Otieno": False}
