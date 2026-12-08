import asyncio
import time
from typing import Any

import pytest
from audit import AuditMiddleware, AuditStats
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient


def _make_test_app(
    stats: AuditStats | None = None,
    exclude_prefixes: tuple[str, ...] = ("/static", "/assets"),
) -> tuple[FastAPI, list[str], AuditStats]:
    logs: list[str] = []
    audit_stats = stats if stats is not None else AuditStats()
    app = FastAPI()
    app.add_middleware(
        AuditMiddleware,
        stats=audit_stats,
        emit_log=logs.append,
        exclude_prefixes=exclude_prefixes,
    )

    @app.get("/items/{item_id}")
    async def get_item(item_id: str, request: Request) -> JSONResponse:
        request.state.audit_user = "alice"
        request.state.audit_auth_type = "oauth"
        return JSONResponse({"item_id": item_id})

    @app.get("/anonymous")
    async def get_anonymous() -> JSONResponse:
        return JSONResponse({"ok": True})

    @app.get("/stream")
    async def stream_data(request: Request) -> StreamingResponse:
        request.state.audit_user = "bob"

        async def _gen() -> Any:
            yield b"chunk1-"
            await asyncio.sleep(0.025)
            yield b"chunk2"

        return StreamingResponse(_gen(), media_type="text/plain")

    @app.get("/boom")
    async def boom() -> JSONResponse:
        raise RuntimeError("secret-internal-failure")

    @app.get("/static/app.js")
    async def static_asset() -> JSONResponse:
        return JSONResponse({"asset": True})

    return app, logs, audit_stats


# ID: API-AUDIT-001
def test_audit_middleware_logs_route_template_user_and_duration() -> None:
    app, logs, stats = _make_test_app()
    client = TestClient(app)

    res = client.get("/items/12345")
    assert res.status_code == 200
    assert len(logs) == 1
    line = logs[0]
    assert line.startswith("AUDIT ")
    assert "req_id=" in line
    assert "user=alice" in line
    assert "auth_type=oauth" in line
    assert "method=GET" in line
    assert "route=/items/{item_id}" in line
    assert "12345" not in line
    assert "status=200" in line
    assert "duration_ms=" in line

    snap = stats.snapshot()
    entry = snap[("GET", "/items/{item_id}")]
    assert entry["count"] == 1
    assert entry["error_count"] == 0
    assert entry["max_ms"] >= entry["min_ms"] >= 0.0


# ID: API-AUDIT-002
def test_audit_middleware_measures_full_streaming_duration() -> None:
    app, logs, _ = _make_test_app()
    client = TestClient(app)

    start = time.perf_counter()
    res = client.get("/stream")
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert res.status_code == 200
    assert res.text == "chunk1-chunk2"
    assert len(logs) == 1

    duration_field = next(
        p for p in logs[0].split() if p.startswith("duration_ms=")
    )
    duration_ms = float(duration_field.split("=", 1)[1])
    assert duration_ms >= 20.0
    assert duration_ms <= elapsed_ms + 50.0


# ID: API-AUDIT-003
def test_audit_middleware_never_logs_sensitive_headers_or_query() -> None:
    app, logs, _ = _make_test_app()
    client = TestClient(app)

    res = client.get(
        "/anonymous?code=secret-auth-code&token=secret-query-tok",
        headers={
            "Authorization": "Bearer secret-jwt-token",
            "Cookie": "session=secret-cookie-value",
            "X-CSRF-Token": "secret-csrf-token",
        },
    )
    assert res.status_code == 200
    assert len(logs) == 1
    line = logs[0]
    for secret in (
        "secret-auth-code",
        "secret-query-tok",
        "secret-jwt-token",
        "secret-cookie-value",
        "secret-csrf-token",
    ):
        assert secret not in line
    assert "user=-" in line


# ID: API-AUDIT-004
def test_audit_middleware_records_unhandled_exception_as_500() -> None:
    app, logs, stats = _make_test_app()
    client = TestClient(app, raise_server_exceptions=False)

    res = client.get("/boom")
    assert res.status_code == 500
    assert len(logs) == 1
    line = logs[0]
    assert "status=500" in line
    assert "route=/boom" in line
    assert "secret-internal-failure" not in line

    # Verify direct ASGI exception propagation when not caught by ServerErrorMiddleware
    app2, logs2, stats2 = _make_test_app()
    client2 = TestClient(app2, raise_server_exceptions=True)
    with pytest.raises(RuntimeError):
        client2.get("/boom")
    assert len(logs2) == 1
    assert "status=500" in logs2[0]
    assert "error=RuntimeError" in logs2[0]
    assert "secret-internal-failure" not in logs2[0]
    assert stats2.snapshot()[("GET", "/boom")]["error_count"] == 1
    assert stats.snapshot()[("GET", "/boom")]["error_count"] == 1


# ID: API-AUDIT-005
def test_audit_middleware_skips_excluded_prefixes_and_normalizes_404() -> None:
    app, logs, stats = _make_test_app()
    client = TestClient(app)

    res_static = client.get("/static/app.js")
    assert res_static.status_code == 200
    assert logs == []

    res_404 = client.get("/nonexistent/secret-path-123")
    assert res_404.status_code == 404
    assert len(logs) == 1
    assert "route=UNMATCHED" in logs[0]
    assert "secret-path-123" not in logs[0]
    assert "status=404" in logs[0]
    assert stats.snapshot()[("GET", "UNMATCHED")]["error_count"] == 1


# ID: API-AUDIT-006
def test_audit_stats_summary_aggregation() -> None:
    stats = AuditStats()
    for d in (10.0, 20.0, 30.0, 40.0, 50.0):
        stats.record("GET", "/dir/{path:path}", 200, d)
    stats.record("GET", "/dir/{path:path}", 404, 5.0)

    snap = stats.snapshot()
    entry = snap[("GET", "/dir/{path:path}")]
    assert entry["count"] == 6
    assert entry["error_count"] == 1
    assert entry["min_ms"] == 5.0
    assert entry["max_ms"] == 50.0
    assert abs(entry["avg_ms"] - 25.83) < 0.1
    assert entry["p95_ms"] >= 40.0

    summary = stats.format_summary()
    assert "AUDIT_STATS" in summary
    assert "GET /dir/{path:path}" in summary
    assert "count=6" in summary
    assert "errors=1" in summary


# ID: API-AUDIT-007
def test_gateway_app_registers_audit_middleware_and_stats() -> None:
    import gfarm_http_gateway as gw
    import routes  # noqa: F401  # registers API routes on gw.app

    assert hasattr(gw.app.state, "audit_stats")
    gw.app.state.audit_stats.reset()

    client = TestClient(gw.app)
    res = client.get("/user_info")
    assert res.status_code in (200, 401, 403)
    snap = gw.app.state.audit_stats.snapshot()
    assert ("GET", "/user_info") in snap
    assert snap[("GET", "/user_info")]["count"] >= 1


# ID: API-AUDIT-008
def test_audit_middleware_disabled_and_uvicorn_access_logger_toggle() -> None:
    import logging

    import gfarm_http_gateway as gw

    logs: list[str] = []
    stats = AuditStats()
    app = FastAPI()
    app.add_middleware(
        AuditMiddleware,
        stats=stats,
        emit_log=logs.append,
        enabled=False,
    )

    @app.get("/ping")
    async def ping() -> JSONResponse:
        return JSONResponse({"ok": True})

    client = TestClient(app)
    res = client.get("/ping")
    assert res.status_code == 200
    assert logs == []
    assert stats.snapshot() == {}

    dummy_logger = logging.getLogger("test.uvicorn.access.toggle")
    dummy_handler = logging.NullHandler()
    gw.configure_uvicorn_access_logger(dummy_logger, False, dummy_handler)
    assert dummy_logger.disabled is True
    assert dummy_logger.handlers == []

    gw.configure_uvicorn_access_logger(dummy_logger, True, dummy_handler)
    assert dummy_logger.disabled is False
    assert dummy_logger.handlers == [dummy_handler]
