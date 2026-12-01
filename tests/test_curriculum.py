import copy

import pytest

from services import curriculum


def test_every_content_file_is_valid():
    assert curriculum.validate_all() == {}


@pytest.mark.parametrize("subject", ["maths", "science"])
def test_maps_match_kicd_lesson_totals(subject):
    m = curriculum.load_map(7, subject)
    total = sum(s["lessons"] for st in m["strands"] for s in st["sub_strands"])
    assert total == m["total_lessons"] == 150
    assert "kicd.ac.ke" in m["source"]["url"]


def test_science_map_is_the_2024_design():
    m = curriculum.load_map(7, "science")
    ids = [s["id"] for st in m["strands"] for s in st["sub_strands"]]
    assert ids == ["1.1", "1.2", "1.3", "2.1", "2.2", "3.1", "3.2", "4.1", "4.2"]
    _, magnetism = curriculum.find_in_map(m, "4.2")
    assert magnetism["title"] == "Magnetism"


def test_load_sub_strand():
    fractions = curriculum.load_sub_strand(7, "maths", "1.3")
    assert fractions["title"]["en"] == "Fractions"
    assert curriculum.load_sub_strand(7, "maths", "9.9") is None


@pytest.fixture
def fractions():
    return copy.deepcopy(curriculum.load_sub_strand(7, "maths", "1.3"))


def _errors(data):
    return curriculum.validate_sub_strand(data, curriculum.load_map(7, "maths"))


def test_validator_catches_a_wrong_answer_label(fractions):
    fractions["items"][0]["answer"] = "C"
    assert any("answer must be A or B" in e for e in _errors(fractions))


def test_validator_catches_three_choices(fractions):
    fractions["items"][0]["choices"].append({"label": "C", "text": "1/8"})
    assert any("two device buttons" in e for e in _errors(fractions))


def test_validator_catches_hints_that_give_the_answer(fractions):
    item = next(i for i in fractions["items"] if i["type"] == "choice" and i["answer"] == "B"
                and isinstance(i["choices"][1]["text"], str) and len(i["choices"][1]["text"]) > 3)
    item["hints"][0]["en"] = f"It is {item['choices'][1]['text']}."
    assert any("gives away the answer" in e for e in _errors(fractions))


def test_validator_catches_missing_kiswahili(fractions):
    fractions["concepts"][0]["explain"]["sw"] = ""
    assert any("'en' and 'sw'" in e for e in _errors(fractions))


def test_validator_catches_unknown_outcome(fractions):
    fractions["items"][0]["outcome_ids"] = ["1.3.z"]
    assert any("unknown outcome_id" in e for e in _errors(fractions))


def test_validator_requires_a_spoken_version_of_symbols(fractions):
    del fractions["items"][0]["say"]
    assert any("add a 'say' version" in e for e in _errors(fractions))


def test_validator_requires_coverage(fractions):
    fractions["items"] = [i for i in fractions["items"] if "1.3.e" not in i["outcome_ids"]]
    assert any("outcome 1.3.e" in e for e in _errors(fractions))
