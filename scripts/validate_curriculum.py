"""Checks every curriculum file and prints any problems.

Usage, from the repo root:  python scripts/validate_curriculum.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from services import curriculum  # noqa: E402


def main() -> int:
    problems = curriculum.validate_all()
    if not problems:
        print("All curriculum files are valid.")
        return 0
    for path, errors in problems.items():
        print(path)
        for e in errors:
            print("  -", e)
    return 1


if __name__ == "__main__":
    sys.exit(main())
