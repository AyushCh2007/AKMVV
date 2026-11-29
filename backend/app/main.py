from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html

from app.api.business import business_error_response, router as business_router
from app.api.catalog import CatalogNotFound, not_found_response, router as catalog_router, validation_response
from app.api.health import router as health_router
from app.api.voice import router as voice_router
from app.core.business_errors import BusinessError

API = "/api/v1"
SCHEMA = f"{API}/openapi.json"
OAUTH_REDIRECT = f"{API}/docs/oauth2-redirect"
DOC_ASSETS = "/api-doc-assets"

app = FastAPI(title="AKMVV API", openapi_url=SCHEMA, docs_url=None, redoc_url=None)
app.include_router(health_router, prefix=API)
app.include_router(catalog_router, prefix=API)
app.include_router(business_router, prefix=API)
app.include_router(voice_router, prefix=API)
app.add_exception_handler(CatalogNotFound, not_found_response)
app.add_exception_handler(RequestValidationError, validation_response)
app.add_exception_handler(BusinessError, business_error_response)


@app.get(f"{API}/docs", include_in_schema=False)
async def swagger():
    return get_swagger_ui_html(
        openapi_url=SCHEMA, title=f"{app.title} - Swagger UI", oauth2_redirect_url=OAUTH_REDIRECT,
        swagger_js_url=f"{DOC_ASSETS}/swagger-ui-bundle.js", swagger_css_url=f"{DOC_ASSETS}/swagger-ui.css",
        swagger_favicon_url=f"{DOC_ASSETS}/favicon-32x32.png",
        swagger_ui_parameters={"validatorUrl": None},
    )


@app.get(f"{API}/redoc", include_in_schema=False)
async def redoc():
    response = get_redoc_html(
        openapi_url=SCHEMA, title=f"{app.title} - ReDoc", redoc_js_url=f"{DOC_ASSETS}/redoc.standalone.js",
        redoc_favicon_url=f"{DOC_ASSETS}/favicon-32x32.png", with_google_fonts=False,
    )
    # Keep ReDoc's optional external footer image from making a network request.
    response.headers["Content-Security-Policy"] = "img-src 'self' data:"
    return response


@app.get(OAUTH_REDIRECT, include_in_schema=False)
async def oauth_redirect():
    return get_swagger_ui_oauth2_redirect_html()
