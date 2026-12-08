from __future__ import annotations

from typing import Any

from starlette.datastructures import Headers
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import cookie_parser
from starlette.types import Receive, Scope, Send

_CHUNK_SIZE = 3800


class ChunkedSessionMiddleware(SessionMiddleware):
    """SessionMiddleware that splits cookies exceeding ~4KB across numbered chunks."""

    def _clear_cookie(self, name: str) -> tuple[bytes, bytes]:
        val = f"{name}=; path={self.path}; Max-Age=0"
        return (b"set-cookie", val.encode("latin-1"))

    def _reassemble_cookie_header(self, scope: Scope) -> int:
        headers = Headers(scope=scope)
        cookie_headers = headers.getlist("cookie")
        if not cookie_headers:
            return 0
        cookies = {
            key: value
            for header in cookie_headers
            for key, value in cookie_parser(header).items()
        }
        chunk_count = 0
        while f"{self.session_cookie}.{chunk_count}" in cookies:
            chunk_count += 1
        if self.session_cookie in cookies or chunk_count == 0:
            return chunk_count
        chunks = [cookies[f"{self.session_cookie}.{i}"] for i in range(chunk_count)]
        joined = "".join(chunks)
        cookie_header = "; ".join([*cookie_headers, f"{self.session_cookie}={joined}"])
        raw_headers = [
            (key, value) for key, value in scope["headers"] if key != b"cookie"
        ]
        raw_headers.append((b"cookie", cookie_header.encode("latin-1")))
        scope["headers"] = raw_headers
        return chunk_count

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        prev_chunks = self._reassemble_cookie_header(scope)

        async def send_wrapper(message: Any) -> None:
            if message["type"] == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(
                    message.get("headers", [])
                )
                out_headers: list[tuple[bytes, bytes]] = []
                prefix = f"{self.session_cookie}=".encode("latin-1")
                for k, v in raw_headers:
                    if k.lower() == b"set-cookie" and v.startswith(prefix):
                        decoded = v.decode("latin-1")
                        eq_idx = decoded.index("=")
                        semi_idx = decoded.find(";", eq_idx)
                        if semi_idx == -1:
                            val = decoded[eq_idx + 1 :]
                            attrs = ""
                        else:
                            val = decoded[eq_idx + 1 : semi_idx]
                            attrs = decoded[semi_idx:]
                        new_chunks = 0
                        if len(val) > _CHUNK_SIZE:
                            # Clear unchunked cookie if present
                            out_headers.append(self._clear_cookie(self.session_cookie))
                            for i in range(0, len(val), _CHUNK_SIZE):
                                chunk = val[i : i + _CHUNK_SIZE]
                                cookie_str = (
                                    f"{self.session_cookie}.{new_chunks}={chunk}{attrs}"
                                )
                                out_headers.append(
                                    (b"set-cookie", cookie_str.encode("latin-1"))
                                )
                                new_chunks += 1
                            for stale in range(new_chunks, prev_chunks):
                                out_headers.append(
                                    self._clear_cookie(f"{self.session_cookie}.{stale}")
                                )
                            continue
                        out_headers.append((k, v))
                        for stale in range(prev_chunks):
                            out_headers.append(
                                self._clear_cookie(f"{self.session_cookie}.{stale}")
                            )
                        continue
                    out_headers.append((k, v))
                message["headers"] = out_headers
            await send(message)

        await super().__call__(scope, receive, send_wrapper)
