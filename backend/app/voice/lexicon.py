"""Conservative vocabulary for short English, Hindi and Hinglish shop commands."""
import re
import unicodedata
from decimal import Decimal

UNITS = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "किलो": "kg", "किलोग्राम": "kg", "केजी": "kg", "g": "g", "gm": "g", "gram": "g", "grams": "g",
    "ग्राम": "g", "ग्राम्स": "g", "जीएम": "g",
    "pack": "pack", "packs": "pack", "packet": "pack", "packets": "pack", "पैक": "pack", "पैकेट": "pack",
    "piece": "pcs", "pieces": "pcs", "pcs": "pcs", "पीस": "pcs",
    "l": "L", "liter": "L", "litre": "L", "liters": "L", "litres": "L", "लीटर": "L",
    "ml": "ml", "milliliter": "ml", "milliliters": "ml", "मिलीलीटर": "ml", "एमएल": "ml",
}
PRODUCTS = {
    "rice": ("chawal", "chaawal", "chaval", "chaaval", "चावल", "राइस", "राईस"),
    "sugar": ("chini", "cheeni", "chinni", "चीनी", "शक्कर", "shakkar", "सुगर", "शुगर"),
    "assam tea": ("assam chai", "assamtea", "chai", "tea", "असम चाय", "असम टी", "चाय"),
    "toor dal": ("arhar dal", "tur dal", "अरहर दाल", "तूर दाल"),
    "yellow moong dal": ("moong dal", "mung dal", "मूंग दाल"),
    "whole wheat atta": ("atta", "wheat flour", "gehun ka atta", "आटा", "गेहूं का आटा"),
    "iodised salt": ("namak", "नमक"),
    "jaggery": ("gud", "gur", "गुड़"),
    "mustard oil": ("sarson ka tel", "सरसों का तेल"),
    "turmeric powder": ("haldi", "हल्दी"),
    "cumin seeds": ("jeera", "जीरा"),
    "fennel seeds": ("saunf", "सौंफ"),
}
CUSTOMERS = {"ramesh": ("रमेश", "raamesh"), "meera joshi": ("मीरा जोशी", "mira joshi", "meerajoshi")}
PAYMENTS = {"cash": ("cash", "nakad", "nagad", "नकद", "कैश", "कॅश"),
            "upi": ("upi", "यू पी आई", "यूपीआई"),
            "credit": ("credit", "udhaar", "udhar", "उधार", "क्रेडिट", "क्रेडीट")}
EXPENSES = {
    "Electricity": ("electricity", "electricity bill", "bijli", "बिजली"),
    "Rent": ("rent", "kiraya", "किराया"),
    "Transport": ("transport", "delivery charge", "भाड़ा", "भाड़ा", "bhada"),
    "Wages": ("wages", "salary", "mazdoori", "मजदूरी"),
}

SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "ek": 1, "एक": 1, "do": 2, "दो": 2, "teen": 3, "तीन": 3, "char": 4, "chaar": 4, "चार": 4,
    "paanch": 5, "panch": 5, "पांच": 5, "पाँच": 5, "chhe": 6, "छह": 6, "saat": 7, "सात": 7,
    "aath": 8, "आठ": 8, "nau": 9, "नौ": 9, "das": 10, "दस": 10,
    "gyarah": 11, "ग्यारह": 11, "barah": 12, "बारह": 12, "pandrah": 15, "पंद्रह": 15,
    "terah": 13, "तेरह": 13, "chaudah": 14, "चौदह": 14, "solah": 16, "सोलह": 16,
    "satrah": 17, "सत्रह": 17, "atharah": 18, "अठारह": 18, "unnis": 19, "उन्नीस": 19,
    "pachis": 25, "pachees": 25, "पच्चीस": 25, "paintalis": 45, "पैंतालीस": 45,
    "pachhattar": 75, "पचहत्तर": 75, "pachasi": 85, "pachaasi": 85, "पचासी": 85,
    "athasi": 88, "अट्ठासी": 88, "ninyanve": 99, "निन्यानवे": 99,
    "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फाइव": 5,
    "छः": 6, "अट्ठाईस": 28, "अठाईस": 28, "पैंतालिस": 45,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "bees": 20, "बीस": 20, "tees": 30, "तीस": 30, "chalis": 40,
    "चालीस": 40, "pachas": 50, "pachaas": 50, "पचास": 50, "saath": 60, "साठ": 60,
    "sattar": 70, "सत्तर": 70, "assi": 80, "अस्सी": 80, "एटी": 80, "nabbe": 90, "नब्बे": 90,
}
SCALES = {"hundred": 100, "sau": 100, "सौ": 100, "सो": 100, "हंड्रेड": 100, "हन्ड्रेड": 100,
          "thousand": 1000, "hazaar": 1000, "hazar": 1000, "हजार": 1000, "हज़ार": 1000}
FRACTIONS = {"half": "0.5", "aadha": "0.5", "adha": "0.5", "आधा": "0.5", "dedh": "1.5", "डेढ़": "1.5",
             "dhai": "2.5", "ढाई": "2.5"}
CURRENCY = {"rupee", "rupees", "rs", "₹", "rupaye", "rupay", "rupe", "rupey",
            "रुपये", "रुपए", "रुपया", "रुपे", "रुपें", "रूपे", "रूपए", "रूपये",
            "रूपीस", "रुपीस", "रूपीज", "रुपीज", "रूपीज़", "रुपीज़"}
TOTAL = {"total", "totl", "कुल", "kul", "टोटल", "टॉटल", "तोटल", "तोर्टल"}
NUMBER_CONJUNCTIONS = {"and", "aur", "और", "एंड"}
SEPARATORS = NUMBER_CONJUNCTIONS | {",", "&"}
ALTERNATIVES = {"or", "ya", "या", "ऑर"}
WORDS = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?|[a-z]+|[\u0900-\u0963\u0970-\u097f]+|₹|[,/&]", re.I)
SPELLED_ABBREVIATIONS = {
    ("के", "जी"): "केजी", ("जी", "एम"): "जीएम", ("एम", "एल"): "एमएल", ("यू", "पी", "आई"): "यूपीआई",
}

NUMBER_WORDS = set(SMALL) | set(TENS) | set(SCALES) | set(FRACTIONS)
JOINABLE = (NUMBER_WORDS | set(UNITS) | CURRENCY | TOTAL | SEPARATORS
            | {name for name in PRODUCTS.keys() | CUSTOMERS.keys() if " " not in name}
            | {name for group in (PRODUCTS, CUSTOMERS, PAYMENTS) for values in group.values() for name in values if " " not in name}
            | {"को", "ने", "का", "के", "दिया", "दिए", "में", "रकम", "राशि", "मिलाकर",
               "ko", "ne", "ka", "ke", "diya", "diye", "mein", "me", "rakam", "milakar"})


def split_joined(word: str) -> list[str]:
    if word in JOINABLE or len(word) > 40 or not word.isalpha() and not re.fullmatch(r"[\u0900-\u097f]+", word):
        return [word]
    paths: dict[int, list[list[str]]] = {0: [[]]}
    for end in range(1, len(word) + 1):
        possible = []
        for start in range(end):
            piece = word[start:end]
            if piece in JOINABLE:
                possible.extend(path + [piece] for path in paths.get(start, []) if len(path) < 5)
            if len(possible) >= 2:
                break
        if possible:
            paths[end] = possible[:2]
    solutions = paths.get(len(word), [])
    return solutions[0] if len(solutions) == 1 else [word]


def tokens(text: str) -> list[str]:
    normal = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char
                     for char in unicodedata.normalize("NFKC", text).casefold())
    # Preserve decimal separators and remove only unambiguous thousands separators.
    normal = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", normal)
    words = WORDS.findall(normal)
    result = []
    index = 0
    while index < len(words):
        for width in (3, 2):
            abbreviation = SPELLED_ABBREVIATIONS.get(tuple(words[index:index + width]))
            if abbreviation and index + width <= len(words):
                result.append(abbreviation)
                index += width
                break
        else:
            result.extend(split_joined(words[index]))
            index += 1
    return result


def contains(words: list[str], phrase: str) -> bool:
    parts = tokens(phrase)
    return any(words[index:index + len(parts)] == parts for index in range(len(words) - len(parts) + 1))


def number(words: list[str]) -> Decimal | None:
    if len(words) == 1 and words[0] in FRACTIONS:
        return Decimal(FRACTIONS[words[0]])
    if len(words) == 1 and re.fullmatch(r"[+-]?\d{1,14}(?:\.\d{1,3})?", words[0]):
        return Decimal(words[0])
    if not words:
        return None
    for scale in (1000, 100):
        positions = [index for index, word in enumerate(words) if SCALES.get(word) == scale]
        if positions:
            if len(positions) != 1:
                return None
            index = positions[0]
            left = number(words[:index]) if index else Decimal(1)
            tail = words[index + 1:]
            if tail and tail[0] in NUMBER_CONJUNCTIONS:
                tail = tail[1:]
                if not tail:
                    return None
            right = number(tail) if tail else Decimal(0)
            if left is None or right is None or not 0 <= right < scale or left < 1 or left != int(left):
                return None
            return left * scale + right
    if len(words) == 1:
        value = SMALL.get(words[0], TENS.get(words[0]))
        return Decimal(value) if value is not None else None
    if len(words) == 2 and words[0] in TENS and 1 <= SMALL.get(words[1], 0) <= 9:
        return Decimal(TENS[words[0]] + SMALL[words[1]])
    return None


def before(words: list[str], end: int) -> tuple[Decimal | None, int]:
    start = end
    while start and (words[start - 1] in NUMBER_WORDS or words[start - 1] in NUMBER_CONJUNCTIONS
                     or words[start - 1][:1].lstrip("+-").isdigit()
                     or re.match(r"^[+-]\d", words[start - 1])):
        start -= 1
    while start < end and words[start] in NUMBER_CONJUNCTIONS:
        start += 1
    return number(words[start:end]), start


def bounded(value: Decimal | None, decimals: int) -> Decimal | None:
    if value is None or not Decimal(0) < value < Decimal(10) ** (14 - decimals):
        return None
    return value if value == value.quantize(Decimal(10) ** -decimals) else None
