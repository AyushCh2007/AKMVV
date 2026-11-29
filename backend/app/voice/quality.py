"""Conservative quality gate for English, Hindi and Hinglish voice input."""
import unicodedata
from collections.abc import Sequence

from app.core.business_errors import BusinessError

UNUSABLE = "Voice recognition didn't produce usable text. Try again or enter the details manually."
TRANSCRIPT_LIMIT = 2000


def has_loop(parts: Sequence[str], max_period: int, minimum_repeats: int, minimum_width: int) -> bool:
    for start in range(len(parts)):
        for period in range(1, min(max_period, (len(parts) - start) // minimum_repeats) + 1):
            unit = parts[start:start + period]
            if all(part.isdecimal() for part in unit):
                continue
            end = start + period
            while parts[end:end + period] == unit:
                end += period
            width = end - start
            if width >= max(minimum_width, period * minimum_repeats) and width * 5 >= len(parts) * 3:
                return True
    return False


def usable_transcript(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text.strip())
    if not text or len(text) > TRANSCRIPT_LIMIT:
        return False
    supported = unsupported = 0
    words = []
    word = ""
    for char in text.casefold():
        category = unicodedata.category(char)
        dev = "\u0900" <= char <= "\u097f"
        if category.startswith("L") or char.isdecimal():
            if (dev and char != "ॐ") or ("0" <= char <= "9") or unicodedata.name(char, "").startswith("LATIN "):
                supported += 1
            else:
                unsupported += 1
        if category.startswith(("L", "M")) or char.isdecimal():
            word += char
        elif word:
            words.append(word)
            word = ""
    if word:
        words.append(word)
    if not supported or unsupported > supported:
        return False
    if has_loop(words, max_period=4, minimum_repeats=3, minimum_width=3):
        return False
    return not has_loop("".join(words), max_period=12, minimum_repeats=4, minimum_width=12)


def require_usable_transcript(text: str) -> None:
    if not usable_transcript(text):
        raise BusinessError("invalid_transcript", "Enter readable English or Hindi text before continuing.", 422, "transcript")
