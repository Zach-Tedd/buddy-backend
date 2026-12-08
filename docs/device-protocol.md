# Buddy device protocol

How a Buddy device and the backend talk. The firmware and the backend are
built against this file; a change to one side starts with a change here.

Status: **v2**. Section 3 is built on the backend. Sections marked *(new)* are
not built in the firmware yet.

## 1. Connection (built)

1. On boot the device sends `POST /buddy/ota/` with its MAC address in the
   `Device-Id` header.
2. If the MAC is registered and active, the reply carries the WebSocket URL
   and a signed token. Unregistered devices are refused and logged.
3. The device opens `WS /buddy/ws` with `Authorization: Bearer <token>`
   and sends `hello`. The server answers `hello` with its audio settings.

Audio is Opus, 16 kHz mono, 60 ms frames, sent as raw binary WebSocket
messages in both directions.

## 2. Messages the device already understands (built)

These come from the upstream open-source firmware and stay as they are, so
older firmware keeps working.

| Direction | Message | Meaning |
|---|---|---|
| device → server | `{"type":"hello", ...}` | Start of session |
| device → server | `{"type":"listen","state":"start","mode":"auto"}` | Start listening; the server detects the end of speech |
| device → server | `{"type":"listen","state":"stop"}` | Stop listening (manual mode) |
| device → server | `{"type":"abort"}` | Learner interrupted; stop speaking |
| server → device | `{"type":"stt","text":"..."}` | What the learner said |
| server → device | `{"type":"llm","emotion":"thinking"}` | Buddy is working on an answer |
| server → device | `{"type":"tts","state":"start" / "sentence_start" / "stop"}` | Speaking; `sentence_start` carries the text spoken so far |
| server → device | `{"type":"mcp", ...}` | Tool call; used to show a picture by URL |

## 3. Buddy messages *(new)*

Everything the new screens need travels in one message type, `buddy`,
with an `event` field. Firmware that doesn't know `buddy` ignores it.

### 3.1 Server → device

**`state`**: who is signed in and what the home screen offers. Sent after
`hello`, and again whenever any of it changes.

```json
{
  "type": "buddy", "event": "state",
  "learner": {
    "first_name": "Wanjiru",
    "language": "sw",
    "prefs": {"background": "night", "shade": "blush", "accent": "sun"},
    "tour_needed": true
  },
  "subject": "maths",
  "menu": [
    {"id": "maths",     "kind": "subject", "title": {"en": "Maths",     "sw": "Hisabati"}},
    {"id": "science",   "kind": "subject", "title": {"en": "Science",   "sw": "Sayansi"}},
    {"id": "kiswahili", "kind": "subject", "title": {"en": "Kiswahili", "sw": "Kiswahili"}},
    {"id": "quiz",      "kind": "action",  "title": {"en": "Quiz me",   "sw": "Nipe mazoezi"}},
    {"id": "camera",    "kind": "action",  "title": {"en": "Camera",    "sw": "Kamera"}}
  ]
}
```

- `learner` is `null` for a guest. The firmware then keeps its own
  "tour shown" flag and colours for the device.
- `prefs` holds only the settings the learner has chosen; the firmware uses
  its defaults for the rest. Values: `background` night (default) or blush;
  `shade` blush (default), peach or lilac; `accent` sun (default), ocean,
  forest or rose.
- `tour_needed` is true until the learner finishes the tour on any device.
- `menu` is the home screen, in order. The server decides it, so subjects
  can be added without new firmware. Icons are built into the firmware and
  chosen by `id`. An unknown `id` gets a plain circle with its title.

**`show`**: what to put on screen. Sent before Buddy starts speaking, so
the screen and the voice start together.

Answer to a question:

```json
{
  "type": "buddy", "event": "show", "screen": "answer",
  "subject": "science",
  "topic": {"id": "2.1", "title": "Mixtures"},
  "title": "Mixtures",
  "key_idea": "Mixed, but not joined.",
  "text": "Mixed, but not joined. We can separate them again.",
  "visual": {"animation": "mixture"}
}
```

- `title` is short and `text` is one or two sentences. Buddy speaks the
  full answer.
- `title` is the topic's name, or `null` when the answer has no topic.
- `key_idea` is the answer's first sentence, to show large. Answers for the
  device are short (3 or 4 sentences) and open with the key idea.
- `visual` is one of:
  - `{"animation": "<id>"}`, a scene built into the firmware;
  - `{"image": "<url>"}`, a PNG to download, sized for the screen;
  - `null`.

  An unknown animation id is skipped. The server picks it from
  `app/curriculum/g7/visuals.json`, by subject and sub-strand. Animation ids
  so far: `mixture` (Science 2.1), `fraction_parts` (Maths 1.3).

Quiz question:

```json
{
  "type": "buddy", "event": "show", "screen": "quiz",
  "subject": "maths", "topic": {"id": "1.3", "title": "Fractions"},
  "index": 2, "total": 5,
  "question": "Which is bigger: 1/6 or 1/4?",
  "options": [{"key": "A", "text": "1/6"}, {"key": "B", "text": "1/4"}],
  "feedback": null
}
```

- `options` is empty when the answer is a number or spoken.
- `feedback` says how the last answer went: `null` (a new quiz or a repeat),
  `"hint"`, `"correct"`, `"reveal"` or `"unclear"`. `message` is text to show
  with it: the hint, the "say A or B" reminder, or the right answer of the
  question just revealed. It is `null` for `"correct"`. After `"correct"` or
  `"reveal"` the question shown is already the next one.

End of a quiz:

```json
{"type": "buddy", "event": "show", "screen": "quiz_done",
 "subject": "maths", "topic": {"id": "1.3", "title": "Fractions"},
 "correct": 4, "total": 5, "level": "meeting"}
```

`total` counts the questions answered. `level` is the learner's mastery band
for the topic, or `null` for a guest or when the database is slow.

### 3.2 Device → server

| Message | When |
|---|---|
| `{"type":"buddy","event":"select","id":"science"}` | Learner opened a home option with B |
| `{"type":"buddy","event":"answer","key":"A"}` | Learner pressed A or B on a quiz question |
| `{"type":"buddy","event":"sign_in","code":"482915"}` | Camera read a learner card's QR code |
| `{"type":"buddy","event":"sign_out"}` | Learner chose sign out |
| `{"type":"buddy","event":"tour_done"}` | First-time tour finished |
| `{"type":"buddy","event":"prefs","prefs":{"background":"blush","shade":"peach","accent":"ocean"}}` | Learner changed their colours |

`tour_done` and `prefs` are saved to the signed-in learner without a spoken
reply; for a guest the server ignores them. `prefs` may carry only the
settings that changed.

The server answers each one with voice and, where the screen changes, a
`state` or `show` message. Voice commands such as "science", "quiz me" and
"sign out" keep working and produce the same messages.

## 4. Buttons and screens on the device *(new, firmware only)*

| Where | A | B |
|---|---|---|
| Asleep | Wake (no wake word needed) | — |
| Home | Next option | Open option |
| Inside a subject | Back to home | — |
| Quiz with two options | Answer A | Answer B |
| Camera | Back | Take photo |

After waking, conversation is hands-free: the device listens, the server
detects the end of speech, and the device listens again after Buddy
finishes. After 30 seconds without speech the server ends the voice
session and the device goes back to home; after 2 minutes without a button
press it sleeps.

First-time tour: 6 screens, built into the firmware so it works before
sign-in. It plays when `tour_needed` is true, or on a device's first boot
for guests. It replays when the learner says "help" or presses A and B
together.

## 5. Camera *(new, later step)*

The device sends the photo as a JPEG over HTTP to `POST /buddy/photo`,
using the same token as the WebSocket. The server explains it in the open
voice session with a `show` (`screen: "photo"`) and speech. Photos are
never stored.

## 6. Versions

The device includes `"buddy_protocol": 2` in its `hello`. The server sends
`buddy` messages only to devices that declare version 2 or higher, so
devices running older firmware are not affected.

## 7. Conversation memory

Within one connection the server remembers the last four questions and
answers, so follow-ups such as "why?" or "say that again" work. The memory is
cleared when a learner signs in or out. For a signed-in learner the tutor also
knows the topics they practised most recently. Keeping the connection open
between questions keeps the memory and avoids reconnecting.
