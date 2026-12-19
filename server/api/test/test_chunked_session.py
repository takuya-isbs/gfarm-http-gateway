from chunked_session import ChunkedSessionMiddleware
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient


# ID: API-AUTH-026
def test_chunked_session_splits_and_reassembles_large_session() -> None:
    app = FastAPI()
    app.add_middleware(
        ChunkedSessionMiddleware, secret_key="test-secret", same_site="lax"
    )

    @app.post("/set")
    async def set_val(request: Request) -> JSONResponse:
        request.session["big"] = "x" * 6000
        return JSONResponse({"ok": True})

    @app.get("/get")
    async def get_val(request: Request) -> JSONResponse:
        return JSONResponse({"len": len(request.session.get("big", ""))})

    client = TestClient(app)
    res_set = client.post("/set")
    assert res_set.status_code == 200
    set_cookies = res_set.headers.get_list("set-cookie")
    assert any(c.startswith("session.0=") for c in set_cookies)
    assert any(c.startswith("session.1=") for c in set_cookies)

    chunk0 = next(c for c in set_cookies if c.startswith("session.0="))
    chunk1 = next(c for c in set_cookies if c.startswith("session.1="))
    for chunk_hdr in (chunk0, chunk1):
        lower = chunk_hdr.lower()
        assert "httponly" in lower
        assert "samesite=lax" in lower
        assert "path=/" in lower

    res_get = client.get("/get")
    assert res_get.status_code == 200
    assert res_get.json()["len"] == 6000

    # Tampering a chunk must fail signature verification and yield an empty session
    tampered_client = TestClient(app)
    tampered_client.cookies.update(client.cookies)
    c1 = client.cookies.get("session.1", "")
    tampered_c1 = ("A" if not c1.startswith("A") else "B") + c1[1:]
    chunk_cookie = next(c for c in client.cookies.jar if c.name == "session.1")
    tampered_client.cookies.set(
        chunk_cookie.name,
        tampered_c1,
        domain=chunk_cookie.domain,
        path=chunk_cookie.path,
    )
    assert tampered_client.get("/get").json()["len"] == 0

    @app.post("/shrink")
    async def shrink_val(request: Request) -> JSONResponse:
        request.session["big"] = "y" * 10
        return JSONResponse({"ok": True})

    res_shrink = client.post("/shrink")
    assert res_shrink.status_code == 200
    shrink_cookies = res_shrink.headers.get_list("set-cookie")
    assert any(
        c.startswith("session.0=; ") and "Max-Age=0" in c for c in shrink_cookies
    )
    assert any(
        c.startswith("session.1=; ") and "Max-Age=0" in c for c in shrink_cookies
    )
    assert client.get("/get").json()["len"] == 10


# ID: API-AUTH-027
def test_chunked_session_accepts_multiple_cookie_headers() -> None:
    app = FastAPI()
    app.add_middleware(ChunkedSessionMiddleware, secret_key="test-secret")
    session_value = "x" * 6000

    @app.post("/session")
    def create_session(request: Request) -> None:
        request.session["value"] = session_value

    @app.get("/session")
    def read_session(request: Request) -> dict[str, str | None]:
        return {
            "value": request.session.get("value"),
            "other": request.cookies.get("other"),
        }

    client = TestClient(app)
    assert client.post("/session").is_success
    headers = [("cookie", "other=preserved")]
    headers.extend(
        ("cookie", f"{name}={value}") for name, value in client.cookies.items()
    )
    assert client.get("/session", headers=headers).json() == {
        "value": session_value,
        "other": "preserved",
    }


# ID: API-AUTH-034
def test_chunked_session_handles_three_chunks_and_clear() -> None:
    app = FastAPI()
    app.add_middleware(ChunkedSessionMiddleware, secret_key="test-secret")
    large_value = "z" * 10000

    @app.post("/set")
    def set_large(request: Request) -> JSONResponse:
        request.session["big"] = large_value
        return JSONResponse({"ok": True})

    @app.get("/get")
    def get_large(request: Request) -> JSONResponse:
        return JSONResponse({"len": len(request.session.get("big", ""))})

    @app.post("/clear")
    def clear_session(request: Request) -> JSONResponse:
        request.session.clear()
        return JSONResponse({"ok": True})

    client = TestClient(app)
    res_set = client.post("/set")
    assert res_set.status_code == 200
    chunk_names = {
        hdr.split("=", 1)[0]
        for hdr in res_set.headers.get_list("set-cookie")
        if hdr.startswith("session.")
    }
    assert {"session.0", "session.1", "session.2"}.issubset(chunk_names)
    assert client.get("/get").json()["len"] == 10000

    res_clear = client.post("/clear")
    assert res_clear.status_code == 200
    cleared = res_clear.headers.get_list("set-cookie")
    for idx in range(3):
        assert any(
            c.startswith(f"session.{idx}=; ") and "Max-Age=0" in c for c in cleared
        )
    assert client.get("/get").json()["len"] == 0
