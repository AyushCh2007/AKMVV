"""Extract draft fields without performing inventory or ledger mutations."""
import re
from decimal import Decimal
from uuid import UUID

from app.core.business_errors import BusinessError
from app.models import Customer, Product
from app.schemas.business import DraftInput, DraftItem, VoiceContext, VoiceIssue
from app.voice.lexicon import (
    ALTERNATIVES, CURRENCY, CUSTOMERS, EXPENSES, NUMBER_WORDS, PAYMENTS, PRODUCTS, SEPARATORS, TOTAL, UNITS,
    before, bounded, contains, number, tokens,
)
from app.voice.matching import Record, candidate_issue, catalog_order, labels, suggestions
from app.voice.query import looks_like_query, question_in_transaction

PURCHASE = ("bought", "purchase", "purchased", "kharida", "kharide", "खरीदा", "खरीदे")
SALE = ("sold", "sale", "becha", "bechi", "बेचा", "बेची", "सोल्ड")
CREDIT = ("add credit", "add udhaar", "standalone credit", "udhaar jodo", "उधार जोड़ो", "उधार लिखो", "ऐड क्रेडिट")
REPAYMENT = ("paid", "repaid", "repayment", "diye", "दिए", "दिये", "chukaya", "चुकाया", "पेड", "रीपेमेंट")
ITEM_END = SEPARATORS | ALTERNATIVES | CURRENCY | TOTAL | set(PURCHASE + SALE) | {
    "to", "for", "from", "at", "on", "in", "with", "per",
    "ka", "ke", "ko", "se", "mein", "me", "par", "diya",
    "का", "के", "को", "से", "में", "पर", "दिया", "supplier", "rate", "दर",
} | {alias for aliases in PAYMENTS.values() for alias in aliases}


def matches(words: list[str], records: list[Record], aliases: dict[str, tuple[str, ...]], *, exact: bool) -> list[Record]:
    spans = []
    for record in records:
        for label_words in labels(record, aliases):
            if not label_words:
                continue
            if exact:
                if words == label_words:
                    spans.append((0, len(words), record))
                continue
            for start in range(len(words) - len(label_words) + 1):
                end = start + len(label_words)
                if words[start:end] == label_words:
                    spans.append((start, end, record))
    choices = []
    for start, end, record in spans:
        if record not in choices and not any(
            low <= start and end <= high and (start, end) != (low, high) for low, high, _ in spans
        ):
            choices.append(record)
    return choices


def entity(field: str, choices: list[Record], description: str, context: VoiceContext, *, suggested: list[Record] | None = None) -> Record | None:
    if len(choices) == 1:
        return choices[0]
    candidates = sorted(choices, key=catalog_order) if choices else suggested or []
    context.issues.append(candidate_issue(field, description, candidates))
    return None


def customer_mentions(words: list[str]) -> list[list[str]]:
    after = {"to", "for", "from"}
    before_name = {"ne", "ने", "ko", "को", "paid", "repaid"}
    boundaries = ITEM_END | NUMBER_WORDS | set(REPAYMENT) | before_name | {"just", "credit"}
    mentions = []
    for index, word in enumerate(words):
        if word in after:
            phrase = words[index + 1:index + 8]
        elif word in before_name:
            end = index - 1 if index and words[index - 1] == "just" else index
            phrase = words[max(0, end - 7):end][::-1]
        else:
            continue
        stop = next((i for i, value in enumerate(phrase) if value in boundaries or value.lstrip("+-")[:1].isdigit()), len(phrase))
        name = phrase[:stop]
        mentions.append(name if word in after else name[::-1])
    return mentions


def methods(words: list[str]) -> list[str]:
    if any(word in {"not", "nahi", "nahin", "नहीं", "मत", "नॉट"} for word in words):
        return []
    return [method for method, aliases in PAYMENTS.items() if any(contains(words, alias) for alias in aliases)]


def amounts(words: list[str]) -> tuple[list[Decimal], list[Decimal]]:
    stated_totals, unmarked = [], []
    for index, word in enumerate(words):
        if word not in CURRENCY:
            continue
        value, start = before(words, index)
        end = index
        if value is None and word in {"₹", "rs"}:
            start = index
            for candidate in range(index + 1, min(len(words), index + 7) + 1):
                parsed = number(words[index + 1:candidate])
                if parsed is not None:
                    value, end = parsed, candidate - 1
        if value is None:
            continue
        after = words[end + 1:end + 4]
        if (after and (after[0] in {"per", "/"} or after[0] in UNITS or
                       after[:1] in (["prati"], ["प्रति"], ["each"]))
                or words[max(0, start - 1):start] in (["at"], ["rate"], ["दर"])):
            continue
        values = stated_totals if words[max(0, start - 1):start] and words[start - 1] in TOTAL else unmarked
        values.append(value)
    return stated_totals, unmarked


def explicit_price(words: list[str]) -> Decimal | None:
    prices = []
    for index, word in enumerate(words):
        if word not in CURRENCY:
            continue
        value, start = before(words, index)
        after = words[index + 1:index + 2]
        if after and (after[0] in UNITS or after[0] in {"per", "/", "each", "prati", "प्रति"}) or (
            start and words[start - 1] in {"at", "rate", "दर"}
        ):
            prices.append(value)
    if not prices:
        for index, word in enumerate(words):
            if word in {"per", "/", "each", "prati", "प्रति"}:
                value, _ = before(words, index)
                if value is not None:
                    prices.append(value)
    return bounded(prices[0], 2) if len(prices) == 1 else None


def catalog_price(product: Product, unit: str | None) -> Decimal | None:
    if unit == product.unit:
        return product.selling_price
    factors = {("kg", "g"): Decimal("0.001"), ("L", "ml"): Decimal("0.001"),
               ("g", "kg"): Decimal(1000), ("ml", "L"): Decimal(1000)}
    factor = factors.get((product.unit, unit))
    return bounded(product.selling_price * factor, 2) if factor is not None else None


def item_spans(words: list[str]) -> list[tuple[int, int, Decimal | None]]:
    spans = []
    for index, word in enumerate(words):
        if word not in UNITS:
            continue
        value, start = before(words, index)
        prefix = words[max(0, start - 2):index]
        if prefix and any(token in CURRENCY or token in {"per", "प्रति", "/"} for token in prefix):
            continue
        if index + 1 == len(words) or words[index + 1] in ITEM_END:
            continue
        spans.append((start, index, value))
    return spans


def extract_items(words: list[str], products: list[Product], context: VoiceContext, sale: bool) -> list[DraftItem]:
    spans = item_spans(words)
    items = []
    for index, (_, unit_index, value) in enumerate(spans[:100]):
        next_start = spans[index + 1][0] if index + 1 < len(spans) else len(words)
        following = words[unit_index + 1:next_start]
        if following[:1] == ["of"]:
            following = following[1:]
        end = next((i for i, word in enumerate(following) if word in ITEM_END or word[0].isdigit()), len(following))
        name = following[:end]
        choices = matches(name, products, PRODUCTS, exact=True)
        product = entity(f"items.{index}.product_id", choices, "product", context,
                         suggested=suggestions([name], products, PRODUCTS) if not choices else None)
        unit = UNITS[words[unit_index]]
        price = explicit_price(following[end:])
        source = "spoken"
        # Ambiguous price markers must not silently fall back to the catalog.
        if sale and price is None and product is not None and not any(
            word in {"per", "rate", "दर", "each", "prati", "प्रति", "/"} for word in following[end:]
        ):
            price, source = catalog_price(product, unit), "catalog"
        if price is not None:
            context.price_sources[str(index)] = source
        items.append(DraftItem(product_id=product.id if product else None, quantity=bounded(value, 3), unit=unit, unit_price=price))
    if not items:
        # Preserve an exact catalog name even when the spoken quantity or unit is missing.
        choices = matches(words, products, PRODUCTS, exact=False)
        nearby = []
        if not choices:
            start = next((i + 1 for i, word in enumerate(words) if word in SALE + PURCHASE), len(words))
            while start < len(words) and (words[start] in NUMBER_WORDS or words[start][:1].isdigit()):
                start += 1
            phrase = words[start:start + 7]
            stop = next((i for i, word in enumerate(phrase) if word in ITEM_END or word[:1].isdigit()), len(phrase))
            nearby = suggestions([phrase[:stop]], products, PRODUCTS)
        product = entity("items.0.product_id", choices, "product", context, suggested=nearby)
        quantity = None
        if product:
            for alias in (product.name, *PRODUCTS.get(" ".join(tokens(product.name)), ())):
                first = tokens(alias)
                match = next((i for i in range(len(words)) if words[i:i + len(first)] == first), None)
                if match is not None:
                    quantity = bounded(before(words, match)[0], 3)
                    break
        context.issues.append(VoiceIssue(field="items.0.unit", message="Provide the item unit."))
        items.append(DraftItem(product_id=product.id if product else None, quantity=quantity))
    return items


def preferred_amount(words: list[str]) -> tuple[Decimal | None, bool]:
    markers = [index for index, word in enumerate(words) if word in TOTAL]
    if markers:
        values = []
        boundaries = CURRENCY | TOTAL | {",", "on", "in", "mein", "में", "का", "ka", "received", "paid", "diya", "दिया"} | {
            alias for aliases in PAYMENTS.values() for alias in aliases
        }
        introductions = CURRENCY | {"of", "is", "amount", "rakam", "रकम", "राशि", "milakar", "मिलाकर"}
        for marker in markers:
            start = marker + 1
            while start < len(words) and words[start] in introductions:
                start += 1
            end = next((i for i in range(start, len(words)) if words[i] in boundaries), len(words))
            value = bounded(number(words[start:end]), 2)
            following = words[end + 1:end + 2]
            trailing_number = (end < len(words) and words[end] in CURRENCY and following
                               and (following[0] in ALTERNATIVES or number(following) is not None))
            if value is None or trailing_number:
                # A readable prefix is not a complete spoken total.
                return None, True
            values.append(value)
        _, unmarked = amounts(words)
        candidates = list(dict.fromkeys(values + unmarked))
    else:
        _, unmarked = amounts(words)
        if unmarked and any(word in CURRENCY and words[index + 1] in ALTERNATIVES
                            for index, word in enumerate(words[:-1])):
            return None, True
        candidates = list(dict.fromkeys(unmarked))
    value = bounded(candidates[0], 2) if len(candidates) == 1 else None
    return value, bool(candidates and value is None)


def parse_repayment_follow_up(transcript: str, customer_id: UUID) -> tuple[DraftInput, VoiceContext]:
    words = tokens(transcript)
    invalid = BusinessError(
        "invalid_repayment_follow_up",
        "Say one repayment for the selected customer, without a name, or clear the context and start a new command.",
        422, "transcript",
    )
    if (not words or not re.fullmatch(r"[a-zA-Z\d\u0900-\u097f₹+\-.,!&\s]+", transcript)
            or re.search(r"[+-](?!\d)", transcript)):
        raise invalid
    subject, *details = words
    if subject in {"he", "she"}:
        if details[:1] == ["just"]:
            details = details[1:]
        if details[:1] not in (["paid"], ["repaid"]):
            raise invalid
        details = details[1:]
    elif subject in {"usne", "उसने"}:
        if not details or details[-1] not in {"diye", "die", "दिए", "दिये", "chukaya", "चुकाया"}:
            raise invalid
        details = details[:-1]
        if details[:1] in (["abhi"], ["अभी"]):
            details = details[1:]
    else:
        raise invalid

    payment_tokens = {part for names in PAYMENTS.values() for alias in names for part in tokens(alias)}
    connectors = {"in", "by", "with", "se", "में", "mein", "से"}
    split = next((i for i, word in enumerate(details) if word in payment_tokens | connectors), len(details))
    amount_words, payment_words = details[:split], details[split:]
    if any(word not in NUMBER_WORDS | CURRENCY | SEPARATORS | ALTERNATIVES and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", word)
           for word in amount_words):
        raise invalid
    if any(word not in payment_tokens | connectors | SEPARATORS | ALTERNATIVES for word in payment_words):
        raise invalid
    amount_parts = [word for word in amount_words if word not in CURRENCY]
    markers = [i for i, word in enumerate(amount_words) if word in CURRENCY]
    amount = bounded(number(amount_parts), 2) if markers in ([], [0], [len(amount_words) - 1]) else None
    choices = methods(payment_words)
    payment = choices[0] if choices in (["cash"], ["upi"]) and not ALTERNATIVES.intersection(payment_words) else None
    context = VoiceContext()
    if amount is None:
        context.issues.append(VoiceIssue(field="amount", message="Provide one clear repayment amount in rupees."))
    if payment is None:
        context.issues.append(VoiceIssue(field="payment_method", message="Choose cash or UPI for this repayment."))
    return DraftInput(type="repayment", customer_id=customer_id, amount=amount, payment_method=payment), context


def parse(transcript: str, products: list[Product], customers: list[Customer]) -> tuple[DraftInput, VoiceContext]:
    words = tokens(transcript)
    if looks_like_query(words):
        raise question_in_transaction()
    payment = methods(words)
    name_matches = matches(words, customers, CUSTOMERS, exact=False)
    category = next((label for label, names in EXPENSES.items() if any(contains(words, alias) for alias in names)), None)
    amount, unclear_amount = preferred_amount(words)
    context = VoiceContext()

    purchase_command = any(contains(words, phrase) for phrase in PURCHASE)
    sale_command = any(contains(words, phrase) for phrase in SALE)
    if purchase_command and sale_command:
        raise BusinessError("ambiguous_command", "Say one purchase or sale at a time.", 422, "transcript")
    if purchase_command:
        kind = "purchase"
    elif any(contains(words, phrase) for phrase in CREDIT) or (
        not item_spans(words) and "credit" in payment and amount is not None
        and any(word in {"add", "record", "jodo", "जोड़ो", "लिखो"} for word in words)
    ):
        kind = "credit"
    elif sale_command or item_spans(words):
        kind = "sale"
    elif category or any(word in {"expense", "kharcha", "खर्च", "खर्चा"} for word in words):
        kind = "expense"
    elif any(contains(words, phrase) for phrase in REPAYMENT) and (
        name_matches or any(word in {"ne", "ने", "repaid", "repayment"} for word in words)
        or any(word in {"cash", "upi", "नकद"} for word in words)
    ):
        kind = "repayment"
    else:
        raise BusinessError("unrecognized_command", "Name a sale, purchase, expense, credit or repayment and try again.", 422, "transcript")

    if any(mark in transcript for mark in "?？"):
        raise question_in_transaction()

    if unclear_amount:
        context.issues.append(VoiceIssue(field="amount", message="Provide one clear total in rupees."))
    values = {"type": kind, "amount": amount}
    if kind in {"sale", "repayment"}:
        allowed = payment if kind == "sale" else [method for method in payment if method != "credit"]
        if len(payment) == 1 and len(allowed) == 1:
            values["payment_method"] = allowed[0]
        else:
            context.issues.append(VoiceIssue(field="payment_method", message="Say the payment method clearly."))
    if kind in {"credit", "repayment"} or kind == "sale" and values.get("payment_method") == "credit":
        customer = entity("customer_id", name_matches, "customer", context,
                          suggested=suggestions(customer_mentions(words), customers, CUSTOMERS) if not name_matches else None)
        if customer:
            values["customer_id"] = customer.id
    elif kind == "sale" and "payment_method" not in values and len(name_matches) == 1:
        # Keep a recognized name available if the merchant resolves the payment to credit.
        values["customer_id"] = name_matches[0].id
    if kind in {"sale", "purchase"}:
        spans = item_spans(words)
        if any(any(word in ALTERNATIVES for word in words[left[1] + 1:right[0]])
               for left, right in zip(spans, spans[1:])):
            context.issues.append(VoiceIssue(field="items", message="Check which items belong in this transaction."))
        items = extract_items(words, products, context, sale=kind == "sale")
        if kind == "purchase":
            if (len(items) == 1 and amount is not None and items[0].unit_price is None and items[0].quantity
                    and not any(word in {"per", "rate", "दर", "each", "prati", "प्रति", "/"} for word in words)):
                price = bounded(amount / items[0].quantity, 2)
                if price is not None:
                    items[0].unit_price = price
                    context.price_sources["0"] = "spoken_total"
            for index, word in enumerate(words):
                if word not in {"from", "se", "से", "supplier"}:
                    continue
                if word in {"from", "supplier"}:
                    tail = words[index + 1:]
                    end = next((i for i, token in enumerate(tail) if token in ITEM_END or token[0].isdigit()), len(tail))
                    supplier = " ".join(tail[:end])
                else:
                    prefix = words[:index]
                    start = max((i for i, token in enumerate(prefix) if token in ITEM_END), default=-1)
                    # A suffix marker may be part of a price phrase; require a leading supplier name.
                    supplier = " ".join(prefix) if start == -1 and not any(token[0].isdigit() for token in prefix) else ""
                if 0 < len(supplier) <= 120:
                    values["supplier_name"] = supplier
                    break
        values["items"] = items
    if kind == "expense" and category:
        values.update(category=category, description=category + " bill" if category == "Electricity" else category)

    return DraftInput.model_validate(values), context
