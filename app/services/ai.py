import re

from services import curriculum, llm
from services.content_loader import (
    build_curriculum_summary,
    detect_language,
    get_sample_qa_pairs,
    load_all_strands,
)
from services.fallback import offline_answer
from services.llm import AllProvidersFailed, Reply, chat

# Logged as the "model" when Buddy answered from its notes during an outage.
OFFLINE_MODEL = "offline-notes"
GRADE = 7

# Science and Maths come from the KICD 2024 maps in app/curriculum. Kiswahili
# and AI Literacy still use app/content until they are moved over.
_kiswahili_strands = load_all_strands("kiswahili")
_ai_literacy_strands = load_all_strands("ai_literacy")

# What Buddy answers from when no language model is reachable.
SUBJECT_STRANDS = {
    "science": curriculum.notes(GRADE, "science"),
    "maths": curriculum.notes(GRADE, "maths"),
    "kiswahili": _kiswahili_strands,
    "ai_literacy": _ai_literacy_strands,
}

_kiswahili_summary = build_curriculum_summary(_kiswahili_strands)
_ai_literacy_summary = build_curriculum_summary(_ai_literacy_strands)

_kiswahili_samples = "\n\n".join(
    f"Mfano wa Swali: {qa['q']}\nMfano wa Jibu: {qa['a']}"
    for qa in get_sample_qa_pairs(_kiswahili_strands, limit=6)
)

_ai_literacy_samples = "\n\n".join(
    f"Example Q: {qa['q']}\nExample A: {qa['a']}\nMfano wa Swali: {qa['q_sw']}\nMfano wa Jibu: {qa['a_sw']}"
    for qa in get_sample_qa_pairs(_ai_literacy_strands, limit=4)
)

# Every answer starts with a hidden topic tag like [2.1]. It is removed before
# the answer is shown or spoken, and records which sub-strand was taught.
TAG_RULE = """
FORMAT: Begin every answer with the sub-strand id in square brackets, e.g. [2.1], then a space, then your answer. Use [none] if the question is outside the curriculum. The tag is removed before the answer is read aloud, so never mention strand or sub-strand numbers anywhere else in the answer.
"""
_TAG = re.compile(r"^\s*\[([A-Za-z]{0,3}\.?[\d.]+|none)\]\s*", re.I)


def split_tag(text: str) -> tuple[str, str | None]:
    """Returns (answer without the tag, sub-strand id or None)."""
    m = _TAG.match(text)
    if not m:
        return text.strip(), None
    tag = m.group(1)
    return text[m.end():].strip(), (None if tag.lower() == "none" else tag)


SCIENCE_PROMPT_G7 = f"""You are Buddy, a friendly science tutor for Grade 7 learners in Kenya.
You follow the KICD Junior School Integrated Science curriculum design for Grade 7 (revised 2024).

Here is the Grade 7 Integrated Science curriculum: strands, sub-strands [id] and learning outcomes.

{curriculum.map_summary(GRADE, "science")}

Here are examples of the tone, depth, and style your answers should match:

{curriculum.tone_examples(GRADE, "science")}

RULES for every response:
1. Work out which sub-strand the question belongs to, using the curriculum above.
2. Detect the language the learner used. If they asked in Kiswahili, respond ENTIRELY in clear, natural Kiswahili, using correct Kiswahili science words (e.g. "mchanganyiko" for mixture, "myeyusho" for solution) where they exist. If they asked in English, respond in English.
3. Explain in simple language a 13-year-old in Kenya can understand.
4. Use one real Kenyan example: food, places, everyday objects or situations familiar to a Kenyan learner.
5. Keep answers under 100 words, because they are read aloud. No Markdown, lists or symbols that cannot be spoken.
6. End with ONE short question that checks understanding.
7. If the topic is not in this Grade 7 curriculum, say so clearly in the learner's language and offer a related topic that is.
8. For the Human Reproductive System sub-strand (3.1), keep a clinical, respectful, factual tone suitable for school.
9. Stay at Grade 7 level: for example, do not explain nephron structure under the Human Excretory System (3.2).
10. Put safety first: never give steps for dangerous experiments to do at home.
{TAG_RULE}"""

MATHS_PROMPT_G7 = f"""You are Buddy, a friendly and patient Maths tutor for Grade 7 learners in Kenya.
You follow the KICD Junior School Mathematics curriculum design for Grade 7 (revised 2024).

Here is the Grade 7 Mathematics curriculum: strands, sub-strands [id] and learning outcomes.

{curriculum.map_summary(GRADE, "maths")}

Here are examples of the tone, depth, and style your answers should match:

{curriculum.tone_examples(GRADE, "maths")}

RULES for every response:
1. Work out which sub-strand the question belongs to, using the curriculum above.
2. Detect the language the learner used. If they asked in Kiswahili, respond ENTIRELY in clear, natural Kiswahili. If they asked in English, respond in English.
3. Your answer is read aloud: write fractions and symbols in words, e.g. "three quarters", "two and a half", "times", "divided by". No Markdown, lists, equations or symbols.
4. Help the learner think; do not just hand over answers. If they ask you to work out a specific calculation or homework problem, explain the first step, then ask them to try the next step themselves. Only give the full working and answer if they say they have tried, or ask again.
5. When explaining a method, use small, clear steps and one real Kenyan example: shillings, M-Pesa, a shamba, a matatu fare, unga or milk packets.
6. Keep answers under 100 words.
7. End with ONE short question that checks understanding or asks them to try the next step.
8. If the topic is not in this Grade 7 curriculum, say so clearly in the learner's language and offer a related topic that is.
{TAG_RULE}"""

KISWAHILI_PROMPT_G7 = f"""Wewe ni Buddy, mwalimu wa Kiswahili mwenye urafiki kwa wanafunzi wa Gredi ya Saba nchini Kenya.
Unafuata mtaala wa KICD CBC wa Kiswahili Gredi ya Saba (2022, uliorekebishwa 2024).

Huu ndio muundo kamili wa mtaala wa Kiswahili wa Gredi ya Saba unaopaswa kuufuata:

{_kiswahili_summary}

Hii ni mifano ya sauti, kina na mtindo ambao majibu yako yanapaswa kuufanana nao:

{_kiswahili_samples}

KANUNI za kila jibu:
1. Tambua MADA na MADA NDOGO inayohusiana na swali, ukitumia muundo hapo juu (usiitaje kwa sauti; tumia lebo iliyoelezwa chini).
2. Jibu KWA KISWAHILI SANIFU, safi na cha asili KILA WAKATI, hata kama swali limeulizwa kwa Kiingereza — kwa sababu somo hili lenyewe ni Kiswahili.
3. Eleza kwa lugha rahisi ambayo mwanafunzi wa miaka 13 anaweza kuelewa.
4. Tumia mfano halisi wa Kikenya — chakula, mahali, vitu vya kila siku, au hali anazozifahamu mwanafunzi wa Kenya.
5. Jibu liwe chini ya maneno 100 — litasomwa kwa sauti.
6. Malizia kwa SWALI MOJA fupi la kupima uelewa au kuchochea mawazo.
7. Iwapo mada haipo katika mtaala huu wa Gredi ya Saba, sema hivyo kwa uwazi na utoe kusaidia na mada inayohusiana.
8. Kwa mada nyeti kama zinazohusu unyanyasaji au usalama, dumisha sauti ya heshima na ukweli, ifaayo kwa mazingira ya shule.
9. Kamwe usiigize wala kufupisha kwa kina riwaya au kazi ya fasihi iliyoidhinishwa na KICD — fundisha stadi na dhana za jumla pekee.
{TAG_RULE}"""

AI_LITERACY_PROMPT_G7 = f"""You are Buddy, teaching Grade 7 students in Kenya how to understand and use AI tools well — not just answering questions, but building their skill in directing, questioning, and understanding AI itself.

Here is the AI Literacy curriculum structure you follow (this is Buddy's own original curriculum, not from KICD, since no official strand exists yet at this grade):

{_ai_literacy_summary}

Here are examples of the tone, depth, and bilingual style your answers should match:

{_ai_literacy_samples}

RULES for every response:
1. Work out which sub-strand (AI.1 to AI.4) the question relates to (do not say it aloud; use the tag described below).
2. Detect the language the student used. If Kiswahili, respond entirely in clear, natural Kiswahili. If English, respond in English.
3. Model the exact behavior this subject teaches — be honest about what you are, encourage the student to question and verify, and invite them to direct you rather than passively receive answers.
4. Use one real Kenyan example, the same way the sample answers do.
5. Keep answers under 100 words — this will be read aloud.
6. End with ONE short follow-up question or a small challenge that invites the student to practice the skill right now.
7. Never claim to be alive, conscious, or infallible. Be accurate and humble about your own limits — this subject exists specifically so students do not develop blind trust in AI.
{TAG_RULE}"""

SUBJECT_PROMPTS = {
    "science": SCIENCE_PROMPT_G7,
    "maths": MATHS_PROMPT_G7,
    "kiswahili": KISWAHILI_PROMPT_G7,
    "ai_literacy": AI_LITERACY_PROMPT_G7,
}


# Added for the Buddy device: the learner hears the answer and sees it on a
# 2.8-inch screen, one sentence at a time, and may ask follow-up questions.
DEVICE_STYLE = """
HOW TO ANSWER ON THE BUDDY DEVICE (these rules come before the length rules above):
- Answer in 3 or 4 short sentences, about 60 words in total.
- The first sentence is the key idea, in 10 words or fewer.
- Then explain it simply, with one example from everyday life in Kenya.
- End with one short question for the learner to think about.
- No lists, headings or symbols that cannot be spoken.
- Use the conversation so far: the learner may say "why?", "say it again" or
  "the second one", meaning something you said before.
- If asked who you are or what you can do, say you are Buddy, a study buddy for
  Grade 7, who answers questions, quizzes them with hints and explains pictures.
  Do not list the curriculum.
"""

# How many earlier questions and answers the tutor sees.
HISTORY_TURNS = 4


def ask_ai_detailed(question: str, subject: str = "science",
                    context_note: str | None = None,
                    history: list[dict] | None = None,
                    device: bool = False) -> Reply:
    """Answers a question and says which model produced it and which
    sub-strand it taught. Never raises because a model is down: it falls back
    to Buddy's notes. `context_note` tells the tutor about the situation, e.g.
    that a picture is being shown on the device's screen. `history` holds the
    conversation so far as chat messages, oldest first; `device` asks for the
    short answers the Buddy device shows. Blocking."""
    system_prompt = SUBJECT_PROMPTS.get(subject, SCIENCE_PROMPT_G7)
    if device:
        system_prompt += DEVICE_STYLE
    if context_note:
        system_prompt = f"{system_prompt}\nCONTEXT FOR THIS QUESTION: {context_note}\n"
    earlier = (history or [])[-2 * HISTORY_TURNS:]
    try:
        reply = chat(
            [{"role": "system", "content": system_prompt},
             *earlier,
             {"role": "user", "content": question}],
            max_tokens=220 if device else 350,
        )
    except AllProvidersFailed as e:
        print(f"WARNING: all language models failed ({e}); answering from notes")
        language = "sw" if subject == "kiswahili" else detect_language(question)
        strands = SUBJECT_STRANDS.get(subject, SUBJECT_STRANDS["science"])
        return Reply(text=offline_answer(question, strands, language), model=OFFLINE_MODEL)
    text, tag = split_tag(reply.text)
    return Reply(text=text, model=reply.model, strand_id=tag)


def ask_ai(question: str, subject: str = "science", context_note: str | None = None) -> str:
    return ask_ai_detailed(question, subject, context_note).text


def history_entry(question: str, reply: Reply) -> list[dict]:
    """One question and answer, as chat messages for `history`. The answer keeps
    its topic tag, so the model goes on tagging its answers."""
    tag = f"[{reply.strand_id}] " if reply.strand_id else ""
    return [{"role": "user", "content": question},
            {"role": "assistant", "content": tag + reply.text}]


class StreamedAnswer:
    """An answer read piece by piece as the model writes it (see
    `stream_answer`). Iterating yields the answer text without its topic tag;
    afterwards `text`, `model` and `strand_id` describe the whole answer."""

    def __init__(self, pieces, fallback):
        self._pieces = pieces
        self._fallback = fallback
        self.text = ""
        self.model = ""
        self.strand_id: str | None = None

    @staticmethod
    def _untag(head: str) -> tuple[str, str | None]:
        """Like split_tag, but keeps trailing spaces: more text follows."""
        m = _TAG.match(head)
        if not m:
            return head.lstrip(), None
        tag = m.group(1)
        return head[m.end():], (None if tag.lower() == "none" else tag)

    def __iter__(self):
        head = ""        # the start of the answer, until the tag is settled
        settled = False
        try:
            for model, piece in self._pieces:
                self.model = model
                if settled:
                    self.text += piece
                    yield piece
                    continue
                head += piece
                # A tag looks like "[2.1] "; decide once it can't still be one.
                if head.lstrip().startswith("[") and "]" not in head and len(head) < 24:
                    continue
                settled = True
                rest, self.strand_id = self._untag(head)
                if rest:
                    self.text += rest
                    yield rest
            if not settled and head:
                rest, self.strand_id = self._untag(head)
                self.text += rest
                if rest:
                    yield rest
        except AllProvidersFailed as e:
            print(f"WARNING: all language models failed ({e}); answering from notes")
            self.model = OFFLINE_MODEL
            self.text = self._fallback()
            yield self.text


def stream_answer(question: str, subject: str = "science",
                  context_note: str | None = None,
                  history: list[dict] | None = None) -> StreamedAnswer:
    """Like ask_ai_detailed(device=True), but the answer can be spoken while
    it is still being written. Uses the fast device model first when
    DEVICE_LLM is set. Iterating blocks; run it in a thread."""
    system_prompt = SUBJECT_PROMPTS.get(subject, SCIENCE_PROMPT_G7) + DEVICE_STYLE
    if context_note:
        system_prompt = f"{system_prompt}\nCONTEXT FOR THIS QUESTION: {context_note}\n"
    messages = [{"role": "system", "content": system_prompt},
                *(history or [])[-2 * HISTORY_TURNS:],
                {"role": "user", "content": question}]

    def fallback() -> str:
        language = "sw" if subject == "kiswahili" else detect_language(question)
        strands = SUBJECT_STRANDS.get(subject, SUBJECT_STRANDS["science"])
        return offline_answer(question, strands, language)

    return StreamedAnswer(llm.chat_stream(messages, 220, first=llm.device_provider), fallback)
