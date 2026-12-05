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
                   "learner": {"first_name": "Wanjiru", "language": "sw",
                               "prefs": {}, "tour_needed": True}}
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
    assert _buddy(s)[-1]["learner"]["first_name"] == "Wanjiru"
    _event(s, event="sign_out")
    assert s.learner is None and _buddy(s)[-1]["learner"] is None


# ---------------------------------------------------------------- answer screens

from services import practice  # noqa: E402


def test_short_text_keeps_whole_sentences():
    text = "A mixture is two or more substances mixed but not joined. " \
           "We can separate them again. For example, sand and water can be separated by pouring them through filter paper into a beaker."
    assert screens.short_text(text) == ("A mixture is two or more substances mixed but not joined. "
                                        "We can separate them again.")
    long = "word " * 60
    assert len(screens.short_text(long)) <= 160 and screens.short_text(long).endswith("…")
    assert screens.short_text("") == ""


def test_answer_screen_has_topic_and_animation():
    msg = screens.answer("science", "2.1", "Mixed, but not joined. More detail follows here.")
    assert msg["screen"] == "answer" and msg["topic"] == {"id": "2.1", "title": "Mixtures"}
    assert msg["title"] == "Mixtures" and msg["visual"] == {"animation": "mixture"}
    plain = screens.answer("kiswahili", None, "Habari.")
    assert plain["topic"] is None and plain["visual"] is None and plain["text"] == "Habari."


def test_every_visual_points_at_a_real_sub_strand():
    from services import curriculum
    for subject, strands in screens.VISUALS.items():
        cmap = curriculum.load_map(7, subject)
        for strand_id, vis in strands.items():
            assert curriculum.find_in_map(cmap, strand_id), (subject, strand_id)
            assert set(vis) <= {"animation", "image"} and all(isinstance(v, str) for v in vis.values())


# ---------------------------------------------------------------- quiz screens

def _at_choice_item():
    state, _ = practice.start("maths", "en", seed=1)
    types = {i["id"]: i["type"] for i in practice._content(state)["items"]}
    state.index = next(k for k, item_id in enumerate(state.item_ids) if types[item_id] == "choice")
    return state


def test_quiz_screen_for_a_two_choice_question():
    state = _at_choice_item()
    msg = screens.quiz(state, practice.ask(state))
    item = practice._item(state)
    assert msg["screen"] == "quiz" and msg["index"] == state.index + 1 and msg["total"] == 5
    assert msg["topic"] == {"id": "1.3", "title": "Fractions"}
    assert [o["key"] for o in msg["options"]] == ["A", "B"]
    assert msg["question"] == item["prompt"]["en"] and msg["feedback"] is None


def test_quiz_feedback_hint_then_correct():
    state = _at_choice_item()
    item = practice._item(state)
    wrong = "A" if item["answer"] == "B" else "B"
    hint = screens.quiz(state, practice.answer(state, wrong))
    assert hint["feedback"] == "hint" and hint["message"]
    right = screens.quiz(state, practice.answer(state, item["answer"]))
    assert right["feedback"] == "correct" and right["index"] == hint["index"] + 1


def test_quiz_done_summary():
    state, _ = practice.start("maths", "en", seed=1)
    turn = practice.answer(state, "stop")
    msg = screens.quiz(state, turn, "meeting")
    assert msg == {"type": "buddy", "event": "show", "screen": "quiz_done", "subject": "maths",
                   "topic": {"id": "1.3", "title": "Fractions"}, "correct": 0, "total": 0,
                   "level": "meeting"}


def test_buttons_answer_quiz_questions_on_the_device(monkeypatch):
    s = _session(monkeypatch)
    s.screens, s.subject = True, "maths"
    monkeypatch.setattr(firmware, "log_practice_event", lambda **kw: None)
    _event(s, event="select", id="quiz")
    first = _buddy(s)[-1]
    assert first["screen"] == "quiz" and first["index"] == 1
    _event(s, event="answer", key="A")
    assert _buddy(s)[-1]["screen"] == "quiz"


def test_answer_button_outside_a_quiz_is_ignored(monkeypatch):
    s = _session(monkeypatch)
    asyncio.run(s.on_text(json.dumps({"type": "buddy", "event": "answer", "key": "A"})))
    assert s.turn is None


# ---------------------------------------------------------------- tour and colours

def test_state_carries_tour_and_colours():
    learner = {**WANJIRU, "tour_completed_at": None,
               "ui_prefs": {"background": "blush", "accent": "ocean", "font": "comic", "shade": "red"}}
    who = screens.state(learner, "maths", [])["learner"]
    assert who["tour_needed"] is True
    assert who["prefs"] == {"background": "blush", "accent": "ocean"}
    done = {**learner, "tour_completed_at": "2026-12-05T08:00:00+00:00", "ui_prefs": None}
    assert screens.state(done, "maths", [])["learner"]["tour_needed"] is False
    assert screens.state(done, "maths", [])["learner"]["prefs"] == {}


def _signed_in(monkeypatch):
    s = _session(monkeypatch)
    s.learner = {**WANJIRU, "ui_prefs": {"background": "night"}}
    updates = FakeSupabase()
    monkeypatch.setattr(learners, "supabase", updates)
    return s, updates


def _settle(s, *msgs):
    async def run():
        for m in msgs:
            await s.on_text(json.dumps({"type": "buddy", **m}))
        await asyncio.gather(*s.background)

    asyncio.run(run())


def test_tour_done_is_saved_to_the_learner(monkeypatch):
    s, db = _signed_in(monkeypatch)
    _settle(s, {"event": "tour_done"})
    row = db.writes("users", "update")[0]
    assert set(row) == {"tour_completed_at"} and s.learner["tour_completed_at"]
    assert s.turn is None and s.spoken == []


def test_colours_are_merged_checked_and_saved(monkeypatch):
    s, db = _signed_in(monkeypatch)
    _settle(s, {"event": "prefs", "prefs": {"accent": "rose", "background": "purple"}})
    assert db.writes("users", "update")[0] == {"ui_prefs": {"background": "night", "accent": "rose"}}
    _settle(s, {"event": "prefs", "prefs": {"nonsense": 1}})
    assert len(db.writes("users", "update")) == 1


def test_guest_settings_are_not_saved(monkeypatch):
    s = _session(monkeypatch)
    db = FakeSupabase()
    monkeypatch.setattr(learners, "supabase", db)
    _settle(s, {"event": "tour_done"}, {"event": "prefs", "prefs": {"accent": "rose"}})
    assert db.writes("users", "update") == []
