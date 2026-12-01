from fastapi.testclient import TestClient

from conftest import FakeSupabase
import main
from routers import students
from routers.firmware import detect_subject_switch

client = TestClient(main.app)


def test_health_does_not_leak_database_errors(monkeypatch):
    monkeypatch.setattr(main, "supabase", FakeSupabase(fail=True))
    body = client.get("/health").json()
    assert body == {"api": "healthy", "database": "error"}


def test_student_list_never_returns_pins(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(students, "supabase", fake)
    r = client.get("/api/v1/students", params={"org_id": "org-1"},
                   headers={"x-admin-key": "test-admin-key"})
    assert r.status_code == 200
    selected = [args[0] for table, method, args in fake.calls if method == "select"]
    assert selected and "pin" not in selected[0]


def test_student_list_needs_admin_key():
    assert client.get("/api/v1/students", params={"org_id": "x"}).status_code in (401, 403)


def test_subject_switch_by_voice():
    assert detect_subject_switch("Tusome Kiswahili") == "kiswahili"
    assert detect_subject_switch("Let's do science") == "science"
    assert detect_subject_switch("Why does salt dissolve in water?") is None
