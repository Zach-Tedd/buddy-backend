"""Learners: card codes, sign-in and consent.

Every learner has a 6-digit code printed on their card (digits and QR). The
last digit is a check digit (Luhn), so a mis-heard or mis-typed code is
rejected instead of signing in the wrong child.

A learner can sign in only on a device of their own school, and only while
a parent's consent is active. Their own words are stored only if the
deployment allows it (STORE_TRANSCRIPTS) and their consent says so.
"""
import random
import re
from datetime import datetime, timezone

from config import STORE_TRANSCRIPTS
from database import supabase

CODE_LENGTH = 6

_DIGIT_WORDS = {
    # English
    # (Sound-alikes such as "to" and "for" are left out: they are ordinary
    # words too, and would turn sentences into wrong codes.)
    "zero": "0", "oh": "0", "one": "1", "two": "2",
    "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9",
    # Kiswahili
    "sifuri": "0", "moja": "1", "mbili": "2", "tatu": "3", "nne": "4", "tano": "5",
    "sita": "6", "saba": "7", "nane": "8", "tisa": "9",
}
_SIGN_IN = re.compile(r"\b(sign ?in|log ?in|my code|my number|ingia|namba yangu|nambari yangu|"
                      r"msimbo wangu)\b", re.I)
_SIGN_OUT = re.compile(r"\b(sign ?out|log ?out|toka|ondoka|nimemaliza)\b", re.I)


# ---------------------------------------------------------------- codes

def _luhn_digit(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:          # doubled positions, counted from the check digit
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def is_valid_code(code: str) -> bool:
    return (len(code) == CODE_LENGTH and code.isdigit()
            and _luhn_digit(code[:-1]) == code[-1])


def new_code(taken: set[str] = frozenset(), rng=random) -> str:
    """A fresh code. Codes don't start with 0, so they are never shortened
    by spreadsheets."""
    while True:
        body = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(CODE_LENGTH - 2))
        code = body + _luhn_digit(body)
        if code not in taken:
            return code


def extract_code(text: str) -> str | None:
    """Finds a learner code in what was said: '482915', '482 915',
    'four eight two nine one five', 'nne nane mbili...'."""
    lowered = text.lower()
    m = re.search(r"(?<!\d)(\d[\d\s-]{4,14}\d)(?!\d)", lowered)
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == CODE_LENGTH:
            return digits
    digits = "".join(_DIGIT_WORDS.get(w, "") if not w.isdigit() else w
                     for w in re.findall(r"[a-z]+|\d", lowered)
                     if w.isdigit() or w in _DIGIT_WORDS)
    return digits if len(digits) == CODE_LENGTH else None


def is_sign_in_request(text: str) -> bool:
    if _SIGN_IN.search(text):
        return True
    # Just the code on its own ("482915").
    code = extract_code(text)
    return bool(code) and len(re.sub(r"[\d\s.,-]", "", text)) == 0


def is_sign_out_request(text: str) -> bool:
    return bool(_SIGN_OUT.search(text)) and len(text.split()) <= 4


# ---------------------------------------------------------------- lookups

LEARNER_FIELDS = ("id, org_id, first_name, grade, class_section, preferred_language, "
                  "is_active, tour_completed_at, ui_prefs")


def find_by_code(code: str) -> dict | None:
    result = supabase.table("users") \
        .select(LEARNER_FIELDS) \
        .eq("learner_code", code) \
        .eq("role", "student") \
        .execute()
    return result.data[0] if result.data else None


def find_by_id(student_id: str) -> dict | None:
    result = supabase.table("users") \
        .select(LEARNER_FIELDS) \
        .eq("id", student_id) \
        .execute()
    return result.data[0] if result.data else None


def active_consent(student_id: str) -> dict | None:
    result = supabase.table("consents") \
        .select("id, store_transcripts, form_version, providers, given_at, withdrawn_at") \
        .eq("student_id", student_id) \
        .is_("withdrawn_at", "null") \
        .order("given_at", desc=True) \
        .limit(1) \
        .execute()
    rows = [r for r in (result.data or []) if not r.get("withdrawn_at")]
    return rows[0] if rows else None


def may_store_words(consent: dict | None) -> bool:
    """Learner's own words are stored only with both switches on."""
    return bool(STORE_TRANSCRIPTS and consent and consent.get("store_transcripts"))


def sign_in(code: str, device: dict) -> tuple[dict | None, dict | None, str]:
    """Returns (learner, consent, problem). problem is "" on success, or one
    of: invalid, unknown, other_school, inactive, no_consent."""
    if not is_valid_code(code):
        return None, None, "invalid"
    learner = find_by_code(code)
    if not learner:
        return None, None, "unknown"
    if learner.get("org_id") != device.get("org_id"):
        return None, None, "other_school"
    if not learner.get("is_active", True):
        return None, None, "inactive"
    consent = active_consent(learner["id"])
    if not consent:
        return None, None, "no_consent"
    return learner, consent, ""


def learner_for_device(device: dict) -> tuple[dict | None, dict | None]:
    """For an 'individual' device assigned to one learner: that learner,
    if they have active consent."""
    if device.get("mode") != "individual" or not device.get("assigned_student_id"):
        return None, None
    learner = find_by_id(device["assigned_student_id"])
    if not learner or learner.get("org_id") != device.get("org_id") or not learner.get("is_active", True):
        return None, None
    consent = active_consent(learner["id"])
    return (learner, consent) if consent else (None, None)


# ---------------------------------------------------------------- device settings

# Screen colours a learner can choose, with the default first.
UI_CHOICES = {
    "background": ("night", "blush"),
    "shade": ("blush", "peach", "lilac"),
    "accent": ("sun", "ocean", "forest", "rose"),
}


def clean_prefs(prefs) -> dict:
    """Keeps only known settings with allowed values."""
    if not isinstance(prefs, dict):
        return {}
    return {k: v for k, v in prefs.items() if k in UI_CHOICES and v in UI_CHOICES[k]}


def mark_tour_done(student_id: str) -> None:
    supabase.table("users").update({"tour_completed_at": now_iso()}) \
        .eq("id", student_id).execute()


def save_prefs(student_id: str, prefs: dict) -> None:
    supabase.table("users").update({"ui_prefs": prefs}).eq("id", student_id).execute()


# ---------------------------------------------------------------- messages

MESSAGES = {
    "welcome": {"en": "Welcome, {name}! What shall we learn today?",
                "sw": "Karibu, {name}! Tujifunze nini leo?"},
    "ask_code": {"en": "Please say the six numbers on your Buddy card.",
                 "sw": "Tafadhali sema namba sita zilizo kwenye kadi yako ya Buddy."},
    "invalid": {"en": "I didn't get that code right. Please say the six numbers on your card again, slowly.",
                "sw": "Sikupata namba hiyo sawasawa. Tafadhali sema namba sita za kadi yako tena, polepole."},
    "unknown": {"en": "I can't find that card. Please check the numbers with your teacher.",
                "sw": "Siipati kadi hiyo. Tafadhali angalia namba hizo na mwalimu wako."},
    "other_school": {"en": "That card belongs to another school, so I can't sign you in here.",
                     "sw": "Kadi hiyo ni ya shule nyingine, kwa hivyo siwezi kukuingiza hapa."},
    "inactive": {"en": "That card isn't active. Please ask your teacher.",
                 "sw": "Kadi hiyo haitumiki. Tafadhali muulize mwalimu wako."},
    "no_consent": {"en": "I can't sign you in yet, because I don't have your parent's permission. "
                         "You can still ask me questions without signing in.",
                   "sw": "Siwezi kukuingiza bado, kwa sababu sina ruhusa ya mzazi wako. "
                         "Bado unaweza kuniuliza maswali bila kuingia."},
    "signed_out": {"en": "Goodbye, {name}! You're signed out.",
                   "sw": "Kwaheri, {name}! Umetoka."},
}


def message(key: str, lang: str, **kw) -> str:
    return MESSAGES[key]["sw" if lang == "sw" else "en"].format(**kw)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
