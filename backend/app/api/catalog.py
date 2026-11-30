from typing import Annotated, TypeVar
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.database import get_read_session
from app.schemas.catalog import CustomerSummary, LedgerPage, Page, ProductRead, ShopRead, StockMovementRead
from app.services import catalog

router = APIRouter(tags=["catalog"])
ReadSession = Annotated[Session, Depends(get_read_session)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
Search = Annotated[str, Query(max_length=120)]
T = TypeVar("T")


class CatalogNotFound(Exception):
    def __init__(self, resource: str) -> None:
        self.resource = resource


def require_record(record: T | None, resource: str) -> T:
    if record is None:
        raise CatalogNotFound(resource)
    return record


async def not_found_response(_: Request, error: CatalogNotFound) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"error": {
            "code": "not_found", "message": f"{error.resource} was not found.", "request_id": str(uuid4()),
        }},
    )


async def validation_response(_: Request, error: RequestValidationError) -> JSONResponse:
    first = error.errors()[0]
    return JSONResponse(
        status_code=422,
        content={"error": {
            "code": "validation_error", "message": first["msg"], "request_id": str(uuid4()),
            "field": str(first["loc"][-1]),
        }},
    )


@router.get("/shop")
def get_shop(session: ReadSession) -> ShopRead:
    return require_record(catalog.read_shop(session), "Shop")


@router.get("/products")
def get_products(
    session: ReadSession,
    search: Search = "",
    category: Annotated[str | None, Query(max_length=120)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
    low_stock: bool = False,
) -> Page[ProductRead]:
    return catalog.list_products(session, search, category, limit, offset, low_stock)


@router.get("/products/{product_id}")
def get_product(product_id: UUID, session: ReadSession) -> ProductRead:
    return require_record(catalog.read_product(session, product_id), "Product")


@router.get("/products/{product_id}/stock-movements")
def get_movements(product_id: UUID, session: ReadSession, limit: Limit = 50, offset: Offset = 0) -> Page[StockMovementRead]:
    return require_record(catalog.list_movements(session, product_id, limit, offset), "Product")


@router.get("/customers")
def get_customers(session: ReadSession, search: Search = "", limit: Limit = 50, offset: Offset = 0) -> Page[CustomerSummary]:
    return catalog.list_customers(session, search, limit, offset)


@router.get("/customers/{customer_id}")
def get_customer(customer_id: UUID, session: ReadSession) -> CustomerSummary:
    return require_record(catalog.read_customer(session, customer_id), "Customer")


@router.get("/customers/{customer_id}/ledger")
def get_ledger(customer_id: UUID, session: ReadSession, limit: Limit = 50, offset: Offset = 0) -> LedgerPage:
    return require_record(catalog.read_ledger(session, customer_id, limit, offset), "Customer")
