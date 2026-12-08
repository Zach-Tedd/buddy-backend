"""Text-to-speech with Kenyan English and Kiswahili voices.

Two providers serve the same Microsoft neural voices:
- "azure": the official Azure Speech REST API. Use this in production.
- "edge": Microsoft Edge's free online voices via edge-tts. No key needed,
  but the endpoint is unofficial and can change or block servers without
  notice, so it is only a development fallback.
"""
import re
from xml.sax.saxutils import escape

import httpx

from config import (
    AZURE_SPEECH_KEY,
    AZURE_SPEECH_REGION,
    TTS_PROVIDER,
    TTS_VOICE_EN,
    TTS_VOICE_SW,
)
from services.audio import mp3_to_pcm

# Azure returns raw PCM in exactly the format the device pipeline uses,
# so no decoding step is needed.
_AZURE_FORMAT = "raw-16khz-16bit-mono-pcm"
_azure_client: httpx.AsyncClient | None = None

_MARKDOWN = re.compile(r"[*_#`>]+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def clean_for_speech(text: str) -> str:
    """Strips Markdown so it is not read aloud."""
    text = _MARKDOWN.sub("", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str, min_chars: int = 40) -> list[str]:
    """Splits text into sentences, merging short ones, so the first audio can
    start playing while later sentences are still being synthesised."""
    chunks: list[str] = []
    for part in _SENTENCE_END.split(text):
        part = part.strip()
        if not part:
            continue
        if chunks and len(chunks[-1]) < min_chars:
            chunks[-1] = f"{chunks[-1]} {part}"
        else:
            chunks.append(part)
    return chunks


class SentenceBuffer:
    """Splits text into sentences as it arrives piece by piece, with the same
    merging of short sentences as split_sentences(), so speaking can start
    while the rest of the answer is still being written."""

    def __init__(self, min_chars: int = 40, first_min_chars: int = 12):
        self.min_chars = min_chars
        # The first sentence goes out sooner, so Buddy starts talking quickly.
        self.first_min_chars = first_min_chars
        self.sent_any = False
        self.buffer = ""   # text after the last complete sentence
        self.held = ""     # complete but short sentences, waiting for more

    def add(self, piece: str) -> list[str]:
        self.buffer += piece
        parts = _SENTENCE_END.split(self.buffer)
        self.buffer = parts[-1]
        ready = []
        for part in parts[:-1]:
            part = clean_for_speech(part)
            if not part:
                continue
            self.held = f"{self.held} {part}".strip()
            if len(self.held) >= (self.min_chars if self.sent_any else self.first_min_chars):
                ready.append(self.held)
                self.held = ""
                self.sent_any = True
        return ready

    def flush(self) -> list[str]:
        rest = clean_for_speech(f"{self.held} {self.buffer}")
        self.held = self.buffer = ""
        return [rest] if rest else []


def voice_for(language: str) -> str:
    return TTS_VOICE_SW if language == "sw" else TTS_VOICE_EN


def build_ssml(text: str, voice: str) -> str:
    lang = "-".join(voice.split("-")[:2])
    return (
        f"<speak version='1.0' xml:lang='{lang}'>"
        f"<voice name='{voice}'>{escape(text)}</voice></speak>"
    )


async def synthesize(text: str, language: str = "en") -> bytes:
    """Returns 16 kHz mono 16-bit PCM for `text`."""
    if TTS_PROVIDER == "azure":
        return await _synthesize_azure(text, voice_for(language))
    return await _synthesize_edge(text, voice_for(language))


async def _synthesize_azure(text: str, voice: str) -> bytes:
    global _azure_client
    if _azure_client is None:
        _azure_client = httpx.AsyncClient(timeout=20)
    response = await _azure_client.post(
        f"https://{AZURE_SPEECH_REGION}.tts.speech.microsoft.com/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": _AZURE_FORMAT,
            "User-Agent": "buddy-backend",
        },
        content=build_ssml(text, voice).encode("utf-8"),
    )
    response.raise_for_status()
    return response.content


async def _synthesize_edge(text: str, voice: str) -> bytes:
    # Imported only when used: edge-tts loads aiohttp, which reads the
    # computer's certificate store at import time and fails on machines with
    # a damaged certificate, even when Azure is the voice in use.
    import edge_tts

    mp3 = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            mp3 += chunk["data"]
    if not mp3:
        return b""
    return mp3_to_pcm(bytes(mp3))
