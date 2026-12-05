import asyncio
import json
import random

from conftest import FakeSupabase
from routers import firmware
from services import learners, screens, sessions

DEVICE = {"id": "dev-1", "org_id": "school-1", "device_id": "aa:bb", "mode": "shared"}
WANJIRU = {"id": "stu-1", "org_id": "school-1", "first_name": "Wanjiru", "grade": 7,
           "preferred_language": "sw", "is_active": True}
CONSENT = {"id": "con-1", "store_transcripts": False, "withdrawn_at": None}
SUBJECTS = {"science", "maths", "kiswahili", "ai_literacy"}


# ---------------------------------------------------------------- messages

def test_menu_keeps_order_and_skips_subjects_without_a_tutor():
    items = screens.menu(SUBJECTS, ["quiz", "english", "maths", "nonsense", "science"])
    assert [i["id"] for i in items] == ["quiz", "maths", "science"]
    assert items[1] == {"id": "maths", "kind": "subject",
                        "title": {"en": "Maths", "sw": "Hisabati"}}


def test_default_menu():
    assert [i["id"] for i in screens.menu(SUBJECTS)] == ["maths", "science", "kiswahili", "quiz"]


def test_protocol_version_from_hello():
    assert screens.is_supported({"buddy_protocol": 2})
    assert screens.is_supported({"buddy_protocol": "3"})
    assert not screens.is_supported({"type": "hello"})
    assert not screens.is_supported({"buddy_protocol": "x"})


def test_state_for_a_learner_and_a_guest():
    msg = screens.state(WANJIRU, "maths", [])
    assert msg == {"type": "buddy", "event": "state", "subject": "maths", "menu": [],
                   "learner": {"first_name": "Wanjiru", "language": "sw"}}
    assert screens.state(None, "science", [])["learner"] is None


# ---------------------------------------------------------------- device session

def _session(monkeypatch, protocol=2):
    fake = FakeSupabase(data={"users": [WANJIRU], "consents": [CONSENT]})
    monkeypatch.setattr(learners, "supabase", fake)
    monkeypatch.setattr(sessions, "supabase", FakeSupabase())
    s = firmware.VoiceSession.__new__(firmware.VoiceSession)
    s.device, s.subject, s.practice = DEVICE, "science", None
    s.learner = s.consent = s.db_session = None
    s.awaiting_code, s.turns, s.db_session_started = False, 0, 0
    s.background, s.turn, s.listening, s.screens = set(), None, False, False
    s.decoder = None
    s.session_id = "sess-1"
    s.sent, s.spoken = [], []

    async def send_json(msg):
        s.sent.append(msg)

    async def speak(text, language, display=None):
        s.spoken.append((text, language))

    s.send_json, s.speak = send_json, speak
    return s


def _buddy(s):
    return [m for m in s.sent if m.get("type") == "buddy"]


def test_new_firmware_gets_state_after_hello(monkeypatch):
    s = _session(monkeypatch)
    asyncio.run(s.on_text(json.dumps({"type": "hello", "buddy_protocol": 2})))
    assert s.sent[0]["type"] == "hello"
    assert _buddy(s)[0]["event"] == "state" and _buddy(s)[0]["subject"] == "science"


def test_old_firmware_gets_no_buddy_messages(monkeypatch):
    s = _session(monkeypatch)
    asyncio.run(s.on_text(json.dumps({"type": "hello"})))
    asyncio.run(s.select_turn("maths"))
    assert _buddy(s) == [] and s.subject == "maths"


def _event(s, **msg):
    async def run():
        await s.on_text(json.dumps({"type": "buddy", **msg}))
        await s.turn

    asyncio.run(run())


def test_select_a_subject_with_button_b(monkeypatch):
    s = _session(monkeypatch)
    s.screens = True
    _event(s, event="select", id="maths")
    assert s.subject == "maths"
    assert _buddy(s)[-1]["subject"] == "maths"
    assert s.spoken[-1][0].startswith("Okay, let's do Maths")


def test_select_quiz_starts_practice(monkeypatch):
    s = _session(monkeypatch)
    s.subject = "maths"
    _event(s, event="select", id="quiz")
    assert s.practice is not None and s.practice.subject == "maths"


def test_unknown_events_are_ignored(monkeypatch):
    s = _session(monkeypatch)
    asyncio.run(s.on_text(json.dumps({"type": "buddy", "event": "dance"})))
    asyncio.run(s.on_text(json.dumps({"type": "buddy", "event": "select", "id": 5})))
    assert s.turn is None and s.spoken == []


def test_sign_in_with_a_scanned_card_then_out(monkeypatch):
    s = _session(monkeypatch)
    s.screens = True
    code = learners.new_code(rng=random.Random(3))
    _event(s, event="sign_in", code=code)
    assert s.learner["first_name"] == "Wanjiru"
    assert _buddy(s)[-1]["learner"] == {"first_name": "Wanjiru", "language": "sw"}
    _event(s, event="sign_out")
    assert s.learner is None and _buddy(s)[-1]["learner"] is None
