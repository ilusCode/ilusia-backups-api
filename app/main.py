"""The backups API of Ilusia: copies the data every so often, lists the copies and restores them."""

import asyncio
import hmac
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import backups, health
from app.core.config import Settings, get_settings
from app.core.infisical import InfisicalError, secrets
from app.repositories.database import Database, DataChangedError, MongoDatabase
from app.repositories.folder import BackupFolder
from app.services.backups import BackupService, MissingBackupError

logger = logging.getLogger("ilusia_backups_api")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


# The header with the key the Ilusia service sends, and the one route that needs no key: the
# container's health check, which tells nothing about the backups.
INTERNAL_KEY_HEADER = "X-Internal-Key"
OPEN_PATHS = {"/health"}


def is_internal(given: str | None, key: bytes | None) -> bool:
    """Whether the request carries the key, compared in constant time."""
    return bool(key and given) and hmac.compare_digest(given.encode(), key)


def error(status_code: int, message: str) -> JSONResponse:
    """Errors look like those of the Node service: `{"error": "..."}`."""
    return JSONResponse(status_code=status_code, content={"error": message})


def create_app(settings: Settings | None = None, database: Database | None = None) -> FastAPI:
    """With `database`, it uses that one instead of connecting to MongoDB, as the tests do."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def run(app: FastAPI, chosen: Database) -> AsyncIterator[None]:
        service = BackupService(
            chosen,
            BackupFolder(settings.backup_folder),
            settings.backup_folder_label,
            settings.time_zone,
        )
        app.state.backups = service
        stop = asyncio.Event()
        task = None
        if settings.auto_backups:
            task = asyncio.create_task(service.run(settings.backup_interval_seconds, stop))
        try:
            yield
        finally:
            stop.set()
            # Lets a backup that is being made finish.
            if task is not None:
                await task

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if database is not None:
            if settings.internal_api_key is None:
                raise InfisicalError("INTERNAL_API_KEY is missing.")
            app.state.internal_key = settings.internal_api_key.get_secret_value().encode()
            async with run(app, database):
                yield
            return
        try:
            found = await secrets(settings)
        except InfisicalError as problem:
            logger.error("Cannot start: %s", problem)
            await asyncio.sleep(settings.startup_retry_seconds)
            raise
        app.state.internal_key = found.internal_api_key.get_secret_value().encode()
        client: AsyncMongoClient = AsyncMongoClient(
            found.mongodb_uri, serverSelectionTimeoutMS=5000, appname="ilusia-backups-api"
        )
        try:
            async with run(app, MongoDatabase(client.get_default_database())):
                logger.info("Ready; backups go to %s.", settings.backup_folder)
                yield
        finally:
            await client.close()

    app = FastAPI(
        title="Ilusia backups API",
        version="1.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.middleware("http")
    async def internal_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Answers only the Ilusia service, which sends the key; the log never shows it."""
        if request.url.path not in OPEN_PATHS and not is_internal(
            request.headers.get(INTERNAL_KEY_HEADER),
            getattr(request.app.state, "internal_key", None),
        ):
            logger.warning("Refused a request without the internal key: %s", request.method)
            return error(403, "Only the Ilusia service may call this API.")
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(MissingBackupError)
    async def missing(_: Request, problem: MissingBackupError) -> JSONResponse:
        return error(400, str(problem))

    @app.exception_handler(DataChangedError)
    async def changed(_: Request, problem: DataChangedError) -> JSONResponse:
        return error(409, str(problem))

    @app.exception_handler(RequestValidationError)
    async def not_valid(_: Request, __: RequestValidationError) -> JSONResponse:
        return error(400, "The request is not valid.")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, problem: HTTPException) -> JSONResponse:
        message = "Not found." if problem.status_code == 404 else str(problem.detail)
        return error(problem.status_code, message)

    @app.exception_handler(PyMongoError)
    async def database_error(_: Request, problem: PyMongoError) -> JSONResponse:
        logger.error("Database error: %s", type(problem).__name__)
        return error(503, "The database could not be used.")

    @app.exception_handler(OSError)
    async def folder_error(_: Request, problem: OSError) -> JSONResponse:
        logger.error("Folder error: %s", type(problem).__name__)
        return error(503, "The backup folder could not be used.")

    app.include_router(backups.router)
    app.include_router(health.router)
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Its request lines carry the project's id; only its problems are of interest.
logging.getLogger("httpx").setLevel(logging.WARNING)
app = create_app()
