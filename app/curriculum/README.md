# Buddy curriculum

Teaching content for Buddy, built on the KICD Junior School curriculum
designs (revised 2024). Content is plain JSON so teachers can review it and
new sub-strands need no code changes.

```
g7/
  maths/
    curriculum.json        KICD map: strands, sub-strands, lessons, outcomes
    1.3-fractions.json     teaching content for one sub-strand
  science/
    curriculum.json
    2.1-mixtures.json
```

## The map (`curriculum.json`)

Copied from the official design: every strand and sub-strand with its
number of lessons, specific learning outcomes (verbatim, ids like `1.3.a`)
and key inquiry questions. The `source` block records the KICD document and
when it was checked. Change it only when KICD revises the design.

## A sub-strand file

| Part | What it holds |
|---|---|
| `title` | Sub-strand title in `en` and `sw` |
| `review` | `status`: `draft` → `teacher_reviewed` → `approved`; `sw_status`: `draft` → `native_reviewed` |
| `concepts` | Short explanations Buddy speaks (≤ 80 words), a Kenyan example, and a check question |
| `worked_examples` | Problems solved step by step |
| `items` | Practice questions (see below) |
| `misconceptions` | Common mistakes and how Buddy corrects them |

Every text Buddy says or shows has both `en` and `sw`.

### Practice items

- `choice`: exactly two options, `A` and `B`, answered with the device's two
  buttons. A wrong option can point to the misconception it reveals.
- `number`: a numeric answer, with `accept` listing equivalent forms
  (`5/2`, `2 1/2`, `2.5`).
- `spoken`: a short spoken answer, marked against `keywords`.

Each item has **2–3 hints** that lead the learner towards the answer
without giving it away. Buddy shows them one at a time, before ever showing
the answer.

If a prompt contains fractions or symbols (`3/4`, `°`, `×`), add a `say`
version written as words, because text-to-speech can misread symbols (for
example "3/4" as a date).

## Rules the checker enforces

Run `python scripts/validate_curriculum.py` (the test suite runs it too):

- ids are unique and start with the sub-strand id (`1.3.c1`, `1.3.i04`…);
- every outcome id exists in the map;
- every skill outcome has at least one practice item (attitude outcomes
  such as "appreciate…" are exempt);
- choice items have exactly A and B, and the right answer has no misconception;
- hints don't contain the answer;
- explanations stay short enough to be read aloud;
- no Markdown symbols in spoken text.

## Review workflow

1. Draft the file and run the checker.
2. A subject teacher reviews accuracy, level and Kenyan context, then sets
   `status` to `teacher_reviewed`.
3. A native Kiswahili speaker reviews every `sw` text, then sets
   `sw_status` to `native_reviewed`.
4. Content is used with learners only once both reviews are done.

## Visuals

`g7/visuals.json` says which built-in device animation (or picture URL)
goes with a sub-strand, by subject:

```json
{"science": {"2.1": {"animation": "mixture"}}}
```

The device shows it with answers on that sub-strand. Only add an animation
id the firmware has; the device skips ids it doesn't know.
