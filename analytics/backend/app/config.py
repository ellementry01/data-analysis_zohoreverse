"""Runtime configuration. Every secret comes from the environment (or backend/.env)."""
import os
import re
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_ALLOWED_MODEL = re.compile(r"^claude-(haiku|sonnet)-[0-9a-z-]+$")


def check_model(model: str) -> str:
    """Only Claude Haiku / Sonnet IDs are permitted; Opus, Fable and Mythos are refused by policy."""
    m = (model or "").strip().lower()
    if any(w in m for w in ("opus", "fable", "mythos")) or not _ALLOWED_MODEL.match(m):
        raise ValueError(f"Model '{model}' is not allowed: only Claude Haiku and Claude Sonnet models may be configured")
    return m


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=os.path.join(BACKEND_DIR, ".env"), env_file_encoding="utf-8", extra="ignore")

    # Primary application database. Passwords may be omitted when supplied by pgpass.conf / PGPASSWORD.
    database_url: str = "postgresql+psycopg://postgres@localhost:5432/ellementry_analytics"
    # Optional dedicated read-only login used for AI / ad-hoc SQL. Falls back to database_url
    # with a READ ONLY transaction, statement timeout and schema scoping.
    readonly_database_url: str | None = None
    # The login READONLY_DATABASE_URL uses (scripts/setup_readonly_role.py). New workspace schemas are granted to it.
    readonly_role: str = "ellementry_reader"
    # Connections per server process and engine (the app's own, the read-only one). With WEB_CONCURRENCY processes the
    # total is processes x 2 x (pool + overflow): keep it under PostgreSQL's max_connections (100 by default).
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_timeout_s: int = 20

    # Metadata lives in its own schema; each workspace's analytical data lives in schema ws_<id>.
    meta_schema: str = "ellementry_meta"

    upload_dir: str = os.path.join(BACKEND_DIR, "data", "uploads")
    max_upload_mb: int = 200

    # Query guard rails
    query_timeout_ms: int = 15000
    query_row_limit: int = 5000
    # Dataset export (CSV / Excel): the whole table up to this many rows, then cut and reported (X-Truncated header).
    # Larger than query_row_limit because an export is meant to be the full table: today's largest is about 135k rows,
    # and Excel holds at most 1,048,576 rows on a sheet.
    export_row_limit: int = 500_000
    ai_query_timeout_ms: int = 10000

    # Optional OpenAI-compatible LLM (OpenAI, Azure OpenAI, Ollama, LM Studio, vLLM, OpenRouter, ...)
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_s: float = 60.0

    # Anthropic Claude (preferred AI provider). Routing: Haiku for ordinary questions, Sonnet for complex ones.
    # Only Claude Haiku / Sonnet model IDs are accepted - Opus, Fable and Mythos are rejected at startup.
    anthropic_api_key: str | None = None
    anthropic_simple_model: str = "claude-haiku-5-5"
    anthropic_complex_model: str = "claude-sonnet-5-5"

    @field_validator("anthropic_simple_model", "anthropic_complex_model")
    @classmethod
    def _only_haiku_or_sonnet(cls, v: str) -> str:
        return check_model(v)

    # AI spend caps, in rupees (0 = no cap). When a cap is reached Claude is not called and the offline engine
    # answers with a note. Placeholder values until the owner sets the budget (AI_ASSISTANTS_PLAN.md, open question 5).
    ai_daily_limit_user_inr: float = 100.0
    ai_monthly_limit_inr: float = 3000.0
    usd_inr_rate: float = 88.0
    # Optional JSON overriding the per-model prices in services/ai_usage.py (USD per million tokens), e.g.
    # {"claude-haiku-5-5": {"input": 0.1, "output": 0.5, "cache_read": 0.01, "cache_write": 0.125}}
    ai_prices_json: str | None = None

    # Assistant features, switched on phase by phase after each phase's gate (docs/AI_ASSISTANTS_PLAN.md).
    assistant_dashboard_chat: bool = False
    assistant_agent_loop: bool = False   # Phase 2: multi-step answers with tools in the dashboard chat
    assistant_memory: bool = False
    assistant_data_issues: bool = False   # Phase 5: issue register, tile notes, worth a look
    assistant_global: bool = False
    assistant_scheduled: bool = False   # Phase 7: alerts from the warehouse rules, decisions, briefing
    briefing_every_days: int = 0        # Phase 7: write the executive briefing after a sync every N days (0 = on request)
    # Phase 8: questions to the assistants (and briefings) per person, per minute and per hour (0 = no limit)
    assistant_rate_per_minute: int = 10
    assistant_rate_per_hour: int = 120

    # Sign-in (Phase 3). "dev": identity from the X-User-Email header or DEFAULT_USER, for local development and tests
    # only (refused unless PUBLIC_BASE_URL is localhost). "google": Google Workspace sign-in (OIDC), sessions in a
    # secure cookie, scripts use API tokens (Authorization: Bearer).
    auth_mode: str = "dev"
    public_base_url: str = "http://localhost:8000"   # where users reach the app; Google redirects back here
    google_client_id: str | None = None
    google_client_secret: str | None = None          # secret: env only, never printed
    google_allowed_domain: str | None = None         # e.g. ellementry.com; required in google mode
    session_hours: int = 12                          # absolute session length
    session_idle_hours: int = 4                      # signed out after this long without a request
    bootstrap_admins: str = ""                       # comma-separated emails made platform admins (and workspace admins) on sign-in

    @field_validator("auth_mode")
    @classmethod
    def _auth_mode(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v not in ("dev", "google"):
            raise ValueError("AUTH_MODE must be 'dev' or 'google'")
        return v

    default_user: str = "owner@local"
    # Pin "today" (YYYY-MM-DD) for reproducible relative date ranges in tests/demos; empty = real date.
    today_override: str | None = None
    # The business day is India's (2 Dec 2026 review: on a UTC server date.today() rolled over at 05:30 IST).
    app_timezone: str = "Asia/Kolkata"
    # Browser origins allowed to call the API from another site. Unset: the Vite dev server (localhost:5173) in dev mode,
    # nobody in google mode (the built UI is served by the app itself, same origin). Set explicitly to override.
    cors_origins: str | None = None

    # Security review S4: in dev mode only requests from this PC (loopback) are served. Extra client addresses or
    # networks (comma-separated, e.g. the Docker bridge "172.16.0.0/12") may be allowed here for local Docker use.
    dev_allowed_clients: str = ""

    # Security review S2: database connectors. Hosts that may be reached although they are loopback, link-local or
    # private (comma-separated host names, IP addresses or networks). Unset: "localhost,127.0.0.1,::1" in dev mode
    # (the laptop's warehouse connector), nothing in google mode (set e.g. CONNECTOR_ALLOWED_HOSTS=localhost on the
    # server to keep a warehouse on the same machine reachable).
    connector_allowed_hosts: str | None = None
    # libpq's require_auth for PostgreSQL connectors (libpq 16+), so a fake server can't ask for a cleartext password.
    # Empty switches it off (only for a source that can't do SCRAM).
    connector_require_auth: str = "scram-sha-256"

    # Security review S8/S9: in-memory limits (per server process; 0 = no limit).
    login_rate_per_minute: int = 20      # /api/auth/login per client IP
    sql_rate_per_minute: int = 60        # the SQL console, per person
    export_rate_per_minute: int = 20     # CSV / Excel exports, per person
    # Uploaded files waiting to be imported are deleted after this many hours (at start-up and every hour; 0 = keep).
    upload_max_age_hours: int = 24
    # Uploads held in memory at once by one server process (each up to MAX_UPLOAD_MB); more get a 429 "try again".
    max_concurrent_uploads: int = 2

    enable_scheduler: bool = True
    # The background job queue (services/jobs.py) runs inside the app's scheduler unless this is false (for example
    # when a separate `python -m app.worker` process runs it).
    enable_worker: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()


def cors_origin_list(s: Settings) -> list[str]:
    """CORS origins: the explicit setting, else the Vite dev server in dev mode and none in google mode (S9)."""
    if s.cors_origins is not None:
        return [o.strip() for o in s.cors_origins.split(",") if o.strip()]
    return [] if s.auth_mode == "google" else ["http://localhost:5173", "http://127.0.0.1:5173"]


def connector_allowed_host_list(s: Settings) -> list[str]:
    """Loopback / private connector hosts allowed (S2): the setting, else localhost in dev mode, none in google mode."""
    raw = s.connector_allowed_hosts
    if raw is None:
        raw = "" if s.auth_mode == "google" else "localhost,127.0.0.1,::1"
    return [h.strip().lower() for h in raw.split(",") if h.strip()]


def today():
    """The business day in APP_TIMEZONE (IST), not the machine's local date (2 Dec 2026 review)."""
    from datetime import date, datetime, timedelta, timezone
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    s = get_settings()
    if s.today_override:
        return date.fromisoformat(s.today_override)
    try:
        tz = ZoneInfo(s.app_timezone or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):   # no tz database: IST has no daylight saving, a fixed offset is exact
        tz = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(tz).date()
