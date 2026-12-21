"""Tests for health endpoint, request-ID JSON logging, and Neon URL helpers."""

import json
import logging

from httpx import ASGITransport, AsyncClient

from app.core.config import build_app_database_url, normalize_asyncpg_url
from app.core.logging import JsonLogFormatter, request_id_var
from app.main import app


def test_build_app_database_url_adds_pooler_and_switches_role() -> None:
    owner_url = "postgresql://neondb_owner:secret@ep-frost-123.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    derived = build_app_database_url(owner_url, "app_user", "app_pw", use_pooler=True)
    assert "app_user:app_pw@" in derived
    assert "ep-frost-123-pooler.ap-southeast-1.aws.neon.tech" in derived
    assert "sslmode=require" in derived


def test_normalize_asyncpg_url_strips_libpq_params_and_sets_pooler_args() -> None:
    raw = "postgresql://app_user:pw@ep-frost-123-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    clean_url, connect_args = normalize_asyncpg_url(raw)
    assert clean_url.startswith("postgresql+asyncpg://")
    assert "sslmode" not in clean_url
    assert "channel_binding" not in clean_url
    assert connect_args["ssl"] == "require"
    assert connect_args["statement_cache_size"] == 0


def test_json_log_formatter_includes_request_id() -> None:
    formatter = JsonLogFormatter()
    token = request_id_var.set("req-12345")
    try:
        record = logging.LogRecord(
            name="project_x.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello_world",
            args=(),
            exc_info=None,
        )
        parsed = json.loads(formatter.format(record))
        assert parsed["message"] == "hello_world"
        assert parsed["request_id"] == "req-12345"
        assert parsed["level"] == "INFO"
    finally:
        request_id_var.reset(token)


async def test_health_endpoint_sets_request_id_header() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/health", headers={"X-Request-ID": "day1-smoke"})
    assert resp.status_code in (200, 503)
    assert resp.headers.get("X-Request-ID") == "day1-smoke"
    body = resp.json()
    assert body["service"] == "project-x-api"
