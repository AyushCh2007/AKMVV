from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.catalog import Limit, Offset, ReadSession, Search
from app.core.business_errors import BusinessError, missing
from app.core.database import get_write_session
from app.schemas.business import (
    Adjustment, Confirm, CustomerCreate, CustomerPatch, Day, DraftInput, DraftPatch, DraftRead, Posted,
    ProductCreate, ProductPatch, Reverse, ShopPatch, TransactionDetail, TransactionStatus, TransactionSummary, TransactionType,
)
from app.schemas.catalog import CustomerSummary, Page, ProductRead, ShopRead
from app.schemas.dashboard import DashboardRead
from app.services import catalog_write, dashboard, drafts, history
from app.services.posting import business_day

router = APIRouter(tags=["business"])
WriteSession = Annotated[Session, Depends(get_write_session)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")]
SESSION_COOKIE = "akmvv_draft_session"


async def business_error_response(_: Request, error: BusinessError) -> JSONResponse:
    details = {"code": error.code, "message": str(error), "request_id": str(uuid4())}
    if error.field:
        details["field"] = error.field
    return JSONResponse(status_code=error.status, content={"error": details})


def require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin != str(request.base_url).rstrip("/"):
        raise BusinessError("cross_origin_write", "Use the application origin for mutations.", 403)


SameOrigin = [Depends(require_same_origin)]


def read_session_cookie(request: Request) -> UUID | None:
    value = request.cookies.get(SESSION_COOKIE)
    if value:
        try:
            return UUID(value)
        except ValueError:
            pass
    return None


def require_draft_session(request: Request) -> UUID:
    session_id = read_session_cookie(request)
    if session_id is None:
        raise missing("Draft")
    return session_id


DraftSession = Annotated[UUID, Depends(require_draft_session)]


@router.post("/products", status_code=201, dependencies=SameOrigin)
def create_product(data: ProductCreate, session: WriteSession, key: IdempotencyKey) -> ProductRead:
    return catalog_write.create_product(session, data, key)


@router.patch("/products/{product_id}", dependencies=SameOrigin)
def edit_product(product_id: UUID, data: ProductPatch, session: WriteSession) -> ProductRead:
    return catalog_write.edit_product(session, product_id, data)


@router.post("/products/{product_id}/adjustments", dependencies=SameOrigin)
def adjust_product(product_id: UUID, data: Adjustment, session: WriteSession, key: IdempotencyKey) -> Posted:
    return catalog_write.adjust_stock(session, product_id, data, key)


@router.post("/customers", status_code=201, dependencies=SameOrigin)
def create_customer(data: CustomerCreate, session: WriteSession) -> CustomerSummary:
    return catalog_write.create_customer(session, data)


@router.patch("/customers/{customer_id}", dependencies=SameOrigin)
def edit_customer(customer_id: UUID, data: CustomerPatch, session: WriteSession) -> CustomerSummary:
    return catalog_write.edit_customer(session, customer_id, data)


@router.patch("/shop", dependencies=SameOrigin)
def edit_shop(data: ShopPatch, session: WriteSession) -> ShopRead:
    return catalog_write.edit_shop(session, data)


@router.post("/drafts", status_code=201, dependencies=SameOrigin)
def create_draft(data: DraftInput, request: Request, response: Response, session: WriteSession) -> DraftRead:
    previous = read_session_cookie(request)
    session_id = previous or uuid4()
    draft = drafts.create_draft(session, session_id, data)
    if previous is None:
        response.set_cookie(
            SESSION_COOKIE, str(session_id), httponly=True, samesite="strict",
            secure=request.url.scheme == "https", path="/api/v1",
        )
    return draft


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: UUID, session_id: DraftSession, session: ReadSession) -> DraftRead:
    return drafts.read_draft(session, draft_id, session_id)


@router.patch("/drafts/{draft_id}", dependencies=SameOrigin)
def edit_draft(draft_id: UUID, data: DraftPatch, session_id: DraftSession, session: WriteSession) -> DraftRead:
    return drafts.update_draft(session, draft_id, session_id, data)


@router.post("/drafts/{draft_id}/cancel", dependencies=SameOrigin)
def cancel_draft(draft_id: UUID, session_id: DraftSession, session: WriteSession) -> DraftRead:
    return drafts.cancel_draft(session, draft_id, session_id)


@router.post("/drafts/{draft_id}/confirm", dependencies=SameOrigin)
def confirm_draft(
    draft_id: UUID, data: Confirm, session_id: DraftSession, session: WriteSession, key: IdempotencyKey
) -> Posted:
    return drafts.confirm_draft(session, draft_id, session_id, data, key)


@router.get("/transactions")
def list_transactions(
    session: ReadSession, type: TransactionType | None = None, status: TransactionStatus | None = None,
    start: Annotated[Day | None, Query(alias="from")] = None,
    end: Annotated[Day | None, Query(alias="to")] = None,
    search: Search = "", limit: Limit = 50, offset: Offset = 0,
) -> Page[TransactionSummary]:
    return history.list_transactions(session, type, status, start, end, search, limit, offset)


@router.get("/reports/transactions.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def export_transactions(
    session: ReadSession, type: TransactionType | None = None, status: TransactionStatus | None = None,
    start: Annotated[Day | None, Query(alias="from")] = None,
    end: Annotated[Day | None, Query(alias="to")] = None, search: Search = "",
) -> Response:
    return Response(
        history.export_transactions(session, type, status, start, end, search),
        media_type="text/csv",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="akmvv-transactions-{business_day().isoformat()}.csv"',
        },
    )


@router.get("/dashboard")
def get_dashboard(
    session: ReadSession,
    start: Annotated[Day | None, Query(alias="from")] = None,
    end: Annotated[Day | None, Query(alias="to")] = None,
) -> DashboardRead:
    return dashboard.read_dashboard(session, start, end)


@router.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: UUID, session: ReadSession) -> TransactionDetail:
    return history.transaction_detail(session, transaction_id)


@router.post("/transactions/{transaction_id}/reverse", dependencies=SameOrigin)
def reverse_transaction(
    transaction_id: UUID, data: Reverse, session: WriteSession, key: IdempotencyKey
) -> Posted:
    return history.reverse_transaction(session, transaction_id, data, key)
