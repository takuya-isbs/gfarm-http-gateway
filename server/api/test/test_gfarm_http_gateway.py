import asyncio
import base64
import contextlib
import io
import json
import os
import tempfile
import time
import zipfile
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import gfarm_commands
import gfarm_http_gateway
import pytest
import pytest_asyncio
import routes
from fastapi import HTTPException
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

import config as gw_config
from config import OidcProviderConfig

client = TestClient(gfarm_http_gateway.app)

test_access_token = "TEST_access_token"
req_headers_oidc_auth = {"Authorization": f"Bearer {test_access_token}"}

user_claim = "oidc_user1"

userpass_str = "TESTUSER123:PASSWO:RD123"  # allow colon in password
userpass_b64_bin = base64.b64encode(userpass_str.encode())
userpass_b64_str = userpass_b64_bin.decode()
req_headers_basic_auth = {"Authorization": "Basic " + userpass_b64_str}

req_headers_anon_auth: dict[str, str] = {}

TEST_IDP1_ISSUER = "https://idp1.test"
TEST_IDP2_ISSUER = "https://idp2.test"
TEST_IDP1_META_URL = f"{TEST_IDP1_ISSUER}/.well-known/openid-configuration"
TEST_IDP2_META_URL = f"{TEST_IDP2_ISSUER}/.well-known/openid-configuration"
TEST_DIR_PATH = "/testdir"


# ID: API-CORE-001
def test_openapi_documents_streaming_response_content_types() -> None:
    openapi = client.get("/openapi.json").json()

    dir_operation = openapi["paths"]["/dir/{gfarm_path}"]["get"]
    dir_content = dir_operation["responses"]["200"]["content"]
    assert set(dir_content) == {"application/x-ndjson", "text/plain"}

    file_operation = openapi["paths"]["/file/{gfarm_path}"]["get"]
    file_content = file_operation["responses"]["200"]["content"]
    assert set(file_content) == {"*/*"}


# ID: API-CORE-002
@pytest.mark.parametrize(
    "value, expected",
    [(True, True), (False, False), ("yes", True), ("on", True),
     ("0", False), ("no", False)],
)
def test_str2bool(value: Any, expected: Any) -> None:
    assert gw_config.str2bool(value) is expected


# ID: API-CORE-003
@pytest.mark.parametrize(
    "value, expected",
    [("a,b", ["a", "b"]), ("", [""])],
)
def test_str2list(value: Any, expected: Any) -> None:
    assert gw_config.str2list(value) == expected


# ID: API-CORE-004
@pytest.mark.parametrize(
    "value, expected",
    [(None, None), ("", None), ("none", None), ("value", "value"),
     (123, None)],
)
def test_str2none(value: Any, expected: Any) -> None:
    assert gw_config.str2none(value) == expected


# ID: API-CORE-005
def test_raise_gfarm_http_error_maps_exception_status() -> None:
    with pytest.raises(HTTPException) as caught:
        routes.raise_gfarm_http_error(
            "gfls", PermissionError("permission denied"), "stdout", ["stderr"])

    assert caught.value.status_code == 403
    detail: Any = caught.value.detail
    assert detail == {
        "command": "gfls",
        "message": "permission denied",
        "stdout": "stdout",
        "stderr": ["stderr"],
    }


# ID: API-CORE-011
def test_normalize_fernet_key_converts_standard_base64() -> None:
    standard_b64 = "qU70WDyIpXdSOT9/7l0hICy0597EPRs+aPb5Mj5Xniw="
    normalized = gfarm_http_gateway.normalize_fernet_key(standard_b64)
    assert normalized == b"qU70WDyIpXdSOT9_7l0hICy0597EPRs-aPb5Mj5Xniw="

    from cryptography.fernet import Fernet

    fernet = Fernet(normalized)
    token = fernet.encrypt(b"session-payload")
    assert fernet.decrypt(token) == b"session-payload"
    assert gfarm_http_gateway.normalize_fernet_key(normalized.decode()) == normalized


# ID: API-CORE-006
def test_load_config_from_file_filters_and_unquotes(tmp_path: Any) -> None:
    config_file = tmp_path / "gateway.conf"
    config_file.write_text(
        'GFARM_HTTP_DEBUG="yes" # enable debug\n'
        'GFARM_HTTP_ORIGINS=http://localhost:8000,http://localhost:8080\n'
        'UNRELATED=value\n'
        'invalid line\n'
    )

    config = gw_config.load_legacy_config_from_file(config_file)

    assert config == {
        "GFARM_HTTP_DEBUG": "yes",
        "GFARM_HTTP_ORIGINS": "http://localhost:8000,http://localhost:8080",
    }


# ID: API-CORE-007
def test_load_config_from_env_filters_keys(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        os,
        "environ",
        {
            "GFARM_HTTP_DEBUG": "yes",
            "GFARM_HTTP_TMPDIR": "/tmp/gfarm-http-gateway",
            "UNRELATED": "value",
        },
    )

    config = gw_config.load_config_from_env()

    assert config == {
        "GFARM_HTTP_DEBUG": "yes",
        "GFARM_HTTP_TMPDIR": "/tmp/gfarm-http-gateway",
    }


# ID: API-CORE-008
def test_manage_tempfiles_creates_private_directories(
    tmp_path: Any, monkeypatch: Any
) -> None:
    tmpdir = tmp_path / "gateway-tmp"
    monkeypatch.setattr(gfarm_http_gateway, "TMPDIR", str(tmpdir))
    monkeypatch.setattr(
        gfarm_http_gateway, "TMPDIR_TOKENS", str(tmpdir / "tokens"))
    monkeypatch.setattr(
        gfarm_http_gateway, "TMPDIR_TARTMP", str(tmpdir / "tartmp"))

    gfarm_http_gateway.manage_tempfiles()

    for path in (tmpdir, tmpdir / "tokens", tmpdir / "tartmp"):
        assert path.is_dir()
        assert (path.stat().st_mode & 0o777) == 0o700


# ID: API-CORE-009
@pytest.mark.parametrize(
    "st_uid, st_mode, message",
    [
        (os.getuid() + 1, 0o700, "must be owned"),
        (os.getuid(), 0o755, "must be private"),
    ],
)
def test_check_tempdir_mode_rejects_insecure_directory(
        monkeypatch: Any, st_uid: Any, st_mode: Any, message: Any) -> None:
    monkeypatch.setattr(gfarm_http_gateway, "TMPDIR", "/tmp/test-gateway")
    monkeypatch.setattr(os.path, "exists", lambda path: True)
    monkeypatch.setattr(
        os,
        "stat",
        lambda path: SimpleNamespace(st_uid=st_uid, st_mode=st_mode),
    )

    with pytest.raises(PermissionError, match=message):
        gfarm_http_gateway.check_tempdir_mode()


# ID: API-CORE-010
@pytest.mark.parametrize(
    "error, exception",
    [
        ("No such file or directory", FileNotFoundError),
        ("Unknown host", FileNotFoundError),
        ("Permission denied", PermissionError),
        ("Connection refused", ConnectionRefusedError),
        ("Authentication error", gfarm_commands.AuthenticationError),
        ("unexpected error", RuntimeError),
    ],
)
def test_classify_gfarm_error(error: Any, exception: Any) -> None:
    result = gfarm_commands.classify_gfarm_error([error])

    assert isinstance(result, exception)


# ID: API-OIDC-001
@pytest.mark.asyncio
async def test_login_oidc_username_is_used_by_set_env(monkeypatch: Any) -> None:
    request = Mock()
    request.client.host = "127.0.0.1"
    request.session = {}
    p_allow = OidcProviderConfig(
        id="default",
        display_name="Default",
        redirect_uri_page="index",
        override_redirect_uri="https://example.test/auth",
        client_id="c1",
        client_secret=None,
        base_url="https://idp.test",
        meta_url="https://idp.test/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
        allow_gfarm_username=True,
    )
    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p_allow])
    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS_BY_ID", {p_allow.id: p_allow}
    )
    monkeypatch.setattr(gfarm_http_gateway, "DEFAULT_OIDC_PROVIDER_ID", p_allow.id)
    monkeypatch.setattr(
        gfarm_http_gateway,
        "OIDC_OVERRIDE_REDIRECT_URI",
        "https://example.test/auth",
    )
    redirect_response = Mock()
    authorize_redirect = AsyncMock(return_value=redirect_response)
    monkeypatch.setattr(
        gfarm_http_gateway.provider,
        "authorize_redirect",
        authorize_redirect,
    )

    response = await routes.login_oidc(
        request,
        username=" selected-user ",
    )

    assert response is redirect_response
    assert request.session == {
        gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY: "selected-user"
    }
    authorize_redirect.assert_awaited_once_with(
        request,
        "https://example.test/auth",
    )

    access_token = "access-token"
    with patch("gfarm_http_gateway.switch_auth_from_session",
               new=AsyncMock(return_value=(
                   gfarm_http_gateway.AUTHZ_TYPE_OAUTH,
                   None,
                   access_token))):
        with patch("gfarm_http_gateway.get_user_from_access_token",
                   return_value="claim-user"):
            env = await gfarm_http_gateway.set_env(request, None)

    assert env["GFARM_SASL_USER"] == "selected-user"


@pytest.fixture(params=[False, True], ids=["redis", "stateless"])
def gateway_mode(request: pytest.FixtureRequest) -> Any:
    with patch.object(gfarm_http_gateway, "STATELESS_MODE", request.param):
        yield


@pytest.fixture
def mock_claims() -> Any:
    with patch("jose.jwt.get_unverified_claims") as mock:
        mock.return_value = {
            "sub": user_claim,
        }
        yield mock


@pytest.fixture
def mock_anon() -> Any:
    with patch("gfarm_http_gateway.ALLOW_ANONYMOUS", "yes") as mock:
        yield mock


@pytest.fixture
def mock_access_token() -> Any:
    with patch("gfarm_http_gateway.get_access_token") as mock:
        mock.return_value = test_access_token
        yield mock


@pytest.fixture
def mock_access_token_none() -> Any:
    with patch("gfarm_http_gateway.get_access_token") as mock:
        mock.return_value = None
        yield mock


@pytest.fixture
def mock_user_passwd() -> Any:
    with patch("gfarm_http_gateway.get_user_passwd") as mock:
        mock.return_value = tuple(userpass_str.split(":", 1))
        yield mock


@pytest.fixture
def mock_get_file_info(request: Any) -> Any:
    mapping = getattr(request, "param", None)
    with patch("gfarm_commands.get_file_info") as mock:
        if isinstance(mapping, dict):
            def _side_effect(_env: Any, path: Any) -> Any:
                if path in mapping:
                    exists, is_dir, size = mapping[path]
                    return gfarm_commands.FileInfo(
                        exists=exists, is_file=not is_dir, size=size, mtime=1717232400
                    )
                return gfarm_commands.FileInfo(
                    exists=True, is_file=True, size=1, mtime=1717232400
                )

            mock.side_effect = _side_effect
        else:
            mock.return_value = gfarm_commands.FileInfo(
                exists=True, is_file=True, size=1, mtime=1717232400
            )
        yield mock


def mock_exec_common(mock: Any, stdout: Any, stderr: Any, result: Any) -> Any:
    # Dummy asyncio.subprocess.Process
    mock_proc = Mock()
    mock_proc.stdin = Mock(spec=asyncio.StreamWriter)
    # mock_proc.stdin = Mock(spec=asyncio.StreamWriter()
    mock_proc.stdout = asyncio.StreamReader()
    if stdout is not None:
        mock_proc.stdout.feed_data(stdout)
    mock_proc.stdout.feed_eof()
    mock_proc.stderr = asyncio.StreamReader()
    if stderr is not None:
        mock_proc.stderr.feed_data(stderr)
    mock_proc.stderr.feed_eof()
    mock_future_wait: asyncio.Future[Any] = asyncio.Future()
    mock_proc.wait.return_value = mock_future_wait
    mock_future_wait.set_result(result)
    mock.return_value = mock_proc
    return mock


def _make_mock_exec_fixture(target: str) -> Any:
    """Create a pytest fixture patching a subprocess target with mock_exec_common."""
    @pytest_asyncio.fixture(scope="function")
    async def _fixture(request: Any) -> Any:
        stdout, stderr, result = request.param
        with patch(target) as mock:
            yield mock_exec_common(mock, stdout, stderr, result)

    return _fixture


# See: https://docs.pytest.org/en/latest/example/parametrize.html#apply-indirect-on-particular-arguments  # noqa: E501
mock_exec = _make_mock_exec_fixture("asyncio.create_subprocess_exec")
mock_gfstat = _make_mock_exec_fixture("gfarm_commands.gfstat")
mock_gfmv = _make_mock_exec_fixture("gfarm_commands.gfmv")
mock_gfrm = _make_mock_exec_fixture("gfarm_commands.gfrm")
mock_gfls = _make_mock_exec_fixture("gfarm_commands.gfls")
mock_gfwhoami = _make_mock_exec_fixture("gfarm_commands.gfwhoami")


@pytest.fixture
def mock_get_file_info_not_file() -> Any:
    with patch("gfarm_commands.get_file_info") as mock:
        mock.return_value = gfarm_commands.FileInfo(
            exists=True, is_file=False, size=1, mtime=0
        )
        yield mock


@pytest.fixture
def mock_get_file_info_not_found() -> Any:
    with patch("gfarm_commands.get_file_info") as mock:
        mock.side_effect = FileNotFoundError("no such file or directory")
        yield mock


@pytest_asyncio.fixture(scope="function")
async def mock_gfexport(request: Any) -> Any:
    stderr, result = request.param
    with patch('gfarm_commands.gfexport') as mock:
        def _gfexport_dynamic_side_effect(env_arg: Any, filepath_arg: Any) -> Any:
            mock_proc = MagicMock()

            # stdout: simulate read() and readline()
            mock_proc.stdout = AsyncMock()
            data = filepath_arg.encode()
            mock_proc.stdout.read = AsyncMock(side_effect=[data, b""])
            mock_proc.stdout.readline = AsyncMock(side_effect=[
                filepath_arg.encode() + b"\n",  # one line
                b""  # EOF
            ])

            # stderr: simulate readline() to produce all lines
            mock_proc.stderr = AsyncMock()
            mock_proc.stderr.readline = AsyncMock(side_effect=[
                (stderr if isinstance(stderr, bytes) else stderr.encode()) +
                b"\n",  # line 1
                b""  # EOF
            ])

            mock_proc.returncode = result
            mock_proc.wait = AsyncMock(return_value=result)
            return mock_proc, filepath_arg

        mock.side_effect = _gfexport_dynamic_side_effect
        yield mock


def _make_stream_proc(stdout: bytes, stderr: bytes = b"", returncode: int = 0) -> Mock:
    """Create a mock subprocess supporting communicate, stdout iter/read, and stderr."""
    mock_proc = Mock()
    mock_proc.returncode = returncode

    # Simulate .communicate()
    async def communicate(input: Any = None) -> Any:
        return stdout, stderr

    mock_proc.communicate = AsyncMock(side_effect=communicate)

    # Simulate .stdout iteration and .read()
    lines = stdout.splitlines(keepends=True)

    async def _stdout_iter() -> Any:
        for line in lines:
            yield line

    mock_proc.stdout = Mock()
    mock_proc.stdout.__aiter__ = lambda _self: _stdout_iter()
    mock_proc.stdout.read = AsyncMock(return_value=stdout)

    # Simulate .stderr.readline()
    mock_proc.stderr = Mock()
    mock_proc.stderr.readline = AsyncMock(
        side_effect=[stderr, b""] if stderr else [b""]
    )

    # Simulate .wait()
    mock_proc.wait = AsyncMock(return_value=returncode)
    return mock_proc


@pytest.fixture
def mock_setfacl(request: Any) -> Any:
    stdout, stderr, returncode = request.param
    with patch("asyncio.create_subprocess_exec") as mock:
        mock.return_value = _make_stream_proc(stdout, stderr, returncode)
        yield mock  # let test inspect it


@pytest_asyncio.fixture(scope="function")
async def mock_gfptar(request: Any) -> Any:
    stdout, stderr, result = request.param

    mock_proc = MagicMock()
    mock_proc.returncode = result
    mock_proc.wait = AsyncMock(return_value=result)

    # simulate stdout line-by-line (1 byte at a time)
    mock_proc.stdout = AsyncMock()
    b_stream = list(stdout) + [b""]
    mock_proc.stdout.read = AsyncMock(
        side_effect=[
            bytes([b]) if isinstance(b, int) else b for b in b_stream
        ])
    mock_proc.stdout.readline = AsyncMock(side_effect=[
        stdout + b"\n",
        b""
    ])

    mock_proc.stderr = AsyncMock()
    mock_proc.stderr.readline = AsyncMock(side_effect=[
        (stderr if isinstance(stderr, bytes) else stderr.encode()) + b"\n",
        b""
    ])

    with patch("gfarm_commands.gfptar",
               return_value=(mock_proc, ["test"])):
        yield mock_proc


def assert_is_oidc_auth(kwargs: Any) -> None:
    env = kwargs.get("env")
    mech = env.get("GFARM_SASL_MECHANISMS")
    assert mech == "XOAUTH2"
    user = env.get("GFARM_SASL_USER")
    assert user == user_claim


def assert_is_basic_auth(kwargs: Any) -> None:
    env = kwargs.get("env")
    mech = env.get("GFARM_SASL_MECHANISMS")
    assert mech == "PLAIN"
    user = env.get("GFARM_SASL_USER")
    assert user == "TESTUSER123"
    passwd = env.get("GFARM_SASL_PASSWORD")
    assert passwd == "PASSWO:RD123"


def assert_is_anon_auth(kwargs: Any) -> None:
    env = kwargs.get("env")
    mech = env.get("GFARM_SASL_MECHANISMS")
    assert mech == "ANONYMOUS"


def assert_gfarm_http_error(
    response: Any, code: Any, command: Any, expect_msg_list: Any, stdout: Any
) -> None:
    assert response.status_code == code
    j = response.json()
    detail = j.get("detail")
    assert detail.get("command") == command
    if expect_msg_list:
        message = detail.get("message")
        for msg in expect_msg_list:
            assert msg in message
    if stdout:
        assert detail.get("stdout") == stdout


gfstat_file_stdout = """
File: "/tmp/test.pdf"
Size: 54321         Filetype: regular file
Mode: (1777)        Uid: ( user1)  Gid: (gfarmadm)
Inode: 99999999     Gen: 9999999
                    (00000000000000030000000000000000)
Links: 2            Ncopy: 1
Access: 2025-02-10 18:27:33.191688265 +0000
Modify: 2025-02-10 18:27:31.071120060 +0000
Change: 2025-02-10 18:15:09.400000000 +0900
MetadataHost: gfmd1
MetadataPort: 601
MetadataUser: user1
"""
gfstat_dir_stdout = """
File: "/tmp"
Size: 0             Filetype: directory
Mode: (1777)        Uid: ( user1)  Gid: (gfarmadm)
Inode: 3            Gen: 5
                    (00000000000000030000000000000000)
Links: 2            Ncopy: 1
Access: 2025-02-10 18:27:33.191688265 +0000
Modify: 2025-02-10 18:27:31.071120060 +0000
Change: 2025-02-10 18:15:09.400000000 +0900
MetadataHost: gfmd1
MetadataPort: 601
MetadataUser: user1
"""
parsed_stat = {
    "File": "/tmp",
    "Size": 0,
    "Filetype": "directory",
    "Mode": "1777",
    "Uid": "user1",
    "Gid": "gfarmadm",
    "Inode": 3,
    "Gen": 5,
    "Links": 2,
    "Ncopy": 1,
    "Access": "2025-02-10 18:27:33.191688 +0000",
    "AccessSeconds": 1739212053,
    "AccessNanos": 191688265,
    "Modify": "2025-02-10 18:27:31.071120 +0000",
    "ModifySeconds": 1739212051,
    "ModifyNanos": 71120060,
    "Change": "2025-02-10 18:15:09.400000 +0900",
    "ChangeSeconds": 1739178909,
    "ChangeNanos": 400000000,
    "MetadataHost": "gfmd1",
    "MetadataPort": "601",
    "MetadataUser": "user1",
}


def test_parse_gfstat() -> None:
    st = gfarm_commands.parse_gfstat(gfstat_dir_stdout).model_dump()
    assert st == parsed_stat


expect_gfwhoami_stdout = "testuser"
expect_gfwhoami = (expect_gfwhoami_stdout.encode(), b"error", 0)

expect_gfwhoami_error = (None, b"error", 1)


# ID: API-AUTH-001
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_oidc_auth(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/conf/me", headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfwhoami',)
    assert_is_oidc_auth(kwargs)
    assert response.text == expect_gfwhoami_stdout


# ID: API-AUTH-002
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_basic_auth(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/conf/me", headers=req_headers_basic_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfwhoami',)
    assert_is_basic_auth(kwargs)
    assert response.text == expect_gfwhoami_stdout


# ID: API-AUTH-003
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_anon_auth_enabled(
    mock_anon: Any, mock_claims: Any, mock_exec: Any
) -> None:
    # GFARM_HTTP_ALLOW_ANONYMOUS=yes
    response = client.get("/conf/me", headers=req_headers_anon_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfwhoami',)
    assert_is_anon_auth(kwargs)
    assert response.text == expect_gfwhoami_stdout


# ID: API-AUTH-004
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_anon_auth_disabled(mock_claims: Any, mock_exec: Any) -> None:
    # GFARM_HTTP_ALLOW_ANONYMOUS=no (default)
    response = client.get("/conf/me", headers=req_headers_anon_auth)
    assert response.status_code == 401


# ID: API-AUTH-005
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_oidc_session(
    mock_claims: Any, mock_access_token: Any, mock_exec: Any
) -> None:
    response = client.get("/conf/me")
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfwhoami',)
    assert_is_oidc_auth(kwargs)
    assert response.text == expect_gfwhoami_stdout


# ID: API-AUTH-006
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfwhoami], indirect=True)
async def test_whoami_basic_session(mock_claims: Any, mock_access_token_none: Any,
                                    mock_user_passwd: Any, mock_exec: Any) -> None:
    response = client.get("/conf/me")
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfwhoami',)
    assert_is_basic_auth(kwargs)
    assert response.text == expect_gfwhoami_stdout


# ID: API-AUTH-007
def test_debug_page_api_actions(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        gfarm_http_gateway,
        "login_check",
        AsyncMock(return_value=(True, None, "", "")),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "GFARM_HTTP_DEBUG",
        True,
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_logout_url",
        AsyncMock(return_value=""),
    )

    response = client.get("/debug")
    script_response = client.get("/static/js/gfarm.js")

    assert response.status_code == 200
    assert script_response.status_code == 200

    script = script_response.text

    expected_api_fragments = [
        'fetch("./conf/me")',
        'my_fetch("./access_token")',
        'let api_dir = "./dir";',
        'const dlurl = `./file${epath}?action=download`;',
        'const uploadUrl = "./file" + dirPath + file.name;',
        'const url = `./file${epath}${query ? "?" + query : ""}`;',
        'const url = `./dir${epath}${query}`;',
        'const url = `./move`;',
        'const url = `./attr${epath}${query ? "?" + query : ""}`;',
        'const url = `./attr${epath}`;',
        'fetch("./gfptar", {',
        'xhr.open("GET", dlurl);',
        'xhr.open("PUT", uploadUrl);',
        'method: "DELETE"',
        'method: "POST"',
        'await dirCommon("mkdir_path", "mkdir_output", "PUT"',
        'await dirCommon("rmdir_path", "rmdir_output", "DELETE"',
    ]
    for fragment in expected_api_fragments:
        assert fragment in script

    expected_parameters = [
        'params.append("show_hidden", 1)',
        'params.append("long_format", 1)',
        'params.append("recursive", 1)',
        'params.append("effperm", 1)',
        'params.append("ign_err", 1)',
        'params.append("time_format", lsTimeFormat.value)',
        'params.append("output_format", lsOutputFormat.value)',
        'params.append("force", 1)',
        'params.append("check_sum", 1)',
        'params.append("check_symlink", 1)',
        'const params = p ? "?p=1" : "";',
        'source: src',
        'destination: dest',
        'Mode: mode',
        'source: [src]',
        'options: options',
    ]
    for fragment in expected_parameters:
        assert fragment in script


expect_gfls_stdout = "test gfls stdout"
expect_gfls = ((expect_gfls_stdout).encode(), b"error", 0)


# ID: API-LIST-001
@pytest.mark.usefixtures("gateway_mode")
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls], indirect=True)
async def test_dir_list(
    mock_claims: Any, mock_get_file_info_not_file: Any, mock_exec: Any
) -> None:
    response = client.get("/dir/testdir?long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-T', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_stdout in line for line in lines)


# ID: API-LIST-002
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls], indirect=True)
async def test_dir_list_a(
    mock_claims: Any, mock_get_file_info_not_file: Any, mock_exec: Any
) -> None:
    response = client.get("/dir/testdir?show_hidden=1"
                          "&long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    # NOT WORK: mock_exec.assert_called_with(args=['gfls', '-a', 'testdir'])
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-a', '-T', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_stdout in line for line in lines)


# ID: API-LIST-003
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls], indirect=True)
async def test_dir_list_l(
    mock_claims: Any, mock_get_file_info_not_file: Any, mock_exec: Any
) -> None:
    response = client.get("/dir/testdir?long_format=1&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-l', '-T', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_stdout in line for line in lines)


# ID: API-LIST-004
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls], indirect=True)
async def test_dir_list_R(
    mock_claims: Any, mock_get_file_info_not_file: Any, mock_exec: Any
) -> None:
    response = client.get("/dir/testdir?recursive=1"
                          "&long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-R', '-T', '/testdir')
    assert response.text == ""


# ID: API-LIST-005
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls], indirect=True)
async def test_dir_list_e(
    mock_claims: Any, mock_get_file_info_not_file: Any, mock_exec: Any
) -> None:
    response = client.get("/dir/testdir?effperm=1"
                          "&long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-T', '-e', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_stdout in line for line in lines)


expect_gfls_stdout_data = (
    b"-rw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 testfile1.txt\n"
)
gfls_success_param = (expect_gfls_stdout_data, b"", 0)

mtime = time.mktime(time.strptime("Jun 01 09:00:00 2024", '%b %d %H:%M:%S %Y'))
expect_gfls_json_stdout = {
    'mode_str': '-rw-r--r--',
    'is_file': True,
    'is_dir': False,
    'is_sym': False,
    'linkname': '',
    'nlink': 1,
    'uname': 'user',
    'gname': 'group',
    'size': 5678,
    'mtime': mtime,
    'name': 'testfile1.txt',
    'path': '/testdir/testfile1.txt',
    'perms': None
}


# ID: API-LIST-006
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [gfls_success_param], indirect=True)
async def test_dir_list_json(mock_claims: Any, mock_get_file_info_not_file: Any,
                             mock_exec: Any) -> None:
    response = client.get("/dir/testdir",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-ndjson"
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-l', '-T', '/testdir')
    lines = [json.loads(line) async for line in response.aiter_lines()]
    assert expect_gfls_json_stdout in lines


expect_gfls_err_msg = "test gfls (error)"
expect_gfls_err = ((expect_gfls_err_msg + "\n").encode(), b"error", 1)


# ID: API-LIST-007
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls_err], indirect=True)
async def test_dir_list_err(mock_claims: Any, mock_get_file_info_not_file: Any,
                            mock_exec: Any) -> None:
    response = client.get("/dir/testdir?long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-T', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_err_msg in line for line in lines)
    assert any("Failed to execute gfls:" in line for line in lines)


# ID: API-LIST-008
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfls_err], indirect=True)
async def test_dir_list_ign_err(mock_claims: Any, mock_get_file_info_not_file: Any,
                                mock_exec: Any) -> None:
    response = client.get("/dir/testdir?ign_err=1"
                          "&long_format=0&output_format=plain",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfls', '-T', '/testdir')
    lines = [line async for line in response.aiter_lines()]
    assert any(expect_gfls_err_msg in line for line in lines)
    assert not any("Failed to execute gfls:" in line for line in lines)


no_stdout = ""
expect_no_stdout = (no_stdout.encode(), b"", 0)


# ID: API-FILE-001
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_dir_create(mock_claims: Any, mock_exec: Any) -> None:
    response = client.put("/dir/a/testdir", headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfmkdir', '/a/testdir')
    assert response.text == no_stdout


# ID: API-FILE-002
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_dir_remove(mock_claims: Any, mock_exec: Any) -> None:
    response = client.delete("/dir/testdir", headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfrmdir', '/testdir')
    assert response.text == no_stdout


gfexport_stdout = b"test output data"
expect_gfexport = (gfexport_stdout, b"", 0)
expect_gfstat_file = (gfstat_file_stdout.encode(), b"", 0)


# ID: API-FILE-003
@pytest.mark.usefixtures("gateway_mode")
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path, expected_content_type",
    [
        ("/file/a/testfile.txt", "text/plain; charset=utf-8"),
        ("/file/a/testfile.unknown", "application/octet-stream"),
    ],
)
@pytest.mark.parametrize("mock_gfstat", [expect_gfstat_file], indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_gfexport], indirect=True)
async def test_file_export(
    mock_claims: Any, mock_gfstat: Any, mock_exec: Any, path: Any,
    expected_content_type: Any,
) -> None:
    response = client.get(path,
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    assert response.headers["content-type"] == expected_content_type
    args, kwargs = mock_exec.call_args
    assert args == ('gfexport', path.removeprefix("/file"))
    assert response.content == gfexport_stdout


# ID: API-FILE-004
@pytest.mark.usefixtures("gateway_mode")
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfmv", [expect_no_stdout], indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_file_import(mock_claims: Any, mock_gfmv: Any, mock_exec: Any) -> None:
    input_data = b"test data"
    response = client.put("/file/a/testfile.txt",
                          content=input_data,
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    assert response.text == no_stdout
    gfreg_proc = mock_exec.return_value
    written_data = b"".join([call.args[0] for call in
                             gfreg_proc.stdin.write.call_args_list])
    assert written_data == input_data
    args, kwargs = mock_exec.call_args
    assert args[0] == 'gfreg'
    args, kwargs = mock_gfmv.call_args
    assert args[2] == '/a/testfile.txt'


expect_gfreg_err = (b"", b"error", 1)


def repeat_str(text: Any, length: Any) -> Any:
    repeated_string = ""
    while len(repeated_string) < length:
        repeated_string += text
    return repeated_string[:length]


# ID: API-FILE-005
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfrm", [expect_no_stdout], indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_gfreg_err], indirect=True)
async def test_file_import_err(
    mock_claims: Any, mock_gfrm: Any, mock_exec: Any
) -> None:
    MAXNAMELEN = 255
    MAXVIEWNAMELEN = 128
    fname = "/dir/" + repeat_str("abcde", MAXNAMELEN)
    input_data = b"input data2"
    response = client.put(f"/file{fname}",
                          content=input_data,
                          headers=req_headers_oidc_auth)
    expect_msg_list = ["Failed to execute: gfreg",
                       repeat_str("abcde", MAXVIEWNAMELEN)]
    assert_gfarm_http_error(response, 500, "gfreg", expect_msg_list, None)
    gfreg_proc = mock_exec.return_value
    written_data = b"".join([call.args[0] for call in
                             gfreg_proc.stdin.write.call_args_list])
    assert written_data == input_data

    args, kwargs = mock_exec.call_args
    assert args[0] == 'gfreg'
    assert len(args[1]) < MAXNAMELEN

    args, kwargs = mock_gfrm.call_args
    assert len(args[1]) < MAXNAMELEN
    assert kwargs["force"] is True


# ID: API-FILE-006
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_file_remove(mock_claims: Any, mock_exec: Any) -> None:
    response = client.delete("/file/test.pptx", headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfrm', '/test.pptx')
    assert response.text == no_stdout


# ID: API-FILE-007
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_file_remove_with_args(mock_claims: Any, mock_exec: Any) -> None:
    response = client.delete("/file/test.pptx?force=on&recursive=on",
                             headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfrm', '-f', '-r', '/test.pptx')
    assert response.text == no_stdout


# ID: API-FILE-008
@pytest.mark.usefixtures("gateway_mode")
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_move_rename(mock_claims: Any, mock_exec: Any) -> None:
    src = "/dir1/file1.txt"
    dest = "/dir2/file2.txt"
    move = {
        "source": src,
        "destination": dest
    }
    response = client.post("/move",
                           json=move,
                           headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfmv', src, dest)
    assert response.text == no_stdout


expect_gfstat_dir = (gfstat_dir_stdout.encode(), b"", 0)


# ID: API-FILE-009
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfstat_dir], indirect=True)
async def test_get_attr(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/attr/dir/testfile.txt",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfstat', '-M', '/dir/testfile.txt')
    assert response.json() == parsed_stat


# ID: API-FILE-010
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_change_attr(mock_claims: Any, mock_exec: Any) -> None:
    mode = "1750"
    update_stat = {
        "Mode": mode,
    }
    response = client.put("/attr/dir/file1.mp4",
                          json=update_stat,
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfchmod', mode, "/dir/file1.mp4")
    assert response.text == no_stdout


expect_gfuser_stdout = "testuser:testuser:/home:test"
expect_gfuser = (expect_gfuser_stdout.encode(), b"error", 0)


# ID: API-AUTH-008
@pytest.mark.usefixtures("gateway_mode")
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfwhoami", [expect_gfwhoami], indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_gfuser], indirect=True)
async def test_user_info_with_access_token(
    mock_claims: Any, mock_exec: Any, mock_gfwhoami: Any, mock_access_token: Any
) -> None:
    response = client.get("/user_info",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    json = response.json()
    assert json["username"] == expect_gfwhoami_stdout


# ID: API-AUTH-009
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfwhoami", [expect_gfwhoami], indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_gfuser], indirect=True)
async def test_user_info_with_password(
    mock_claims: Any, mock_exec: Any, mock_gfwhoami: Any, mock_user_passwd: Any
) -> None:
    response = client.get("/user_info",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    json = response.json()
    assert json["username"] == expect_gfwhoami_stdout


# ID: API-AUTH-010
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfwhoami",
                         [expect_gfwhoami_error], indirect=True)
async def test_user_info_None(mock_claims: Any, mock_gfwhoami: Any) -> None:
    response = client.get("/user_info",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 401


# ID: API-AUTH-035
# New test: no existing /user_info test raises from get_access_token().
@pytest.mark.asyncio
async def test_user_info_handles_get_access_token_exception(monkeypatch: Any) -> None:
    mock_get_token: AsyncMock = AsyncMock(
        side_effect=RuntimeError("token fetch failed")
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "get_access_token",
        mock_get_token,
    )
    response = client.get("/user_info")
    assert response.status_code == 401
    mock_get_token.assert_awaited_once()


# ID: API-AUTH-011
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_gfwhoami, expected_error, hidden_detail",
    [
        (
            (None, b"gfwhoami: authentication error for unknown user", 1),
            "Authentication failed",
            "authentication error for unknown user",
        ),
        (
            (None, b"gfwhoami: connection refused by gfmd", 1),
            "Failed to connect to Gfarm",
            "connection refused by gfmd",
        ),
    ],
    indirect=["mock_gfwhoami"],
)
async def test_user_info_distinguishes_auth_and_connection_error(
    mock_claims: Any,
    mock_gfwhoami: Any,
    expected_error: str,
    hidden_detail: str,
) -> None:
    local_client = TestClient(
        gfarm_http_gateway.app, base_url="https://testserver"
    )
    response = local_client.get(
        "/user_info", headers=req_headers_oidc_auth
    )
    assert response.status_code == 401

    login_response = local_client.get("/login")
    assert login_response.status_code == 200
    assert expected_error in login_response.text
    assert hidden_detail not in login_response.text


# ID: API-OIDC-002
@pytest.mark.asyncio
async def test_per_provider_token_settings_in_verify_and_user_claim(
    monkeypatch: Any,
) -> None:
    from jose import jwt as jose_jwt

    p1 = OidcProviderConfig(
        id="p1",
        display_name="P1",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
        token_verify=True,
        token_min_valid_time_remaining=60,
        token_audience="aud-1",
        token_user_claim="hpci.id",
    )
    p2 = OidcProviderConfig(
        id="p2",
        display_name="P2",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url=TEST_IDP2_ISSUER,
        meta_url=TEST_IDP2_META_URL,
        keys_url=None,
        logout_url=None,
        token_verify=False,
        token_min_valid_time_remaining=120,
        token_audience="aud-2",
        token_user_claim="preferred_username",
    )
    jwk1 = {"kty": "oct", "k": "c2VjcmV0LWtleS0xMjM0NTY3ODkwMTIzNDU2", "kid": "k1"}

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_metadata",
        AsyncMock(return_value={"issuer": TEST_IDP1_ISSUER}),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_jwks",
        AsyncMock(return_value={"keys": [jwk1]}),
    )

    exp_soon = int(time.time()) + 90
    tok1 = jose_jwt.encode(
        {
            "iss": TEST_IDP1_ISSUER,
            "aud": "aud-1",
            "hpci.id": "user-one",
            "sub": "sub-one",
            "exp": exp_soon,
        },
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    tok1_wrong_aud = jose_jwt.encode(
        {
            "iss": TEST_IDP1_ISSUER,
            "aud": "aud-2",
            "hpci.id": "user-one",
            "exp": exp_soon,
        },
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    tok2 = jose_jwt.encode(
        {
            "iss": TEST_IDP2_ISSUER,
            "aud": "aud-2",
            "preferred_username": "user-two",
            "sub": "sub-two",
            "exp": exp_soon,
        },
        jwk1,
        algorithm="HS256",
    )

    assert await gfarm_http_gateway.verify_token(tok1) is not None
    assert await gfarm_http_gateway.verify_token(tok1_wrong_aud) is None
    assert gfarm_http_gateway.get_user_from_access_token(tok1) == "user-one"
    assert gfarm_http_gateway.get_user_from_access_token(tok2) == "user-two"
    # p1 has min_valid_time_remaining=60 (not expired for +90s);
    # p2 has verify=False and min_valid_time_remaining=120 (expired).
    assert await gfarm_http_gateway.is_expired_token({"access_token": tok1}) is False
    assert await gfarm_http_gateway.is_expired_token({"access_token": tok2}) is True


# ID: API-OIDC-003
def test_login_page_renders_provider_select_only_for_multiple_providers(
    monkeypatch: Any,
) -> None:
    single = [gfarm_http_gateway.OIDC_PROVIDERS[0]]
    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", single)
    single_resp = client.get("/login")
    assert single_resp.status_code == 200
    assert 'name="provider"' not in single_resp.text

    p1 = OidcProviderConfig(
        id="z-last",
        display_name="First in File",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url="https://idp1.example",
        meta_url="https://idp1.example/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
    )
    p2 = OidcProviderConfig(
        id="a-first",
        display_name="Second in File",
        redirect_uri_page="auth",
        override_redirect_uri="",
        client_id="c2",
        client_secret="s2",
        base_url="https://idp2.example",
        meta_url="https://idp2.example/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
    )
    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    multi_resp = client.get("/login")
    assert multi_resp.status_code == 200
    assert 'name="provider"' in multi_resp.text
    first_pos = multi_resp.text.index(
        '<option value="z-last">First in File</option>'
    )
    second_pos = multi_resp.text.index(
        '<option value="a-first">Second in File</option>'
    )
    assert first_pos < second_pos


# ID: API-OIDC-004
def test_login_oidc_selects_provider_and_rejects_unknown(monkeypatch: Any) -> None:
    p1 = gfarm_http_gateway.OIDC_PROVIDERS[0]
    p2 = OidcProviderConfig(
        id="second",
        display_name="Second IdP",
        redirect_uri_page="auth",
        override_redirect_uri="",
        client_id="c2",
        client_secret="s2",
        base_url="https://idp2.example",
        meta_url="https://idp2.example/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
    )
    c1_mock = MagicMock()
    c1_mock.authorize_redirect = AsyncMock(
        return_value=RedirectResponse(url="https://idp1.example/auth")
    )
    c2_mock = MagicMock()
    c2_mock.authorize_redirect = AsyncMock(
        return_value=RedirectResponse(url="https://idp2.example/auth")
    )

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS_BY_ID", {p1.id: p1, p2.id: p2}
    )
    monkeypatch.setattr(gfarm_http_gateway, "DEFAULT_OIDC_PROVIDER_ID", p1.id)
    monkeypatch.setattr(gfarm_http_gateway, "provider", c1_mock)
    monkeypatch.setattr(
        gfarm_http_gateway, "oauth_clients", {p1.id: c1_mock, p2.id: c2_mock}
    )

    tc = TestClient(gfarm_http_gateway.app, base_url="https://testserver")
    bad = tc.get("/login_oidc?provider=unknown", follow_redirects=False)
    assert bad.status_code == 400

    default_resp = tc.get("/login_oidc", follow_redirects=False)
    assert default_resp.status_code == 307
    assert c1_mock.authorize_redirect.await_count == 1

    second_resp = tc.get("/login_oidc?provider=second", follow_redirects=False)
    assert second_resp.status_code == 307
    assert c2_mock.authorize_redirect.await_count == 1
    called_redirect_uri = c2_mock.authorize_redirect.await_args.args[1]
    assert called_redirect_uri.endswith("/auth")


def _setup_second_oidc_provider(
    monkeypatch: Any,
) -> tuple[OidcProviderConfig, MagicMock]:
    p1 = gfarm_http_gateway.OIDC_PROVIDERS[0]
    p2 = OidcProviderConfig(
        id="second",
        display_name="Second IdP",
        redirect_uri_page="auth",
        override_redirect_uri="",
        client_id="client-2",
        client_secret="secret-2",
        base_url="https://idp2.example",
        meta_url="https://idp2.example/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
    )
    c1_mock = MagicMock()
    c2_mock = MagicMock()
    c2_mock.authorize_redirect = AsyncMock(
        return_value=RedirectResponse(url="https://idp2.example/auth")
    )
    c2_mock.authorize_access_token = AsyncMock(
        return_value={"access_token": "tok2", "refresh_token": "rt2"}
    )

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS_BY_ID", {p1.id: p1, p2.id: p2}
    )
    monkeypatch.setattr(gfarm_http_gateway, "DEFAULT_OIDC_PROVIDER_ID", p1.id)
    monkeypatch.setattr(gfarm_http_gateway, "provider", c1_mock)
    monkeypatch.setattr(
        gfarm_http_gateway, "oauth_clients", {p1.id: c1_mock, p2.id: c2_mock}
    )
    return p2, c2_mock


# ID: API-OIDC-005
@pytest.mark.asyncio
async def test_auth_callback_uses_session_provider(
    monkeypatch: Any,
) -> None:
    _p2, c2_mock = _setup_second_oidc_provider(monkeypatch)
    monkeypatch.setattr(
        gfarm_http_gateway, "set_token", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        gfarm_http_gateway, "get_access_token", AsyncMock(return_value="tok2")
    )
    monkeypatch.setattr(
        gfarm_http_gateway, "get_user_from_access_token", lambda _t: "user2"
    )
    monkeypatch.setattr(
        gfarm_http_gateway, "get_next_url", AsyncMock(return_value="/")
    )

    tc = TestClient(gfarm_http_gateway.app, base_url="https://testserver")
    tc.get("/login_oidc?provider=second", follow_redirects=False)
    auth_resp = tc.get("/auth?code=abc", follow_redirects=False)
    assert auth_resp.status_code == 307
    assert c2_mock.authorize_access_token.await_count == 1


# ID: API-OIDC-006
@pytest.mark.asyncio
async def test_refresh_token_uses_session_provider(
    monkeypatch: Any,
) -> None:
    _setup_second_oidc_provider(monkeypatch)
    fake_request = SimpleNamespace(
        session={gfarm_http_gateway.OIDC_PROVIDER_SESSION_KEY: "second"}
    )
    posted: list[tuple[str, dict[str, Any]]] = []

    async def fake_http_post(url: str, data: dict[str, Any]) -> Any:
        posted.append((url, data))
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json = MagicMock(return_value={"access_token": "new_tok2"})
        return resp

    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_metadata",
        AsyncMock(return_value={"token_endpoint": "https://idp2.example/token"}),
    )
    monkeypatch.setattr(gfarm_http_gateway, "http_post", fake_http_post)
    monkeypatch.setattr(gfarm_http_gateway, "TOKEN_STORE", "session")

    new_tok = await gfarm_http_gateway.use_refresh_token(
        fake_request,  # type: ignore[arg-type]
        {"refresh_token": "rt2"},
    )
    assert new_tok == {"access_token": "new_tok2"}
    assert posted[0][0] == "https://idp2.example/token"
    assert posted[0][1]["client_id"] == "client-2"
    assert posted[0][1]["client_secret"] == "secret-2"


# ID: API-OIDC-007
@pytest.mark.asyncio
async def test_all_oidc_jwks_merges_multiple_provider_keys(monkeypatch: Any) -> None:
    p1 = gfarm_http_gateway.OIDC_PROVIDERS[0]
    p2 = OidcProviderConfig(
        id="second",
        display_name="Second IdP",
        redirect_uri_page="auth",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url="https://idp2.example",
        meta_url="https://idp2.example/.well-known/openid-configuration",
        keys_url=None,
        logout_url=None,
    )
    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_jwks",
        AsyncMock(
            side_effect=[
                {"keys": [{"kid": "k1"}]},
                {"keys": [{"kid": "k2"}]},
            ]
        ),
    )

    merged = await gfarm_http_gateway._all_oidc_jwks()
    assert merged == {"keys": [{"kid": "k1"}, {"kid": "k2"}]}


# ID: API-OIDC-015
# Extra modes vary one at a time instead of full matrix combinations.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "outcomes",
        "expected_attempts",
        "expected_ok",
        "expected_session_has_token",
        "extra_mode",
    ),
    [
        # Transient 503 followed by 200 saves the latest access/refresh tokens.
        ([503, 200], 2, True, True, ""),
        # Non-transient 400 (invalid_grant) is not retried and clears stale session.
        ([400], 1, False, False, ""),
        # Exhausting max attempts (3) on 503 clears stale session token.
        ([503, 503, 503], 3, False, False, ""),
        # Transient network error followed by 200 saves the latest tokens.
        (["request_error", 200], 2, True, True, ""),
        # Exhausting max attempts (3) on network errors clears stale session token.
        (["request_error", "request_error", "request_error"], 3, False, False, ""),
        # Post-refresh validation error clears session after saving token.
        ([200], 1, False, False, "post_refresh_error"),
        # Redis lock contention preserves existing session token and re-raises.
        ([], 0, False, True, "lock_error"),
        # Missing refresh_token skips IdP call and clears session token.
        ([], 0, False, False, "no_refresh_token"),
        # Database mode deletes stale Redis RT when refresh_token is omitted.
        ([], 0, False, False, "no_refresh_token_db"),
        # A refresh response without refresh_token keeps the previous one.
        ([200], 1, True, True, "refresh_omits_rt"),
        ([200], 1, True, True, "refresh_omits_rt_db"),
    ],
)
async def test_refresh_token_retry_and_stale_session_cleanup(
    monkeypatch: Any,
    outcomes: list[int | str],
    expected_attempts: int,
    expected_ok: bool,
    expected_session_has_token: bool,
    extra_mode: str,
) -> None:
    import httpx

    calls = 0
    saved_tokens: list[dict[str, Any]] = []
    use_raise_calls: list[bool | None] = []
    latest_token = {"access_token": "new-at", "refresh_token": "new-rt"}
    refresh_omits_rt = extra_mode in ("refresh_omits_rt", "refresh_omits_rt_db")
    if refresh_omits_rt:
        del latest_token["refresh_token"]

    def _make_response(outcome: int | str) -> Any:
        req = httpx.Request("POST", "https://idp.example/token")
        if outcome == "request_error":
            raise httpx.RequestError("network error", request=req)
        if outcome == 200:
            return httpx.Response(200, json=latest_token, request=req)
        assert isinstance(outcome, int)
        return httpx.Response(
            outcome,
            json={"error": "invalid_grant" if outcome == 400 else "unavailable"},
            request=req,
        )

    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def request(self, method: str, url: str, **kwargs: Any) -> Any:
            nonlocal calls
            idx = min(calls, len(outcomes) - 1)
            calls += 1
            return _make_response(outcomes[idx])

    fake_request = MagicMock()
    fake_request.session = {"token": "encrypted-stale-token"}

    async def _fake_set_token(_req: Any, tok: dict[str, Any]) -> None:
        saved_tokens.append(tok)
        _req.session["token"] = "encrypted-new-token"

    async def _fake_is_expired(tok: dict[str, Any], **kwargs: Any) -> bool:
        use_raise_calls.append(kwargs.get("use_raise"))
        if extra_mode == "post_refresh_error" and tok.get("access_token") == "new-at":
            raise ValueError("invalid signature")
        return tok.get("access_token") != "new-at"

    stale_payload: dict[str, Any] = {"access_token": "stale-at"}
    if extra_mode not in ("no_refresh_token", "no_refresh_token_db"):
        stale_payload["refresh_token"] = "old-rt"
    if extra_mode == "lock_error":
        stale_payload["token_id"] = "tid-1"
        monkeypatch.setattr(
            gfarm_http_gateway,
            "acquire_lock_db",
            AsyncMock(side_effect=gfarm_http_gateway.RedisLockError("busy")),
        )

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(gfarm_http_gateway, "HTTP_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(gfarm_http_gateway, "HTTP_RETRY_INTERVAL", 0)
    token_store_mode = (
        "database"
        if extra_mode in ("lock_error", "no_refresh_token_db", "refresh_omits_rt_db")
        else "session"
    )
    monkeypatch.setattr(gfarm_http_gateway, "TOKEN_STORE", token_store_mode)
    if extra_mode == "no_refresh_token_db" or refresh_omits_rt:
        redis_data: dict[str, bytes] = {}
        get_calls: list[str] = []
        lock_calls: list[str] = []
        release_calls: list[tuple[str, str]] = []

        class _FakeRedisStore:
            async def setex(self, k: str, _ttl: int, v: bytes) -> None:
                redis_data[k] = v

            async def get(self, k: str) -> bytes | None:
                get_calls.append(k)
                return redis_data.get(k)

            async def delete(self, k: str) -> None:
                redis_data.pop(k, None)

            async def acquire_lock(
                self,
                key: str,
                ttl: int = 30,
                retry_count: int = 3,
                retry_interval: float = 0.1,
            ) -> tuple[bool, str]:
                lock_calls.append(key)
                return True, "lock-val-1"

            async def release_lock(self, key: str, val: str) -> bool:
                release_calls.append((key, val))
                return True

        fake_store = _FakeRedisStore()
        fake_request.session = {}
        fake_request.app.state.redis = fake_store
        monkeypatch.setattr(
            gfarm_http_gateway.app.state, "redis", fake_store, raising=False
        )
        if refresh_omits_rt:
            monkeypatch.setattr(
                gfarm_http_gateway,
                "oidc_metadata",
                AsyncMock(return_value={"token_endpoint": "https://idp.example/token"}),
            )
            monkeypatch.setattr(
                gfarm_http_gateway, "is_expired_token", _fake_is_expired
            )
            await gfarm_http_gateway.set_token(
                fake_request, {"access_token": "at-1", "refresh_token": "old-rt"}
            )
            refreshed = await gfarm_http_gateway.get_token(fake_request)
            assert refreshed is not None and refreshed["access_token"] == "new-at"
            assert calls == expected_attempts
            # Read back what was really stored, not only the returned value.
            stored = await gfarm_http_gateway.decrypt_token(
                fake_request, fake_request.session["token"]
            )
            assert stored["access_token"] == "new-at"
            if token_store_mode == "database":
                stored_rt = await gfarm_http_gateway.get_rt_from_db(stored)
            else:
                stored_rt = stored.get("refresh_token")
            assert stored_rt == "old-rt"
            return
        monkeypatch.setattr(
            gfarm_http_gateway,
            "is_expired_token",
            AsyncMock(side_effect=[False, True]),
        )
        await gfarm_http_gateway.set_token(
            fake_request, {"access_token": "at-1", "refresh_token": "old-rt"}
        )
        assert len(redis_data) == 1
        # Updating without refresh_token must delete the old Redis RT entry.
        await gfarm_http_gateway.set_token(fake_request, {"access_token": "at-2"})
        assert redis_data == {}
        # Active access token still works before expiry, then clears session on expiry.
        active = await gfarm_http_gateway.get_token(fake_request)
        assert active is not None and active.get("access_token") == "at-2"
        expired = await gfarm_http_gateway.get_token(fake_request)
        assert expired is None
        assert len(lock_calls) == 1
        assert get_calls == [lock_calls[0]]
        assert release_calls == [(lock_calls[0], "lock-val-1")]
        assert calls == 0
        assert "token" not in fake_request.session
        return

    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_metadata",
        AsyncMock(return_value={"token_endpoint": "https://idp.example/token"}),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "decrypt_token",
        AsyncMock(return_value=stale_payload),
    )
    monkeypatch.setattr(gfarm_http_gateway, "set_token", _fake_set_token)
    monkeypatch.setattr(gfarm_http_gateway, "is_expired_token", _fake_is_expired)

    if extra_mode == "lock_error":
        with pytest.raises(gfarm_http_gateway.RedisLockError):
            await gfarm_http_gateway.get_token(fake_request)
        assert calls == expected_attempts
        assert ("token" in fake_request.session) is expected_session_has_token
        assert fake_request.session.get("token") == "encrypted-stale-token"
        assert saved_tokens == []
        return

    result = await gfarm_http_gateway.get_token(fake_request)
    assert calls == expected_attempts
    assert (result == latest_token) is expected_ok
    assert ("token" in fake_request.session) is expected_session_has_token
    if expected_ok:
        assert saved_tokens == [latest_token]
    elif extra_mode == "post_refresh_error":
        assert result is None
        assert saved_tokens == [latest_token]
        assert True in use_raise_calls
    else:
        assert result is None
        assert saved_tokens == []


# ID: API-OIDC-008
@pytest.mark.asyncio
async def test_verify_token_auto_fetches_issuer_from_metadata(
    monkeypatch: Any,
) -> None:
    from jose import jwt as jose_jwt

    p1 = OidcProviderConfig(
        id="p1",
        display_name="P1",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
    )
    jwk1 = {"kty": "oct", "k": "c2VjcmV0LWtleS0xMjM0NTY3ODkwMTIzNDU2", "kid": "k1"}

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1])
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_metadata",
        AsyncMock(return_value={"issuer": TEST_IDP1_ISSUER}),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_jwks",
        AsyncMock(return_value={"keys": [jwk1]}),
    )

    exp = int(time.time()) + 3600
    valid_tok = jose_jwt.encode(
        {"iss": TEST_IDP1_ISSUER, "sub": "user1", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    wrong_iss_tok = jose_jwt.encode(
        {"iss": "https://evil.test", "sub": "user1", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    no_iss_tok = jose_jwt.encode(
        {"sub": "user1", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )

    claims = await gfarm_http_gateway.verify_token(valid_tok)
    assert claims is not None
    assert claims["sub"] == "user1"
    assert await gfarm_http_gateway.verify_token(wrong_iss_tok) is None
    assert await gfarm_http_gateway.verify_token(no_iss_tok) is None


# ID: API-OIDC-009
@pytest.mark.asyncio
async def test_verify_token_uses_matching_provider_jwks_and_issuer(
    monkeypatch: Any,
) -> None:
    from jose import jwt as jose_jwt

    p1 = OidcProviderConfig(
        id="p1",
        display_name="P1",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
        issuers=[TEST_IDP1_ISSUER],
    )
    p2 = OidcProviderConfig(
        id="p2",
        display_name="P2",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url=TEST_IDP2_ISSUER,
        meta_url=TEST_IDP2_META_URL,
        keys_url=None,
        logout_url=None,
    )
    jwk1 = {"kty": "oct", "k": "a2V5LW9uZS1zZWNyZXQtMTIzNDU2Nzg5MDEyMzQ1", "kid": "k1"}
    jwk2 = {"kty": "oct", "k": "a2V5LXR3by1zZWNyZXQtMTIzNDU2Nzg5MDEyMzQ1", "kid": "k2"}

    async def fake_meta(pid: str | None = None) -> dict[str, str]:
        if pid == "p2":
            return {"issuer": TEST_IDP2_ISSUER}
        raise AssertionError(f"unexpected metadata fetch for {pid}")

    async def fake_jwks(pid: str | None = None) -> dict[str, Any]:
        if pid == "p1":
            return {"keys": [jwk1]}
        if pid == "p2":
            return {"keys": [jwk2]}
        return {"keys": []}

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p1, p2])
    monkeypatch.setattr(gfarm_http_gateway, "oidc_metadata", fake_meta)
    monkeypatch.setattr(gfarm_http_gateway, "oidc_jwks", fake_jwks)

    exp = int(time.time()) + 3600
    tok1 = jose_jwt.encode(
        {"iss": TEST_IDP1_ISSUER, "sub": "u1", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    tok2 = jose_jwt.encode(
        {"iss": TEST_IDP2_ISSUER, "sub": "u2", "exp": exp},
        jwk2,
        algorithm="HS256",
        headers={"kid": "k2"},
    )
    # Cross-provider confusion: claims idp2 issuer, signed with idp1 key.
    confused_tok = jose_jwt.encode(
        {"iss": TEST_IDP2_ISSUER, "sub": "u2", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )

    assert (await gfarm_http_gateway.verify_token(tok1))["sub"] == "u1"
    assert (await gfarm_http_gateway.verify_token(tok2))["sub"] == "u2"
    assert await gfarm_http_gateway.verify_token(confused_tok) is None


# ID: API-AUTH-012
@pytest.mark.asyncio
async def test_parse_authorization_scheme_case_insensitive(monkeypatch: Any) -> None:
    import base64

    from fastapi import HTTPException

    basic_cred = base64.b64encode(b"alice:s3cr3t").decode()
    for scheme in ("Basic", "basic", "BASIC", "BaSiC"):
        res = await gfarm_http_gateway.parse_authorization(f"{scheme} {basic_cred}")
        assert res == (gfarm_http_gateway.AUTHZ_TYPE_PASSWORD, "alice", "s3cr3t")

    from dataclasses import replace

    p_no_verify = replace(gfarm_http_gateway.OIDC_PROVIDERS[0], token_verify=False)
    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p_no_verify])
    for scheme in ("Bearer", "bearer", "BEARER", "BeArEr"):
        res = await gfarm_http_gateway.parse_authorization(f"{scheme} tok123")
        assert res == (gfarm_http_gateway.AUTHZ_TYPE_OAUTH, None, "tok123")

    for bad_header in ("Digest abc", "Token tok123", "Basic", "Unknown scheme"):
        with pytest.raises(HTTPException) as exc_info:
            await gfarm_http_gateway.parse_authorization(bad_header)
        assert exc_info.value.status_code == 401


# ID: API-OIDC-010
@pytest.mark.asyncio
async def test_index_oidc_callback_requires_only_code(monkeypatch: Any) -> None:
    called = AsyncMock(return_value=RedirectResponse(url="/after-auth"))
    monkeypatch.setattr(gfarm_http_gateway, "oidc_auth_common", called)
    monkeypatch.setattr(
        gfarm_http_gateway, "render_index_html", lambda: "index-ok"
    )

    tc = TestClient(gfarm_http_gateway.app, base_url="https://testserver")

    resp_with_code = tc.get("/?code=abc&state=xyz", follow_redirects=False)
    assert resp_with_code.status_code == 307
    assert resp_with_code.headers["location"] == "/after-auth"
    assert called.await_count == 1

    resp_without_code = tc.get("/?session_state=only-session", follow_redirects=False)
    assert resp_without_code.status_code == 200
    assert resp_without_code.text == "index-ok"
    assert called.await_count == 1

    resp_empty_code = tc.get("/?code=", follow_redirects=False)
    assert resp_empty_code.status_code == 200
    assert resp_empty_code.text == "index-ok"
    assert called.await_count == 1


# ID: API-OIDC-011
def test_oidc_build_oauth_client_kwargs_includes_scope_when_configured() -> None:
    p_with_scopes = OidcProviderConfig(
        id="p1",
        display_name="P1",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
        issuers=[TEST_IDP1_ISSUER],
        request_scopes=["openid", "hpci"],
        token_required_scopes=["openid", "hpci"],
    )
    p_without_scopes = OidcProviderConfig(
        id="p2",
        display_name="P2",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url=TEST_IDP2_ISSUER,
        meta_url=TEST_IDP2_META_URL,
        keys_url=None,
        logout_url=None,
        issuers=[TEST_IDP2_ISSUER],
    )
    assert gfarm_http_gateway._build_oauth_client_kwargs(p_with_scopes) == {
        "verify": gfarm_http_gateway.VERIFY_CERT,
        "scope": "openid hpci",
    }
    assert gfarm_http_gateway._build_oauth_client_kwargs(p_without_scopes) == {
        "verify": gfarm_http_gateway.VERIFY_CERT,
    }


# ID: API-OIDC-012
@pytest.mark.asyncio
async def test_verify_token_enforces_token_required_scopes(
    monkeypatch: Any,
) -> None:
    from jose import jwt as jose_jwt

    p_with_scopes = OidcProviderConfig(
        id="p1",
        display_name="P1",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
        issuers=[TEST_IDP1_ISSUER],
        request_scopes=["openid", "hpci"],
        token_required_scopes=["openid", "hpci"],
    )
    p_without_scopes = OidcProviderConfig(
        id="p2",
        display_name="P2",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url=TEST_IDP2_ISSUER,
        meta_url=TEST_IDP2_META_URL,
        keys_url=None,
        logout_url=None,
        issuers=[TEST_IDP2_ISSUER],
    )

    jwk1 = {"kty": "oct", "k": "c2VjcmV0LWtleS0xMjM0NTY3ODkwMTIzNDU2", "kid": "k1"}
    jwk2 = {"kty": "oct", "k": "a2V5LXR3by1zZWNyZXQtMTIzNDU2Nzg5MDEyMzQ1", "kid": "k2"}

    async def fake_jwks(pid: str | None = None) -> dict[str, Any]:
        if pid == "p1":
            return {"keys": [jwk1]}
        if pid == "p2":
            return {"keys": [jwk2]}
        return {"keys": []}

    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS", [p_with_scopes, p_without_scopes]
    )
    monkeypatch.setattr(gfarm_http_gateway, "oidc_jwks", fake_jwks)

    exp = int(time.time()) + 3600
    ok_str_tok = jose_jwt.encode(
        {
            "iss": TEST_IDP1_ISSUER,
            "sub": "u1",
            "scope": "openid profile hpci",
            "exp": exp,
        },
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    ok_list_tok = jose_jwt.encode(
        {
            "iss": TEST_IDP1_ISSUER,
            "sub": "u1",
            "scp": ["openid", "hpci"],
            "exp": exp,
        },
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    missing_scope_tok = jose_jwt.encode(
        {"iss": TEST_IDP1_ISSUER, "sub": "u1", "scope": "openid", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    no_scope_tok = jose_jwt.encode(
        {"iss": TEST_IDP1_ISSUER, "sub": "u1", "exp": exp},
        jwk1,
        algorithm="HS256",
        headers={"kid": "k1"},
    )
    p2_no_scope_tok = jose_jwt.encode(
        {"iss": TEST_IDP2_ISSUER, "sub": "u2", "exp": exp},
        jwk2,
        algorithm="HS256",
        headers={"kid": "k2"},
    )

    assert (await gfarm_http_gateway.verify_token(ok_str_tok))["sub"] == "u1"
    assert (await gfarm_http_gateway.verify_token(ok_list_tok))["sub"] == "u1"
    assert await gfarm_http_gateway.verify_token(missing_scope_tok) is None
    assert await gfarm_http_gateway.verify_token(no_scope_tok) is None
    # Provider p2 does not require scopes, so its token passes without scope claims.
    assert (await gfarm_http_gateway.verify_token(p2_no_scope_tok))["sub"] == "u2"


def _make_username_selection_providers() -> (
    tuple[OidcProviderConfig, OidcProviderConfig, MagicMock, MagicMock]
):
    p_disabled = OidcProviderConfig(
        id="p1",
        display_name="Disabled",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c1",
        client_secret=None,
        base_url=TEST_IDP1_ISSUER,
        meta_url=TEST_IDP1_META_URL,
        keys_url=None,
        logout_url=None,
        allow_gfarm_username=False,
    )
    p_allowed = OidcProviderConfig(
        id="p2",
        display_name="Allowed List",
        redirect_uri_page="index",
        override_redirect_uri="",
        client_id="c2",
        client_secret=None,
        base_url=TEST_IDP2_ISSUER,
        meta_url=TEST_IDP2_META_URL,
        keys_url=None,
        logout_url=None,
        allow_gfarm_username=True,
        allowed_gfarm_usernames=["grp1", "grp2"],
    )
    c1 = MagicMock()
    c1.authorize_redirect = AsyncMock(return_value=RedirectResponse(url="https://idp1"))
    c2 = MagicMock()
    c2.authorize_redirect = AsyncMock(return_value=RedirectResponse(url="https://idp2"))
    return p_disabled, p_allowed, c1, c2


# ID: API-OIDC-013
@pytest.mark.asyncio
async def test_oidc_username_selection_disabled_rejects_username(
    monkeypatch: Any,
) -> None:
    p_disabled, _p_allowed, c1, _c2 = _make_username_selection_providers()

    monkeypatch.setattr(gfarm_http_gateway, "OIDC_PROVIDERS", [p_disabled])
    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS_BY_ID", {p_disabled.id: p_disabled}
    )
    monkeypatch.setattr(gfarm_http_gateway, "DEFAULT_OIDC_PROVIDER_ID", p_disabled.id)
    monkeypatch.setattr(gfarm_http_gateway, "provider", c1)
    monkeypatch.setattr(
        gfarm_http_gateway, "oauth_clients", {p_disabled.id: c1}
    )

    # Disabled: /login hides username UI.
    login_disabled = client.get("/login")
    assert login_disabled.status_code == 200
    assert 'id="gfarm-username-box"' not in login_disabled.text

    # Disabled: /login_oidc ignores username and clears any stale session value.
    req = Mock()
    req.client.host = "127.0.0.1"
    req.session = {gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY: "stale-user"}
    await routes.login_oidc(req, username="attacker")
    assert gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY not in req.session

    # Disabled: set_env ignores GFARM_USERNAME_SESSION_KEY even if present in session.
    req_env = Mock()
    req_env.client.host = "127.0.0.1"
    req_env.session = {gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY: "stale-user"}
    with (
        patch(
            "gfarm_http_gateway.switch_auth_from_session",
            new=AsyncMock(
                return_value=(gfarm_http_gateway.AUTHZ_TYPE_OAUTH, None, "tok")
            ),
        ),
        patch("gfarm_http_gateway.get_user_from_access_token", return_value="claim"),
    ):
        env = await gfarm_http_gateway.set_env(req_env, None)
    assert env["GFARM_SASL_USER"] == "claim"


# ID: API-OIDC-014
@pytest.mark.asyncio
async def test_oidc_username_selection_allowed_list_enforces_whitelist(
    monkeypatch: Any,
) -> None:
    from fastapi import HTTPException

    p_disabled, p_allowed, c1, c2 = _make_username_selection_providers()

    # Multi-provider with allowed_gfarm_usernames on second provider.
    monkeypatch.setattr(
        gfarm_http_gateway, "OIDC_PROVIDERS", [p_disabled, p_allowed]
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "OIDC_PROVIDERS_BY_ID",
        {p_disabled.id: p_disabled, p_allowed.id: p_allowed},
    )
    monkeypatch.setattr(
        gfarm_http_gateway, "oauth_clients", {p_disabled.id: c1, p_allowed.id: c2}
    )

    login_multi = client.get("/login")
    assert login_multi.status_code == 200
    assert "grp1" in login_multi.text
    assert "grp2" in login_multi.text

    req_ok = Mock()
    req_ok.client.host = "127.0.0.1"
    req_ok.session = {}
    await routes.login_oidc(req_ok, username="grp1", provider="p2")
    assert req_ok.session[gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY] == "grp1"

    with pytest.raises(HTTPException) as exc_info:
        await routes.login_oidc(req_ok, username="other", provider="p2")
    assert exc_info.value.status_code == 400

    await routes.login_oidc(req_ok, username="", provider="p2")
    assert gfarm_http_gateway.GFARM_USERNAME_SESSION_KEY not in req_ok.session


expect_gfls_stdout_data1 = (
    b'drwxr-xr-x 4 user group 0 Jul 25 04:13:58 2025 .\n'
    b'drwxrwxr-x 5 user group 4 Jul 25 04:14:43 2025 ..\n'
    b"-rw-r--r-- 1 user group 6686 Mar 31 17:20:10 2025 file_a.txt\n"
    b"-rw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 file_b.txt\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test\n"
    b"\n"
    b"./testdir/test:\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test2\n"
    b"lrw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 symlink -> ./test\n"
    b"\n"
    b"./testdir/test/test2:\n"
    b"-rw-r--r-- 1 user group 1234 May 20 15:30:00 2024 file_c.txt\n"
)
gfls_success_param1 = (expect_gfls_stdout_data1, b"", 0)


async def zip_export_check(paths: Any, expect_names: Any, expect_contents: Any) -> None:
    test_files = {"paths": paths}

    response = client.post("/zip",
                           headers=req_headers_oidc_auth,
                           data=test_files)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "attachment; filename=" in response.headers["content-disposition"]
    assert '.zip"; filename*=UTF-8\'\'' in response.headers["content-disposition"]
    assert response.headers["content-disposition"].endswith(".zip")

    zip_content = b""
    async for chunk in response.aiter_bytes():
        zip_content += chunk

    zip_buffer = io.BytesIO(zip_content)

    with zipfile.ZipFile(zip_buffer, 'r') as zf:
        namelist = zf.namelist()
        print(f"Zip file contains: {namelist}")

        for i in range(0, len(expect_names)):
            assert expect_names[i] in namelist

            if not expect_names[i].endswith('.txt'):
                continue

            with zf.open(expect_names[i], 'r') as f:
                content = f.read().decode()
                assert expect_contents[i] in content


@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param1], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"", 0)], indirect=True)
# @pytest.mark.parametrize("mock_exec", [expect_gfexport], indirect=True)
# ID: API-ARCH-001
async def test_zip_export_file_and_directory(
        mock_claims: Any,
        mock_get_file_info_not_file: Any,
        mock_gfls: Any,
        mock_gfexport: Any) -> None:
    expected_zip_paths = [
        "testdir/file_a.txt",
        "testdir/file_b.txt",
        "testdir/test/",
        "testdir/test/test2/",
        "testdir/test/symlink",
        "testdir/test/test2/file_c.txt"
    ]
    await zip_export_check(["/testdir"],
                           expected_zip_paths,
                           expected_zip_paths)


expect_gfls_stdout_data2 = (
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test\n"
    b"\n"
    b"./testdir/test:\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test2\n"
    b"\n"
    b"./testdir/test/test2:\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test3\n"
    b"\n"
    b"./testdir/test/test2/test3:\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test4\n"
    b"\n"
    b"./testdir/test/test2/test3/test4:\n"
    b"drw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test5\n"
    b"\n"
    b"./testdir/test/test2/test3/test4/test5:\n"
    b"-rw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 test6.txt\n"
)
gfls_success_param2 = (expect_gfls_stdout_data2, b"", 0)


# ID: API-ARCH-002
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param2], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"", 0)], indirect=True)
async def test_zip_export_nest_directory(
        mock_claims: Any,
        mock_get_file_info_not_file: Any,
        mock_gfls: Any,
        mock_gfexport: Any) -> None:
    expected_zip_paths = [
        "testdir/test/",
        "testdir/test/test2/",
        "testdir/test/test2/test3/",
        "testdir/test/test2/test3/test4/",
        "testdir/test/test2/test3/test4/test5/",
        "testdir/test/test2/test3/test4/test5/test6.txt",
    ]
    await zip_export_check(["/testdir"],
                           expected_zip_paths,
                           expected_zip_paths)


expect_gfls_stdout_data3 = (
    b"-rw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 \
    ./tmp/testdir/testfile1.txt\n"
)
gfls_success_param3 = (expect_gfls_stdout_data3, b"", 0)


# ID: API-ARCH-003
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param3], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"", 0)], indirect=True)
async def test_zip_export_file(
        mock_claims: Any,
        mock_get_file_info: Any,
        mock_gfls: Any,
        mock_gfexport: Any) -> None:
    expected_zip_paths = [
        "testfile1.txt",
    ]
    expected_contents = [
        "/tmp/testdir/testfile1.txt",
    ]
    await zip_export_check(
        ["/tmp/testdir/testfile1.txt"],
        expected_zip_paths,
        expected_contents
    )


# ID: API-ARCH-004
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"", 0)], indirect=True)
async def test_zip_export_file_not_found(
        mock_claims: Any,
        mock_get_file_info_not_found: Any,
        mock_gfls: Any,
        mock_gfexport: Any) -> None:
    test_files = {"paths": ["testdir"]}

    response = client.post("/zip",
                           headers=req_headers_oidc_auth,
                           data=test_files)

    assert response.status_code == 404


expect_gfls_stdout_data4 = (
    b"no such file or directory\n"
)
gfls_error_param = (expect_gfls_stdout_data4, b"", 1)


# ID: API-ARCH-005
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_error_param], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"", 0)], indirect=True)
async def test_zip_export_gfls_error(
        mock_claims: Any,
        mock_get_file_info: Any,
        mock_gfls: Any,
        mock_gfexport: Any) -> None:
    test_files = {"paths": ["/tmp/testdir/testfile1.txt"]}
    with pytest.raises(RuntimeError) as exc_info:
        response = client.post("/zip",
                               headers=req_headers_oidc_auth,
                               data=test_files)
        _ = [chunk async for chunk in response.aiter_bytes()]
    assert "no such file or directory" in str(exc_info.value)


# ID: API-ARCH-006
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param3], indirect=True)
@pytest.mark.parametrize("mock_exec", [(b"", b"error", 1)], indirect=True)
async def test_zip_export_gfexport_error(
        mock_claims: Any,
        mock_get_file_info: Any,
        mock_gfls: Any,
        mock_exec: Any) -> None:
    test_files = {"paths": ["/tmp/testdir/testfile1.txt"]}
    with pytest.raises(RuntimeError) as exc_info:
        response = client.post("/zip",
                               headers=req_headers_oidc_auth,
                               data=test_files)
        _ = [chunk async for chunk in response.aiter_bytes()]
    assert "error" in str(exc_info.value)


expect_gfgetfacl_stdout = """# file: testfile.txt
# owner: user
# group: group
user::rwx
group::r-x
other::r-x
"""

expect_gfgetfacl = (expect_gfgetfacl_stdout.encode(), b"", 0)

parsed_acl = {
    'acl': [
        {
            'acl_type': 'user',
            'acl_name': None,
            'acl_perms': {'r': True, 'w': True, 'x': True},
            'is_default': False
        },
        {
            'acl_type': 'group',
            'acl_name': None,
            'acl_perms': {'r': True, 'w': False, 'x': True},
            'is_default': False
        },
        {
            'acl_type': 'other',
            'acl_name': None,
            'acl_perms': {'r': True, 'w': False, 'x': True},
            'is_default': False
        }
    ]
}


# ID: API-ACL-001
@pytest.mark.asyncio
async def test_get_acl(mock_claims: Any) -> None:
    with patch(
        "asyncio.create_subprocess_exec",
        new=AsyncMock(
            side_effect=[
                _make_stream_proc(gfstat_file_stdout.encode()),
                _make_stream_proc(expect_gfgetfacl_stdout.encode()),
            ]
        ),
    ) as mock_exec:
        response = client.get("/acl/dir/testfile.txt", headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, _kwargs = mock_exec.call_args
    assert args == ('gfgetfacl', '/dir/testfile.txt')
    assert response.json() == parsed_acl


# ID: API-ACL-002
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_setfacl", [expect_no_stdout], indirect=True)
async def test_set_acl(mock_claims: Any, mock_setfacl: Any) -> None:
    response = client.put("/acl/dir/testfile.txt",
                          json=parsed_acl,
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_setfacl.call_args
    assert args == ('gfsetfacl', '-b', '-M', '-', '/dir/testfile.txt')
    assert response.text == no_stdout
    stdin_bytes = mock_setfacl.return_value.communicate.call_args.kwargs["input"]
    stdin_text = stdin_bytes.decode()
    assert "user::rwx" in stdin_text
    assert "group::r-x" in stdin_text
    assert "other::r-x" in stdin_text


# ID: API-ACL-003
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfuser], indirect=True)
async def test_get_users(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/users",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfuser', )
    assert response.json()["list"] == [expect_gfuser_stdout]


parsed_userlist = [{
    'home_directory': '/home',
    'id': 'testuser',
    'identifier': 'test',
    'name': 'testuser'
}]


# ID: API-ACL-004
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfuser], indirect=True)
async def test_get_users_with_long_format(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/users?long_format=on",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfuser', '-l')
    assert response.json()["list"] == parsed_userlist


expect_gfgroup_stdout = "testgroup:testuser"
expect_gfgroup = (expect_gfgroup_stdout.encode(), b"error", 0)
parsed_grouplist = [{'group': 'testgroup', 'members': 'testuser'}]


# ID: API-ACL-005
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfgroup], indirect=True)
async def test_get_groups(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/groups",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfgroup', )
    assert response.json()["list"] == [expect_gfgroup_stdout]


# ID: API-ACL-006
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfgroup], indirect=True)
async def test_get_group_with_long_format(mock_claims: Any, mock_exec: Any) -> None:
    response = client.get("/groups?long_format=on",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfgroup', '-l')
    assert response.json()["list"] == parsed_grouplist


# ID: API-FILE-011
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_create_symlink(mock_claims: Any, mock_exec: Any) -> None:
    src = "/dir1/file1.txt"
    dest = "/dir2/file2.txt"
    move = {
        "source": src,
        "destination": dest
    }
    response = client.post("/symlink",
                           json=move,
                           headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfln', '-s', src, dest)
    assert response.text == no_stdout


expect_gfls_stdout_owndata = (
    b"-rw-r--r-- 1 user group 5678 Jun 01 09:00:00 2024 .\n"
)
gfls_success_param_own = (expect_gfls_stdout_owndata, b"", 0)


# ID: API-FILE-012
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfstat_dir], indirect=True)
@pytest.mark.parametrize("mock_gfls",
                         [gfls_success_param_own], indirect=True)
async def test_get_symlink(mock_claims: Any, mock_exec: Any, mock_gfls: Any) -> None:
    response = client.get("/symlink/testdir/testfile1.txt",
                          headers=req_headers_oidc_auth)
    assert response.status_code == 200
    args, kwargs = mock_exec.call_args
    assert args == ('gfstat', '/testdir/testfile1.txt')
    assert response.json() == expect_gfls_json_stdout


# ID: API-FILE-013
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chunks", "file_size", "export_rc", "expect_status", "expect_copied"),
    [
        # Empty 0-byte file with rc=0 copies successfully.
        ([], 0, 0, 200, 0),
        # Single-chunk file copies successfully.
        ([b"hello"], 5, 0, 200, 5),
        # Multi-chunk file copies successfully.
        ([b"ab", b"cde"], 5, 0, 200, 5),
        # Empty stdout with non-zero rc fails before streaming.
        ([], 0, 1, 500, None),
    ],
)
async def test_file_copy(
    mock_claims: Any,
    monkeypatch: Any,
    chunks: list[bytes],
    file_size: int,
    export_rc: int,
    expect_status: int,
    expect_copied: int | None,
) -> None:
    chunk_queue: list[bytearray] = [bytearray(c) for c in chunks if c]

    async def _read(n: int = -1) -> bytes:
        if not chunk_queue:
            return b""
        cur = chunk_queue[0]
        if n is None or n < 0 or n >= len(cur):
            chunk_queue.pop(0)
            return bytes(cur)
        out = bytes(cur[:n])
        del cur[:n]
        return out

    p_export = _make_stream_proc(b"".join(chunks), returncode=export_rc)
    p_export.stdout.read = AsyncMock(side_effect=_read)

    reg_written = bytearray()
    p_reg = _make_stream_proc(b"", returncode=0)
    p_reg.stdin = Mock()
    p_reg.stdin.write = lambda d: reg_written.extend(d)
    p_reg.stdin.drain = AsyncMock()
    p_reg.stdin.close = Mock()

    p_mv = _make_stream_proc(b"", returncode=0)
    p_rm = _make_stream_proc(b"", returncode=0)

    monkeypatch.setattr(
        gfarm_commands,
        "get_file_info",
        AsyncMock(
            return_value=gfarm_commands.FileInfo(
                exists=True, is_file=True, size=file_size, mtime=100
            )
        ),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "gfexport",
        AsyncMock(return_value=(p_export, ["gfexport", "/dir1/file1.txt"])),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "gfreg",
        AsyncMock(return_value=(p_reg, ["gfreg"])),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "match_checksum",
        AsyncMock(return_value=(True, None)),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "gfmv",
        AsyncMock(return_value=p_mv),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "gfrm",
        AsyncMock(return_value=p_rm),
    )
    monkeypatch.setattr(
        gfarm_commands,
        "can_access",
        AsyncMock(return_value=True),
    )

    copy_data = {
        "source": "/dir1/file1.txt",
        "destination": "/dir2/file2.txt",
    }
    response = client.put(
        "/copy", json=copy_data, headers=req_headers_oidc_auth
    )

    assert response.status_code == expect_status
    if expect_status == 200:
        lines = [json.loads(line) async for line in response.aiter_lines() if line]
        assert lines[-1]["done"] is True
        assert lines[-1]["error"] is None
        assert lines[-1]["copied"] == expect_copied
        assert lines[-1]["total"] == file_size
        assert bytes(reg_written) == b"".join(chunks)
        p_mv.wait.assert_awaited_once()
        p_rm.wait.assert_not_awaited()


# ID: API-ARCH-007
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfptar", [(b"creating...\n", b"", 0)],
                         indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_gfptar_create(
    mock_claims: Any,
    mock_get_file_info_not_found: Any,
    mock_exec: Any,
    mock_gfptar: Any
) -> None:
    tar_data = {
        "command": "create",
        "basedir": "/source/dir",
        "source": ["file1.txt", "file2.txt"],
        "outdir": "/dest/dir",
        "options": []
    }

    response = client.post("/gfptar",
                           json=tar_data,
                           headers=req_headers_oidc_auth)

    assert response.status_code == 200
    lines = [line async for line in response.aiter_lines()]
    assert any("creating..." in line for line in lines)


# ID: API-ARCH-008
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfptar", [(b"updating...\n", b"", 0)],
                         indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_gfptar_update(
    mock_claims: Any,
    mock_get_file_info: Any,
    mock_exec: Any,
    mock_gfptar: Any
) -> None:
    tar_data = {
        "command": "update",
        "basedir": "/source/dir",
        "source": ["file1.txt", "file2.txt"],
        "outdir": "/dest/dir",
        "options": []
    }

    response = client.post("/gfptar",
                           json=tar_data,
                           headers=req_headers_oidc_auth)

    assert response.status_code == 200
    lines = [line async for line in response.aiter_lines()]
    assert any("updating..." in line for line in lines)


# ID: API-ARCH-009
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfptar", [(b"appending...\n", b"", 0)],
                         indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
async def test_gfptar_append(
    mock_claims: Any,
    mock_get_file_info: Any,
    mock_exec: Any,
    mock_gfptar: Any
) -> None:
    tar_data = {
        "command": "append",
        "basedir": "/source/dir",
        "source": ["file1.txt", "file2.txt"],
        "outdir": "/dest/dir",
        "options": []
    }

    response = client.post("/gfptar",
                           json=tar_data,
                           headers=req_headers_oidc_auth)

    assert response.status_code == 200
    lines = [line async for line in response.aiter_lines()]
    assert any("appending..." in line for line in lines)


# ID: API-ARCH-010
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_gfptar", [(b"", b"error!", 1)],
                         indirect=True)
@pytest.mark.parametrize("mock_exec", [expect_no_stdout], indirect=True)
@pytest.mark.parametrize(
    (
        "command",
        "outdir_exists",
        "failure_mode",
        "expected_status",
        "expect_token_created",
    ),
    [
        ("append", False, "none", 500, True),
        ("create", True, "none", 403, False),
        ("append", False, "launch_error", 500, True),
        ("append", False, "read_cancel", 500, True),
        ("append", False, "stderr_error", 500, True),
    ],
)
async def test_gfptar_error(
    mock_claims: Any,
    mock_get_file_info: Any,
    mock_exec: Any,
    mock_gfptar: Any,
    monkeypatch: Any,
    command: str,
    outdir_exists: bool,
    failure_mode: str,
    expected_status: int,
    expect_token_created: bool,
) -> None:
    import asyncio
    import os

    token_created: list[str] = []
    token_removed: list[str] = []
    proc_waited: list[bool] = []
    proc_terminated: list[bool] = []
    tmp_token: str = "/tmp/fake-gfptar-token"

    async def _fake_update_token_file(
        _req: Any, env: dict[str, str], *_args: Any
    ) -> tuple[str, dict[str, str], int]:
        token_created.append(tmp_token)
        return tmp_token, env, 9999999999

    monkeypatch.setattr(
        gfarm_http_gateway, "update_token_file", _fake_update_token_file
    )
    monkeypatch.setattr(
        os, "remove", lambda path: token_removed.append(str(path))
    )
    if outdir_exists:
        monkeypatch.setattr(
            gfarm_commands,
            "get_file_info",
            AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=False, size=0, mtime=0
                )
            ),
        )
    if failure_mode == "launch_error":
        monkeypatch.setattr(
            gfarm_commands,
            "gfptar",
            AsyncMock(side_effect=RuntimeError("launch boom")),
        )
    elif failure_mode in ("read_cancel", "stderr_error"):
        fake_proc = MagicMock()
        fake_proc.returncode = None
        fake_proc.terminate = MagicMock(
            side_effect=lambda: proc_terminated.append(True)
        )

        async def _wait() -> int:
            proc_waited.append(True)
            return 1

        fake_proc.wait = _wait
        if failure_mode == "read_cancel":
            fake_proc.stdout = MagicMock()
            fake_proc.stdout.read = AsyncMock(side_effect=asyncio.CancelledError())
        else:
            fake_proc.stdout = MagicMock()
            fake_proc.stdout.read = AsyncMock(return_value=b"")
            monkeypatch.setattr(
                gfarm_commands,
                "log_stderr",
                AsyncMock(side_effect=RuntimeError("stderr boom")),
            )

        monkeypatch.setattr(
            gfarm_commands,
            "gfptar",
            AsyncMock(return_value=(fake_proc, ["gfptar"])),
        )

    captured_workdirs: list[str] = []
    orig_gfptar = gfarm_commands.gfptar

    async def _spy_gfptar(*a: Any, **kw: Any) -> Any:
        captured_workdirs.append(kw.get("workdir", ""))
        return await orig_gfptar(*a, **kw)

    monkeypatch.setattr(gfarm_commands, "gfptar", _spy_gfptar)
    monkeypatch.setattr(
        gfarm_http_gateway, "TMPDIR_TARTMP", "/custom/tartmp"
    )
    tar_data = {
        "command": command,
        "basedir": "/source/dir",
        "source": ["file1.txt", "file2.txt"],
        "outdir": "/dest/dir",
        "options": []
    }

    if failure_mode == "none":
        response = client.post("/gfptar",
                               json=tar_data,
                               headers=req_headers_oidc_auth)
        assert response.status_code == expected_status
        if expect_token_created:
            lines = [line async for line in response.aiter_lines()]
            assert any("error!" in line for line in lines)
            assert token_created == [tmp_token]
            assert token_removed == [tmp_token]
            assert captured_workdirs == ["/custom/tartmp"]
        else:
            assert token_created == []
            assert token_removed == []
    else:
        cancelled_or_failed = False
        try:
            client.post(
                "/gfptar",
                json=tar_data,
                headers=req_headers_oidc_auth,
            )
        except BaseException:
            cancelled_or_failed = True
        assert cancelled_or_failed is True
        assert token_created == [tmp_token]
        assert token_removed == [tmp_token]
        if failure_mode in ("read_cancel", "stderr_error"):
            assert proc_terminated == [True]
            assert proc_waited == [True]


# ID: API-CSRF-001
def test_csrf_required_for_session_state_changing_requests() -> None:
    req = Mock()
    req.headers = {}
    req.session = {"username": "testuser"}

    # Missing CSRF token in session and header must fail with 403.
    with pytest.raises(HTTPException) as exc_missing:
        gfarm_http_gateway.check_csrf(req, x_csrf_token=None)
    assert exc_missing.value.status_code == 403

    token = gfarm_http_gateway.gen_csrf(req)
    with pytest.raises(HTTPException) as exc_mismatch:
        gfarm_http_gateway.check_csrf(req, x_csrf_token="wrong-token")
    assert exc_mismatch.value.status_code == 403

    # Matching token passes.
    gfarm_http_gateway.check_csrf(req, x_csrf_token=token)


# ID: API-CSRF-002
def test_csrf_skipped_for_authorization_header_requests() -> None:
    req = Mock()
    req.headers = {"authorization": "Bearer cli-token"}
    req.session = {}

    gfarm_http_gateway.check_csrf(req, x_csrf_token=None)


# ID: API-CSRF-003
def test_csrf_enforced_on_login_passwd_and_logout_endpoints() -> None:
    # Unauthenticated GET /logout redirects to /login without requiring state.
    unauth_logout = client.get("/logout", follow_redirects=False)
    assert unauth_logout.status_code in (302, 307)

    # POST /login_passwd without CSRF token must fail with 403 (CSRF, not disabled).
    with patch.object(gfarm_http_gateway, "LOGIN_TYPE", "password"):
        bad_login = client.post(
            "/login_passwd",
            data={"username": "u", "password": "p"},
            follow_redirects=False,
        )
    assert bad_login.status_code == 403
    assert "csrf" in bad_login.text.lower()

    # POST /logout without CSRF token must fail with 403 on the endpoint itself.
    bad_logout = client.post("/logout", follow_redirects=False)
    assert bad_logout.status_code == 403
    assert "csrf" in bad_logout.text.lower()


# ID: API-CSRF-005
@pytest.mark.parametrize(
    ("method", "url", "json_body"),
    [
        ("PUT", "/dir/testdir", None),
        ("DELETE", "/dir/testdir", None),
        ("DELETE", "/file/test.txt", None),
        ("POST", "/move", {"source": "/a", "destination": "/b"}),
        ("PUT", "/copy", {"source": "/a", "destination": "/b"}),
        ("POST", "/symlink", {"source": "/a", "destination": "/b"}),
        ("PUT", "/attr/test.txt", {"Mode": "644"}),
        ("PUT", "/acl/test.txt", parsed_acl),
    ],
)
def test_state_changing_endpoints_require_csrf_without_auth_header(
    method: str, url: str, json_body: dict[str, Any] | None
) -> None:
    """Reject cookie/anonymous state-changing requests missing X-CSRF-Token."""
    response = client.request(method, url, json=json_body)
    assert response.status_code == 403
    assert "csrf" in response.text.lower()


# ID: API-TMPDIR-001
def test_prepare_tmpdir_creates_with_0700() -> None:
    with tempfile.TemporaryDirectory() as base:
        target = os.path.join(base, "new_tmpdir")
        gfarm_http_gateway.prepare_tmpdir(target)
        assert os.path.isdir(target)
        assert (os.stat(target).st_mode & 0o777) == 0o700


# ID: API-AUTH-024
def test_login_page_toggles_form_by_login_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gfarm_http_gateway, "LOGIN_TYPE", "oidc")
    res_oidc = client.get("/login")
    assert res_oidc.status_code == 200
    assert 'id="oidc-btn"' in res_oidc.text
    assert 'id="login-form"' not in res_oidc.text

    monkeypatch.setattr(gfarm_http_gateway, "LOGIN_TYPE", "password")
    res_password = client.get("/login")
    assert res_password.status_code == 200
    assert 'id="oidc-btn"' not in res_password.text
    assert 'id="login-form"' in res_password.text
    assert 'action="./login_passwd"' in res_password.text


# ID: API-AUTH-025
def test_login_endpoints_enforce_login_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gfarm_http_gateway, "LOGIN_TYPE", "oidc")
    res_passwd = client.post(
        "/login_passwd",
        data={"username": "u", "password": "p"},
        follow_redirects=False,
    )
    assert res_passwd.status_code == 403
    assert "Password login is disabled" in res_passwd.json()["detail"]

    monkeypatch.setattr(gfarm_http_gateway, "LOGIN_TYPE", "password")
    res_oidc = client.get("/login_oidc", follow_redirects=False)
    assert res_oidc.status_code == 403
    assert "OIDC login is disabled" in res_oidc.json()["detail"]


# ID: API-TMPDIR-002
def test_prepare_tmpdir_cleans_existing_valid_dir() -> None:
    with tempfile.TemporaryDirectory() as base:
        target = os.path.join(base, "valid_tmpdir")
        os.mkdir(target, mode=0o700)
        keep_file = os.path.join(target, "keep.txt")
        with open(keep_file, "w", encoding="utf-8") as f:
            f.write("unrelated")
        keep_dir = os.path.join(target, "keep_dir")
        os.mkdir(keep_dir, mode=0o700)
        keep_nested = os.path.join(keep_dir, "nested")
        with open(keep_nested, "w", encoding="utf-8") as f:
            f.write("unrelated")
        for sub in gfarm_http_gateway.TMPDIR_SUBDIRS:
            sub_dir = os.path.join(target, sub)
            os.mkdir(sub_dir, mode=0o700)
            with open(os.path.join(sub_dir, "stale"), "w", encoding="utf-8") as f:
                f.write("secret")

        gfarm_http_gateway.prepare_tmpdir(target)
        assert os.path.isdir(target)
        assert os.path.isfile(keep_file)
        assert os.path.isfile(keep_nested)
        for sub in gfarm_http_gateway.TMPDIR_SUBDIRS:
            assert not os.path.exists(os.path.join(target, sub))


# ID: API-TMPDIR-003
def test_prepare_tmpdir_rejects_non_0700_permissions() -> None:
    with tempfile.TemporaryDirectory() as base:
        target = os.path.join(base, "loose_tmpdir")
        os.mkdir(target, mode=0o755)
        os.chmod(target, 0o755)
        with pytest.raises(RuntimeError, match="0700"):
            gfarm_http_gateway.prepare_tmpdir(target)


# ID: API-TMPDIR-004
def test_prepare_tmpdir_rejects_different_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tempfile.TemporaryDirectory() as base:
        target = os.path.join(base, "other_owner_tmpdir")
        os.mkdir(target, mode=0o700)
        real_stat = os.stat(target)
        fake_stat = Mock(
            st_mode=real_stat.st_mode,
            st_uid=real_stat.st_uid + 1,
        )
        with monkeypatch.context() as mp:
            mp.setattr(os, "lstat", lambda _p: fake_stat)
            with pytest.raises(RuntimeError, match="owner"):
                gfarm_http_gateway.prepare_tmpdir(target)


# ID: API-TMPDIR-005
def test_prepare_tmpdir_requires_tmp_or_temp_token() -> None:
    for bad_path in ("/var/lib/dir-tempura", "/var/lib/workdir"):
        with pytest.raises(RuntimeError, match="tmp.*temp"):
            gfarm_http_gateway.prepare_tmpdir(bad_path)

    with tempfile.TemporaryDirectory() as base:
        for good_name in ("gfarm-http-gateway-tmp", "gfarm-http-gateway-TEMP"):
            target = os.path.join(base, good_name)
            gfarm_http_gateway.prepare_tmpdir(target)
            assert os.path.isdir(target)


# ID: API-TMPDIR-006
def test_tmpdir_subdirs_match_configured_paths() -> None:
    configured_names = {
        os.path.basename(gfarm_http_gateway.TMPDIR_TOKENS),
        os.path.basename(gfarm_http_gateway.TMPDIR_TARTMP),
    }
    assert set(gfarm_http_gateway.TMPDIR_SUBDIRS) == configured_names


# ID: API-CSRF-004
def test_readonly_get_routes_do_not_call_check_csrf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import re

    import routes
    from fastapi.routing import APIRoute

    called_paths: list[str] = []
    allowed_get_paths = {"/logout", "/access_token"}

    def _record_check_csrf(*_args: Any, **_kwargs: Any) -> None:
        called_paths.append(current_path)

    monkeypatch.setattr(gfarm_http_gateway, "check_csrf", _record_check_csrf)

    for route in routes.router.routes:
        if not isinstance(route, APIRoute):
            continue
        if (
            route.methods
            and "GET" in route.methods
            and route.path not in allowed_get_paths
        ):
            current_path = route.path
            req_path = re.sub(r"\{[^}]+\}", "test", route.path)
            client.get(req_path, follow_redirects=False)

    assert called_paths == []


# ID: API-ERR-001
def test_raise_gfarm_http_error_exc_to_status_mapping() -> None:
    """Verify EXC_TO_STATUS entries map to HTTP codes and others fall back to 500."""
    for exc_cls, expected_status in routes.EXC_TO_STATUS.items():
        with pytest.raises(HTTPException) as exc_info:
            routes.raise_gfarm_http_error("gfcmd", exc_cls("boom"))
        assert exc_info.value.status_code == expected_status

    # Unmapped exception should fall back to 500
    with pytest.raises(HTTPException) as exc_info:
        routes.raise_gfarm_http_error("gfcmd", ValueError("unmapped"))
    assert exc_info.value.status_code == 500


# ID: API-HTTP-001
@pytest.mark.asyncio
async def test_http_request_transient_status_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify http_request retries TRANSIENT_STATUS codes and skips others."""
    monkeypatch.setattr(gfarm_http_gateway, "HTTP_RETRY_INTERVAL", 0)

    class _DummyResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

    class _DummyAsyncClient:
        def __init__(self, status_code: int, calls: list[int]) -> None:
            self._status_code = status_code
            self._calls = calls

        async def __aenter__(self) -> "_DummyAsyncClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def request(self, *_args: Any, **_kwargs: Any) -> _DummyResponse:
            self._calls.append(self._status_code)
            return _DummyResponse(self._status_code)

    import httpx

    for code in sorted(gfarm_http_gateway.TRANSIENT_STATUS):
        calls: list[int] = []
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *_a, _code=code, _calls=calls, **_kw: _DummyAsyncClient(
                _code, _calls
            ),
        )
        resp = await gfarm_http_gateway.http_request(
            "GET", "https://example.invalid", attempts=2
        )
        assert resp.status_code == code
        assert len(calls) == 2

    for non_transient in (400, 401, 403, 404):
        calls = []
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *_a, _code=non_transient, _calls=calls, **_kw: _DummyAsyncClient(
                _code, _calls
            ),
        )
        resp = await gfarm_http_gateway.http_request(
            "GET", "https://example.invalid", attempts=2
        )
        assert resp.status_code == non_transient
        assert len(calls) == 1


# ID: API-FILE-014
@pytest.mark.asyncio
@pytest.mark.parametrize("mock_exec", [expect_gfstat_dir], indirect=True)
async def test_attr_with_japanese_and_space_path(
    mock_claims: Any, mock_exec: Any
) -> None:
    """Verify GET /attr preserves Japanese and space characters in path."""
    from urllib.parse import quote

    special_path = "/tmp/日本語 フォルダ/ファイル 名.txt"
    encoded = quote(special_path, safe="/")
    resp = client.get(f"/attr{encoded}", headers=req_headers_oidc_auth)
    assert resp.status_code == 200
    args, _kwargs = mock_exec.call_args
    assert args == ("gfstat", "-M", special_path)


# ID: API-FILE-015
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "endpoint", "kwargs"),
    [
        (
            "POST",
            "/move",
            {
                "json": {
                    "source": "/tmp/日本語 フォルダ/元\nファイル.txt",
                    "destination": "/tmp/日本語 フォルダ/先ファイル.txt",
                }
            },
        ),
        (
            "POST",
            "/symlink",
            {"json": {"source": "/tmp/a\rb", "destination": "/tmp/dst"}},
        ),
        (
            "POST",
            "/zip",
            {"data": {"paths": ["/tmp/ok", "/tmp/a\x00b"]}},
        ),
        (
            "PUT",
            "/copy",
            {"json": {"source": "/tmp/src", "destination": "/tmp/a\nb"}},
        ),
        (
            "POST",
            "/gfptar",
            {
                "json": {
                    "command": "create",
                    "basedir": "/tmp/base",
                    "source": ["ok.txt", "a\nb.txt"],
                    "outdir": "/tmp/out",
                    "options": [],
                }
            },
        ),
    ],
)
async def test_routes_reject_control_characters_in_path(
    mock_claims: Any,
    monkeypatch: Any,
    method: str,
    endpoint: str,
    kwargs: dict[str, Any],
) -> None:
    """Verify API endpoints reject NUL/CR/LF paths before running commands."""
    mock_cmd = AsyncMock()
    monkeypatch.setattr(gfarm_commands, "gfmv", mock_cmd)
    monkeypatch.setattr(gfarm_commands, "gfln", mock_cmd)
    monkeypatch.setattr(gfarm_commands, "gfls", mock_cmd)
    monkeypatch.setattr(gfarm_commands, "get_file_info", mock_cmd)
    monkeypatch.setattr(gfarm_commands, "gfptar", mock_cmd)
    resp = client.request(
        method,
        endpoint,
        headers=req_headers_oidc_auth,
        **kwargs,
    )
    assert resp.status_code == 400
    assert "Control characters" in resp.json()["detail"]
    mock_cmd.assert_not_called()


# ID: API-LIST-009
@pytest.mark.asyncio
async def test_gfls_generator_merges_newline_in_filename() -> None:
    """Verify gfls_generator merges continuation lines for newline filenames."""
    stdout = (
        b"-rw-r--r-- 1 ubuntu gfarm 0 Dec  6 07:13:00 2026 a b\n"
        b"c\n"
        b"-rw-r--r-- 1 ubuntu gfarm 5 Dec  6 07:13:00 2026 normal.txt\n"
    )
    mock_proc = Mock()
    mock_proc.stdout = asyncio.StreamReader()
    mock_proc.stdout.feed_data(stdout)
    mock_proc.stdout.feed_eof()
    mock_proc.stderr = asyncio.StreamReader()
    mock_proc.stderr.feed_eof()
    mock_proc.wait = AsyncMock(return_value=0)

    with patch("gfarm_commands.gfls", new=AsyncMock(return_value=mock_proc)):
        entries = [
            e
            async for e in gfarm_commands.gfls_generator(
                {}, "/tmp", is_file=False, long_format=True, recursive=False
            )
        ]

    assert len(entries) == 2
    assert isinstance(entries[0], gfarm_commands.Gfls_Entry)
    assert entries[0].name == "a b\nc"
    assert isinstance(entries[1], gfarm_commands.Gfls_Entry)
    assert entries[1].name == "normal.txt"


# ID: API-LIST-010
@pytest.mark.asyncio
async def test_dir_list_long_format_false_respects_output_format(
    mock_claims: Any,
    mock_get_file_info_not_file: Any,
) -> None:
    """Verify GET /dir with long_format=false returns JSON when output_format=json."""
    mock_proc_json = Mock()
    mock_proc_json.stdout = asyncio.StreamReader()
    mock_proc_json.stdout.feed_data(b"file1.txt\nfile2.txt\n")
    mock_proc_json.stdout.feed_eof()
    mock_proc_json.stderr = asyncio.StreamReader()
    mock_proc_json.stderr.feed_eof()
    mock_proc_json.wait = AsyncMock(return_value=0)

    with patch("gfarm_commands.gfls", new=AsyncMock(return_value=mock_proc_json)):
        resp_json = client.get(
            "/dir/tmp?long_format=false&output_format=json",
            headers=req_headers_oidc_auth,
        )
    assert resp_json.status_code == 200
    lines = [json.loads(line) for line in resp_json.text.strip().splitlines()]
    assert lines == [{"name": "file1.txt"}, {"name": "file2.txt"}]

    mock_proc_plain = Mock()
    mock_proc_plain.stdout = asyncio.StreamReader()
    mock_proc_plain.stdout.feed_data(b"file1.txt\nfile2.txt\n")
    mock_proc_plain.stdout.feed_eof()
    mock_proc_plain.stderr = asyncio.StreamReader()
    mock_proc_plain.stderr.feed_eof()
    mock_proc_plain.wait = AsyncMock(return_value=0)

    with patch("gfarm_commands.gfls", new=AsyncMock(return_value=mock_proc_plain)):
        resp_plain = client.get(
            "/dir/tmp?long_format=false&output_format=plain",
            headers=req_headers_oidc_auth,
        )
    assert resp_plain.status_code == 200
    assert resp_plain.text == "file1.txt\nfile2.txt\n"


# ID: API-FILE-016
@pytest.mark.asyncio
async def test_file_download_empty_file_returns_200(
    mock_claims: Any,
    mock_get_file_info: Any,
) -> None:
    """Verify GET /file returns HTTP 200 with empty body for 0-byte files."""
    mock_get_file_info.return_value = gfarm_commands.FileInfo(
        exists=True, is_file=True, size=0, mtime=1717232400
    )

    resp_view = client.get("/file/tmp/empty.txt", headers=req_headers_oidc_auth)
    assert resp_view.status_code == 200
    assert resp_view.content == b""
    assert resp_view.headers["content-length"] == "0"

    resp_dl = client.get(
        "/file/tmp/empty.txt?action=download", headers=req_headers_oidc_auth
    )
    assert resp_dl.status_code == 200
    assert resp_dl.content == b""
    assert resp_dl.headers["content-length"] == "0"
    assert 'filename="empty.txt"' in resp_dl.headers["content-disposition"]


# ID: API-ARCH-012
def test_stateless_mode_disables_zip_and_gfptar() -> None:
    with patch.object(gfarm_http_gateway, "STATELESS_MODE", True):
        res_zip = client.post(
            "/zip",
            data={"paths": ["/tmp/a.txt"]},
            headers=req_headers_oidc_auth,
        )
        assert res_zip.status_code == 403
        assert "stateless mode" in res_zip.json()["detail"]

        res_tar = client.post(
            "/gfptar",
            json={
                "command": "create",
                "basedir": "/tmp",
                "source": ["a"],
                "outdir": "/tmp",
                "options": [],
            },
            headers=req_headers_oidc_auth,
        )
        assert res_tar.status_code == 403
        assert "stateless mode" in res_tar.json()["detail"]


# ID: API-CONF-036
@pytest.mark.asyncio
async def test_lifespan_exits_when_redis_ping_fails() -> None:
    with (
        patch.object(gfarm_http_gateway, "TOKEN_STORE", "database"),
        patch("gfarm_http_gateway.RedisClient") as mock_redis_cls,
    ):
        mock_redis = mock_redis_cls.return_value
        mock_redis.connect = AsyncMock()
        mock_redis.ping = AsyncMock(side_effect=ConnectionError("redis down"))
        mock_redis.close = AsyncMock()
        with pytest.raises(ConnectionError, match="redis down"):
            async with gfarm_http_gateway.lifespan(gfarm_http_gateway.app):
                pass
        mock_redis.close.assert_awaited_once()


# ID: API-CONF-031
@pytest.mark.asyncio
async def test_decrypt_token_clears_session_on_store_mismatch() -> None:
    req = MagicMock()
    req.session = {"token": "encrypted"}
    with (
        patch.object(gfarm_http_gateway, "TOKEN_STORE", "session"),
        patch.object(
            gfarm_http_gateway,
            "decrypt_json",
            return_value={"token_id": "id1", "key": "k1", "access_token": "at"},
        ),
    ):
        assert await gfarm_http_gateway.decrypt_token(req, "encrypted") is None
        assert "token" not in req.session

    req2 = MagicMock()
    req2.session = {"token": "encrypted"}
    with (
        patch.object(gfarm_http_gateway, "TOKEN_STORE", "database"),
        patch.object(
            gfarm_http_gateway,
            "decrypt_json",
            return_value={"access_token": "at", "refresh_token": "rt"},
        ),
    ):
        assert await gfarm_http_gateway.decrypt_token(req2, "encrypted") is None
        assert "token" not in req2.session


# ID: API-FILE-017
def test_fullpath_restores_dot_gfarm_prefix() -> None:
    assert routes.fullpath(".gfarm/c1:601/tmp/a") == "gfarm://c1:601/tmp/a"
    assert routes.fullpath("gfarm:///tmp/a") == "gfarm:///tmp/a"
    assert routes.fullpath("tmp/a") == "/tmp/a"


# ID: API-AUTH-029
def test_debug_page_returns_404_when_debug_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gfarm_http_gateway, "GFARM_HTTP_DEBUG", False)
    response = client.get("/debug")
    assert response.status_code == 404


# ID: API-AUTH-028
def test_login_page_escapes_error_message_with_tojson() -> None:
    error_message = 'line1\nline2 "</script>'
    rendered = gfarm_http_gateway.templates.env.get_template(
        "login.html"
    ).render(
        error=error_message,
        csrf_token="dummy-csrf",
        oidc_providers=[],
        login_type="oidc",
    )
    assert "tmp.innerHTML" not in rendered
    assert "line1\nline2" not in rendered
    assert "</script>\"" not in rendered
    assert "line1\\nline2" in rendered
    assert "\\u003c/script\\u003e" in rendered


# ID: API-CORE-012
def test_security_headers_prevent_clickjacking() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert (
        response.headers.get("Content-Security-Policy")
        == "frame-ancestors 'none'"
    )


# ID: API-CORE-013
def test_security_headers_attached_to_unhandled_500_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(gfarm_http_gateway, "login_check", boom)
    monkeypatch.setattr(gfarm_http_gateway, "GFARM_HTTP_DEBUG", True)
    error_client = TestClient(
        gfarm_http_gateway.app, raise_server_exceptions=False
    )
    response = error_client.get("/debug")
    assert response.status_code == 500
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert (
        response.headers.get("Content-Security-Policy")
        == "frame-ancestors 'none'"
    )


# ID: API-AUTH-031
def test_custom_login_template_includes_partials_with_fallback(
    tmp_path: Any,
) -> None:
    custom_dir = tmp_path / "templates"
    custom_dir.mkdir()
    (custom_dir / "login.html").write_text(
        "<!DOCTYPE html><html><body>"
        '<main class="custom-wrapper">'
        '{% include "login_form.html" %}'
        "</main>"
        '{% include "login_script.html" %}'
        "</body></html>",
        encoding="utf-8",
    )
    loader = gfarm_http_gateway.create_templates(
        custom_dir=str(custom_dir),
        default_dir="templates",
    )
    rendered_oidc = loader.env.get_template("login.html").render(
        error="bad login",
        csrf_token="tok-123",
        oidc_providers=[
            {
                "id": "idp1",
                "display_name": "IdP One",
                "allow_gfarm_username": False,
                "allowed_gfarm_usernames": [],
            }
        ],
        login_type="oidc",
    )
    assert "custom-wrapper" in rendered_oidc
    assert 'action="./login_oidc"' in rendered_oidc
    assert '"bad login"' in rendered_oidc

    rendered_pw = loader.env.get_template("login.html").render(
        error="",
        csrf_token="tok-pw",
        oidc_providers=[],
        login_type="password",
    )
    assert "custom-wrapper" in rendered_pw
    assert 'action="./login_passwd"' in rendered_pw
    assert 'value="tok-pw"' in rendered_pw


# ID: API-CORE-014
def test_index_and_manifest_reflect_ui_text_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from config import UiConfig

    custom_ui = UiConfig(
        name="Lab <Storage>",
        short_name="LabGfarm",
        description="Research & data portal",
        login_title="Sign In",
    )
    monkeypatch.setattr(gfarm_http_gateway, "UI_CONFIG", custom_ui)

    index_res = client.get("/")
    assert index_res.status_code == 200
    assert "<title>Lab &lt;Storage&gt;</title>" in index_res.text
    assert 'content="Research &amp; data portal"' in index_res.text

    manifest_res = client.get("/assets/manifest.json")
    assert manifest_res.status_code == 200
    manifest = manifest_res.json()
    assert manifest["name"] == "Lab <Storage>"
    assert manifest["short_name"] == "LabGfarm"
    assert manifest["description"] == "Research & data portal"

    empty_desc_ui = UiConfig(
        name="Lab",
        short_name="Lab",
        description="",
        login_title="Login",
    )
    monkeypatch.setattr(gfarm_http_gateway, "UI_CONFIG", empty_desc_ui)
    manifest_empty = client.get("/assets/manifest.json").json()
    assert "description" not in manifest_empty


# ID: API-AUTH-032
def test_login_page_reflects_ui_text_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from config import UiConfig

    custom_ui = UiConfig(
        name="Lab Storage",
        short_name="LabGfarm",
        description="Research portal",
        login_title="Sign In",
    )
    monkeypatch.setattr(gfarm_http_gateway, "UI_CONFIG", custom_ui)

    res = client.get("/login")
    assert res.status_code == 200
    assert "<title>Sign In Lab Storage</title>" in res.text
    assert '<h2 id="title" class="mb-4 text-center">Sign In</h2>' in res.text


# ID: API-CORE-015
def test_ui_assets_serve_custom_files_urls_and_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    from config import UiConfig

    logo_svg = tmp_path / "custom-logo.svg"
    logo_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8"
    )
    custom_ui = UiConfig(
        logo_file=str(logo_svg),
        favicon_url="/brand/custom.ico",
        apple_touch_icon_url="https://cdn.example.com/touch.png",
    )
    monkeypatch.setattr(gfarm_http_gateway, "UI_CONFIG", custom_ui)

    logo_res = client.get("/assets/ui/logo")
    assert logo_res.status_code == 200
    assert "image/svg+xml" in logo_res.headers.get("content-type", "")
    assert "<svg" in logo_res.text

    # login-logo and manifest-icon fall back to logo_file when unset
    login_logo_res = client.get("/assets/ui/login-logo")
    assert login_logo_res.status_code == 200
    assert "<svg" in login_logo_res.text

    manifest_icon_res = client.get("/assets/ui/manifest-icon")
    assert manifest_icon_res.status_code == 200
    assert "<svg" in manifest_icon_res.text

    # URL overrides are injected directly into index.html and manifest.json
    index_res = client.get("/")
    assert index_res.status_code == 200
    assert 'href="/brand/custom.ico"' in index_res.text
    assert 'href="https://cdn.example.com/touch.png"' in index_res.text
    assert "window.__GFARM_UI__" in index_res.text
    assert '"logoUrl": "./assets/ui/logo"' in index_res.text

    manifest = client.get("/assets/manifest.json").json()
    icon_srcs = [icon["src"] for icon in manifest["icons"]]
    assert "/brand/custom.ico" in icon_srcs
    assert "ui/manifest-icon" in icon_srcs


# ID: API-AUTH-033
def test_login_page_reflects_custom_ui_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from config import UiConfig

    custom_ui = UiConfig(
        login_logo_url="/brand/login.svg",
        favicon_url="/brand/favicon.ico",
        apple_touch_icon_url="/brand/apple.png",
    )
    monkeypatch.setattr(gfarm_http_gateway, "UI_CONFIG", custom_ui)

    res = client.get("/login")
    assert res.status_code == 200
    assert 'src="/brand/login.svg"' in res.text
    assert 'href="/brand/favicon.ico"' in res.text
    assert 'href="/brand/apple.png"' in res.text


# ID: API-AUTH-030
def test_session_cookie_sets_secure_attribute_when_enabled() -> None:
    response = client.get("/login")
    assert response.status_code == 200
    set_cookie = response.headers.get("set-cookie", "")
    assert "session=" in set_cookie
    assert "; Secure" in set_cookie or "; secure" in set_cookie


# ID: API-ARCH-013
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_get_file_info",
    [{"/tmp/a\"b\\c": (True, False, 0)}],
    indirect=True,
)
@pytest.mark.parametrize("mock_gfls", [(b"", b"", 0)], indirect=True)
@pytest.mark.parametrize("mock_gfexport", [(b"ok", 0)], indirect=True)
async def test_zip_export_escapes_content_disposition_filename(
    mock_claims: Any,
    mock_get_file_info: Any,
    mock_gfls: Any,
    mock_gfexport: Any,
) -> None:
    response = client.post(
        "/zip",
        data={"paths": '/tmp/a"b\\c'},
        headers=req_headers_oidc_auth,
    )
    assert response.status_code == 200
    cd = response.headers.get("content-disposition", "")
    assert 'filename="a\\"b\\\\c_' in cd
    assert "filename*=UTF-8''a%22b%5Cc_" in cd


gfstat_symlink_stdout = """
File: "/dir/link" -> "/dir/target"
Size: 11            Filetype: symbolic link
Mode: (0777)        Uid: ( user1)  Gid: (gfarmadm)
Inode: 10           Gen: 1
                    (000000000000000a0000000000000000)
Links: 1            Ncopy: 0
Access: 2025-02-10 18:27:33.191688265 +0000
Modify: 2025-02-10 18:27:31.071120060 +0000
Change: 2025-02-10 18:15:09.400000000 +0900
"""


# ID: API-FILE-018
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_exec",
    [(gfstat_symlink_stdout.encode(), b"", 0)],
    indirect=True,
)
async def test_change_attr_rejects_symlink(mock_claims: Any, mock_exec: Any) -> None:
    """Reject PUT /attr/{path} mode updates on symbolic links with 400."""
    response = client.put(
        "/attr/dir/link",
        json={"Mode": "644"},
        headers=req_headers_oidc_auth,
    )
    assert response.status_code == 400
    assert mock_exec.call_count == 1
    args, _kwargs = mock_exec.call_args
    assert args == ("gfstat", "-l", "/dir/link")
    detail = response.json()["detail"]
    assert "symbolic link" in detail["message"].lower()


# ID: API-ACL-007
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_exec",
    [(gfstat_symlink_stdout.encode(), b"", 0)],
    indirect=True,
)
async def test_set_acl_rejects_symlink(mock_claims: Any, mock_exec: Any) -> None:
    """Reject PUT /acl/{path} ACL updates on symbolic links with 400."""
    response = client.put(
        "/acl/dir/link",
        json=parsed_acl,
        headers=req_headers_oidc_auth,
    )
    assert response.status_code == 400
    assert mock_exec.call_count == 1
    args, _kwargs = mock_exec.call_args
    assert args == ("gfstat", "-l", "/dir/link")
    detail = response.json()["detail"]
    assert "symbolic link" in detail["message"].lower()


# ID: API-ACL-009
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_exec",
    [(gfstat_symlink_stdout.encode(), b"", 0)],
    indirect=True,
)
async def test_get_acl_rejects_symlink(mock_claims: Any, mock_exec: Any) -> None:
    """Reject GET /acl/{path} ACL reads on symbolic links with 400."""
    response = client.get(
        "/acl/dir/link",
        headers=req_headers_oidc_auth,
    )
    assert response.status_code == 400
    assert mock_exec.call_count == 1
    args, _kwargs = mock_exec.call_args
    assert args == ("gfstat", "-l", "/dir/link")
    detail = response.json()["detail"]
    assert "symbolic link" in detail["message"].lower()


# ID: API-LIST-011
@pytest.mark.asyncio
async def test_gfls_generator_defaults_to_non_recursive() -> None:
    """Verify gfls_generator does not pass -R unless recursive=True."""
    with patch.object(
        gfarm_commands,
        "gfls",
        new=AsyncMock(return_value=_make_stream_proc(b"")),
    ) as mock_gfls:
        _ = [e async for e in gfarm_commands.gfls_generator({}, "/tmp", is_file=False)]
    assert mock_gfls.call_count == 1
    assert mock_gfls.call_args.args[3] is False


# ID: API-LIST-012
@pytest.mark.asyncio
async def test_can_access_checks_target_without_recursion() -> None:
    """Verify can_access invokes gfls_generator with recursive=False."""
    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=True, size=10, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(
                return_value=_make_stream_proc(
                    b"r-- -rw-r--r-- 1 u g 10 Dec 6 07:13:00 2026 file.txt\n"
                )
            ),
        ) as mock_gfls,
    ):
        assert await gfarm_commands.can_access({}, "/tmp/file.txt", "r") is True
    assert mock_gfls.call_count == 1
    assert mock_gfls.call_args.args[3] is False


# ID: API-LIST-013
# New test: verifies full/short time_format and effperm combinations on GET /dir.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "time_format",
        "effperm",
        "raw_line",
        "expect_t_flag",
        "expected_perms",
        "now",
        "expected_mtime",
    ),
    [
        (
            "full",
            0,
            b"-rw-r--r-- 1 user group 42 Jun 01 09:00:00 2024 my file.txt\n",
            True,
            None,
            "2026-06-10 00:00:00",
            "2024-06-01 09:00:00",
        ),
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Jun 01 09:00 my file.txt\n",
            False,
            None,
            "2026-06-10 00:00:00",
            "2026-06-01 09:00:00",
        ),
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Jun 01 2024 my file.txt\n",
            False,
            None,
            "2026-06-10 00:00:00",
            "2024-06-01 00:00:00",
        ),
        (
            "short",
            1,
            b"rw- -rw-r--r-- 1 user group 42 Jun 01 09:00 my file.txt\n",
            False,
            "rw-",
            "2026-06-10 00:00:00",
            "2026-06-01 09:00:00",
        ),
        (
            "full",
            0,
            b"-rw-r--r-- 1 user group 42 Jun 01 09:00:00 2024  lead trail \n",
            True,
            None,
            "2026-06-10 00:00:00",
            "2024-06-01 09:00:00",
        ),
        (
            "full",
            0,
            b"lrwxrwxrwx 1 user group 42 Jun 01 09:00:00 2024 sym -> a -> b\n",
            True,
            None,
            "2026-06-10 00:00:00",
            "2024-06-01 09:00:00",
        ),
        # Past file just inside the 182.5-day window across the year boundary.
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Jul 12 13:00 my file.txt\n",
            False,
            None,
            "2027-01-10 12:00:00",
            "2026-07-12 13:00:00",
        ),
        # Past file across the year boundary, one minute apart.
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Dec 31 23:59 my file.txt\n",
            False,
            None,
            "2027-01-01 00:00:00",
            "2026-12-31 23:59:00",
        ),
        # Future file across the year boundary.
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Jan 01 00:00 my file.txt\n",
            False,
            None,
            "2026-12-31 23:59:00",
            "2027-01-01 00:00:00",
        ),
        # Future file just inside the 182.5-day window across the year boundary.
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Jun 20 11:00 my file.txt\n",
            False,
            None,
            "2026-12-20 00:00:00",
            "2027-06-20 11:00:00",
        ),
        # Leap day seen from the leap year and from the previous year.
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Feb 29 10:00 my file.txt\n",
            False,
            None,
            "2028-03-01 00:00:00",
            "2028-02-29 10:00:00",
        ),
        (
            "short",
            0,
            b"-rw-r--r-- 1 user group 42 Feb 29 10:00 my file.txt\n",
            False,
            None,
            "2027-12-31 00:00:00",
            "2028-02-29 10:00:00",
        ),
    ],
)
async def test_dir_list_time_format_and_effperm_matrix(
    mock_claims: Any,
    mock_get_file_info_not_file: Any,
    time_format: str,
    effperm: int,
    raw_line: bytes,
    expect_t_flag: bool,
    expected_perms: str | None,
    now: str,
    expected_mtime: str,
) -> None:
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Any:
            return cls.fromisoformat(now)

    proc = _make_stream_proc(raw_line)
    with (
        patch.object(gfarm_commands, "datetime", _FixedDatetime),
        patch(
            "asyncio.create_subprocess_exec",
            new=AsyncMock(return_value=proc),
        ) as mock_exec,
    ):
        resp = client.get(
            f"/dir/testdir?long_format=1&time_format={time_format}"
            f"&effperm={effperm}&output_format=json",
            headers=req_headers_oidc_auth,
        )

    assert resp.status_code == 200
    args = mock_exec.call_args.args
    assert ("-T" in args) is expect_t_flag
    assert ("-e" in args) is bool(effperm)
    lines = [json.loads(line) async for line in resp.aiter_lines() if line]
    assert len(lines) == 1
    if b"lead trail" in raw_line:
        assert lines[0]["name"] == " lead trail "
        assert lines[0]["path"] == "/testdir/ lead trail "
    elif b"sym -> a -> b" in raw_line:
        assert lines[0]["name"] == "sym"
        assert lines[0]["linkname"] == "a -> b"
    else:
        assert lines[0]["name"] == "my file.txt"
    assert lines[0]["size"] == 42
    assert lines[0]["perms"] == expected_perms
    assert isinstance(lines[0]["mtime"], float)
    assert datetime.fromtimestamp(lines[0]["mtime"]) == datetime.fromisoformat(
        expected_mtime
    )


# ID: API-FILE-019
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "url", "json_body", "can_read", "expected_status", "expected_text"),
    [
        ("GET", "/file/dir/src.txt", None, False, 403, "Cannot read"),
        ("GET", "/file/dir/src.txt", None, True, 500, "Failed to execute: gfexport"),
        (
            "PUT",
            "/copy",
            {"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
            False,
            403,
            "Cannot read",
        ),
        (
            "PUT",
            "/copy",
            {"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
            True,
            500,
            "Failed to execute: gfexport",
        ),
    ],
)
async def test_gfexport_failure_maps_status_from_can_access(
    mock_claims: Any,
    method: str,
    url: str,
    json_body: dict[str, str] | None,
    can_read: bool,
    expected_status: int,
    expected_text: str,
) -> None:
    """Return 403 when unreadable and 500 when readable but gfexport fails."""
    empty_proc = _make_stream_proc(b"", returncode=1)

    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=True, size=10, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfexport",
            new=AsyncMock(return_value=(empty_proc, ["/dir/src.txt"])),
        ),
        patch.object(
            gfarm_commands,
            "can_access",
            new=AsyncMock(return_value=can_read),
        ),
        patch.object(gfarm_http_gateway, "ASYNC_GFEXPORT", True),
    ):
        response = client.request(
            method,
            url,
            json=json_body,
            headers=req_headers_oidc_auth,
        )

    assert response.status_code == expected_status
    assert expected_text in response.json()["detail"]["message"]


# ID: API-ACL-008
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stdout", "returncode", "expected"),
    [
        (b"grp1 user1 user2\n", 0, ["user1", "user2"]),
        (b"grp1\n", 0, []),
        (b"", 1, None),
    ],
)
async def test_get_groupuser_cases(
    stdout: bytes, returncode: int, expected: list[str] | None
) -> None:
    """Parse group members, empty group, and command failure in get_groupuser."""
    proc = _make_stream_proc(stdout, returncode=returncode)
    with patch.object(
        gfarm_commands, "gfgroup", new=AsyncMock(return_value=(proc, []))
    ):
        assert await gfarm_commands.get_groupuser({}, "grp1") == expected


# ID: API-FILE-020
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stdout", "returncode", "expected_ok", "expected_msg"),
    [
        (b"", 1, None, "gfcksum failed"),
        (b"abc (md5) 10 /src\n", 0, None, "no checksum"),
        (b"abc (md5) 10 /src\ndef (md5) 10 /dst\n", 0, False, "checksum mismatch"),
        (b"abc (md5) 10 /src\nabc (md5) 10 /dst\n", 0, True, None),
    ],
)
async def test_match_checksum_cases(
    stdout: bytes,
    returncode: int,
    expected_ok: bool | None,
    expected_msg: str | None,
) -> None:
    """Verify match_checksum covers failure, missing, mismatch, and match."""
    proc = _make_stream_proc(stdout, returncode=returncode)
    with patch.object(
        gfarm_commands, "gfcksum", new=AsyncMock(return_value=(proc, []))
    ):
        ok, msg = await gfarm_commands.match_checksum(
            {}, "PUT", "/copy", "/src", "/dst", []
        )
    assert ok is expected_ok
    if expected_msg is None:
        assert msg is None
    else:
        assert msg is not None and expected_msg in msg


# ID: API-ARCH-014
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("cmd", "options", "src", "expected_tail"),
    [
        (
            "c",
            ["-v"],
            ["a", "b"],
            ["-v", "--workdir=/w", "-c", "/out", "-C", "/b", "--", "a", "b"],
        ),
        ("t", None, [], ["--workdir=/w", "-t", "/b"]),
        ("x", None, ["a"], ["--workdir=/w", "-x", "/out", "/b", "a"]),
    ],
)
async def test_gfptar_builds_expected_arguments(
    cmd: str,
    options: list[str] | None,
    src: list[str],
    expected_tail: list[str],
) -> None:
    """Verify gfptar constructs arguments for create, list, and extract modes."""
    with patch("asyncio.create_subprocess_exec", new=AsyncMock()) as mock_exec:
        _proc, args = await gfarm_commands.gfptar(
            {}, cmd, "/out", "/b", src, options=options, workdir="/w"
        )
    assert args == expected_tail
    assert mock_exec.call_args.args == ("gfptar", *expected_tail)


# ID: API-FILE-021
@pytest.mark.asyncio
async def test_get_lsinfo_cases(mock_claims: Any) -> None:
    """Verify get_lsinfo enforces symlink limit, follows links, and rejects broken."""
    with pytest.raises(RuntimeError, match="maximum symlink follow limit"):
        await gfarm_commands.get_lsinfo({}, "/a", depth=2, recursive_max_depth=1)

    sym_line = (
        b"lrwxrwxrwx 1 u g 6 Dec 6 07:13:00 2026 link -> target\n"
    )
    file_line = (
        b"-rw-r--r-- 1 u g 10 Dec 6 07:13:00 2026 target\n"
    )
    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=True, size=10, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(
                side_effect=[
                    _make_stream_proc(sym_line),
                    _make_stream_proc(file_line),
                ]
            ),
        ),
    ):
        entry = await gfarm_commands.get_lsinfo({}, "/dir/link", depth=0)
        assert entry.name == "target"
        assert entry.is_sym is False
        assert entry.mode_str == "-rw-r--r--"

    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(side_effect=FileNotFoundError("/dir/broken")),
        ),
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(return_value=_make_stream_proc(sym_line)),
        ),
    ):
        with pytest.raises(FileNotFoundError, match="/dir/target"):
            await gfarm_commands.get_lsinfo({}, "/dir/broken", depth=0)

    # Verify recursive_max_depth=1 is propagated across recursive hops and /symlink.
    hop1 = b"lrwxrwxrwx 1 u g 6 Dec 6 07:13:00 2026 link1 -> link2\n"
    hop2 = b"lrwxrwxrwx 1 u g 6 Dec 6 07:13:00 2026 link2 -> target\n"
    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=False, size=0, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(
                side_effect=[
                    _make_stream_proc(hop1),
                    _make_stream_proc(hop2),
                ]
            ),
        ),
    ):
        with pytest.raises(RuntimeError, match="maximum symlink follow limit"):
            await gfarm_commands.get_lsinfo(
                {}, "/dir/link1", depth=0, recursive_max_depth=1
            )

    with (
        patch.object(
            gfarm_http_gateway, "RECURSIVE_MAX_DEPTH", 1
        ),
        patch.object(
            gfarm_commands,
            "gfstat",
            new=AsyncMock(
                return_value=_make_stream_proc(gfstat_dir_stdout.encode())
            ),
        ),
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=False, size=0, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(
                side_effect=[
                    _make_stream_proc(hop1),
                    _make_stream_proc(hop2),
                ]
            ),
        ),
    ):
        resp_limit = client.get(
            "/symlink/dir/link1", headers=req_headers_oidc_auth
        )
    assert resp_limit.status_code == 500


# ID: API-FILE-022
@pytest.mark.asyncio
async def test_get_symlink_regular_file_and_missing(mock_claims: Any) -> None:
    """Return shortcut info for regular symlink targets and 404 on gfstat failure."""
    reg_stat = gfstat_dir_stdout.replace("directory", "regular file").encode()
    with patch.object(
        gfarm_commands,
        "gfstat",
        new=AsyncMock(return_value=_make_stream_proc(reg_stat)),
    ):
        resp = client.get("/symlink/dir/link", headers=req_headers_oidc_auth)
    assert resp.status_code == 200
    assert resp.json() == {
        "name": "/dir/link",
        "path": "/dir/link",
        "is_file": True,
        "is_dir": False,
        "is_sym": True,
    }

    with patch.object(
        gfarm_commands,
        "gfstat",
        new=AsyncMock(
            return_value=_make_stream_proc(b"", b"no such file or directory\n", 1)
        ),
    ):
        resp = client.get("/symlink/dir/missing", headers=req_headers_oidc_auth)
    assert resp.status_code == 404


async def _put_and_disconnect(
    path: str, body: dict[str, Any], disconnect: asyncio.Event
) -> None:
    """Run a PUT through ASGI and disconnect the client when the event is set."""
    received = False

    async def _receive() -> dict[str, Any]:
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": json.dumps(body).encode()}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def _send(_message: Any) -> None:
        return None

    headers = {**req_headers_oidc_auth, "Content-Type": "application/json"}
    scope: dict[str, Any] = {
        "type": "http",
        # uvicorn advertises this version; Starlette cancels on http.disconnect.
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "PUT",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    await gfarm_http_gateway.app(scope, _receive, _send)


# ID: API-FILE-023
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reg_rc", "mv_rc", "cksum_result", "io_fail_stage", "expected_error"),
    [
        (0, 0, (False, "checksum mismatch"), "", "checksum mismatch"),
        (1, 0, (True, None), "", "copy failed"),
        (0, 1, (True, None), "", "gfmv failed: rc=1"),
        (0, 0, (True, None), "first_drain", "I/O error"),
        (0, 0, (True, None), "mid_read", "I/O error"),
        (0, 0, (True, None), "mid_read_wait_timeout", "I/O error"),
        (0, 0, (True, None), "stderr_cancel", "I/O error"),
        (0, 0, (True, None), "first_read_error", "I/O error"),
        (0, 0, (True, None), "gfreg_launch_error", "I/O error"),
        (0, 0, (True, None), "mv_cancel", "I/O error"),
        (0, 0, (True, None), "mv_stderr_error", "bad utf8"),
        (0, 0, (True, None), "mv_cancel_after_exit", "I/O error"),
        (0, 0, (True, None), "kill_stuck", "I/O error"),
        (0, 0, (True, None), "gfmv_kill_stuck", "mv stuck"),
        (0, 0, (True, None), "post_mv_cksum_error", "cksum crash"),
        # Client disconnects while the copy or its cleanup is in progress.
        (0, 0, (True, None), "disconnect_transfer", ""),
        (0, 0, (True, None), "disconnect_io_error_cleanup", ""),
        (0, 1, (True, None), "disconnect_mv_error_cleanup", ""),
        (0, 0, (False, "checksum mismatch"), "disconnect_cksum_cleanup", ""),
    ],
)
async def test_file_copy_cleans_up_temp_file_on_failure(
    mock_claims: Any,
    reg_rc: int,
    mv_rc: int,
    cksum_result: tuple[bool | None, str | None],
    io_fail_stage: str,
    expected_error: str,
) -> None:
    """Remove temporary copy file and emit NDJSON error on copy failure paths."""
    def _attach_running_lifecycle(proc: Any, rc: int) -> None:
        proc.returncode = None

        def _stop(sig_rc: int) -> None:
            proc.returncode = sig_rc

        proc.terminate = Mock(side_effect=lambda: _stop(-15))
        proc.kill = Mock(side_effect=lambda: _stop(-9))

        async def _wait() -> int:
            if proc.returncode is None:
                proc.returncode = rc
            return int(proc.returncode)

        proc.wait = AsyncMock(side_effect=_wait)

    export_proc = _make_stream_proc(b"", returncode=0)
    _attach_running_lifecycle(export_proc, 0)
    if io_fail_stage == "first_read_error":
        export_proc.stdout.read = AsyncMock(side_effect=OSError("first read failed"))
    elif io_fail_stage in ("mid_read", "mid_read_wait_timeout", "stderr_cancel"):
        export_proc.stdout.read = AsyncMock(
            side_effect=[b"a", OSError("broken pipe")]
        )
    else:
        export_proc.stdout.read = AsyncMock(side_effect=[b"a", b""])
    if io_fail_stage == "mid_read_wait_timeout":
        export_proc.terminate = Mock()
        export_proc.wait = AsyncMock(side_effect=[TimeoutError("wait timed out"), -9])
    reg_proc = _make_stream_proc(b"", returncode=reg_rc)
    _attach_running_lifecycle(reg_proc, reg_rc)
    if io_fail_stage == "kill_stuck":
        reg_proc.terminate = Mock()
        reg_proc.kill = Mock()
        reg_proc.wait = AsyncMock(side_effect=TimeoutError("stuck"))
    reg_proc.stdin = Mock()
    reg_proc.stdin.write = Mock()
    reg_proc.stdin.drain = AsyncMock(
        side_effect=OSError("disk full") if io_fail_stage == "first_drain" else None
    )
    reg_proc.stdin.close = Mock()
    mv_proc = _make_stream_proc(b"", returncode=mv_rc)
    call_events: list[str] = []
    if io_fail_stage == "gfmv_kill_stuck":
        _attach_running_lifecycle(mv_proc, mv_rc)
        mv_proc.terminate = Mock()
        mv_proc.kill = Mock()
        mv_proc.wait = AsyncMock(side_effect=TimeoutError("mv stuck"))
    elif io_fail_stage in ("mv_cancel", "mv_stderr_error", "mv_cancel_after_exit"):
        _attach_running_lifecycle(mv_proc, mv_rc)
        mv_calls = 0

        async def _mv_wait() -> int:
            nonlocal mv_calls
            mv_calls += 1
            if io_fail_stage == "mv_cancel" and mv_calls == 1:
                raise asyncio.CancelledError()
            if io_fail_stage == "mv_cancel_after_exit":
                mv_proc.returncode = 0
                if mv_calls == 1:
                    raise asyncio.CancelledError()
                return 0
            if io_fail_stage == "mv_stderr_error":
                mv_proc.returncode = -15
                call_events.append("mv_wait")
                return -15
            return -15

        mv_proc.wait = AsyncMock(side_effect=_mv_wait)
    rm_proc = _make_stream_proc(b"", returncode=0)

    disconnect = asyncio.Event()
    if io_fail_stage.startswith("disconnect_"):
        # Real awaits let repeated cancellation interrupt an unprotected cleanup.
        def _attach_slow_wait(name: str, proc: Any, rc: int) -> None:
            proc.returncode = None

            async def _wait() -> int:
                await asyncio.sleep(0.02)
                proc.returncode = rc
                call_events.append(f"{name}_exit")
                if name == "gfmv" and io_fail_stage == "disconnect_mv_error_cleanup":
                    disconnect.set()
                return rc

            proc.terminate = Mock()
            proc.wait = AsyncMock(side_effect=_wait)

        _attach_slow_wait("gfexport", export_proc, 0)
        _attach_slow_wait("gfreg", reg_proc, reg_rc)
        _attach_slow_wait("gfmv", mv_proc, mv_rc)
        _attach_slow_wait("gfrm", rm_proc, 0)
        if io_fail_stage == "disconnect_transfer":

            async def _read_then_block(_size: int) -> bytes:
                if export_proc.stdout.read.await_count == 1:
                    return b"a"
                disconnect.set()
                await asyncio.sleep(60)
                return b""

            export_proc.stdout.read = AsyncMock(side_effect=_read_then_block)
        elif io_fail_stage == "disconnect_io_error_cleanup":
            reg_proc.stdin.drain = AsyncMock(side_effect=OSError("disk full"))
            export_proc.terminate = Mock(side_effect=disconnect.set)

    async def _log_stderr(cmd: str, proc: Any, elist: list[str]) -> None:
        if io_fail_stage == "stderr_cancel" and cmd == "gfexport":
            raise asyncio.CancelledError()
        if io_fail_stage == "mv_stderr_error" and cmd == "gfmv":
            raise RuntimeError("bad utf8")
        return None

    captured_tmppaths: list[str] = []

    async def _fake_gfreg(_env: Any, path: str, _mtime: Any) -> Any:
        if io_fail_stage == "gfreg_launch_error":
            raise RuntimeError("gfreg failed")
        captured_tmppaths.append(path)
        return (reg_proc, [])

    async def _fake_gfrm(_env: Any, path: str, force: bool = False) -> Any:
        if io_fail_stage.startswith("disconnect_"):
            if io_fail_stage == "disconnect_cksum_cleanup":
                disconnect.set()
            await asyncio.sleep(0.02)
        call_events.append(f"gfrm:{path}")
        return rm_proc

    cksum_calls = 0

    async def _fake_cksum(*_a: Any, **_kw: Any) -> tuple[bool | None, str | None]:
        nonlocal cksum_calls
        cksum_calls += 1
        if io_fail_stage == "post_mv_cksum_error" and cksum_calls == 2:
            raise RuntimeError("cksum crash")
        return cksum_result

    with (
        patch.object(
            gfarm_commands,
            "get_file_info",
            new=AsyncMock(
                return_value=gfarm_commands.FileInfo(
                    exists=True, is_file=True, size=1, mtime=0
                )
            ),
        ),
        patch.object(
            gfarm_commands,
            "gfexport",
            new=AsyncMock(return_value=(export_proc, ["/dir/src.txt"])),
        ),
        patch.object(
            gfarm_commands,
            "gfreg",
            side_effect=_fake_gfreg,
        ),
        patch.object(
            gfarm_commands,
            "gfmv",
            new=AsyncMock(return_value=mv_proc),
        ),
        patch.object(
            gfarm_commands,
            "gfrm",
            side_effect=_fake_gfrm,
        ) as mock_gfrm,
        patch.object(
            gfarm_commands,
            "match_checksum",
            side_effect=_fake_cksum,
        ),
        patch.object(
            gfarm_commands,
            "log_stderr",
            side_effect=_log_stderr,
        ),
    ):
        if io_fail_stage.startswith("disconnect_"):
            with contextlib.suppress(OSError):
                await asyncio.wait_for(
                    _put_and_disconnect(
                        "/copy",
                        {"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                        disconnect,
                    ),
                    timeout=10,
                )
            assert disconnect.is_set()
            assert mock_gfrm.call_count == 1
            assert call_events[-2:] == [f"gfrm:{captured_tmppaths[0]}", "gfrm_exit"]
            assert "gfreg_exit" in call_events[:-2]
            return
        if io_fail_stage in ("first_read_error", "gfreg_launch_error"):
            expected_exc = (
                OSError if io_fail_stage == "first_read_error" else RuntimeError
            )
            with pytest.raises(expected_exc):
                client.put(
                    "/copy",
                    json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                    headers=req_headers_oidc_auth,
                )
            export_proc.terminate.assert_called_once()
            export_proc.wait.assert_awaited()
            mock_gfrm.assert_not_awaited()
            return
        if io_fail_stage == "mv_cancel_after_exit":
            response = client.put(
                "/copy",
                json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                headers=req_headers_oidc_auth,
            )
            async for _line in response.aiter_lines():
                pass
            mv_proc.terminate.assert_not_called()
            assert mv_proc.wait.await_count == 2
            mock_gfrm.assert_not_called()
            return
        if io_fail_stage == "mv_cancel":
            response = client.put(
                "/copy",
                json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                headers=req_headers_oidc_auth,
            )
            async for _line in response.aiter_lines():
                pass
            mv_proc.terminate.assert_called_once()
            mock_gfrm.assert_called_once()
            assert mock_gfrm.call_args.args[1] == captured_tmppaths[0]
            rm_proc.wait.assert_awaited_once()
            return
        if io_fail_stage == "kill_stuck":
            with pytest.raises(TimeoutError):
                response = client.put(
                    "/copy",
                    json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                    headers=req_headers_oidc_auth,
                )
                _ = [line async for line in response.aiter_lines()]
            reg_proc.terminate.assert_called_once()
            reg_proc.kill.assert_called_once()
            mock_gfrm.assert_not_called()
            return
        if io_fail_stage in (
            "first_drain",
            "mid_read",
            "mid_read_wait_timeout",
            "stderr_cancel",
        ):
            with pytest.raises(OSError):
                response = client.put(
                    "/copy",
                    json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
                    headers=req_headers_oidc_auth,
                )
                _ = [line async for line in response.aiter_lines()]
            export_proc.terminate.assert_called_once()
            if io_fail_stage == "mid_read_wait_timeout":
                export_proc.kill.assert_called_once()
                assert export_proc.wait.await_count == 2
            reg_proc.terminate.assert_called_once()
            mock_gfrm.assert_called_once()
            assert mock_gfrm.call_args.args[1] == captured_tmppaths[0]
            rm_proc.wait.assert_awaited_once()
            return
        response = client.put(
            "/copy",
            json={"source": "/dir/src.txt", "destination": "/dir/dst.txt"},
            headers=req_headers_oidc_auth,
        )

    assert response.status_code == 200
    events = [
        json.loads(line) for line in response.text.splitlines() if line.strip()
    ]
    assert events[-1]["done"] is True
    assert expected_error in events[-1]["error"]
    if io_fail_stage == "post_mv_cksum_error":
        mock_gfrm.assert_not_called()
    elif io_fail_stage == "gfmv_kill_stuck":
        mv_proc.terminate.assert_called_once()
        mv_proc.kill.assert_called_once()
        mock_gfrm.assert_not_called()
    elif io_fail_stage == "mv_stderr_error":
        mv_proc.terminate.assert_called_once()
        assert call_events == ["mv_wait", f"gfrm:{captured_tmppaths[0]}"]
    else:
        mock_gfrm.assert_called_once()
        assert mock_gfrm.call_args.args[1] == captured_tmppaths[0]


# ID: API-ARCH-015
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mock_get_file_info",
    [{"/tmp/dir": (True, True, 0)}],
    indirect=True,
)
async def test_zip_export_stops_when_client_disconnects(
    mock_claims: Any,
    mock_get_file_info: Any,
) -> None:
    """Stop queueing entries when the client disconnects during POST /zip."""
    entry_line = b"-rw-r--r-- 1 u g 5 Dec 6 07:13:00 2026 a.txt\n"
    with (
        patch.object(
            gfarm_commands,
            "gfls",
            new=AsyncMock(return_value=_make_stream_proc(entry_line)),
        ),
        patch.object(
            gfarm_commands,
            "gfexport",
            new=AsyncMock(),
        ) as mock_gfexport,
        patch(
            "starlette.requests.Request.is_disconnected",
            new=AsyncMock(return_value=True),
        ),
    ):
        response = client.post(
            "/zip",
            data={"paths": "/tmp/dir"},
            headers=req_headers_oidc_auth,
        )

    assert response.status_code == 200
    mock_gfexport.assert_not_called()


# ID: API-AUTH-036
# New test: no existing test captures logger.error on Bearer parse error.
@pytest.mark.asyncio
async def test_set_env_invalid_bearer_does_not_log_token(monkeypatch: Any) -> None:
    from fastapi import HTTPException

    secret_token: str = "super-secret-bearer-token-value"
    logged: list[str] = []

    fake_request = MagicMock()
    fake_request.session = {}
    fake_request.client = MagicMock(host="127.0.0.1")

    monkeypatch.setattr(
        gfarm_http_gateway,
        "switch_auth_from_session",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "parse_authorization",
        AsyncMock(
            return_value=(gfarm_http_gateway.AUTHZ_TYPE_OAUTH, None, secret_token)
        ),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "get_user_from_access_token",
        MagicMock(side_effect=ValueError(f"bad token {secret_token}")),
    )
    fake_logger = MagicMock()
    fake_logger.error.side_effect = lambda msg: logged.append(str(msg))
    monkeypatch.setattr(gfarm_http_gateway, "logger", fake_logger)

    with pytest.raises(HTTPException) as exc_info:
        await gfarm_http_gateway.set_env(fake_request, f"Bearer {secret_token}")

    assert exc_info.value.status_code == 401
    assert len(logged) == 1
    assert secret_token not in logged[0]


# ID: API-LIST-014
# New test: existing tests omit diagnostic truncation on empty stderr failure.
@pytest.mark.asyncio
async def test_gfls_generator_limits_diagnostic_seen_lines_bytes(
    monkeypatch: Any,
) -> None:
    suffix = "あ" * 100
    hdr = "-rw-r--r-- 1 user1 g1 10 Jun 01 09:00:00 2024"
    lines_out: list[bytes] = [
        f"{hdr} file_{i:02d}_{suffix}\n".encode()
        for i in range(25)
    ]

    class _FakeStdout:
        def __init__(self, items: list[bytes]) -> None:
            self._items = iter(items)

        def __aiter__(self) -> Any:
            return self

        async def __anext__(self) -> bytes:
            try:
                return next(self._items)
            except StopIteration:
                raise StopAsyncIteration from None

    class _FakeStderr:
        async def readline(self) -> bytes:
            return b""

    fake_proc = MagicMock()
    fake_proc.stdout = _FakeStdout(lines_out)
    fake_proc.stderr = _FakeStderr()
    fake_proc.wait = AsyncMock(return_value=1)

    monkeypatch.setattr(gfarm_commands, "gfls", AsyncMock(return_value=fake_proc))

    entries: list[Any] = []
    with pytest.raises(RuntimeError) as exc_info:
        async for entry in gfarm_commands.gfls_generator(
            {}, "/dir", is_file=False, long_format=True, time_format="full"
        ):
            entries.append(entry)

    # Normal parsing yields all 25 Gfls_Entry objects with full names.
    assert len(entries) == 25
    for i, entry in enumerate(entries):
        assert isinstance(entry, gfarm_commands.Gfls_Entry)
        assert entry.name == f"file_{i:02d}_{suffix}"
    msg = str(exc_info.value)
    diag_lines = msg.splitlines()
    assert len(diag_lines) == 20
    assert "file_04_" not in msg
    assert "file_05_" in diag_lines[0]
    assert "file_24_" in diag_lines[-1]
    assert all(len(line.encode("utf-8")) <= 256 for line in diag_lines)


# ID: API-ARCH-016
# New test: verifies ZIP_QUEUE_MAXSIZE bounds queued entries under slow consumer.
@pytest.mark.asyncio
async def test_zip_export_queue_bounded_under_slow_consumer(
    mock_claims: Any,
    mock_get_file_info_not_file: Any,
    monkeypatch: Any,
) -> None:
    produced = 0
    consumed = 0
    max_in_flight = 0

    async def _slow_gfls_gen(*_a: Any, **_kw: Any) -> Any:
        nonlocal produced, max_in_flight
        for i in range(6):
            entry = gfarm_commands.Gfls_Entry(
                name=f"f{i}.txt",
                nlink=1,
                uname="u",
                gname="g",
                size=3,
                dirname=".",
                mtime_str="Dec 6 07:13:00 2026",
                mode_str="-rw-r--r--",
            )
            produced += 1
            max_in_flight = max(max_in_flight, produced - consumed)
            yield entry

    async def _slow_gfexport(_env: Any, _path: str) -> Any:
        nonlocal consumed
        await asyncio.sleep(0.01)
        consumed += 1
        proc = _make_stream_proc(b"abc")
        proc.stdout.read = AsyncMock(side_effect=[b"abc", b""])
        return (proc, ["gfexport"])

    monkeypatch.setattr(routes, "ZIP_QUEUE_MAXSIZE", 2)
    with (
        patch.object(gfarm_commands, "gfls_generator", side_effect=_slow_gfls_gen),
        patch.object(gfarm_commands, "gfexport", side_effect=_slow_gfexport),
    ):
        resp = client.post(
            "/zip",
            data={"paths": "/tmp/dir"},
            headers=req_headers_oidc_auth,
        )
        content = b"".join([chunk async for chunk in resp.aiter_bytes()])

    assert resp.status_code == 200
    # 1 in consumer + 2 in queue + 1 blocked at put() < 6 total entries.
    assert max_in_flight <= 4
    with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
        assert len(zf.namelist()) == 6


# ID: API-OIDC-016
# New test: verifies Redis refresh lock heartbeat extends TTL and aborts on loss.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extend_results", "post_seconds", "expect_saved"),
    [
        (["ok"], 0.12, True),
        (["lost"], 0.12, False),
        # A transient Redis error is retried while the lock is still valid.
        (["error", "ok"], 0.12, True),
        # Errors or a hung call lasting until the lock expires abort the refresh.
        (["error"], 2.0, False),
        (["hang"], 2.0, False),
    ],
)
async def test_use_refresh_token_extends_lock_and_aborts_on_loss(
    monkeypatch: Any,
    extend_results: list[str],
    post_seconds: float,
    expect_saved: bool,
) -> None:
    extend_calls: list[tuple[str, str]] = []
    saved_tokens: list[dict[str, Any]] = []
    released: list[tuple[str, str]] = []

    async def _slow_http_post(_url: str, _data: dict[str, Any]) -> Any:
        await asyncio.sleep(post_seconds)
        resp = Mock()
        resp.raise_for_status = Mock()
        resp.json = Mock(
            return_value={"access_token": "new-at", "refresh_token": "new-rt"}
        )
        return resp

    # Same contract as RedisClient.extend_lock().
    async def _fake_extend(
        key: str, val: str, ttl: int = 10, raise_on_error: bool = False
    ) -> bool:
        result = extend_results[min(len(extend_calls), len(extend_results) - 1)]
        extend_calls.append((key, val))
        if result == "hang":
            await asyncio.sleep(60)
        if result == "error":
            if raise_on_error:
                raise ConnectionError("redis unavailable")
            return False
        return result == "ok"

    async def _fake_release(token_id: str, val: str) -> None:
        released.append((token_id, val))

    async def _fake_set_token(_req: Any, tok: dict[str, Any]) -> None:
        saved_tokens.append(tok)

    fake_req = MagicMock()
    fake_req.session = {}
    monkeypatch.setattr(gfarm_http_gateway, "TOKEN_STORE", "database")
    monkeypatch.setattr(gfarm_http_gateway, "REDIS_LOCK_TTL", 0.15)
    monkeypatch.setattr(
        gfarm_http_gateway,
        "acquire_lock_db",
        AsyncMock(return_value="lock-owner-1"),
    )
    monkeypatch.setattr(
        gfarm_http_gateway,
        "get_rt_from_db",
        AsyncMock(return_value="old-rt"),
    )
    monkeypatch.setattr(
        gfarm_http_gateway.app.state,
        "redis",
        Mock(extend_lock=_fake_extend),
        raising=False,
    )
    monkeypatch.setattr(gfarm_http_gateway, "release_lock_db", _fake_release)
    monkeypatch.setattr(
        gfarm_http_gateway,
        "oidc_metadata",
        AsyncMock(return_value={"token_endpoint": "https://idp.example/token"}),
    )
    monkeypatch.setattr(gfarm_http_gateway, "http_post", _slow_http_post)
    monkeypatch.setattr(gfarm_http_gateway, "set_token", _fake_set_token)

    if expect_saved:
        tok = await gfarm_http_gateway.use_refresh_token(
            fake_req, {"token_id": "tid-1"}
        )
        assert tok == {"access_token": "new-at", "refresh_token": "new-rt"}
        assert len(saved_tokens) == 1
    else:
        with pytest.raises(gfarm_http_gateway.RedisLockError):
            await gfarm_http_gateway.use_refresh_token(
                fake_req, {"token_id": "tid-1"}
            )
        assert saved_tokens == []

    assert len(extend_calls) >= (2 if "error" in extend_results else 1)
    assert set(extend_calls) == {("tid-1", "lock-owner-1")}
    assert released == [("tid-1", "lock-owner-1")]

