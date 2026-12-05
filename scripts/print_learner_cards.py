"""Makes printable learner cards (HTML) for one school or class.

Usage, from the repo root (needs SUPABASE_URL and SUPABASE_KEY in .env):

    python scripts/print_learner_cards.py --org ORG_ID [--class "7 East"]

Writes learner_cards.html: open it in a browser and print (A4, 10 cards a
page). Only learners with active parental consent get a card, since a card
is what signs a learner in to Buddy. Each card shows the first name, class,
the 6-digit code and a QR code of it; no surname, PIN or other details.
"""
import argparse
import html
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import segno  # noqa: E402

from database import supabase  # noqa: E402

CARD = """<div class="card">
  <div class="top"><span class="brand">Buddy</span><span class="class">{klass}</span></div>
  <div class="body">
    <div><div class="name">{name}</div><div class="code">{code}</div></div>
    {qr}
  </div>
</div>"""

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Buddy learner cards</title>
<style>
  @page {{ size: A4; margin: 10mm; }}
  body {{ font-family: Arial, Helvetica, sans-serif; margin: 0; color: #1a1a1a; }}
  .grid {{ display: grid; grid-template-columns: repeat(2, 85.6mm); gap: 6mm; }}
  .card {{ width: 85.6mm; height: 54mm; box-sizing: border-box; border: 0.3mm solid #bbb;
          border-radius: 3mm; padding: 4mm 5mm; display: flex; flex-direction: column;
          justify-content: space-between; break-inside: avoid; }}
  .top {{ display: flex; justify-content: space-between; font-size: 9pt; color: #555; }}
  .brand {{ font-weight: bold; letter-spacing: 0.5pt; }}
  .body {{ display: flex; justify-content: space-between; align-items: flex-end; }}
  .name {{ font-size: 16pt; font-weight: bold; margin-bottom: 2mm; }}
  .code {{ font-size: 20pt; letter-spacing: 1.5pt; font-family: "Courier New", monospace; }}
  .body svg {{ width: 28mm; height: 28mm; }}
</style></head>
<body><div class="grid">{cards}</div></body></html>"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", required=True, help="organisation (school) id")
    parser.add_argument("--class", dest="klass", help='class section, e.g. "7 East"')
    parser.add_argument("--out", default="learner_cards.html")
    args = parser.parse_args()

    query = supabase.table("users") \
        .select("id, first_name, grade, class_section, learner_code, is_active") \
        .eq("org_id", args.org).eq("role", "student")
    if args.klass:
        query = query.eq("class_section", args.klass)
    students = [s for s in (query.execute().data or []) if s.get("is_active") and s.get("learner_code")]

    consents = supabase.table("consents").select("student_id, withdrawn_at") \
        .in_("student_id", [s["id"] for s in students] or ["-"]).execute().data or []
    consented = {c["student_id"] for c in consents if not c.get("withdrawn_at")}

    cards, skipped = [], []
    for s in sorted(students, key=lambda s: (s.get("class_section") or "", s["first_name"])):
        if s["id"] not in consented:
            skipped.append(s["first_name"])
            continue
        code = s["learner_code"]
        qr = segno.make(code, error="m").svg_inline(scale=4, border=0)
        cards.append(CARD.format(
            klass=html.escape(s.get("class_section") or f"Grade {s.get('grade') or ''}"),
            name=html.escape(s["first_name"]),
            code=f"{code[:3]} {code[3:]}",
            qr=qr,
        ))

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(PAGE.format(cards="\n".join(cards)))
    print(f"Wrote {len(cards)} cards to {args.out}")
    if skipped:
        print(f"No card (no active consent yet): {', '.join(skipped)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
