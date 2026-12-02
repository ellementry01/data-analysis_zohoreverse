import asyncio
import hashlib
import ipaddress
import logging
import os
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .config import cors_origin_list, get_settings
from .db import get_engine, init_db
from .routers import agents as agents_router, monitor as monitor_router, analysis, auth as auth_router, data, data_issues as issues_router, memory as memory_router, reorder as reorder_router, workspaces
from .services import auth as auth_svc

from .logsafe import install as _install_logging  # noqa: E402

_install_logging()  # no secrets or customer personal data in logs
settings = get_settings()


log = logging.getLogger("ellementry")


def cleanup_uploads(s=None) -> int:
    """Delete uploaded files (and their .json notes) older than UPLOAD_MAX_AGE_HOURS: an upload is only kept until it
    is imported (security review S9). Returns the number of files removed."""
    s = s or get_settings()
    if s.upload_max_age_hours <= 0 or not os.path.isdir(s.upload_dir):
        return 0
    cutoff = time.time() - s.upload_max_age_hours * 3600
    removed = 0
    for entry in os.scandir(s.upload_dir):
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < cutoff:
                os.remove(entry.path)
                removed += 1
        except OSError:
            log.warning("could not remove an old upload")
    if removed:
        log.info("removed %s old upload file(s)", removed)
    return removed


async def _cleanup_uploads_hourly():
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(cleanup_uploads)
        except Exception:  # noqa: BLE001
            log.exception("upload clean-up failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _install_logging()                 # again, once uvicorn's own handlers exist
    auth_svc.check_startup(settings)   # refuses an unsafe sign-in configuration before serving anything
    init_db()
    cleanup_uploads(settings)
    cleaner = asyncio.create_task(_cleanup_uploads_hourly())
    if settings.enable_scheduler:
        from .services import scheduler
        scheduler.start()
    yield
    cleaner.cancel()
    if settings.enable_scheduler:
        from .services import scheduler
        scheduler.stop()


# S9: no public API description in google mode (also refused at request time below, whatever the mode was at import)
_google = settings.auth_mode == "google"
app = FastAPI(title="Ellementry Analytics", version="1.0.0", lifespan=lifespan,
              docs_url=None if _google else "/docs", redoc_url=None if _google else "/redoc",
              openapi_url=None if _google else "/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=cors_origin_list(settings),
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(auth_router.router)
app.include_router(workspaces.router)
app.include_router(data.router)
app.include_router(analysis.router)
app.include_router(memory_router.router)
app.include_router(monitor_router.router)
app.include_router(issues_router.router)
app.include_router(agents_router.router)
app.include_router(reorder_router.router)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    # The built UI has no inline scripts; React/ECharts set inline styles; PNG export uses data: URLs.
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
                               "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
}


HSTS = "max-age=31536000; includeSubDomains"
API_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")
_SQL_PATH = re.compile(r"^/api/workspaces/\d+/sql/?$")
_EXPORT_PATH = re.compile(r"^/api/workspaces/\d+/(datasets/\d+/export|query/export|reorder/export\.csv)/?$")


def is_local_client(request: Request, s=None) -> bool:
    """Dev mode serves only this PC (security review S4): a loopback client address, the test client, or an address in
    DEV_ALLOWED_CLIENTS. Behind a proxy the address is the one uvicorn takes from X-Forwarded-For, and only from the
    proxies FORWARDED_ALLOW_IPS lists."""
    s = s or get_settings()
    c = request.client
    if c is None:
        return False
    if c.host == "testclient" and c.port == 50000:    # Starlette's TestClient (no real socket has this "address")
        return True
    try:
        ip = ipaddress.ip_address(c.host.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    for net in (n.strip() for n in s.dev_allowed_clients.split(",") if n.strip()):
        try:
            if ip in ipaddress.ip_network(net, strict=False):
                return True
        except ValueError:
            continue
    return False


def _caller_key(request: Request, s) -> str:
    """Who is calling, for the per-person limits, without a database lookup: the dev-mode identity, else a hash of the
    API token or session cookie, else the client address."""
    if s.auth_mode == "dev":
        return "u:" + (request.headers.get("x-user-email") or s.default_user).strip().lower()
    authz = request.headers.get("authorization") or ""
    secret = authz[7:].strip() if authz.lower().startswith("bearer ") else request.cookies.get(auth_svc.SESSION_COOKIE)
    if secret:
        return "k:" + hashlib.sha256(secret.encode()).hexdigest()
    return "ip:" + (request.client.host if request.client else "")


def _too_many(what: str, wait: float) -> JSONResponse:
    return JSONResponse({"detail": f"Too many {what} in the last minute. Please wait a little and try again."},
                        status_code=429, headers={"Retry-After": str(int(wait) + 1)})


@app.middleware("http")
async def access_guards(request: Request, call_next):
    s = get_settings()
    path = request.url.path
    if s.auth_mode == "dev" and not is_local_client(request, s):
        return JSONResponse({"detail": "This server runs in development mode (AUTH_MODE=dev) and only answers requests "
                                       "from this computer. Set AUTH_MODE=google to serve other people."}, status_code=403)
    if s.auth_mode == "google" and path.rstrip("/") in API_DOC_PATHS:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    if request.method != "OPTIONS":
        from .services import throttle

        if request.method == "POST" and _SQL_PATH.match(path):
            wait = throttle.sql.hit(_caller_key(request, s), s.sql_rate_per_minute)
            if wait:
                return _too_many("SQL queries", wait)
        elif _EXPORT_PATH.match(path):
            wait = throttle.export.hit(_caller_key(request, s), s.export_rate_per_minute)
            if wait:
                return _too_many("exports", wait)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if auth_svc.secure_cookies():           # S9: browsers keep to https once they have seen it
        response.headers.setdefault("Strict-Transport-Security", HSTS)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    # Details go to the server log only; clients get an opaque reference.
    import uuid

    ref = uuid.uuid4().hex[:8]
    logging.getLogger("ellementry").exception("Unhandled error %s on %s", ref, request.url.path)
    return JSONResponse({"detail": f"Internal error (reference {ref}). See the server log for details."}, status_code=500)


@app.get("/api/health")
def health():
    with get_engine().connect() as c:
        c.execute(text("SELECT 1"))
    return {"status": "ok"}


# Serve the built frontend (frontend/dist) when present, so one process runs the whole app.
_dist = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "frontend", "dist")
if os.path.isdir(_dist):
    app.mount("/assets", StaticFiles(directory=os.path.join(_dist, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        candidate = os.path.join(_dist, path)
        if path and os.path.isfile(candidate) and os.path.commonpath([_dist, os.path.abspath(candidate)]) == _dist:
            return FileResponse(candidate)
        # The page shell must always be revalidated so a new build is picked up; hashed /assets/* can cache.
        return FileResponse(os.path.join(_dist, "index.html"), headers={"Cache-Control": "no-cache"})
