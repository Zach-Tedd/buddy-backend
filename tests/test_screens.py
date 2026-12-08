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
    s.history, s.learner_note, s.setup_task, s.connected_at = [], None, None, 0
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


# ---------------------------------------------------------------- answers for the device

def test_key_idea_is_the_first_sentence():
    assert screens.key_idea("Mixed, but not joined. Sand stays sand.") == "Mixed, but not joined."
    assert screens.answer("science", "2.1", "Mixed, but not joined. More.")["key_idea"] == "Mixed, but not joined."
    assert len(screens.key_idea("word " * 40)) <= 70


def test_hello_is_answered_before_the_database_is_ready(monkeypatch):
    s = _session(monkeypatch)

    async def run():
        never = asyncio.get_running_loop().create_future()
        s.setup_task = asyncio.ensure_future(never)
        await asyncio.wait_for(s.on_text(json.dumps({"type": "hello"})), 1)
        s.setup_task.cancel()

    asyncio.run(run())
    assert s.sent[0]["type"] == "hello"


def _tutor_session(monkeypatch, answers):
    from services import ai
    s = _session(monkeypatch)
    calls = []

    def fake_stream(question, subject, note, history):
        calls.append({"question": question, "note": note, "history": list(history)})
        text = "[2.1] " + answers[len(calls) - 1]
        pieces = ((("test", text[i:i + 5]) for i in range(0, len(text), 5)))
        return ai.StreamedAnswer(pieces, lambda: "offline")

    async def fake_speak_from(sentences, language, display=None):
        async for sentence in sentences:
            s.spoken.append((sentence, language(sentence) if callable(language) else language))

    monkeypatch.setattr(firmware, "stream_answer", fake_stream)
    monkeypatch.setattr(firmware.stt, "transcribe", lambda pcm: pcm.decode())
    monkeypatch.setattr(firmware, "log_interaction", lambda **kw: None)

    async def no_picture(question):
        return None

    s.prepare_picture = no_picture
    s.speak_from = fake_speak_from
    s.first_audio_at = None
    return s, calls


def test_follow_up_questions_see_the_conversation(monkeypatch):
    s, calls = _tutor_session(monkeypatch, ["Mixed, but not joined.", "Because they keep their own properties."])
    s.learner_note = "This learner recently practised: Fractions (getting there)."

    async def run():
        await s.handle_turn(b"What is a mixture?")
        await s.handle_turn(b"Why can we separate them?")

    asyncio.run(run())
    assert calls[0]["history"] == []
    assert "Fractions" in calls[0]["note"]
    assert calls[1]["history"] == [
        {"role": "user", "content": "What is a mixture?"},
        {"role": "assistant", "content": "[2.1] Mixed, but not joined."},
    ]


def test_memory_keeps_the_last_four_exchanges(monkeypatch):
    s, calls = _tutor_session(monkeypatch, [f"Answer {i}." for i in range(6)])

    async def run():
        for i in range(6):
            await s.handle_turn(f"Question {i}".encode())

    asyncio.run(run())
    assert len(s.history) == 8 and s.history[0]["content"] == "Question 2"


def test_signing_out_forgets_the_conversation(monkeypatch):
    s = _session(monkeypatch)
    s.learner = dict(WANJIRU)
    s.history, s.learner_note = [{"role": "user", "content": "x"}], "note"
    asyncio.run(s.sign_out_turn("sign out"))
    assert s.history == [] and s.learner_note is None


def test_streamed_answer_shows_its_screen_at_the_first_sentence(monkeypatch):
    s, calls = _tutor_session(monkeypatch, ["Mixed, but not joined. Sand stays sand, so we can filter it out."])
    s.screens = True
    asyncio.run(s.handle_turn(b"What is a mixture?"))
    shown = [m for m in _buddy(s) if m.get("screen") == "answer"]
    assert len(shown) == 1
    assert shown[0]["topic"]["title"] == "Mixtures" and shown[0]["key_idea"] == "Mixed, but not joined."
    assert shown[0]["visual"] == {"animation": "mixture"}
    assert [x[0] for x in s.spoken] == ["Mixed, but not joined.", "Sand stays sand, so we can filter it out."]


def test_speak_from_plays_sentences_in_order(monkeypatch):
    s = _session(monkeypatch)
    s.first_audio_at, s.play_end = None, None
    audio = []

    async def synth(text, language):
        await asyncio.sleep(0.05 if text == "First one." else 0)  # finishes last
        return text.encode()

    async def send_audio(packet):
        audio.append(packet)

    monkeypatch.setattr(firmware.tts, "synthesize", synth)
    monkeypatch.setattr(firmware, "encode_opus", lambda pcm: [pcm])
    s.send_audio = send_audio

    async def sentences():
        yield "First one."
        yield "Second one."

    asyncio.run(firmware.VoiceSession.speak_from(s, sentences(), "en"))
    assert audio == [b"First one.", b"Second one."]
    tts_msgs = [m for m in s.sent if m.get("type") == "tts"]
    assert [m["state"] for m in tts_msgs] == ["start", "sentence_start", "sentence_start", "stop"]
    assert tts_msgs[2]["text"] == "First one. Second one."
