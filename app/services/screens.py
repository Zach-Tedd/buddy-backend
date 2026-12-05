"""What the device's screen shows: the `buddy` messages of the device
protocol (docs/device-protocol.md).

Only devices whose `hello` declares `buddy_protocol` 2 or higher get these
messages; older firmware never sees them.
"""
from config import DEVICE_MENU

PROTOCOL_VERSION = 2

# Everything that can appear on the home screen. The device has an icon for
# each id; the server decides which ones are shown and in what order.
MENU_ITEMS = {
    "maths":       {"kind": "subject", "title": {"en": "Maths", "sw": "Hisabati"}},
    "science":     {"kind": "subject", "title": {"en": "Science", "sw": "Sayansi"}},
    "kiswahili":   {"kind": "subject", "title": {"en": "Kiswahili", "sw": "Kiswahili"}},
    "english":     {"kind": "subject", "title": {"en": "English", "sw": "Kiingereza"}},
    "ai_literacy": {"kind": "subject", "title": {"en": "About AI", "sw": "Akili bandia"}},
    "quiz":        {"kind": "action", "title": {"en": "Quiz me", "sw": "Nipe mazoezi"}},
    "camera":      {"kind": "action", "title": {"en": "Camera", "sw": "Kamera"}},
}


def menu(subjects: set[str], ids: list[str] = DEVICE_MENU) -> list[dict]:
    """The home screen. Subjects without a tutor are left out, so a subject
    listed before its content exists never appears."""
    items = []
    for item_id in ids:
        item = MENU_ITEMS.get(item_id)
        if item is None or (item["kind"] == "subject" and item_id not in subjects):
            continue
        items.append({"id": item_id, **item})
    return items


def is_supported(hello: dict) -> bool:
    try:
        return int(hello.get("buddy_protocol") or 0) >= PROTOCOL_VERSION
    except (TypeError, ValueError):
        return False


def state(learner: dict | None, subject: str, menu_items: list[dict]) -> dict:
    """Who is signed in, the current subject and the home screen."""
    who = None
    if learner:
        who = {
            "first_name": learner.get("first_name"),
            "language": learner.get("preferred_language")
            if learner.get("preferred_language") in ("en", "sw") else None,
        }
    return {"type": "buddy", "event": "state", "learner": who,
            "subject": subject, "menu": menu_items}
