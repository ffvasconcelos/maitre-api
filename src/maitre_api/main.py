import logging

from fastapi import FastAPI, HTTPException, status
from sqlalchemy import text

from maitre_api.presentation.http.auth import settings, staff
from maitre_api.presentation.http.dependencies import DBSession
from maitre_api.presentation.http.exception_handlers import register_exception_handlers
from maitre_api.presentation.http.routers import orders, products, tables, users
from maitre_api.presentation.http.schemas.health import HealthErrorResponse

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Maitre API",
    swagger_ui_init_oauth={
        "clientId": settings.oauth_swagger_client_id,
        "usePkceWithAuthorizationCodeGrant": True,
        "scopes": "openid",
    },
    version="0.1.0",
)

register_exception_handlers(app)

for router in (products.router, tables.router, orders.router, users.router):
    app.include_router(
        router,
        dependencies=[staff],
        responses={
            401: {"description": "Missing or invalid access token"},
            403: {"description": "Insufficient permissions"},
            503: {"description": "Identity provider unavailable"},
        },
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/db", responses={503: {"model": HealthErrorResponse}})
def health_check_db(session: DBSession) -> dict[str, str]:
    try:
        session.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as e:
        logger.exception("Database health check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Banco de dados indisponível.",
        ) from e
