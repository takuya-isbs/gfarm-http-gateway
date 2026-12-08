import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from loguru import logger
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_MAX_SAMPLES_PER_ROUTE = 1024
_ERROR_STATUS_THRESHOLD = int(HTTPStatus.BAD_REQUEST)
_DEFAULT_ERROR_STATUS = int(HTTPStatus.INTERNAL_SERVER_ERROR)


@dataclass
class _RouteStats:
    count: int = 0
    error_count: int = 0
    total_ms: float = 0.0
    min_ms: float = math.inf
    max_ms: float = 0.0
    samples_ms: deque[float] = field(
        default_factory=lambda: deque(maxlen=_MAX_SAMPLES_PER_ROUTE)
    )


class AuditStats:
    """Thread-safe in-memory aggregator for API request audit statistics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._routes: dict[tuple[str, str], _RouteStats] = {}

    def record(
        self, method: str, route: str, status: int, duration_ms: float
    ) -> None:
        key = (method, route)
        with self._lock:
            entry = self._routes.get(key)
            if entry is None:
                entry = _RouteStats()
                self._routes[key] = entry
            entry.count += 1
            if status >= _ERROR_STATUS_THRESHOLD:
                entry.error_count += 1
            entry.total_ms += duration_ms
            if duration_ms < entry.min_ms:
                entry.min_ms = duration_ms
            if duration_ms > entry.max_ms:
                entry.max_ms = duration_ms
            entry.samples_ms.append(duration_ms)

    def snapshot(self) -> dict[tuple[str, str], dict[str, Any]]:
        with self._lock:
            result: dict[tuple[str, str], dict[str, Any]] = {}
            for key, entry in self._routes.items():
                avg_ms = (
                    entry.total_ms / entry.count if entry.count > 0 else 0.0
                )
                p95_ms = _percentile(entry.samples_ms, 0.95)
                min_ms = 0.0 if entry.min_ms is math.inf else entry.min_ms
                result[key] = {
                    "count": entry.count,
                    "error_count": entry.error_count,
                    "total_ms": entry.total_ms,
                    "avg_ms": avg_ms,
                    "min_ms": min_ms,
                    "max_ms": entry.max_ms,
                    "p95_ms": p95_ms,
                }
            return result

    def reset(self) -> None:
        with self._lock:
            self._routes.clear()

    def format_summary(self) -> str:
        snap = self.snapshot()
        if not snap:
            return "AUDIT_STATS routes=0"
        parts = [f"AUDIT_STATS routes={len(snap)}"]
        for (method, route), data in sorted(snap.items()):
            parts.append(
                f"{method} {route}: count={data['count']} "
                f"errors={data['error_count']} avg_ms={data['avg_ms']:.2f} "
                f"p95_ms={data['p95_ms']:.2f} max_ms={data['max_ms']:.2f}"
            )
        return " | ".join(parts)


def _percentile(samples: deque[float], q: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return ordered[idx]


def _sanitize_token(value: Any) -> str:
    if value is None:
        return "-"
    text = str(value).strip()
    if not text:
        return "-"
    # Keep single-line key=value format safe from whitespace/newline injection.
    return "_".join(text.split())


class AuditMiddleware:
    """Pure ASGI middleware that emits structured AUDIT logs and collects stats."""

    def __init__(
        self,
        app: ASGIApp,
        stats: AuditStats | None = None,
        emit_log: Callable[[str], None] | None = None,
        exclude_prefixes: tuple[str, ...] = ("/static", "/assets"),
        enabled: bool = True,
    ) -> None:
        self.app = app
        self.stats = stats if stats is not None else AuditStats()
        self.emit_log = emit_log if emit_log is not None else logger.info
        self.exclude_prefixes = exclude_prefixes
        self.enabled = enabled

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if not self.enabled or scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if any(path.startswith(prefix) for prefix in self.exclude_prefixes):
            await self.app(scope, receive, send)
            return

        scope.setdefault("state", {})
        req_id = uuid.uuid4().hex[:8]
        method = str(scope.get("method", "UNKNOWN"))
        client_info = scope.get("client")
        client_ip = _sanitize_token(client_info[0] if client_info else None)

        status_code = _DEFAULT_ERROR_STATUS
        error_name: str | None = None
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", _DEFAULT_ERROR_STATUS))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except BaseException as exc:
            error_name = type(exc).__name__
            status_code = _DEFAULT_ERROR_STATUS
            raise
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            route_obj = scope.get("route")
            route_path = getattr(route_obj, "path", None)
            route = _sanitize_token(route_path if route_path else "UNMATCHED")

            state = scope.get("state") or {}
            user = _sanitize_token(state.get("audit_user"))
            auth_type = _sanitize_token(state.get("audit_auth_type"))

            self.stats.record(method, route, status_code, duration_ms)

            line = (
                f"AUDIT req_id={req_id} client={client_ip} "
                f"user={user} auth_type={auth_type} "
                f"method={method} route={route} "
                f"status={status_code} duration_ms={duration_ms:.2f}"
            )
            if error_name is not None:
                line += f" error={error_name}"
            self.emit_log(line)
