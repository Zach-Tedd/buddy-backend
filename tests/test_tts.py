from services import tts


def test_ssml_escapes_text_and_sets_language():
    ssml = tts.build_ssml('Is 3 < 5 & "yes"?', "sw-KE-ZuriNeural")
    assert "xml:lang='sw-KE'" in ssml
    assert "<voice name='sw-KE-ZuriNeural'>" in ssml
    assert "3 &lt; 5 &amp;" in ssml


def test_voice_follows_language():
    assert tts.voice_for("sw") == tts.TTS_VOICE_SW
    assert tts.voice_for("en") == tts.TTS_VOICE_EN


def test_markdown_is_not_read_aloud():
    assert tts.clean_for_speech("**Salt** dissolves\n- in _water_") == "Salt dissolves in water"


def test_short_sentences_are_merged():
    parts = tts.split_sentences("Yes. Salt dissolves in water because water pulls it apart. Try it!")
    assert parts[0].startswith("Yes. Salt dissolves")


def test_azure_request_shape(monkeypatch):
    import asyncio
    import httpx

    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = request.content.decode()
        return httpx.Response(200, content=b"\x01\x02")

    monkeypatch.setattr(tts, "TTS_PROVIDER", "azure")
    monkeypatch.setattr(tts, "AZURE_SPEECH_KEY", "k")
    monkeypatch.setattr(tts, "AZURE_SPEECH_REGION", "southafricanorth")
    monkeypatch.setattr(tts, "_azure_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    pcm = asyncio.run(tts.synthesize("Habari", "sw"))
    assert pcm == b"\x01\x02"
    assert seen["url"] == "https://southafricanorth.tts.speech.microsoft.com/cognitiveservices/v1"
    assert seen["headers"]["X-Microsoft-OutputFormat"] == "raw-16khz-16bit-mono-pcm"
    assert "sw-KE-ZuriNeural" in seen["body"]


def test_sentence_buffer_matches_split_sentences_and_starts_early():
    text = ("Mixed, but not joined. Sand and water share the beaker, but each stays itself. "
            "Why? Because they don't react with each other. Can you name one?")
    buffer = tts.SentenceBuffer()
    out = []
    for i in range(0, len(text), 7):
        out += buffer.add(text[i:i + 7])
    out += buffer.flush()
    assert out[0] == "Mixed, but not joined."          # the key idea goes out alone
    assert " ".join(out) == " ".join(tts.split_sentences(text))
    assert all(len(s) >= 40 for s in out[1:-1])


def test_sentence_buffer_holds_unfinished_text():
    buffer = tts.SentenceBuffer()
    assert buffer.add("A mixture is two or more") == []
    assert buffer.add(" substances. And") == ["A mixture is two or more substances."]
    assert buffer.flush() == ["And"]
