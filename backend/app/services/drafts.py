from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError, missing
from app.core.demo import DEMO_SHOP_ID
from app.models import Draft
from app.schemas.business import Confirm, DraftInput, DraftPatch, DraftRead, Posted, VoiceContext
from app.services.posting import (
    business_day, confirmed, fingerprint, missing_fields, post_result, post_transaction, prepare,
    quote_total, start_idempotent_write,
)

DRAFT_TTL = timedelta(minutes=30)


def load_draft(session: Session, draft_id: UUID, session_id: UUID, *, lock: bool) -> Draft:
    query = select(Draft).where(Draft.shop_id == DEMO_SHOP_ID, Draft.session_id == session_id, Draft.id == draft_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    draft = session.scalar(query)
    if draft is None:
        raise missing("Draft")
    return draft


def status_of(draft: Draft) -> str:
    if draft.status == "pending" and draft.expires_at <= datetime.now(UTC):
        return "expired"
    return draft.status


def require_pending(draft: Draft, version: int | None = None) -> None:
    status = status_of(draft)
    if status != "pending":
        raise BusinessError(f"draft_{status}", f"This draft is {status}.", 409)
    if version is not None and version != draft.version:
        raise BusinessError("stale_draft", "This draft changed. Review the latest version.", field="version")


def preview(session: Session, draft: Draft) -> DraftRead:
    data = DraftInput.model_validate(draft.payload)
    status = status_of(draft)
    missing_values = missing_fields(data)
    voice = VoiceContext.model_validate(draft.voice_context) if draft.voice_context is not None else None
    warnings = []
    total = None
    try:
        total = quote_total(data)
        if status == "pending" and not missing_values:
            prepare(session, data, lock=False)
    except BusinessError as error:
        warnings.append(str(error))
    return DraftRead(
        draft_id=draft.id, version=draft.version, status=status, payload=data, calculated_total=total,
        missing_fields=missing_values, warnings=warnings, correction_counts=draft.correction_counts,
        can_confirm=status == "pending" and not missing_values and not warnings and not (voice and voice.issues),
        expires_at=draft.expires_at, voice_context=voice,
    )


def insert_draft(session: Session, session_id: UUID, data: DraftInput, voice: VoiceContext | None = None) -> DraftRead:
    if data.business_date is None:
        data = data.model_copy(update={"business_date": business_day()})
    draft = Draft(
        shop_id=DEMO_SHOP_ID, session_id=session_id, type=data.type,
        payload=data.model_dump(mode="json", exclude_none=True),
        voice_context=voice.model_dump(mode="json") if voice is not None else None,
        expires_at=datetime.now(UTC) + DRAFT_TTL,
    )
    session.add(draft)
    session.flush()
    return preview(session, draft)


def create_draft(session: Session, session_id: UUID, data: DraftInput) -> DraftRead:
    with session.begin():
        return insert_draft(session, session_id, data)


def read_draft(session: Session, draft_id: UUID, session_id: UUID) -> DraftRead:
    return preview(session, load_draft(session, draft_id, session_id, lock=False))


def update_draft(session: Session, draft_id: UUID, session_id: UUID, patch: DraftPatch) -> DraftRead:
    with session.begin():
        draft = load_draft(session, draft_id, session_id, lock=True)
        require_pending(draft, patch.version)
        values = patch.model_dump(mode="json", exclude_unset=True, exclude={"version"})
        data = DraftInput.model_validate(draft.payload | values)
        if data.business_date is None:
            data = data.model_copy(update={"business_date": business_day()})
        if draft.voice_context is not None:
            voice = VoiceContext.model_validate(draft.voice_context)
            def resolved(field: str) -> bool:
                root, *path = field.split(".")
                if root not in values:
                    return False
                if not path:
                    return getattr(data, root) is not None or root == "amount" and data.type in {"sale", "purchase"} or (
                        root == "customer_id" and data.type == "sale" and data.payment_method in {"cash", "upi"}
                    )
                index, attribute = path
                items = data.items or []
                return int(index) >= len(items) or getattr(items[int(index)], attribute) is not None

            voice.issues = [issue for issue in voice.issues if not resolved(issue.field)]
            old_items = DraftInput.model_validate(draft.payload).items or []
            new_items = data.items or []
            for key in list(voice.price_sources):
                index = int(key)
                if index >= len(new_items) or index >= len(old_items):
                    del voice.price_sources[key]
                    continue
                old, new = old_items[index], new_items[index]
                if (old.product_id, old.unit, old.unit_price) != (new.product_id, new.unit, new.unit_price) or (
                    voice.price_sources[key] == "spoken_total" and old.quantity != new.quantity
                ):
                    del voice.price_sources[key]
            draft.voice_context = voice.model_dump(mode="json")
        draft.payload = data.model_dump(mode="json", exclude_none=True)
        draft.version += 1
        return preview(session, draft)


def cancel_draft(session: Session, draft_id: UUID, session_id: UUID) -> DraftRead:
    with session.begin():
        draft = load_draft(session, draft_id, session_id, lock=True)
        if draft.status != "cancelled":
            require_pending(draft)
            draft.status = "cancelled"
        return preview(session, draft)


def confirm_draft(session: Session, draft_id: UUID, session_id: UUID, data: Confirm, key: str) -> Posted:
    confirmed(data.confirmed)
    digest = fingerprint("confirm_draft", {"draft_id": draft_id, "version": data.version})
    with session.begin():
        # Check ownership before looking up any prior result for the shared shop.
        load_draft(session, draft_id, session_id, lock=False)
        replay = start_idempotent_write(session, key, digest)
        if replay is not None:
            return post_result(session, replay)
        draft = load_draft(session, draft_id, session_id, lock=True)
        require_pending(draft, data.version)
        if draft.voice_context and draft.voice_context["issues"]:
            raise BusinessError("unresolved_voice_fields", "Resolve the voice clarification before confirming.")
        transaction = post_transaction(session, DraftInput.model_validate(draft.payload), key, digest)
        draft.status = "committed"
        draft.committed_transaction_id = transaction.id
        return post_result(session, transaction)
