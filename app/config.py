import os
from dotenv import load_dotenv

load_dotenv()

def _flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY")

# --- Language model --------------------------------------------------------
# Any OpenAI-compatible chat API. Defaults to DeepSeek. Change the provider
# with LLM_BASE_URL + LLM_API_KEY + LLM_MODEL, no code changes needed.
# DEEPSEEK_API_KEY is still accepted so existing deployments keep working.
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-flash")
# Backup providers tried in order when the primary fails or times out:
# comma-separated `base_url|model|KEY_ENV_NAME` entries, e.g.
# https://api.groq.com/openai/v1|openai/gpt-oss-20b|GROQ_API_KEY
LLM_FALLBACKS = os.getenv("LLM_FALLBACKS", "")

# Optional fast model tried first for answers on the Buddy device, in the same
# `base_url|model|KEY_ENV_NAME` form, e.g.
# https://api.groq.com/openai/v1|openai/gpt-oss-120b|GROQ_API_KEY
DEVICE_LLM = os.getenv("DEVICE_LLM", "")
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "12"))
# How long a provider that just failed is skipped before being tried again.
LLM_COOLDOWN_S = float(os.getenv("LLM_COOLDOWN_S", "60"))

if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("Missing SUPABASE_URL or SUPABASE_KEY. Check your .env file.")

if not LLM_API_KEY:
    raise ValueError("Missing LLM_API_KEY (or DEEPSEEK_API_KEY). Check your .env file.")

if not ADMIN_API_KEY:
    raise ValueError("Missing ADMIN_API_KEY. Check your .env file.")

# --- Buddy firmware (voice devices) ---------------------------------------
# These are optional so the text API keeps working without them. The voice
# endpoints refuse to serve devices until they are set.

# Signs the session tokens handed to Buddy firmware devices. Any long random
# string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
DEVICE_TOKEN_SECRET = os.getenv("DEVICE_TOKEN_SECRET")

# Speech-to-text runs on Groq's hosted Whisper (free tier, OpenAI-compatible).
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
STT_MODEL = os.getenv("STT_MODEL", "whisper-large-v3-turbo")

# Text-to-speech. "azure" uses the official Azure Speech API (needs a key and
# region; the free tier is enough for a pilot). "edge" uses Microsoft Edge's
# unofficial online voices (no key, but can break without notice). When
# TTS_PROVIDER is unset, Azure is used if a key is present, otherwise Edge.
AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY")
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION")
TTS_PROVIDER = os.getenv("TTS_PROVIDER") or ("azure" if AZURE_SPEECH_KEY else "edge")
TTS_VOICE_EN = os.getenv("TTS_VOICE_EN", "en-KE-AsiliaNeural")
TTS_VOICE_SW = os.getenv("TTS_VOICE_SW", "sw-KE-ZuriNeural")

if TTS_PROVIDER == "azure" and not (AZURE_SPEECH_KEY and AZURE_SPEECH_REGION):
    raise ValueError("TTS_PROVIDER=azure needs AZURE_SPEECH_KEY and AZURE_SPEECH_REGION.")

# --- Learner privacy ---------------------------------------------------------
# Buddy talks to children. This is the master switch for storing their words:
# when on, a learner's words are stored only if their own recorded consent
# also allows it. When off, nothing is stored for anyone and interactions are
# logged without the question or answer text.
STORE_TRANSCRIPTS = _flag("STORE_TRANSCRIPTS", default=False)

# Subject a voice session starts in. Students can switch by voice.
DEFAULT_DEVICE_SUBJECT = os.getenv("DEFAULT_DEVICE_SUBJECT", "science")

# The device home screen, in order (comma-separated ids). Subjects without a
# tutor are skipped. Ids: maths, science, kiswahili, english, ai_literacy,
# quiz, camera.
DEVICE_MENU = [s.strip() for s in os.getenv(
    "DEVICE_MENU", "maths,science,kiswahili,quiz").split(",") if s.strip()]

# Contact details (an email address or URL) sent in the User-Agent when
# fetching pictures from Wikipedia, which blocks anonymous API clients.
WIKIMEDIA_CONTACT = os.getenv("WIKIMEDIA_CONTACT")

# Optional public base URL (e.g. https://buddy.up.railway.app). When unset,
# the WebSocket URL handed to devices is derived from the incoming request.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL")
