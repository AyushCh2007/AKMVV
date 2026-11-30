"""Recognize short questions for one current catalog value."""
import re
from typing import Literal

from app.core.business_errors import BusinessError
from app.voice.lexicon import ALTERNATIVES, SEPARATORS, tokens

QueryKind = Literal["stock", "balance"]
AMOUNT_WORDS = "kitna|kitni|kitne|कितना|कितनी|कितने"
QUESTION_WORDS = set(AMOUNT_WORDS.split("|")) | {"kya", "क्या", "kab", "कब", "kaunsa", "कौनसा"}
QUESTION_START = {
    "how", "what", "who", "when", "where", "which", "why", "show", "tell", "list", "check",
    "is", "are", "do", "does", "did", "can", "could", "would", "have", "has", "any",
    "stock", "inventory", "balance", "profit", "analytics", "report", "current",
}
QUERY_END = {"left", "remaining", "available", "stock", "inventory", "balance", "dues", "owe",
             "bacha", "bachi", "bache", "बचा", "बची", "बचे"}
BLOCKED_NAME_WORDS = ALTERNATIVES | SEPARATORS | QUESTION_WORDS | {
    "yesterday", "tomorrow", "last", "previous", "ago", "before", "as", "kal", "कल", "पिछले", "पिछली",
    "sold", "bought", "purchase", "paid", "becha", "kharida", "बेचा", "खरीदा", "repaid",
    "how", "what", "owe", "owing",
}
PATTERNS: tuple[tuple[QueryKind, re.Pattern[str]], ...] = (
    ("balance", re.compile(r"how much does (?P<name>.+?) owe")),
    ("balance", re.compile(
        rf"(?P<name>.+?) (?:ka|का) (?:{AMOUNT_WORDS}) (?:udhaar|udhar|उधार) (?:baaki|baki|बाकी)(?: hai| है)?"
    )),
    ("stock", re.compile(r"how much (?P<name>.+?) (?:(?:is )?left|do i have)")),
    ("stock", re.compile(
        rf"(?:{AMOUNT_WORDS}) (?P<name>.+?) (?:bacha|bachi|bache|बचा|बची|बचे)"
        r"(?: hai| (?:(?:हुआ|हुई|हुए) )?(?:है|हैं))?"
    )),
)


def looks_like_query(words: list[str]) -> bool:
    first = next((word for word in words if word not in {"please", "कृपया"}), "")
    return (
        first in QUESTION_START
        or not QUESTION_WORDS.isdisjoint(words)
        or bool(words and words[-1] in QUERY_END)
    )


def question_in_transaction() -> BusinessError:
    return BusinessError("voice_question_requires_query", "Use Ask a question to look up a shop value.", 422, "transcript")


def parse_query(transcript: str) -> tuple[QueryKind, list[str]]:
    words = tokens(transcript)
    if words[:1] in (["please"], ["कृपया"]):
        words = words[1:]
    text = " ".join(words)
    for kind, pattern in PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            name = match["name"].split()
            if len(name) <= 6 and BLOCKED_NAME_WORDS.isdisjoint(name):
                return kind, name
            break
    raise BusinessError(
        "unsupported_voice_query",
        "Ask for the current stock of one product or the current outstanding balance of one customer.",
        422, "transcript",
    )
