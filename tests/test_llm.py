import types

import pytest

from services import ai, fallback, images, llm


class FakeClient:
    def __init__(self, reply=None, error=None):
        self.calls = 0
        self.reply, self.error = reply, error
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        if self.error:
            raise self.error
        msg = types.SimpleNamespace(content=self.reply)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])


def use(monkeypatch, *clients):
    provs = [llm.Provider(name=f"m{i}", model=f"m{i}", client=c) for i, c in enumerate(clients)]
    monkeypatch.setattr(llm, "providers", provs)
    return provs


def test_primary_answers(monkeypatch):
    a, b = FakeClient("hello"), FakeClient("backup")
    use(monkeypatch, a, b)
    assert llm.chat([], 10) == llm.Reply("hello", "m0")
    assert b.calls == 0


def test_fails_over_to_backup(monkeypatch):
    a, b = FakeClient(error=TimeoutError()), FakeClient("backup")
    use(monkeypatch, a, b)
    assert llm.chat([], 10).model == "m1"


def test_empty_reply_counts_as_failure(monkeypatch):
    use(monkeypatch, FakeClient("   "), FakeClient("ok"))
    assert llm.chat([], 10).text == "ok"


def test_failed_provider_is_skipped_while_cooling_down(monkeypatch):
    a, b = FakeClient(error=RuntimeError()), FakeClient("backup")
    use(monkeypatch, a, b)
    llm.chat([], 10)
    llm.chat([], 10)
    assert a.calls == 1 and b.calls == 2


def test_all_cooling_down_still_tries(monkeypatch):
    a = FakeClient("back again")
    (p,) = use(monkeypatch, a)
    p.failed_at = 10 ** 12
    assert llm.chat([], 10).text == "back again"


def test_all_fail_raises(monkeypatch):
    use(monkeypatch, FakeClient(error=RuntimeError()), FakeClient(error=RuntimeError()))
    with pytest.raises(llm.AllProvidersFailed):
        llm.chat([], 10)


def test_json_mode_is_passed_on(monkeypatch):
    a = FakeClient("{}")
    use(monkeypatch, a)
    llm.chat([], 10, json_mode=True)
    assert a.kwargs["response_format"] == {"type": "json_object"}


def test_parse_fallbacks():
    env = {"GROQ_API_KEY": "g"}
    spec = ("https://api.groq.com/openai/v1|openai/gpt-oss-20b|GROQ_API_KEY,"
            "https://api.openai.com/v1|gpt-4.1-nano|OPENAI_API_KEY,"
            "broken-entry")
    assert llm.parse_fallbacks(spec, env) == [
        ("https://api.groq.com/openai/v1", "openai/gpt-oss-20b", "g")
    ]
    assert llm.parse_fallbacks("", env) == []


def test_tutor_answers_from_notes_when_every_model_is_down(monkeypatch):
    use(monkeypatch, FakeClient(error=RuntimeError()))
    question = "What is a homogeneous mixture?"
    reply = ai.ask_ai_detailed(question, "science")
    assert reply.model == ai.OFFLINE_MODEL
    assert reply.text.startswith(fallback.OFFLINE_NOTE["en"])


def test_tutor_admits_it_cannot_answer_unknown_questions_offline(monkeypatch):
    use(monkeypatch, FakeClient(error=RuntimeError()))
    reply = ai.ask_ai_detailed("Who won the football league?", "science")
    assert reply.text == fallback.NO_MATCH["en"]


def test_kiswahili_outage_message_is_in_kiswahili(monkeypatch):
    use(monkeypatch, FakeClient(error=RuntimeError()))
    reply = ai.ask_ai_detailed("Habari ya mpira wa jana?", "kiswahili")
    assert reply.text in (fallback.NO_MATCH["sw"],) or reply.text.startswith(fallback.OFFLINE_NOTE["sw"])


def test_picture_request_is_skipped_when_models_are_down(monkeypatch):
    use(monkeypatch, FakeClient(error=RuntimeError()))
    assert images.extract_picture_query("Show me a picture of the heart") is None


def test_device_answers_are_short_and_see_the_conversation(monkeypatch):
    seen = {}

    def fake_chat(messages, max_tokens=None, json_mode=False):
        seen["messages"], seen["max_tokens"] = messages, max_tokens
        return llm.Reply(text="[2.1] Mixed, but not joined.", model="m")

    monkeypatch.setattr(ai, "chat", fake_chat)
    history = [{"role": "user", "content": f"q{i}"} for i in range(12)]
    reply = ai.ask_ai_detailed("Why?", "science", None, history, device=True)
    assert reply.strand_id == "2.1" and seen["max_tokens"] == 220
    assert "BUDDY DEVICE" in seen["messages"][0]["content"]
    assert len(seen["messages"]) == 1 + 2 * ai.HISTORY_TURNS + 1
    assert seen["messages"][-1] == {"role": "user", "content": "Why?"}
    ai.ask_ai_detailed("What is a mixture?", "science")
    assert "BUDDY DEVICE" not in seen["messages"][0]["content"] and len(seen["messages"]) == 2


def test_history_entry_keeps_the_topic_tag():
    entry = ai.history_entry("What is a mixture?", ai.Reply(text="Mixed.", model="m", strand_id="2.1"))
    assert entry[1] == {"role": "assistant", "content": "[2.1] Mixed."}
    assert ai.history_entry("Hi", ai.Reply(text="Hello.", model="m"))[1]["content"] == "Hello."


# ---------------------------------------------------------------- streaming

class StreamClient:
    """Streams `pieces`; raises `error` before the first piece, or after
    `fail_after` pieces."""

    def __init__(self, pieces=(), error=None, fail_after=None):
        self.pieces, self.error, self.fail_after = list(pieces), error, fail_after
        self.calls, self.kwargs = 0, None
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        if self.error and self.fail_after is None:
            raise self.error
        return self._stream()

    def _stream(self):
        for i, piece in enumerate(self.pieces):
            if self.fail_after is not None and i == self.fail_after:
                raise self.error
            delta = types.SimpleNamespace(content=piece)
            yield types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta)])


def test_stream_fails_over_before_the_first_word(monkeypatch):
    a, b = StreamClient(error=TimeoutError()), StreamClient(["Hel", "lo."])
    use(monkeypatch, a, b)
    assert list(llm.chat_stream([], 10)) == [("m1", "Hel"), ("m1", "lo.")]
    assert b.kwargs["stream"] is True


def test_stream_keeps_half_an_answer_rather_than_restarting(monkeypatch):
    a = StreamClient(["Mixed, ", "but"], error=ConnectionError(), fail_after=1)
    b = StreamClient(["backup"])
    use(monkeypatch, a, b)
    assert list(llm.chat_stream([], 10)) == [("m0", "Mixed, ")]
    assert b.calls == 0


def test_stream_tries_the_device_model_first_and_raises_when_all_fail(monkeypatch):
    use(monkeypatch, StreamClient(["deepseek"]))
    fast = llm.Provider(name="openai/gpt-oss-120b", model="openai/gpt-oss-120b",
                        client=StreamClient(["fast"]))
    assert list(llm.chat_stream([], 10, first=fast)) == [("openai/gpt-oss-120b", "fast")]
    assert fast.client.kwargs["extra_body"]["reasoning_effort"] == "low"
    use(monkeypatch, StreamClient(error=TimeoutError()))
    with pytest.raises(llm.AllProvidersFailed):
        list(llm.chat_stream([], 10))


@pytest.mark.parametrize("pieces, text, tag", [
    (["[2", ".1] Mixed, ", "but not joined."], "Mixed, but not joined.", "2.1"),
    (["[none] Hello", " there."], "Hello there.", None),
    (["No tag", " here."], "No tag here.", None),
    (["[2.1]"], "", "2.1"),
])
def test_streamed_answer_removes_the_topic_tag(pieces, text, tag):
    answer = ai.StreamedAnswer((("m", p) for p in pieces), lambda: "offline")
    assert "".join(answer) == text
    assert answer.text == text and answer.strand_id == tag and answer.model == "m"


def test_streamed_answer_falls_back_to_notes():
    def failing():
        raise llm.AllProvidersFailed("all down")
        yield  # pragma: no cover

    answer = ai.StreamedAnswer(failing(), lambda: "From my notes.")
    assert list(answer) == ["From my notes."] and answer.model == ai.OFFLINE_MODEL


def test_stream_answer_builds_device_messages(monkeypatch):
    seen = {}

    def fake_stream(messages, max_tokens, first=None):
        seen.update(messages=messages, max_tokens=max_tokens)
        yield "m", "[2.1] Mixed."

    monkeypatch.setattr(llm, "chat_stream", fake_stream)
    answer = ai.stream_answer("Why?", "science", "Recently: Fractions.",
                              [{"role": "user", "content": "x"}] * 20)
    assert list(answer) == ["Mixed."]
    assert "BUDDY DEVICE" in seen["messages"][0]["content"]
    assert "Recently: Fractions." in seen["messages"][0]["content"]
    assert len(seen["messages"]) == 2 + 2 * ai.HISTORY_TURNS and seen["max_tokens"] == 220
