from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError, missing
from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, Draft, Product, Transaction
from app.schemas.business import DraftInput, DraftRead, VoiceCandidate, VoiceContext
from app.schemas.voice import (
    BalanceAnswer, CandidateSelection, Corrected, Correction, QueryClarification, StockAnswer, VoiceQuery, VoiceQueryResult,
)
from app.services import catalog, drafts
from app.voice.lexicon import CURRENCY, CUSTOMERS, PAYMENTS, PRODUCTS, TOTAL, UNITS, bounded, number, tokens
from app.voice.matching import Record, candidate_issue, catalog_order, suggestions
from app.voice.parser import catalog_price, matches, methods, parse, parse_repayment_follow_up
from app.voice.query import parse_query
from app.voice.quality import require_usable_transcript

CORRECTION_LIMIT = 2
REPAYMENT_CONTEXT_TTL = timedelta(minutes=30)


def products(session: Session) -> list[Product]:
    return list(session.scalars(select(Product).where(
        Product.shop_id == DEMO_SHOP_ID, Product.active,
    ).order_by(Product.normalized_name, Product.id)))


def customers(session: Session) -> list[Customer]:
    return list(session.scalars(select(Customer).where(
        Customer.shop_id == DEMO_SHOP_ID, Customer.active,
    ).order_by(Customer.normalized_name, Customer.id)))


def repayment_source(session: Session, session_id: UUID, draft_id: UUID) -> tuple[Customer, datetime]:
    source = session.execute(
        select(Customer, Transaction.created_at)
        .select_from(Draft)
        .join(Transaction, (Transaction.shop_id == Draft.shop_id) & (Transaction.id == Draft.committed_transaction_id))
        .join(Customer, (Customer.shop_id == Transaction.shop_id) & (Customer.id == Transaction.customer_id))
        .where(Draft.id == draft_id, Draft.shop_id == DEMO_SHOP_ID, Draft.session_id == session_id,
               Draft.type == "sale", Draft.status == "committed", Draft.voice_context.is_not(None),
               Transaction.type == "sale", Transaction.payment_method == "credit",
               Transaction.status == "posted", Transaction.reversal_of.is_(None), Customer.active)
    ).one_or_none()
    if source is None:
        raise missing("Eligible voice credit sale")
    customer, posted_at = source
    expires_at = posted_at + REPAYMENT_CONTEXT_TTL
    if datetime.now(UTC) >= expires_at:
        raise BusinessError("repayment_context_expired", "This sale is too old for a voice follow-up. Use a new command.", 409)
    return customer, expires_at


def parse_draft(session: Session, session_id: UUID, transcript: str, source_draft_id: UUID | None = None) -> DraftRead:
    require_usable_transcript(transcript)
    with session.begin():
        if source_draft_id is None:
            data, voice = parse(transcript, products(session), customers(session))
        else:
            customer, _ = repayment_source(session, session_id, source_draft_id)
            data, voice = parse_repayment_follow_up(transcript, customer.id)
        return drafts.insert_draft(session, session_id, data, voice)


def query_entity(
    words: list[str], pool: list[Record], aliases: dict[str, tuple[str, ...]], candidate_id: UUID | None,
    field: str, description: str,
) -> Record | QueryClarification:
    exact = matches(words, pool, aliases, exact=True)
    if len(exact) == 1 and candidate_id is None:
        return exact[0]
    options = sorted(exact, key=catalog_order) if exact else suggestions([words], pool, aliases)
    issue = candidate_issue(field, description, options)
    if candidate_id is not None:
        if len(exact) != 1 and any(option.id == candidate_id for option in issue.candidates):
            return next(record for record in options if record.id == candidate_id)
        raise BusinessError("candidate_unavailable", "That suggestion is unavailable. Ask the question again.", field=field)
    if not options:
        raise missing(f"Matching {description}")
    return QueryClarification(kind="stock" if field == "product_id" else "balance", issue=issue)


def answer_query(session: Session, data: VoiceQuery) -> VoiceQueryResult:
    require_usable_transcript(data.transcript)
    kind, words = parse_query(data.transcript)
    session.execute(text("SET TRANSACTION READ ONLY"))
    if kind == "stock":
        selected = query_entity(words, products(session), PRODUCTS, data.candidate_id, "product_id", "product")
        if isinstance(selected, QueryClarification):
            return selected
        product = catalog.read_product(session, selected.id)
        if product is None or not product.active:
            raise missing("Product")
        return StockAnswer(entity=VoiceCandidate(id=product.id, name=product.name), quantity=product.stock_qty, unit=product.unit)
    selected = query_entity(words, customers(session), CUSTOMERS, data.candidate_id, "customer_id", "customer")
    if isinstance(selected, QueryClarification):
        return selected
    customer = catalog.read_customer(session, selected.id)
    if customer is None or not customer.active:
        raise missing("Customer")
    return BalanceAnswer(entity=VoiceCandidate(id=customer.id, name=customer.name), balance=customer.balance)


def correction_entity(
    words: list[str], pool: list[Record], aliases: dict[str, tuple[str, ...]],
    context: VoiceContext, field: str, description: str, candidate_id: UUID | None,
) -> Record | None:
    if candidate_id is not None:
        offered = any(issue.field == field and any(choice.id == candidate_id for choice in issue.candidates)
                      for issue in context.issues)
        selected = next((row for row in pool if row.id == candidate_id), None) if offered else None
        if selected is None:
            raise BusinessError("candidate_unavailable", "That suggestion is unavailable. Choose another or edit manually.", field=field)
        return selected
    choices = matches(words, pool, aliases, exact=True)
    if len(choices) == 1:
        return choices[0]
    candidates = sorted(choices, key=catalog_order) if choices else suggestions([words], pool, aliases)
    if candidates:
        context.issues = [issue for issue in context.issues if issue.field != field]
        context.issues.append(candidate_issue(field, description, candidates))
    return None


def correct_field(session: Session, data: DraftInput, context: VoiceContext, correction: Correction | CandidateSelection) -> bool:
    field = correction.field
    words = tokens(correction.transcript) if isinstance(correction, Correction) else []
    candidate_id = correction.candidate_id if isinstance(correction, CandidateSelection) else None
    if field == "customer_id":
        if data.type not in {"sale", "credit", "repayment"} or data.type == "sale" and data.payment_method != "credit":
            raise BusinessError("invalid_correction_field", "This transaction does not need a customer.", 422, "field")
        customer = correction_entity(words, customers(session), CUSTOMERS, context, field, "customer", candidate_id)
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
        selected = correction_entity(words, product_pool, PRODUCTS, context, field, "product", candidate_id)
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


def correct_draft(session: Session, draft_id: UUID, session_id: UUID, correction: Correction | CandidateSelection) -> Corrected:
    spoken = isinstance(correction, Correction)
    if spoken:
        require_usable_transcript(correction.transcript)
    with session.begin():
        draft = drafts.load_draft(session, draft_id, session_id, lock=True)
        drafts.require_pending(draft, correction.version)
        if draft.voice_context is None:
            raise BusinessError("not_voice_draft", "Open a voice draft to make a spoken correction.")
        field = correction.field
        count = draft.correction_counts.get(field, 0)
        if spoken and count >= CORRECTION_LIMIT:
            raise BusinessError("correction_limit", "Edit this field manually. Two spoken attempts have already failed.")
        data = DraftInput.model_validate(draft.payload)
        context = VoiceContext.model_validate(draft.voice_context)
        applied = correct_field(session, data, context, correction)
        if applied:
            context.issues = [issue for issue in context.issues if issue.field != field]
            draft.payload = data.model_dump(mode="json", exclude_none=True)
            feedback = "Correction applied. Review the latest details."
        else:
            draft.correction_counts = draft.correction_counts | {field: count + 1}
            if any(issue.field == field and issue.candidates for issue in context.issues):
                feedback = "Choose a suggestion or edit this field manually."
            else:
                feedback = ("Edit this field manually. Two spoken attempts have failed." if count + 1 == CORRECTION_LIMIT
                            else "I couldn't identify that answer. Try once more or edit manually.")
        draft.voice_context = context.model_dump(mode="json")
        draft.version += 1
        return Corrected(draft=drafts.preview(session, draft), applied=applied, message=feedback)
