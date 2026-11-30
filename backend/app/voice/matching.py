"""Rank spelling suggestions for already-scoped catalog records."""
from typing import TypeVar

from app.models import Customer, Product
from app.schemas.business import VoiceCandidate, VoiceIssue
from app.voice.lexicon import tokens

Record = TypeVar("Record", Customer, Product)
CANDIDATE_LIMIT = 5


def labels(record: Customer | Product, aliases: dict[str, tuple[str, ...]]) -> list[list[str]]:
    canonical = tokens(record.name)
    return [canonical, *(tokens(alias) for alias in aliases.get(" ".join(canonical), ()))]


def spelling_distance(left: str, right: str, limit: int) -> int | None:
    """Compute edit distance with adjacent swaps, retaining only cells within the limit."""
    if abs(len(left) - len(right)) > limit:
        return None
    outside = limit + 1
    previous = dict(enumerate(range(min(len(right), limit) + 1)))
    two_rows_back: dict[int, int] = {}
    for i, char in enumerate(left, 1):
        row = {0: i} if i <= limit else {}
        for j in range(max(1, i - limit), min(len(right), i + limit) + 1):
            cost = min(previous.get(j, outside) + 1, row.get(j - 1, outside) + 1,
                       previous.get(j - 1, outside) + (char != right[j - 1]))
            if i > 1 and j > 1 and char == right[j - 2] and left[i - 2] == right[j - 1]:
                cost = min(cost, two_rows_back.get(j - 2, outside) + 1)
            if cost <= limit:
                row[j] = cost
        two_rows_back, previous = previous, row
    return previous.get(len(right))


def catalog_order(record: Customer | Product) -> tuple[str, str]:
    return " ".join(tokens(record.name)), str(record.id)


def suggestions(
    mentions: list[list[str]], records: list[Record], aliases: dict[str, tuple[str, ...]],
) -> list[Record]:
    keys = dict.fromkeys("".join(mention) for mention in mentions if 1 <= len(mention) <= 6)
    keys = [key for key in keys if 4 <= len(key) <= 120 and len({char for char in key if char.isalpha()}) >= 2][:12]
    if not keys:
        return []
    ranked: list[tuple[int, tuple[str, str], Record]] = []
    for record in records:
        options = ["".join(label) for label in labels(record, aliases)]
        distances = [
            distance for key in keys for label in options if len(label) >= 4
            if (distance := spelling_distance(key, label, 1 if min(len(key), len(label)) < 8 else 2)) is not None
        ]
        if distances:
            ranked.append((min(distances), catalog_order(record), record))
    ranked.sort(key=lambda entry: entry[:2])
    return [record for _, _, record in ranked[:CANDIDATE_LIMIT]]


def candidate_issue(field: str, description: str, candidates: list[Record]) -> VoiceIssue:
    return VoiceIssue(
        field=field, message=f"Choose the intended {description}." if candidates else f"Provide the {description}.",
        candidates=[VoiceCandidate(id=row.id, name=row.name) for row in candidates[:CANDIDATE_LIMIT]],
    )
