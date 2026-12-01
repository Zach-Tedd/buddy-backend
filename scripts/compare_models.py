"""Compares candidate language models on Buddy's real prompts.

Usage (from the repo root, with keys in .env or the environment):

    python scripts/compare_models.py "BASE_URL|MODEL|KEY_ENV_NAME" [...]

Each question in scripts/eval_questions.json is sent to each model with the
same system prompt Buddy uses on devices. Results go to a CSV with the
answer, latency, token counts and word count, plus empty columns
(correct, grade_level, language_ok, notes) for a teacher to fill in.
"""
import csv
import json
import os
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from openai import OpenAI  # noqa: E402

from services.ai import SUBJECT_PROMPTS  # noqa: E402
from services.llm import parse_fallbacks  # noqa: E402


def main(specs: list[str]) -> str:
    models = parse_fallbacks(",".join(specs))
    if not models:
        sys.exit("No usable models: pass BASE_URL|MODEL|KEY_ENV_NAME and set the key.")
    with open(os.path.join(ROOT, "scripts", "eval_questions.json"), encoding="utf-8") as f:
        questions = json.load(f)

    out_path = os.path.join(ROOT, f"model_comparison_{datetime.now():%Y%m%d_%H%M}.csv")
    fields = ["model", "subject", "language", "question", "answer", "words",
              "latency_ms", "prompt_tokens", "completion_tokens", "error",
              "correct", "grade_level", "language_ok", "notes"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for base_url, model, key in models:
            client = OpenAI(api_key=key, base_url=base_url, timeout=30, max_retries=1)
            for q in questions:
                row = {"model": model, "subject": q["subject"],
                       "language": q["language"], "question": q["question"]}
                started = time.monotonic()
                try:
                    r = client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": SUBJECT_PROMPTS[q["subject"]]},
                            {"role": "user", "content": q["question"]},
                        ],
                        max_tokens=350,
                    )
                    answer = r.choices[0].message.content or ""
                    row.update(answer=answer, words=len(answer.split()),
                               prompt_tokens=getattr(r.usage, "prompt_tokens", ""),
                               completion_tokens=getattr(r.usage, "completion_tokens", ""))
                except Exception as e:
                    row["error"] = f"{type(e).__name__}: {e}"
                row["latency_ms"] = int((time.monotonic() - started) * 1000)
                writer.writerow(row)
                print(f"{model:30} {row['latency_ms']:>6} ms  {q['question'][:50]}")
    return out_path


if __name__ == "__main__":
    print("Results written to", main(sys.argv[1:]))
