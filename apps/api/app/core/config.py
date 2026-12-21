"""Application configuration and Neon-aware database URL helpers."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, quote, urlencode, urlparse, urlunparse

from pydantic_settings import BaseSettings, SettingsConfigDict

API_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = API_ROOT.parent.parent

DEFAULT_DEV_JWT_SECRET = "dev-only-change-in-production-min-32-chars"
DEFAULT_DEV_DB_PASSWORD = "projectx_local_app_pw_change_me"


def _is_placeholder_url(url: str | None) -> bool:
    return not url or "REPLACE_ME" in url


def build_app_database_url(
    owner_url: str,
    app_role: str,
    app_password: str,
    *,
    use_pooler: bool = True,
) -> str:
    """Derive a non-owner runtime URL from an owner Postgres URL."""
    parsed = urlparse(owner_url)
    host = parsed.hostname or ""
    if use_pooler and ".neon.tech" in host and "-pooler" not in host:
        parts = host.split(".", 1)
        host = f"{parts[0]}-pooler.{parts[1]}"

    netloc = f"{quote(app_role, safe='')}:{quote(app_password, safe='')}@{host}"
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    return urlunparse(parsed._replace(netloc=netloc))


def normalize_asyncpg_url(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Normalize PostgreSQL URLs for SQLAlchemy + asyncpg (handling Neon SSL & poolers)."""
    parsed = urlparse(raw_url)
    scheme = parsed.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"

    query = parse_qs(parsed.query, keep_blank_values=True)
    sslmode = (query.pop("sslmode", [""])[0] or "").lower()
    query.pop("channel_binding", None)

    clean_query = urlencode([(k, v) for k, vals in query.items() for v in vals])
    clean_url = urlunparse(parsed._replace(scheme=scheme, query=clean_query))

    connect_args: dict[str, Any] = {}
    host = parsed.hostname or ""
    if sslmode in ("require", "verify-ca", "verify-full") or ".neon.tech" in host:
        connect_args["ssl"] = "require"
    if "-pooler" in host:
        connect_args["statement_cache_size"] = 0

    return clean_url, connect_args


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(API_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Project X API"
    app_env: str = "development"
    log_level: str = "INFO"

    dev_owner_database_url: str | None = None
    test_owner_database_url: str | None = None
    alembic_database_url: str | None = None
    database_url: str | None = None
    test_database_url: str | None = None

    app_db_role: str = "app_user"
    app_db_password: str = "projectx_local_app_pw_change_me"
    use_neon_pooler: bool = True

    jwt_secret_key: str = DEFAULT_DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    refresh_cookie_name: str = "px_refresh_token"
    cookie_secure: bool | None = None
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    trust_proxy_headers: bool = True
    login_rate_limit_max: int = 10
    pin_rate_limit_max: int = 10
    register_rate_limit_max: int = 30
    refresh_rate_limit_max: int = 120
    rate_limit_window_seconds: int = 60
    allowed_origins: str = "http://localhost:3000"
    sentry_dsn: str = ""

    def validate_production_safety(self) -> None:
        """Fail closed in production if weak secrets, open CORS, or insecure cookies are set."""
        if self.app_env.strip().lower() != "production":
            return
        issues: list[str] = []
        secret = self.jwt_secret_key.strip()
        if (
            secret == DEFAULT_DEV_JWT_SECRET
            or len(secret) < 32
            or "replace-with" in secret.lower()
        ):
            issues.append("JWT_SECRET_KEY must be a unique >=32-char production secret.")
        if self.app_db_password == DEFAULT_DEV_DB_PASSWORD or len(self.app_db_password) < 12:
            issues.append("APP_DB_PASSWORD must be changed from the dev default in production.")
        if "*" in self.cors_origins:
            issues.append(
                "ALLOWED_ORIGINS cannot contain wildcard '*' when credentials are enabled."
            )
        if not self.is_cookie_secure:
            issues.append("COOKIE_SECURE must be true in production.")
        if issues:
            raise RuntimeError("Production configuration unsafe: " + "; ".join(issues))

    @property
    def is_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        if self.cookie_samesite == "none":
            return True
        return self.app_env.strip().lower() == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def get_owner_database_url(self) -> str | None:
        if not _is_placeholder_url(self.alembic_database_url):
            return self.alembic_database_url
        if not _is_placeholder_url(self.dev_owner_database_url):
            return self.dev_owner_database_url
        return None

    def get_runtime_database_url(self) -> str | None:
        if not _is_placeholder_url(self.database_url):
            return self.database_url
        owner = self.get_owner_database_url()
        if owner:
            return build_app_database_url(
                owner,
                self.app_db_role,
                self.app_db_password,
                use_pooler=self.use_neon_pooler,
            )
        return None

    def get_test_owner_database_url(self) -> str | None:
        if not _is_placeholder_url(self.test_owner_database_url):
            return self.test_owner_database_url
        return None

    def get_test_runtime_database_url(self) -> str | None:
        if not _is_placeholder_url(self.test_database_url):
            return self.test_database_url
        owner = self.get_test_owner_database_url()
        if owner:
            return build_app_database_url(
                owner,
                self.app_db_role,
                self.app_db_password,
                use_pooler=False,
            )
        return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
