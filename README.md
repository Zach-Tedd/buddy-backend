# buddy-backend

Backend for **Buddy**, an AI learning companion for Kenyan CBC Junior
Secondary classrooms. Students ask questions — by voice on a Buddy device or
as text — and Buddy answers like a patient tutor: short, simple, grounded in
the curriculum, in English or Kiswahili.

It serves two kinds of clients:

- **Buddy devices** — DFRobot UNIHIKER K10 boards running
  [Buddy firmware](../buddy-firmware), used by voice.
- **Text clients** — anything that can call `POST /api/v1/ask`.

Built with FastAPI, Supabase, an OpenAI-compatible language model (DeepSeek
by default), Groq Whisper, Microsoft neural voices (Azure Speech) and Wikipedia. Every external service is free or free-tier except hosting.

---

## Architecture

```
                 ┌──────────────────────── buddy-backend ────────────────────────┐
 Buddy device    │                                                               │
 (UNIHIKER K10)  │  /buddy/ota/  ── device registered? ── issue session token    │
   │  voice      │                                                               │
   └──WebSocket──┼─▶ /buddy/ws                                                   │
     Opus audio  │     │ decode Opus ─▶ detect end of speech                     │
                 │     │ speech-to-text (Groq Whisper)                           │
                 │     │ picture requested? ─▶ picture pipeline ─▶ device screen │
                 │     ▼                                                         │
 Text client ────┼─▶ /api/v1/ask ──▶  tutor pipeline (DeepSeek)                  │
                 │     │                     ├─▶ detect strand ─▶ diagrams       │
                 │     │                     └─▶ log interaction (Supabase)      │
                 │     ▼                                                         │
                 │   text-to-speech (Kenyan voices)       ─▶ Opus ─▶ device      │
                 └───────────────────────────────────────────────────────────────┘
```

---

## Pipelines

### 1. Tutor pipeline

Shared by voice and text ([services/ai.py](app/services/ai.py)).

1. **Prompt building (at startup).** Science and Maths prompts are built
   from the KICD 2024 maps and teaching content in
   [app/curriculum/](app/curriculum/); Kiswahili and AI Literacy still come
   from [app/content/](app/content/). Each prompt holds the curriculum map,
   a few reviewed explanations for tone, and rules: answer in the learner's
   language, simple words, one Kenyan example, under 100 words (it is read
   aloud), end with one question, stay within scope. The Maths tutor
   explains the first step of a homework problem and asks the learner to try
   the next, rather than handing over answers.
2. **Answer.** The question and the subject's prompt go to the language
   model (`LLM_MODEL`, default DeepSeek `deepseek-flash`). If it fails or
   times out, the backups in `LLM_FALLBACKS` are tried in order; if every
   model is down, Buddy answers from the closest question in its curriculum
   notes, or says honestly that it can't answer right now. Optionally a context note is added, e.g. that a
   picture is on the student's screen.
   On the device, answers are streamed: `DEVICE_LLM` (a fast model) is tried
   first, Buddy starts speaking as soon as the first sentence is written,
   and the tutor sees the last few questions of the conversation. Railway's
   logs show a `Buddy timing:` line for every question.
3. **Topic tag.** The model starts each answer with a hidden sub-strand
   tag like `[2.1]`. It is removed before the answer is shown or spoken and
   records what was taught (older text is still scanned as a fallback).
4. **Logging.** Language, subject, strand and latency are written to
   `interactions`, linked to the session and, if one is signed in, the
   learner. The question and answer text are stored only when
   `STORE_TRANSCRIPTS` is on **and** that learner's consent allows it.

Adding content needs no code: drop a JSON file in the subject folder and
restart.

### 2. Device connection pipeline

[routers/firmware.py](app/routers/firmware.py) implements the server side of
the protocol used by Buddy firmware.

1. **Boot.** The device POSTs to `/buddy/ota/` with its Wi-Fi MAC address.
   If the MAC is registered and active in `devices`, the backend replies with
   the WebSocket URL and a signed session token (HMAC, valid 7 days).
   Unknown MACs are logged so they can be registered.
2. **Connect.** The device opens `/buddy/ws` with the token and sends
   `hello`; the server answers with its audio format (Opus, 16 kHz, mono,
   60 ms frames).
3. **Session.** One WebSocket carries the whole conversation. It closes after
   30 s without speech and the device returns to waiting for its wake word.

### 3. Voice pipeline

One spoken question, from microphone to speaker:

1. **Listen.** After the wake word or a button press, the device streams Opus
   frames. The server decodes them to PCM. In hands-free mode it detects the
   end of the question from loudness (≈0.9 s of quiet after speech); in
   push-to-talk mode the device signals when the button is released.
2. **Transcribe.** The audio goes to Whisper on Groq
   (`whisper-large-v3-turbo`), which handles English and Kiswahili. The
   transcript is shown on the device.
3. **Route.** *"Quiz me"* / *"Nipe mazoezi"* starts practice (below), and
   during practice every reply goes to it. Short requests like *"Let's do
   maths"* or *"Tusome sayansi"* switch subject. Picture requests go through
   the picture pipeline first. Everything else goes to the tutor pipeline.
4. **Speak.** The answer is cleaned of Markdown, split into sentences and
   synthesised with Microsoft neural voices (`sw-KE-ZuriNeural` for Kiswahili,
   `en-KE-AsiliaNeural` for English) in parallel. Each sentence is encoded to
   Opus and streamed in order, paced just ahead of playback so the student
   can interrupt at any time.
5. **Show the text.** With each sentence the device receives everything said
   so far, so the screen shows the answer as a paragraph that grows while
   Buddy speaks.
6. **Log** the interaction in the background.

### 4. Practice pipeline

[services/practice.py](app/services/practice.py), used by voice and by
`/api/v1/practice`. No language model is involved, so it is instant, free
and works during model outages.

1. **Start.** Five items from one sub-strand's content, easiest first.
2. **Ask.** The screen shows the question with symbols (`3/4`); Buddy reads
   it in words ("three quarters"), with options A and B for choice items.
3. **Check.** Answers are matched without a model: letters ("B", "bee"),
   option content ("a quarter", "distillation", "chumvi"), numbers in digits
   or words ("five sixths", "two and a half", "robo tatu", "KES 150"), or
   keywords for spoken items. Unclear answers are asked again, not marked
   wrong.
4. **Hints before answers.** A wrong answer first gets the matching
   misconception explained (once), then the next hint. The answer is given
   only when the hints run out.
5. **Mastery.** Each learning outcome's estimate moves towards the credit
   earned: full without hints, less with each hint, none if revealed.
6. **Commands.** "hint"/"nisaidie", "repeat"/"rudia", "skip"/"ruka",
   "stop"/"acha". A short summary ends the session.
7. **Log.** Each attempt is saved to `quiz_attempts`: item, right or
   wrong, credit and hints used (the learner's words only with consent).

### 5. Picture pipeline

When a student asks to see something — *"Show me a picture of a magnet"*,
*"Nionyeshe mchoro wa moyo"* ([services/images.py](app/services/images.py)):

1. **Detect.** A keyword check (picture, diagram, photo, show me, picha,
   mchoro, nionyeshe, …) decides whether to look further, so ordinary
   questions cost nothing extra.
2. **Understand.** A short DeepSeek call returns what to show as an English
   Wikipedia search term (translating from Kiswahili) and whether it is
   suitable for a 13-year-old. Unsuitable requests (nudity, reproductive
   anatomy, gore, violence, weapons, drugs) are refused and Buddy explains in
   words instead.
3. **Find.** Wikipedia search returns the lead image of the best-matching
   article, restricted to freely licensed images.
4. **Fit.** The image is scaled to the device's picture box (240×147),
   placed on white (many diagrams are transparent) and encoded as PNG — the
   firmware decodes PNG but not JPEG.
5. **Serve.** It is stored in memory under a random ID and served at
   `/buddy/img/<id>.png` for 10 minutes.
6. **Show.** The server sends the device an MCP `tools/call` for
   `self.screen.preview_image` with that URL; the device downloads and shows
   the picture for 60 s.
7. **Explain.** The tutor is told what is on screen, so Buddy says to look at
   the screen and explains the picture. If none was found it says so and
   explains in words.

---

## API

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /` | — | Service status |
| `GET /health` | — | API and database status |
| `POST /api/v1/ask` | `X-Device-ID` + `X-Device-Key` | Text question → answer, strand, diagrams |
| `POST /api/v1/students` | `X-Admin-Key` | Create a student (grades 7–9); returns their learner code |
| `GET /api/v1/students?org_id=&class_section=` | `X-Admin-Key` | List students with learner code and consent status |
| `POST /api/v1/students/<id>/consent` | `X-Admin-Key` | Record a guardian's signed consent form |
| `POST /api/v1/students/<id>/consent/withdraw` | `X-Admin-Key` | Withdraw consent; the learner can no longer sign in |
| `POST /api/v1/practice/start` | `X-Device-ID` + `X-Device-Key` | Start practice: `{"subject": "maths", "language": "en", "learner_code": "482915"}` (code optional) |
| `POST /api/v1/practice/<session>/answer` | `X-Device-ID` + `X-Device-Key` | Answer: `{"response": "B"}` |
| `POST /buddy/ota/` | Registered MAC (`Device-Id`) | Device boot: WebSocket URL + token |
| `WS /buddy/ws` | `Authorization: Bearer <token>` | Device voice session |
| `GET /buddy/img/<id>.png` | Unguessable ID | Pictures for the device screen |

Interactive docs at `/docs` when the server is running.

`POST /api/v1/ask` body:

```json
{ "question": "What is a mixture?", "subject": "science", "grade": 7, "student_id": null }
```

## Data (Supabase)

| Table | Used for |
|---|---|
| `organisations` | Schools; health check |
| `devices` | `device_id` (text clients: any ID with `device_key_hash`; Buddy devices: lowercase MAC), `org_id`, `is_active`, `last_seen_at` |
| `users` | Students (`role = student`) with a `learner_code` |
| `consents` | Signed guardian consent: who signed, which form version, which services may process the child's voice, whether words may be stored, withdrawal date |
| `device_sessions` | One row per learner per sitting on a device: duration and number of turns |
| `interactions` | Every question and answer: language, subject, grade, strand, latency, model, session, learner (question and answer text only with consent) |
| `quiz_attempts` | Every practice attempt: item, right or wrong, credit, hints used |
| `student_progress` | Mastery level per learner and sub-strand, from their last 10 attempts |

The full structure, including tables for features still to come
(assignments, progress, pronunciation, textbook reading, career reports),
is in [db/schema.sql](db/schema.sql). Changes go in `db/migrations/`, one
SQL file per change, run in the Supabase SQL Editor and committed here.

The database only accepts certain values (for example the subject
`mathematics`, not `maths`). Buddy translates its own ids when saving, and
`tests/test_db_rules.py` checks that every value the code writes is allowed
by the rules in `db/schema.sql`.

---

### Learners and consent

1. Create learners with `POST /api/v1/students`. Each gets a 6-digit
   learner code; the last digit is a check digit, so a misheard number is
   rejected instead of signing in the wrong child.
2. Collect the signed consent form from a parent or guardian and record it
   with `POST /api/v1/students/<id>/consent`. `providers` lists the services
   the form names (`deepseek`, `groq`, `azure`, …).
3. Print cards for the class:
   `python scripts/print_learner_cards.py --org <org_id> --class "7 East"`
   writes `learner_cards.html` (name, class, code and QR code) for learners
   with active consent. Open it in a browser and print.
4. On a shared device the learner says "sign in", then reads their code
   ("my code is 482 915", in English or Kiswahili). "Sign out" ends their
   sitting. Devices with `mode = individual` sign in their
   `assigned_student_id` automatically.

Without a valid code and active consent Buddy still answers, but nothing
is linked to a learner. Progress is only recorded for signed-in learners.

## Running locally

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# create .env (see below), then:
cd app
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Copy [.env.example](.env.example) to `.env` and fill it in. Run uvicorn from the `app` folder. `--host 0.0.0.0` lets Buddy devices on
the same Wi-Fi reach the server; allow Python through Windows Firewall on
private networks. Check http://localhost:8000/health.

### Comparing models

```
python scripts/compare_models.py \
  "https://api.deepseek.com|deepseek-flash|DEEPSEEK_API_KEY" \
  "https://api.groq.com/openai/v1|openai/gpt-oss-20b|GROQ_API_KEY"
```

Runs the questions in [scripts/eval_questions.json](scripts/eval_questions.json)
through each model with Buddy's real prompts and writes a CSV with answers,
latency and token counts, plus empty columns for a teacher to score.

### Tests

```
pip install -r requirements-dev.txt
pytest
```

Tests use fakes for Supabase and the AI services, so they need no keys or
network. They also run on every push and pull request (GitHub Actions).

### Environment

| Variable | Required | Notes |
|---|---|---|
| `SUPABASE_URL`, `SUPABASE_KEY` | yes | |
| `LLM_API_KEY` | yes | Language model key (`DEEPSEEK_API_KEY` also accepted) |
| `LLM_BASE_URL`, `LLM_MODEL` | no | Defaults `https://api.deepseek.com`, `deepseek-flash`; any OpenAI-compatible API works |
| `LLM_FALLBACKS` | recommended | Backup models, tried in order: comma-separated `base_url\|model\|KEY_ENV_NAME`, e.g. `https://api.groq.com/openai/v1\|openai/gpt-oss-20b\|GROQ_API_KEY` |
| `DEVICE_LLM` | recommended | A fast model tried first for answers on the device, same form, e.g. `https://api.groq.com/openai/v1\|openai/gpt-oss-120b\|GROQ_API_KEY`. The usual chain follows if it fails |
| `LLM_TIMEOUT_S`, `LLM_COOLDOWN_S` | no | Per-call timeout (default 12 s) and how long a failed model is skipped (default 60 s) |
| `ADMIN_API_KEY` | yes | Admin endpoints |
| `DEVICE_TOKEN_SECRET` | for voice | Long random string; signs device tokens |
| `GROQ_API_KEY` | for voice | Speech-to-text; free key at console.groq.com |
| `WIKIMEDIA_CONTACT` | for pictures | Email or URL put in the User-Agent; Wikipedia blocks anonymous clients |
| `STT_MODEL` | no | Default `whisper-large-v3-turbo` |
| `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | for production voice | Official Azure Speech text-to-speech |
| `TTS_PROVIDER` | no | `azure` or `edge`; defaults to `azure` when a key is set, else `edge` (unofficial, development only) |
| `STORE_TRANSCRIPTS` | no | Master switch, default off. When on, a learner's words are stored only if their consent also allows it |
| `TTS_VOICE_EN`, `TTS_VOICE_SW` | no | Defaults `en-KE-AsiliaNeural`, `sw-KE-ZuriNeural` |
| `DEFAULT_DEVICE_SUBJECT` | no | `science` (default), `kiswahili` or `ai_literacy` |
| `DEVICE_MENU` | no | Device home screen in order, default `maths,science,kiswahili,quiz`. Subjects without a tutor are skipped |
| `PUBLIC_BASE_URL` | no | e.g. `https://buddy.up.railway.app`; otherwise taken from the request |

## Deployment

Deployed on Railway with the [Procfile](Procfile) (Python 3.12). Audio uses
PyAV wheels, which bundle FFmpeg and Opus, and images use Pillow, so no
system packages are needed. Railway supports WebSockets; devices use
`https://<domain>/buddy/ota/` as their OTA URL.

Pictures are held in memory, so they assume a single server instance.

## Buddy devices

1. Build and flash [Buddy firmware](../buddy-firmware) with its OTA URL
   pointing at this backend.
2. On first boot, join the device's **Buddy-XXXX** hotspot and choose the
   school Wi-Fi.
3. Register the device: the backend logs
   `Buddy firmware: unregistered device <mac> requested OTA`. Add a `devices`
   row with `device_id` = that MAC (lowercase, colon-separated), the
   school's `org_id` and `is_active = true`, then restart the device.
4. Say "Hi ESP" or press button A and ask a question.

Firmware that sends `"buddy_protocol": 2` in its `hello` also gets screen
messages (who is signed in, the home menu, answer and quiz screens with
animations) and can send button events, including quiz answers; see
[docs/device-protocol.md](docs/device-protocol.md).

---

## Project layout

```
app/
  main.py               FastAPI app and routers
  config.py             Environment settings
  auth.py               Device keys, admin key, Buddy device tokens
  database.py           Supabase client
  routers/
    ask.py              POST /api/v1/ask
    students.py         Student admin
    practice.py         POST /api/v1/practice
    firmware.py         Buddy devices: OTA, voice WebSocket, pictures
  services/
    ai.py               Subject prompts and tutor call
    llm.py              Language models with failover (from LLM_* settings)
    fallback.py         Answers from curriculum notes when no model is reachable
    curriculum.py       Curriculum v2 loader, validator and prompt helpers
    practice.py         Practice sessions: questions, hints, mastery
    mathspeech.py       Numbers between screen, speech and learners' answers
    tutor.py            Strand detection, interaction logging
    learners.py         Learner codes, sign-in rules, consent checks
    screens.py          Screen messages for new device firmware: state, answers, quizzes
    sessions.py         Device sessions and mastery levels
    content_loader.py   Curriculum loading, prompt summaries, language guess
    stt.py              Speech-to-text (Groq Whisper)
    tts.py              Text-to-speech (Azure Speech or Edge)
    audio.py            Opus/MP3/WAV conversion, end-of-speech detection
    images.py           Picture pipeline (Wikipedia, PNG for the device)
  content/              Kiswahili and AI Literacy content (older format)
  curriculum/           KICD 2024 maps and teaching content (v2); see its README
db/
  schema.sql            Full database structure
  migrations/           One SQL file per change
scripts/
  print_learner_cards.py  Printable learner cards with QR codes
  validate_curriculum.py  Checks every curriculum file
  compare_models.py       Compares language models on eval questions
```

## Known limitations

- Practice content exists for Maths 1.3 and Science 2.1 only, and is a
  draft awaiting teacher and Kiswahili review. Mastery lasts for one session
  until learners are identified (learner cards are planned).
- On the device, practice answers are spoken; answering with the A/B
  buttons needs a firmware change.
- Each question is answered on its own — no conversation memory, and voice
  interactions are not yet linked to a student.
- The Edge voice fallback uses an unofficial endpoint and may break without
  notice; use Azure in production. Groq's free tier is rate-limited.
- Pictures come from Wikipedia lead images: good for objects, organs and
  apparatus, weaker for abstract topics.
- Voice devices are identified by MAC address; an activation-code flow
  would be stronger.
- Student PINs are stored unhashed (no longer returned by the API).
