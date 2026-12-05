"""Practice over HTTP: the same engine the devices use by voice.

Useful for testing without a device, and for future apps. A learner can be
signed in with their card code (same rules as on the device: own school and
active consent). Sessions are kept in memory for 30 minutes, so this assumes
a single server instance.
"""
import secrets
import time
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import require_device
from services import learners, practice, sessions
from services.tutor import log_practice_event

router = APIRouter()

SESSION_TTL_S = 30 * 60


@dataclass
class _Session:
    state: practice.PracticeState
    touched: float
    learner: dict | None = None
    consent: dict | None = None


_sessions: dict[str, _Session] = {}


class StartRequest(BaseModel):
    subject: str = "maths"
    language: str = "en"
    sub_strand_id: str | None = None
    learner_code: str | None = None


class AnswerRequest(BaseModel):
    response: str


class TurnResponse(BaseModel):
    session_id: str | None
    say: str
    show: str
    outcome: str
    done: bool
    item_id: str | None = None
    hints_used: int = 0
    mastery: dict[str, float] = {}
    mastery_level: str | None = None


def _prune(now: float):
    for sid in [s for s, sess in _sessions.items() if now - sess.touched > SESSION_TTL_S]:
        _sessions.pop(sid, None)


def _respond(session_id, state, turn: practice.Turn, level=None) -> TurnResponse:
    return TurnResponse(session_id=session_id, say=turn.say, show=turn.show,
                        outcome=turn.outcome, done=turn.done, item_id=turn.item_id,
                        hints_used=turn.hints_used,
                        mastery=state.mastery if state else {}, mastery_level=level)


@router.post("/practice/start", response_model=TurnResponse)
def start_practice(request: StartRequest, device: dict = Depends(require_device)):
    now = time.monotonic()
    _prune(now)
    learner = consent = None
    if request.learner_code:
        learner, consent, problem = learners.sign_in(request.learner_code.strip(), device)
        if problem:
            raise HTTPException(status_code=403, detail=learners.message(problem, request.language))
    state, turn = practice.start(request.subject, request.language, request.sub_strand_id)
    if state is None:
        return _respond(None, None, turn)
    session_id = secrets.token_urlsafe(12)
    _sessions[session_id] = _Session(state, now, learner, consent)
    return _respond(session_id, state, turn)


@router.post("/practice/{session_id}/answer", response_model=TurnResponse)
def answer_practice(session_id: str, request: AnswerRequest,
                    device: dict = Depends(require_device)):
    now = time.monotonic()
    _prune(now)
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Practice session not found or expired")
    state = sess.state
    turn = practice.answer(state, request.response)
    if turn.result:
        log_practice_event(
            device=device, subject=state.subject, grade=state.grade,
            sub_strand_id=state.sub_strand_id, item_id=turn.result_item_id,
            outcome=turn.result, hints_used=turn.hints_used,
            response=request.response, language=state.language,
            student_id=sess.learner["id"] if sess.learner else None,
            store_words=learners.may_store_words(sess.consent),
        )
    level = None
    if turn.done:
        _sessions.pop(session_id, None)
        if sess.learner and state.answered:
            level = sessions.update_progress(sess.learner, state.subject, state.grade,
                                             state.sub_strand_id, state.title)
    else:
        sess.touched = now
    return _respond(session_id, state, turn, level)
