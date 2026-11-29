from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError
from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, Product
from app.schemas.business import DraftInput, DraftRead, VoiceContext
from app.schemas.voice import Corrected, Correction
from app.services import drafts
from app.voice.lexicon import CURRENCY, CUSTOMERS, PAYMENTS, PRODUCTS, TOTAL, UNITS, bounded, number, tokens
from app.voice.parser import catalog_price, matches, methods, parse, preferred_amount
from app.voice.quality import require_usable_transcript

CORRECTION_LIMIT = 2


def products(session: Session) -> list[Product]:
    return list(session.scalars(select(Product).where(
        Product.shop_id == DEMO_SHOP_ID, Product.active,
    ).order_by(Product.normalized_name, Product.id)))


def customers(session: Session) -> list[Customer]:
    return list(session.scalars(select(Customer).where(
        Customer.shop_id == DEMO_SHOP_ID, Customer.active,
    ).order_by(Customer.normalized_name, Customer.id)))


def parse_draft(session: Session, session_id: UUID, transcript: str) -> DraftRead:
    require_usable_transcript(transcript)
    with session.begin():
        data, voice = parse(transcript, products(session), customers(session))
        return drafts.insert_draft(session, session_id, data, voice)


def exact_match(words: list[str], pool, aliases):
    choices = matches(words, pool, aliases, exact=True)
    return choices[0] if len(choices) == 1 else None


def correct_field(session: Session, data: DraftInput, context: VoiceContext, field: str, transcript: str) -> bool:
    words = tokens(transcript)
    if field == "customer_id":
        if data.type not in {"sale", "credit", "repayment"} or data.type == "sale" and data.payment_method != "credit":
            raise BusinessError("invalid_correction_field", "This transaction does not need a customer.", 422, "field")
        customer = exact_match(words, customers(session), CUSTOMERS)
        if customer:
            data.customer_id = customer.id
        return customer is not None
    if field == "payment_method":
        if data.type not in {"sale", "repayment"}:
            raise BusinessError("invalid_correction_field", "This transaction does not have a payment field.", 422, "field")
        choices = methods(words)
        # Accept a short field answer. Sentences such as "not cash" are ambiguous.
        if len(choices) != 1 or not any(words == tokens(alias) for alias in PAYMENTS[choices[0]]):
            return False
        if choices[0] == "credit" and data.type == "repayment":
            return False
        data.payment_method = choices[0]
        if data.type == "sale" and choices[0] != "credit":
            data.customer_id = None
            context.issues = [issue for issue in context.issues if issue.field != "customer_id"]
        return True
    if field == "amount":
        value = bounded(number([word for word in words if word not in CURRENCY and word not in TOTAL]), 2)
        if value is not None:
            data.amount = value
            if data.type == "purchase" and len(data.items or []) == 1 and context.price_sources.get("0") == "spoken_total":
                line = data.items[0]
                line.unit_price = bounded(value / line.quantity, 2) if line.quantity else None
                if line.unit_price is None:
                    context.price_sources.pop("0", None)
        return value is not None

    _, index_text, attribute = field.split(".")
    index = int(index_text)
    if index >= len(data.items or []):
        raise BusinessError("invalid_correction_field", "Choose an existing item.", 422, "field")
    current = data.items[index]
    key = str(index)
    product_pool = products(session) if attribute in {"product_id", "unit"} else []
    product = next((row for row in product_pool if row.id == current.product_id), None)
    if attribute == "quantity":
        unit = UNITS.get(words[-1]) if words else None
        if unit is not None and current.unit != unit:
            return False
        value = bounded(number(words[:-1] if unit else words), 3)
        if value is None:
            return False
        current.quantity = value
        # A purchase cost derived from the original amount needs review if quantity changes.
    elif attribute == "unit_price":
        value = bounded(number([word for word in words if word not in CURRENCY]), 2)
        if value is None:
            return False
        current.unit_price = value
        context.price_sources[key] = "spoken"
    elif attribute == "product_id":
        selected = exact_match(words, product_pool, PRODUCTS)
        if selected is None:
            return False
        current.product_id = selected.id
        if data.type == "sale" and current.unit is not None and (current.unit_price is None or context.price_sources.get(key) == "catalog"):
            current.unit_price = catalog_price(selected, current.unit)
            if current.unit_price is not None:
                context.price_sources[key] = "catalog"
            else:
                context.price_sources.pop(key, None)
    elif attribute == "unit":
        unit = UNITS.get(words[0]) if len(words) == 1 else None
        if unit is None:
            return False
        if product and unit != product.unit and not ({unit, product.unit} <= {"kg", "g"} or {unit, product.unit} <= {"L", "ml"}):
            return False
        if unit != current.unit:
            current.unit = unit
            if data.type == "sale" and product and (current.unit_price is None or context.price_sources.get(key) == "catalog"):
                current.unit_price = catalog_price(product, unit)
                if current.unit_price is not None:
                    context.price_sources[key] = "catalog"
                else:
                    context.price_sources.pop(key, None)
            else:
                current.unit_price = None
                context.price_sources.pop(key, None)
    return True


def correct_draft(session: Session, draft_id: UUID, session_id: UUID, correction: Correction) -> Corrected:
    require_usable_transcript(correction.transcript)
    with session.begin():
        draft = drafts.load_draft(session, draft_id, session_id, lock=True)
        drafts.require_pending(draft, correction.version)
        if draft.voice_context is None:
            raise BusinessError("not_voice_draft", "Open a voice draft to make a spoken correction.")
        field = correction.field
        count = draft.correction_counts.get(field, 0)
        if count >= CORRECTION_LIMIT:
            raise BusinessError("correction_limit", "Edit this field manually. Two spoken attempts have already failed.")
        data = DraftInput.model_validate(draft.payload)
        context = VoiceContext.model_validate(draft.voice_context)
        applied = correct_field(session, data, context, field, correction.transcript)
        if applied:
            context.issues = [issue for issue in context.issues if issue.field != field]
            draft.voice_context = context.model_dump(mode="json")
            draft.payload = data.model_dump(mode="json", exclude_none=True)
            feedback = "Correction applied. Review the latest details."
        else:
            draft.correction_counts = draft.correction_counts | {field: count + 1}
            feedback = ("Edit this field manually. Two spoken attempts have failed." if count + 1 == CORRECTION_LIMIT
                        else "I couldn't identify that answer. Try once more or edit manually.")
        draft.version += 1
        return Corrected(draft=drafts.preview(session, draft), applied=applied, message=feedback)
