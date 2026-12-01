"""The language model behind Buddy's answers, with automatic failover.

Providers are tried in order: the primary (LLM_* settings), then each entry
in LLM_FALLBACKS. A provider that just failed is skipped for a short cool-down
so a struck provider doesn't add its timeout to every question. If every
provider fails, `AllProvidersFailed` is raised and the caller falls back to
Buddy's own curriculum notes (see services/ai.py).
"""
import os
import threading
import time
from dataclasses import dataclass

from openai import OpenAI

from config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_COOLDOWN_S,
    LLM_FALLBACKS,
    LLM_MODEL,
    LLM_TIMEOUT_S,
)

MODEL = LLM_MODEL


class AllProvidersFailed(RuntimeError):
    pass


@dataclass
class Provider:
    name: str          # model id, used in logs and the interactions table
    model: str
    client: OpenAI
    failed_at: float = 0.0

    def cooling_down(self, now: float) -> bool:
        return bool(self.failed_at) and now - self.failed_at < LLM_COOLDOWN_S


@dataclass
class Reply:
    text: str
    model: str
    strand_id: str | None = None   # sub-strand the answer taught, if known


def parse_fallbacks(spec: str, env=os.environ) -> list[tuple[str, str, str]]:
    """Parses LLM_FALLBACKS: comma-separated `base_url|model|KEY_ENV_NAME`
    entries, e.g. `https://api.groq.com/openai/v1|openai/gpt-oss-20b|GROQ_API_KEY`.
    Entries whose key variable is unset are skipped with a warning."""
    out = []
    for raw in (spec or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) != 3 or not all(parts):
            print(f"WARNING: ignoring malformed LLM_FALLBACKS entry: {raw!r}")
            continue
        base_url, model, key_env = parts
        key = env.get(key_env)
        if not key:
            print(f"WARNING: LLM fallback {model} skipped: {key_env} is not set")
            continue
        out.append((base_url, model, key))
    return out


def _build_providers() -> list[Provider]:
    entries = [(LLM_BASE_URL, LLM_MODEL, LLM_API_KEY)] + parse_fallbacks(LLM_FALLBACKS)
    # With no fallback, let the SDK retry once; with fallbacks, move on at once.
    retries = 1 if len(entries) == 1 else 0
    return [
        Provider(
            name=model,
            model=model,
            client=OpenAI(api_key=key, base_url=base_url,
                          timeout=LLM_TIMEOUT_S, max_retries=retries),
        )
        for base_url, model, key in entries
    ]


providers: list[Provider] = _build_providers()
_lock = threading.Lock()

# Kept for code that only needs one client (and for existing imports).
client = providers[0].client


def chat(messages: list[dict], max_tokens: int, json_mode: bool = False) -> Reply:
    """Returns the first successful reply. Blocking; run it in a thread from
    async code. Raises AllProvidersFailed if no provider answers."""
    now = time.monotonic()
    ready = [p for p in providers if not p.cooling_down(now)]
    # If everything is cooling down, try them all anyway rather than give up.
    order = ready or list(providers)
    errors = []
    for p in order:
        kwargs = {"model": p.model, "messages": messages, "max_tokens": max_tokens}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            response = p.client.chat.completions.create(**kwargs)
            text = response.choices[0].message.content or ""
            if not text.strip():
                raise ValueError("empty reply")
            with _lock:
                p.failed_at = 0.0
            return Reply(text=text, model=p.name)
        except Exception as e:  # any provider error means: try the next one
            with _lock:
                p.failed_at = time.monotonic()
            errors.append(f"{p.name}: {type(e).__name__}")
            print(f"WARNING: LLM provider {p.name} failed: {e}")
    raise AllProvidersFailed("; ".join(errors))
