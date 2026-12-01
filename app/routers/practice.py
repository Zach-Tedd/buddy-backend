"""Practice over HTTP: the same engine the devices use by voice.

Useful for testing without a device, and for future apps. Sessions are kept
in memory for 30 minutes, so this assumes a single server instance.
"""
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import require_device
from services import practice
from services.tutor import log_practice_event

router = APIRouter()

SESSION_TTL_S = 30 * 60
_sessions: dict[str, tuple[practice.PracticeState, float]] = {}


class StartRequest(BaseModel):
    subject: str = "maths"
    language: str = "en"
    sub_strand_id: str | None = None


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


def _prune(now: float):
    for sid in [s for s, (_, t) in _sessions.items() if now - t > SESSION_TTL_S]:
        _sessions.pop(sid, None)


def _respond(session_id, state, turn: practice.Turn) -> TurnResponse:
    return TurnResponse(session_id=session_id, say=turn.say, show=turn.show,
                        outcome=turn.outcome, done=turn.done, item_id=turn.item_id,
                        hints_used=turn.hints_used,
                        mastery=state.mastery if state else {})


@router.post("/practice/start", response_model=TurnResponse)
def start_practice(request: StartRequest, device: dict = Depends(require_device)):
    now = time.monotonic()
    _prune(now)
    state, turn = practice.start(request.subject, request.language, request.sub_strand_id)
    if state is None:
        return _respond(None, None, turn)
    session_id = secrets.token_urlsafe(12)
    _sessions[session_id] = (state, now)
    return _respond(session_id, state, turn)


@router.post("/practice/{session_id}/answer", response_model=TurnResponse)
def answer_practice(session_id: str, request: AnswerRequest,
                    device: dict = Depends(require_device)):
    now = time.monotonic()
    _prune(now)
    found = _sessions.get(session_id)
    if not found:
        raise HTTPException(status_code=404, detail="Practice session not found or expired")
    state, _ = found
    turn = practice.answer(state, request.response)
    if turn.result:
        log_practice_event(
            device=device, subject=state.subject, grade=state.grade,
            sub_strand_id=state.sub_strand_id, item_id=turn.result_item_id,
            outcome=turn.result, hints_used=turn.hints_used,
            response=request.response, language=state.language,
        )
    if turn.done:
        _sessions.pop(session_id, None)
    else:
        _sessions[session_id] = (state, now)
    return _respond(session_id, state, turn)
