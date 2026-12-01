"""Numbers between screen, speech and learners' answers.

- `to_speech` turns "2 1/4 − 3/5 × 2" into words a voice can read
  ("two and a quarter minus three fifths times two"), because text-to-speech
  can misread symbols (e.g. "3/4" as a date).
- `parse_number` turns what a learner says or types ("five sixths",
  "2 1/2", "2.5", "robo tatu", "KES 150") into an exact Fraction.
"""
import re
from fractions import Fraction

# ---------------------------------------------------------------- English

_EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
             "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
             "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_EN_ORD = {2: "half", 3: "third", 4: "quarter", 5: "fifth", 6: "sixth", 7: "seventh",
           8: "eighth", 9: "ninth", 10: "tenth", 11: "eleventh", 12: "twelfth",
           15: "fifteenth", 16: "sixteenth", 20: "twentieth", 24: "twenty-fourth",
           25: "twenty-fifth", 100: "hundredth"}


def en_number(n: int) -> str:
    if n < 0:
        return "minus " + en_number(-n)
    if n < 20:
        return _EN_UNITS[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _EN_TENS[tens] + (f"-{_EN_UNITS[unit]}" if unit else "")
    if n < 1000:
        h, rest = divmod(n, 100)
        return f"{_EN_UNITS[h]} hundred" + (f" and {en_number(rest)}" if rest else "")
    if n < 1_000_000:
        th, rest = divmod(n, 1000)
        return f"{en_number(th)} thousand" + (
            (" and " if rest < 100 else " ") + en_number(rest) if rest else "")
    return str(n)


def en_fraction(num: int, den: int) -> str:
    if den == 1:
        return en_number(num)
    if den == 2:
        return "one half" if num == 1 else f"{en_number(num)} halves"
    ordinal = _EN_ORD.get(den)
    if ordinal is None:
        return f"{en_number(num)} over {en_number(den)}"
    if den == 4 and num == 1:
        return "one quarter"
    return f"{en_number(num)} {ordinal}" + ("s" if num != 1 else "")


# ---------------------------------------------------------------- Kiswahili

_SW_UNITS = ["sifuri", "moja", "mbili", "tatu", "nne", "tano", "sita", "saba", "nane", "tisa"]
_SW_TENS = ["", "kumi", "ishirini", "thelathini", "arobaini", "hamsini", "sitini",
            "sabini", "themanini", "tisini"]


def sw_number(n: int) -> str:
    if n < 0:
        return "hasi " + sw_number(-n)
    if n < 10:
        return _SW_UNITS[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _SW_TENS[tens] + (f" na {_SW_UNITS[unit]}" if unit else "")
    if n < 1000:
        h, rest = divmod(n, 100)
        return f"mia {_SW_UNITS[h]}" + (f" na {sw_number(rest)}" if rest else "")
    if n < 1_000_000:
        th, rest = divmod(n, 1000)
        return f"elfu {sw_number(th)}" + (f" na {sw_number(rest)}" if rest else "")
    return str(n)


def sw_fraction(num: int, den: int) -> str:
    if den == 1:
        return sw_number(num)
    if (num, den) == (1, 2):
        return "nusu"
    if den == 4:
        return "robo" if num == 1 else f"robo {sw_number(num)}"
    if den == 3:
        return f"theluthi {sw_number(num)}"
    return f"{sw_number(num)} juu ya {sw_number(den)}"


# ---------------------------------------------------------------- to speech

_MIXED = re.compile(r"(?<![\d/])(\d+)\s+(\d+)\s*/\s*(\d+)(?![\d/])")
_FRAC = re.compile(r"(?<![\d/])(\d+)\s*/\s*(\d+)(?![\d/])")
_DEGREES = re.compile(r"(\d+)\s*°\s*C\b")


def to_speech(text: str, language: str = "en") -> str:
    """Rewrites maths symbols as words for text-to-speech."""
    sw = language == "sw"
    num = sw_number if sw else en_number
    frac = sw_fraction if sw else en_fraction

    def mixed(m):
        whole, n, d = int(m[1]), int(m[2]), int(m[3])
        if sw:
            return f"{num(whole)} na {frac(n, d)}"
        part = "a half" if (n, d) == (1, 2) else "a quarter" if (n, d) == (1, 4) else frac(n, d)
        return f"{num(whole)} and {part}"

    text = _MIXED.sub(mixed, text)
    text = _FRAC.sub(lambda m: frac(int(m[1]), int(m[2])), text)
    text = _DEGREES.sub(lambda m: f"{m[1]} " + ("nyuzi za Selsiasi" if sw else "degrees Celsius"), text)
    words = {"×": " mara " if sw else " times ", "÷": " gawanya kwa " if sw else " divided by ",
             "−": " toa " if sw else " minus ", "+": " jumlisha " if sw else " plus ",
             "=": " ni " if sw else " equals ", "°": " nyuzi" if sw else " degrees"}
    for symbol, word in words.items():
        text = text.replace(symbol, word)
    text = text.replace(" ?", "?")
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- parsing

_WORD_NUMBERS = {w: i for i, w in enumerate(_EN_UNITS)}
_WORD_NUMBERS.update({w: i * 10 for i, w in enumerate(_EN_TENS) if w})
_WORD_NUMBERS.update({"a": 1, "an": 1})
_SW_WORD_NUMBERS = {w: i for i, w in enumerate(_SW_UNITS)}
_SW_WORD_NUMBERS.update({w: i * 10 for i, w in enumerate(_SW_TENS) if w})
_DENOMINATORS = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4,
                 "fourth": 4, "fourths": 4, "fifth": 5, "fifths": 5, "sixth": 6, "sixths": 6,
                 "seventh": 7, "sevenths": 7, "eighth": 8, "eighths": 8, "ninth": 9, "ninths": 9,
                 "tenth": 10, "tenths": 10, "eleventh": 11, "elevenths": 11, "twelfth": 12,
                 "twelfths": 12, "twentieth": 20, "twentieths": 20, "hundredth": 100,
                 "hundredths": 100}
_NOISE = re.compile(
    r"\b(kes|ksh|ksh\.|shillings?|shilingi|sh|litres?|lita|packets?|pakiti|acres?|ekari|"
    r"kg|kilo|kilos|grams?|cm|m|km|the answer is|answer|jibu ni|jibu|it is|it's|is|ni|"
    r"i think|nadhani|equals|sawa na)\b")


def _small_number(tokens: list[str], table: dict) -> int | None:
    """Reads a short spoken number like 'twenty five' or 'kumi na mbili'."""
    total, seen, hundreds = 0, False, False
    for tok in tokens:
        if tok in ("and", "na"):
            continue
        if tok == "hundred":
            total = max(total, 1) * 100
        elif tok == "mia":          # Kiswahili: "mia mbili" = 200
            hundreds = True
            continue
        elif tok in table:
            value = table[tok]
            if hundreds:
                value, hundreds = value * 100, False
            total += value
        else:
            return None
        seen = True
    return total if seen else None


def parse_number(text: str) -> Fraction | None:
    """Returns the value a learner gave, or None if it can't be read."""
    s = text.lower().replace(",", "").replace("-", " ").strip()
    s = _NOISE.sub(" ", s)
    s = re.sub(r"[^\w\s/.]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        return None

    m = re.fullmatch(r"(\d+)\s+(\d+)\s*/\s*(\d+)", s) or re.fullmatch(r"(\d+)\s+and\s+(\d+)\s*/\s*(\d+)", s)
    if m and int(m[3]):
        return int(m[1]) + Fraction(int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", s) or re.fullmatch(r"(\d+)\s+(?:over|juu ya)\s+(\d+)", s)
    if m and int(m[2]):
        return Fraction(int(m[1]), int(m[2]))
    m = re.fullmatch(r"\d+(\.\d+)?", s)
    if m:
        return Fraction(s)

    words = s.split()
    # Kiswahili special fractions: nusu, robo, robo tatu, theluthi mbili
    sw_special = {"nusu": Fraction(1, 2), "robo": Fraction(1, 4)}
    if words and words[0] in ("nusu", "robo", "theluthi"):
        base = {"nusu": Fraction(1, 2), "robo": Fraction(1, 4), "theluthi": Fraction(1, 3)}[words[0]]
        if len(words) == 1:
            return base if words[0] != "theluthi" else None
        n = _small_number(words[1:], _SW_WORD_NUMBERS)
        return base * n if n is not None else None
    # "moja na nusu", "mbili na robo"
    if len(words) >= 3 and words[-2] == "na" and words[-1] in sw_special:
        whole = _small_number(words[:-2], _SW_WORD_NUMBERS)
        if whole is not None:
            return whole + sw_special[words[-1]]
    # "two and a half", "one and three quarters"
    if "and" in words:
        i = words.index("and")
        whole = _small_number(words[:i], _WORD_NUMBERS)
        part = parse_number(" ".join(words[i + 1:]))
        if whole is not None and part is not None and part < 1:
            return whole + part
    # "one twenty-fourth": a tens word plus a small ordinal makes one denominator
    if (len(words) >= 2 and words[-1] in _DENOMINATORS and _DENOMINATORS[words[-1]] < 10
            and words[-2] in _EN_TENS[2:]):
        den = _WORD_NUMBERS[words[-2]] + _DENOMINATORS[words[-1]]
        num = _small_number(words[:-2], _WORD_NUMBERS) if len(words) > 2 else 1
        return Fraction(num, den) if num is not None else None
    # "five sixths", "a half", "one quarter"
    if words and words[-1] in _DENOMINATORS:
        num = _small_number(words[:-1], _WORD_NUMBERS) if len(words) > 1 else 1
        if num is not None:
            return Fraction(num, _DENOMINATORS[words[-1]])
    # plain spoken numbers: "fifteen", "one hundred and fifty", "kumi na mbili"
    for table in (_WORD_NUMBERS, _SW_WORD_NUMBERS):
        n = _small_number(words, table)
        if n is not None:
            return Fraction(n)
    return None
