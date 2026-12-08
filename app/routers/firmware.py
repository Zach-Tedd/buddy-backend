"""Endpoints for Buddy firmware running on UNIHIKER K10 devices.

Flow:
1. On boot the device POSTs to /buddy/ota/ with its MAC in `Device-Id`.
   If the MAC is registered in `devices.device_id`, we reply with the
   WebSocket URL and a signed session token.
2. The device opens /buddy/ws with `Authorization: Bearer <token>`, sends
   a "hello", then streams Opus audio while the student speaks.
3. Per turn: speech-to-text -> Buddy tutor (DeepSeek) -> text-to-speech,
   streamed back as Opus frames between "tts start" and "tts stop".

The wire protocol matches the upstream open-source firmware this is built
on, with audio framing version 1 (raw Opus frames in binary messages).
"""
import asyncio
import json
import re
import time
import uuid

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from auth import (
    get_device_by_id,
    get_device_by_mac,
    issue_device_token,
    normalize_mac,
    verify_device_token,
)
from config import DEFAULT_DEVICE_SUBJECT, DEVICE_TOKEN_SECRET, PUBLIC_BASE_URL
from database import supabase
from services import images, learners, practice, screens, sessions, stt, tts
from services.ai import (
    HISTORY_TURNS, OFFLINE_MODEL, SUBJECT_PROMPTS, history_entry, stream_answer,
)
from services.llm import Reply
from services.audio import (
    FRAME_MS,
    SAMPLE_RATE,
    EndOfSpeechDetector,
    OpusDecoder,
    encode_opus,
)
from services.content_loader import detect_language
from services.tutor import extract_strand, log_interaction, log_practice_event

router = APIRouter(tags=["buddy-firmware"])

EAT_UTC_OFFSET_MINUTES = 180     # Kenya, UTC+3
FRAME_S = FRAME_MS / 1000
PLAYBACK_LEAD_S = 0.3            # how far ahead of the device's playback to send
NO_SPEECH_CLOSE_MS = 30_000      # end the session after this long without speech
IDLE_RECEIVE_TIMEOUT_S = 120     # nothing at all received for this long -> close
PRE_ROLL_BYTES = SAMPLE_RATE * 2 // 2  # keep 0.5 s of audio before speech starts
MAX_UTTERANCE_BYTES = SAMPLE_RATE * 2 * 30
MIN_MANUAL_UTTERANCE_BYTES = SAMPLE_RATE * 2 * 3 // 10  # 0.3 s

SORRY = {
    "en": "Sorry, I had a problem answering that. Please try again.",
    "sw": "Samahani, nimepata tatizo. Tafadhali jaribu tena.",
}


# --- OTA / configuration ---------------------------------------------------

def _http_base_url(conn: Request | WebSocket) -> str:
    """Public http(s) base URL of this server, as the device sees it."""
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL.rstrip("/")
    proto = conn.headers.get("x-forwarded-proto") or conn.url.scheme
    proto = {"ws": "http", "wss": "https"}.get(proto, proto)
    forwarded_host = conn.headers.get("x-forwarded-host")
    if forwarded_host:
        return f"{proto}://{forwarded_host}"
    host = conn.headers.get("host") or ""
    # The device's WebSocket client omits the port from its Host header, so
    # add the port this server is actually listening on (e.g. :8000 locally).
    server = conn.scope.get("server")
    if host and ":" not in host and server and server[1] not in (80, 443):
        host = f"{host}:{server[1]}"
    return f"{proto}://{host}"


def _websocket_url(request: Request) -> str:
    base = re.sub(r"^http", "ws", _http_base_url(request))  # http->ws, https->wss
    return f"{base}/buddy/ws"


@router.get("/buddy/img/{image_id}.png", include_in_schema=False)
def buddy_image(image_id: str):
    """Pictures for the device screen. IDs are random and expire after 10 min."""
    png = images.get(image_id)
    if png is None:
        raise HTTPException(status_code=404)
    # The firmware needs Content-Length (no chunked responses); Response sets it.
    return Response(content=png, media_type="image/png")


@router.get("/buddy/ota/")
@router.get("/buddy/ota", include_in_schema=False)
def buddy_ota_status():
    return {"status": "ok", "service": "Buddy firmware OTA"}


@router.post("/buddy/ota/")
@router.post("/buddy/ota", include_in_schema=False)
async def buddy_ota(request: Request):
    """Called by Buddy firmware on every boot to get its server settings."""
    mac = request.headers.get("device-id")
    if not mac:
        return JSONResponse({"error": "Missing Device-Id header"}, status_code=400)
    if not DEVICE_TOKEN_SECRET:
        return JSONResponse({"error": "Voice devices are not configured"}, status_code=503)

    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}

    device = await asyncio.to_thread(get_device_by_mac, mac)
    if not device:
        # Printed so an admin can find the MAC in the logs and register it.
        print(f"Buddy firmware: unregistered device {normalize_mac(mac)} requested OTA")
        return JSONResponse({"error": "Device not registered"}, status_code=403)
    if not device["is_active"]:
        return JSONResponse({"error": "Device disabled"}, status_code=403)

    application = body.get("application") or {}
    current_version = application.get("version") or "0.0.0"

    await asyncio.to_thread(
        lambda: supabase.table("devices")
        .update({"last_seen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        .eq("id", device["id"])
        .execute()
    )

    # No "mqtt" key: its presence would switch the firmware to MQTT.
    return {
        "server_time": {
            "timestamp": int(time.time() * 1000),
            "timezone_offset": EAT_UTC_OFFSET_MINUTES,
        },
        # Echo the running version with an empty URL: "no update available".
        "firmware": {"version": current_version, "url": ""},
        "websocket": {
            "url": _websocket_url(request),
            "token": issue_device_token(device),
        },
    }


# --- Voice session ---------------------------------------------------------

_SWITCH_WORDS = (
    "switch", "change", "let's", "lets", "learn", "study", "do", "start",
    "badilisha", "tusome", "tujifunze", "nataka", "somo",
)
_SUBJECT_WORDS = {
    "ai_literacy": ("ai literacy", "artificial intelligence", "akili bandia", "akili mnemba", "about ai"),
    "kiswahili": ("kiswahili", "swahili"),
    "science": ("science", "sayansi"),
    "maths": ("maths", "math", "mathematics", "hisabati", "hesabu"),
}
_SWITCH_CONFIRM = {
    "science": ("Okay, let's do Science! What would you like to know?", "en"),
    "kiswahili": ("Sawa, tusome Kiswahili! Ungependa kujua nini?", "sw"),
    "ai_literacy": ("Great, let's learn about AI! What would you like to know?", "en"),
    "maths": ("Okay, let's do Maths! Ask me anything, or say quiz me to practise.", "en"),
}


def detect_subject_switch(text: str) -> str | None:
    """Recognises short requests like "let's do Kiswahili" or "tusome sayansi"."""
    lowered = text.lower()
    words = re.findall(r"[\w']+", lowered)
    if len(words) > 10 or not any(w in _SWITCH_WORDS for w in words):
        return None
    for subject, phrases in _SUBJECT_WORDS.items():
        if any(p in lowered for p in phrases):
            return subject
    return None


class VoiceSession:
    def __init__(self, ws: WebSocket, device: dict):
        self.ws = ws
        self.device = device
        self.session_id = uuid.uuid4().hex
        self.subject = DEFAULT_DEVICE_SUBJECT if DEFAULT_DEVICE_SUBJECT in SUBJECT_PROMPTS else "science"
        self.decoder = OpusDecoder()
        self.vad = EndOfSpeechDetector()
        self.pcm = bytearray()
        self.listening = False
        self.mode = "auto"
        self.turn: asyncio.Task | None = None
        self.background: set[asyncio.Task] = set()
        self.send_lock = asyncio.Lock()
        self.play_end: float | None = None
        self.closing = False
        self.http_base = _http_base_url(ws)
        self.mcp_id = 0
        self.practice: practice.PracticeState | None = None
        # Who is using the device (None = not signed in) and their consent.
        self.learner: dict | None = None
        self.consent: dict | None = None
        self.awaiting_code = False
        # The device_sessions row; a new one starts whenever the learner changes.
        self.db_session: str | None = None
        self.db_session_started = time.monotonic()
        self.turns = 0
        # Firmware that declares the Buddy protocol gets screen messages.
        self.screens = False
        # The conversation so far (chat messages), so follow-ups make sense,
        # and a note on what the signed-in learner practised recently.
        self.history: list[dict] = []
        self.learner_note: str | None = None
        # Database setup runs alongside the device's hello, not before it.
        self.setup_task: asyncio.Task | None = None
        self.connected_at = time.monotonic()
        self.first_audio_at: float | None = None

    # -- sending --

    async def send_json(self, msg: dict):
        async with self.send_lock:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def send_audio(self, packet: bytes):
        """Sends one Opus frame, pacing so we stay just ahead of playback.
        Pacing keeps the device's buffer small, so "abort" stops speech fast."""
        now = time.monotonic()
        if self.play_end is None or self.play_end < now:
            self.play_end = now  # device's buffer has run dry
        ahead = self.play_end - now
        if ahead > PLAYBACK_LEAD_S:
            await asyncio.sleep(ahead - PLAYBACK_LEAD_S)
        async with self.send_lock:
            await self.ws.send_bytes(packet)
        self.play_end += FRAME_S

    async def speak(self, text: str, language: str, display: str | None = None):
        """Speaks `text`. The screen shows the text as it is spoken, or
        `display` instead when given (e.g. "3/4" while saying "three quarters")."""
        sentences = tts.split_sentences(tts.clean_for_speech(text))
        if not sentences:
            return

        async def given():
            for s in sentences:
                yield s

        await self.speak_from(given(), language, display)

    async def speak_from(self, sentences, language, display: str | None = None):
        """Speaks sentences as they arrive (an async iterator), so speaking can
        start while an answer is still being written. Each sentence is
        synthesised as soon as it arrives and played in order. `language` is
        a code, or a function choosing it from the first sentence."""
        jobs: asyncio.Queue = asyncio.Queue()
        started: list[asyncio.Task] = []
        said: list[str] = []
        self.play_end = None

        async def produce():
            lang = language
            try:
                async for s in sentences:
                    if callable(lang):
                        lang = lang(s)
                    job = asyncio.create_task(tts.synthesize(s, lang))
                    started.append(job)
                    await jobs.put((s, job))
            finally:
                await jobs.put(None)

        async def play():
            opened = False
            while True:
                item = await jobs.get()
                if item is None:
                    break
                sentence, job = item
                pcm = await job
                if not opened:
                    await self.send_json({"type": "tts", "state": "start", "session_id": self.session_id})
                    opened = True
                said.append(sentence)
                packets = await asyncio.to_thread(encode_opus, pcm) if pcm else []
                # The device replaces its on-screen text with each sentence_start,
                # so send everything said so far: the screen shows the answer as
                # a paragraph that grows while Buddy speaks.
                await self.send_json({
                    "type": "tts", "state": "sentence_start",
                    "text": display or " ".join(said),
                    "session_id": self.session_id,
                })
                if self.first_audio_at is None:
                    self.first_audio_at = time.monotonic()
                for packet in packets:
                    await self.send_audio(packet)
            # Let the last frames play before telling the device we're done.
            if self.play_end:
                await asyncio.sleep(max(0.0, self.play_end - time.monotonic()))

        producer = asyncio.create_task(produce())
        try:
            await play()
            await producer
        finally:
            producer.cancel()
            for job in started:
                job.cancel()
            try:
                await self.send_json({"type": "tts", "state": "stop", "session_id": self.session_id})
            except Exception:
                pass

    async def send_state(self):
        """Tells new firmware who is signed in and what the home screen shows."""
        if self.screens:
            await self.send_json(screens.state(
                self.learner, self.subject, screens.menu(set(SUBJECT_PROMPTS))))

    # -- receiving --

    @property
    def student_id(self) -> str | None:
        return self.learner["id"] if self.learner else None

    @property
    def store_words(self) -> bool:
        return learners.may_store_words(self.consent)

    async def open_db_session(self):
        self.db_session = await asyncio.to_thread(sessions.start, self.device)
        self.db_session_started, self.turns = time.monotonic(), 0
        if self.learner:
            await asyncio.to_thread(sessions.attach_student, self.db_session, self.learner["id"])

    async def close_db_session(self):
        await asyncio.to_thread(
            sessions.end, self.db_session,
            int(time.monotonic() - self.db_session_started), self.turns,
        )

    async def setup(self):
        """Database work for a new connection: the session row, and signing in
        the learner of an individual device."""
        await self.open_db_session()
        # A device given to one learner signs them in automatically.
        learner, consent = await asyncio.to_thread(learners.learner_for_device, self.device)
        if learner:
            self.learner, self.consent = learner, consent
            await asyncio.to_thread(sessions.attach_student, self.db_session, learner["id"])
            self.learner_note = await asyncio.to_thread(sessions.recent_topics_note, learner["id"])

    async def ready(self):
        """Waits for setup() before anything that needs the learner or the
        session row. Setup failures are logged, not fatal."""
        if self.setup_task is None:
            return
        try:
            await self.setup_task
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Buddy firmware: session setup failed for device {self.device['device_id']}: {e!r}")

    async def run(self):
        self.setup_task = asyncio.create_task(self.setup())
        try:
            while not self.closing:
                try:
                    msg = await asyncio.wait_for(self.ws.receive(), IDLE_RECEIVE_TIMEOUT_S)
                except asyncio.TimeoutError:
                    if self.turn and not self.turn.done():
                        continue
                    break
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("text") is not None:
                    await self.on_text(msg["text"])
                elif msg.get("bytes") is not None:
                    self.on_audio(msg["bytes"])
        except WebSocketDisconnect:
            pass
        finally:
            if self.turn:
                self.turn.cancel()
            try:
                await self.ws.close()
            except Exception:
                pass
            await self.ready()
            await self.close_db_session()

    async def on_text(self, raw: str):
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        kind = msg.get("type")

        if kind == "hello":
            params = msg.get("audio_params") or {}
            rate = params.get("sample_rate", SAMPLE_RATE)
            if rate != SAMPLE_RATE:
                self.decoder = OpusDecoder(sample_rate=rate)
            await self.send_json({
                "type": "hello",
                "transport": "websocket",
                "session_id": self.session_id,
                "audio_params": {
                    "format": "opus",
                    "sample_rate": SAMPLE_RATE,
                    "channels": 1,
                    "frame_duration": FRAME_MS,
                },
            })
            self.screens = screens.is_supported(msg)
            print(f"Buddy firmware: device {self.device['device_id']} answered "
                  f"{int((time.monotonic() - self.connected_at) * 1000)} ms after connecting")
            if self.screens:
                await self.ready()
                await self.send_state()

        elif kind == "listen":
            state = msg.get("state")
            if state == "start":
                self.mode = msg.get("mode", "auto")
                if self.turn and not self.turn.done():
                    self.turn.cancel()
                self.pcm.clear()
                self.vad.reset()
                self.listening = True
            elif state == "stop":
                # Push-to-talk: the student released the button.
                was_listening, self.listening = self.listening, False
                if was_listening and len(self.pcm) >= MIN_MANUAL_UTTERANCE_BYTES:
                    self.begin_turn()
            # "detect" (wake word heard) needs no reply; a "start" follows.

        elif kind == "abort":
            if self.turn and not self.turn.done():
                self.turn.cancel()

        elif kind == "mcp":
            # Replies to our tool calls (e.g. showing a picture). Only errors matter.
            payload = msg.get("payload") or {}
            if isinstance(payload, dict) and payload.get("error"):
                print(f"Buddy firmware: device tool call failed: {payload['error']}")

        elif kind == "buddy":
            self.on_buddy_event(msg)

        # Other message types are not used.

    def on_buddy_event(self, msg: dict):
        """Button and camera events from new firmware. Each one is handled
        like a spoken turn, replacing any turn still running."""
        event = msg.get("event")
        if event in ("tour_done", "prefs"):
            self.save_learner_setting(event, msg)
            return
        if event == "select" and isinstance(msg.get("id"), str):
            job = self.select_turn(msg["id"])
        elif event == "sign_in" and isinstance(msg.get("code"), str):
            job = self.sign_in_turn(msg["code"], code=msg["code"])
        elif event == "sign_out" and self.learner:
            job = self.sign_out_turn("")
        elif event == "answer" and msg.get("key") in ("A", "B") and self.practice:
            job = self.practice_turn(msg["key"])
        else:
            return
        if self.turn and not self.turn.done():
            self.turn.cancel()
        self.listening = False
        self.turn = asyncio.create_task(self.event_turn(job))

    def save_learner_setting(self, event: str, msg: dict):
        """Tour finished, or new screen colours: saved to the signed-in
        learner, so they follow them to other devices. Guests' settings stay
        on the device. Nothing is spoken."""
        if not self.learner:
            return
        if event == "tour_done":
            self.learner["tour_completed_at"] = learners.now_iso()
            self.background_job(learners.mark_tour_done, self.learner["id"])
        else:
            prefs = learners.clean_prefs(msg.get("prefs"))
            if not prefs:
                return
            merged = {**learners.clean_prefs(self.learner.get("ui_prefs")), **prefs}
            self.learner["ui_prefs"] = merged
            self.background_job(learners.save_prefs, self.learner["id"], merged)

    async def event_turn(self, job):
        try:
            await self.ready()
            await job
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Buddy firmware: event failed for device {self.device['device_id']}: {e!r}")

    async def select_turn(self, item_id: str):
        """The learner opened a home screen option with button B."""
        language = self.learner_language()
        if item_id in SUBJECT_PROMPTS:
            self.subject, self.practice = item_id, None
            reply, language = _SWITCH_CONFIRM[item_id]
            await self.send_state()
            await self.speak(reply, language)
        elif item_id == "quiz":
            self.practice = None
            await self.practice_turn("", language=language)

    def learner_language(self) -> str:
        if self.learner and self.learner.get("preferred_language") in ("en", "sw"):
            return self.learner["preferred_language"]
        return "en"

    async def show_picture(self, image_id: str):
        """Asks the device to download and display a picture."""
        self.mcp_id += 1
        await self.send_json({
            "type": "mcp",
            "session_id": self.session_id,
            "payload": {
                "jsonrpc": "2.0",
                "id": self.mcp_id,
                "method": "tools/call",
                "params": {
                    "name": "self.screen.preview_image",
                    "arguments": {"url": f"{self.http_base}/buddy/img/{image_id}.png"},
                },
            },
        })

    async def prepare_picture(self, question: str) -> str | None:
        """Runs the picture pipeline for a picture request. Shows the picture
        if one is found and returns a note telling the tutor what happened;
        returns None if the student did not ask for a picture."""
        if not images.looks_like_picture_request(question):
            return None
        try:
            request = await asyncio.to_thread(images.extract_picture_query, question)
            if request is None:
                return None
            if request.get("blocked"):
                return (
                    "The student asked to see a picture that Buddy will not show because "
                    "it is not suitable for school. Do not describe one. Politely say so "
                    "and offer to explain the topic in words suitable for Grade 7."
                )
            found = await asyncio.to_thread(images.fetch_picture, request["query"])
        except Exception as e:
            print(f"Buddy firmware: picture lookup failed: {e!r}")
            found = None
        if not found:
            return (
                "The student asked to see a picture, but none could be found. Say so "
                "briefly, then explain in words. Do not say you can never show pictures."
            )
        title, image_id = found
        await self.show_picture(image_id)
        return (
            f"The student asked to see a picture. A picture from the Wikipedia article "
            f"'{title}' is now on the student's screen. Tell them to look at the screen "
            f"and explain what it shows. Do not say you cannot show pictures."
        )

    def on_audio(self, packet: bytes):
        if not self.listening:
            return
        pcm = self.decoder.decode(packet)
        self.pcm += pcm

        if self.mode == "manual":
            if len(self.pcm) > MAX_UTTERANCE_BYTES:
                del self.pcm[: len(self.pcm) - MAX_UTTERANCE_BYTES]
            return

        if self.vad.feed(pcm):
            self.listening = False
            self.begin_turn()
        elif not self.vad.heard_speech:
            # Keep only a little audio from before the student starts talking.
            if len(self.pcm) > PRE_ROLL_BYTES:
                del self.pcm[: len(self.pcm) - PRE_ROLL_BYTES]
            if self.vad.total_ms >= NO_SPEECH_CLOSE_MS:
                self.closing = True  # device returns to wake-word standby

    def begin_turn(self):
        pcm = bytes(self.pcm)
        self.pcm.clear()
        self.vad.reset()
        self.turn = asyncio.create_task(self.handle_turn(pcm))

    async def practice_turn(self, said: str, language: str | None = None) -> str:
        """Starts practice, or handles an answer during practice. Returns the
        language Buddy spoke in."""
        level = None
        if self.practice is None:
            if language is None:
                language = "sw" if detect_language(said) == "sw" else "en"
            state, turn = practice.start(self.subject, language)
            self.practice = state
        else:
            state = self.practice
            language = state.language
            turn = practice.answer(state, said)
            if turn.result:
                self.log_practice(state, turn, said)
            if turn.done:
                self.practice = None
                if self.learner and state.answered:
                    progress = self.background_job(
                        sessions.update_progress, self.learner, state.subject, state.grade,
                        state.sub_strand_id, state.title,
                    )
                    if self.screens:
                        # The summary screen shows the new level, so wait
                        # for it; a slow database only delays the screen.
                        try:
                            level = await asyncio.wait_for(asyncio.shield(progress), 3)
                        except Exception:
                            level = None
        if self.screens and state is not None:
            await self.send_json(screens.quiz(state, turn, level))
        await self.speak(turn.say, language, display=turn.show)
        return language

    def log_practice(self, state: "practice.PracticeState", turn: "practice.Turn", said: str):
        self.background_job(
            log_practice_event,
            device=self.device, subject=state.subject, grade=state.grade,
            sub_strand_id=state.sub_strand_id, item_id=turn.result_item_id,
            outcome=turn.result, hints_used=turn.hints_used, response=said,
            language=state.language, student_id=self.student_id,
            session_id=self.db_session, store_words=self.store_words,
        )

    def background_job(self, fn, *args, **kwargs):
        """Runs a blocking database write without delaying the learner. Jobs
        run in order, so progress is updated after the attempts it counts."""
        previous = getattr(self, "_last_job", None)

        async def run():
            if previous is not None:
                try:
                    await previous
                except Exception:
                    pass
            return await asyncio.to_thread(fn, *args, **kwargs)

        job = asyncio.create_task(run())
        self._last_job = job
        self.background.add(job)
        job.add_done_callback(self.background.discard)
        return job

    async def sign_in_turn(self, said: str, code: str | None = None) -> str:
        """Signs a learner in from the code on their card: spoken, or read
        from the card's QR code by the camera (`code`)."""
        language = "sw" if detect_language(said) == "sw" else "en"
        code = code if code is not None else learners.extract_code(said)
        if not code:
            key = "invalid" if self.awaiting_code else "ask_code"
            self.awaiting_code = not self.awaiting_code
            await self.speak(learners.message(key, language), language)
            return language

        self.awaiting_code = False
        learner, consent, problem = await asyncio.to_thread(learners.sign_in, code, self.device)
        if problem:
            await self.speak(learners.message(problem, language), language)
            return language

        # A new learner gets a fresh session, so each session row is one learner.
        self.practice = None
        await self.close_db_session()
        self.learner, self.consent = learner, consent
        self.history = []
        await self.open_db_session()
        self.learner_note = await asyncio.to_thread(sessions.recent_topics_note, learner["id"])
        if learner.get("preferred_language") in ("en", "sw"):
            language = learner["preferred_language"]
        await self.send_state()
        await self.speak(learners.message("welcome", language, name=learner["first_name"]), language)
        return language

    async def sign_out_turn(self, said: str) -> str:
        language = "sw" if detect_language(said) == "sw" else "en"
        name = self.learner["first_name"]
        self.practice = None
        await self.close_db_session()
        self.learner, self.consent = None, None
        self.history, self.learner_note = [], None
        await self.open_db_session()
        await self.send_state()
        await self.speak(learners.message("signed_out", language, name=name), language)
        return language

    async def pieces_of(self, streamed):
        """The pieces of a streamed answer, read in a thread as the model
        writes them."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        done = object()

        def read():
            try:
                for piece in streamed:
                    loop.call_soon_threadsafe(queue.put_nowait, piece)
            except Exception as e:
                print(f"Buddy firmware: answer stream failed: {e!r}")
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, done)

        reader = asyncio.create_task(asyncio.to_thread(read))
        self.background.add(reader)
        reader.add_done_callback(self.background.discard)
        while True:
            piece = await queue.get()
            if piece is done:
                return
            yield piece

    async def answer_started(self, streamed, first_sentence: str, language: str):
        """The first sentence of an answer is ready: tell the device, and show
        the answer screen (topic, key idea, animation) on new firmware."""
        await self.send_json({"type": "llm", "emotion": "happy", "session_id": self.session_id})
        if self.screens:
            await self.send_json(screens.answer(
                self.subject, streamed.strand_id, first_sentence, language))

    async def handle_turn(self, pcm: bytes):
        started = time.monotonic()
        language = "en"
        spoke = False
        try:
            await self.ready()
            question = await asyncio.to_thread(stt.transcribe, pcm)
            if len(question) < 2:
                return  # noise, not speech

            await self.send_json({"type": "stt", "text": question, "session_id": self.session_id})

            self.turns += 1

            if self.awaiting_code or learners.is_sign_in_request(question):
                spoke = True
                language = await self.sign_in_turn(question)
                return

            if self.learner and learners.is_sign_out_request(question):
                spoke = True
                language = await self.sign_out_turn(question)
                return

            if self.practice or practice.is_practice_request(question):
                spoke = True
                language = await self.practice_turn(question)
                return

            switch_to = detect_subject_switch(question)
            if switch_to:
                self.subject = switch_to
                reply, language = _SWITCH_CONFIRM[switch_to]
                spoke = True
                await self.send_state()
                await self.speak(reply, language)
                return

            await self.send_json({"type": "llm", "emotion": "thinking", "session_id": self.session_id})
            heard_at = time.monotonic()
            picture_note = await self.prepare_picture(question)
            note = " ".join(n for n in (picture_note, self.learner_note) if n) or None
            streamed = stream_answer(question, self.subject, note, self.history)
            timing = {"first_text": None}

            def choose_language(first: str) -> str:
                # Set once, from the first sentence; also used for logging.
                nonlocal language
                if self.subject == "kiswahili" or detect_language(first) == "sw":
                    language = "sw"
                return language

            async def sentences():
                buffer = tts.SentenceBuffer()
                first = True
                async for piece in self.pieces_of(streamed):
                    for s in buffer.add(piece):
                        if first:
                            first = False
                            timing["first_text"] = time.monotonic()
                            await self.answer_started(streamed, s, choose_language(s))
                        yield s
                for s in buffer.flush():
                    if first:
                        first = False
                        timing["first_text"] = time.monotonic()
                        await self.answer_started(streamed, s, choose_language(s))
                    yield s

            spoke = True
            self.first_audio_at = None
            await self.speak_from(sentences(), choose_language)

            answer = streamed.text.strip()
            reply = Reply(text=answer, model=streamed.model, strand_id=streamed.strand_id)
            if reply.model != OFFLINE_MODEL and answer:
                self.history = (self.history + history_entry(question, reply))[-2 * HISTORY_TURNS:]
            latency_ms = int(((timing["first_text"] or time.monotonic()) - started) * 1000)
            strand_id = reply.strand_id or extract_strand(answer)
            print(f"Buddy timing: device {self.device['device_id']}: speech to text "
                  f"{int((heard_at - started) * 1000)} ms, first sentence written "
                  f"{int(((timing['first_text'] or heard_at) - heard_at) * 1000)} ms later "
                  f"({reply.model}), first audio sent "
                  f"{int(((self.first_audio_at or heard_at) - started) * 1000)} ms after the "
                  f"learner stopped talking")

            job = asyncio.create_task(asyncio.to_thread(
                log_interaction,
                device=self.device,
                student_id=self.student_id,
                question=question,
                language=detect_language(question),
                subject=self.subject,
                grade=7,
                strand_id=strand_id,
                answer=answer,
                latency_ms=latency_ms,
                ai_model=reply.model,
                session_id=self.db_session,
                store_words=self.store_words,
            ))
            self.background.add(job)
            job.add_done_callback(self.background.discard)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Buddy firmware: turn failed for device {self.device['device_id']}: {e!r}")
            if not spoke:
                try:
                    spoke = True
                    await self.speak(SORRY[language], language)
                except Exception:
                    pass
        finally:
            # Nothing was said, so the device is still in listening state and
            # never gets a "tts stop" to restart from: keep listening ourselves.
            if not spoke and self.mode != "manual":
                self.listening = True


@router.websocket("/buddy/ws")
async def buddy_ws(ws: WebSocket):
    claims = verify_device_token(
        ws.headers.get("authorization", ""), ws.headers.get("device-id")
    )
    if claims is None:
        await ws.close(code=4401)
        return

    device = await asyncio.to_thread(get_device_by_id, claims["d"])
    if not device or not device["is_active"]:
        await ws.close(code=4403)
        return

    if not stt.is_configured():
        print("Buddy firmware: GROQ_API_KEY is not set; refusing voice session")
        await ws.close(code=1011)
        return

    await ws.accept()
    await VoiceSession(ws, device).run()
