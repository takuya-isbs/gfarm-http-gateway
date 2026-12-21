"""FastAPI HTTP route definitions for gfarm-http-gateway."""

import asyncio
import contextlib
import json
import mimetypes
import os
import random
import re
import string
import threading
import time
import urllib
import zipfile
from collections import deque
from collections.abc import AsyncGenerator, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pprint import pformat as pf
from typing import Annotated, Any, Literal, NoReturn

import anyio
import gfarm_commands as gf
import gfarm_http_gateway as gw
from fastapi import APIRouter, Form, Header, HTTPException, Query, Request, status
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from jose import jwt
from loguru import logger
from pydantic import BaseModel

router = APIRouter()
ZIP_QUEUE_MAXSIZE = 1000


@router.get("/", response_class=HTMLResponse)
async def index(request: Request,
                error: str = "",
                code: str | None = None) -> Any:
    if code:
        return await gw.oidc_auth_common(request)

    request.session.pop("error", None)

    return HTMLResponse(content=gw.render_index_html())


@router.get("/debug", response_class=HTMLResponse)
async def debug_page(request: Request,
                     error: str = "",
                     code: str | None = None) -> Any:
    if not gw.GFARM_HTTP_DEBUG:
        raise HTTPException(status_code=404, detail="Not Found")
    login_ok, access_token, sasl_username, error = await gw.login_check(request)

    if error != "":
        request.session["error"] = error

    csrf_token = gw.gen_csrf(request)
    pat = ""
    logout_url_base = str(request.url_for("logout"))
    logout_url = logout_url_base + "?state=" + csrf_token
    logout_url_with_oidc = ""
    provider_id = request.session.get(
        gw.OIDC_PROVIDER_SESSION_KEY, gw.DEFAULT_OIDC_PROVIDER_ID
    )
    provider_cfg = gw._get_oidc_provider_config(provider_id)
    logout_url_oidc_only = (
        await gw.oidc_logout_url()
        if provider_cfg.id == gw.DEFAULT_OIDC_PROVIDER_ID
        else await gw.oidc_logout_url(provider_cfg.id)
    )
    exp = -1
    current_time = int(time.time())
    if login_ok and access_token:
        pat = gw.parse_access_token(access_token)
        # NOTE: post_logout_redirect_uri for Keycloak 19 or later
        logout_url_with_oidc = logout_url_oidc_only + "?client_id=" \
            + provider_cfg.client_id + "&post_logout_redirect_uri=" \
            + logout_url + "&state=" + csrf_token
        claims = jwt.get_unverified_claims(access_token)
        exp = claims.get("exp")
    return gw.template_response(request, "debug.html",
                             {"error": error,
                              "csrf_token": csrf_token,
                              "login_ok": login_ok,
                              "access_token": access_token,
                              "parsed_at": pat,
                              "sasl_username": sasl_username,
                              "logout_url": logout_url,
                              "logout_url_with_oidc": logout_url_with_oidc,
                              "logout_url_oidc_only": logout_url_oidc_only,
                              "current_time": current_time,
                              "exp": exp})


@router.get("/user_info")
async def user_info(request: Request,
                    authorization: str | None = Header(default=None)) -> Any:
    access_token: str | None = None
    try:
        access_token = await gw.get_access_token(request)
    except Exception as e:
        logger.error(f"login error: {str(e)}")
        request.session["error"] = "Failed to get access_token"
    user = None
    if access_token:
        user = gw.get_user_from_access_token(access_token, request)
    else:
        user_passwd = gw.get_user_passwd(request)
        if user_passwd:
            user, _ = user_passwd
    if user or authorization:
        try:
            env = await gw.set_env(request, authorization)
            username = await gf.get_username(env, raise_on_error=True)
            if username:
                name, _, home_directory, _ = await gf.gfuser_info(env, username)
                return JSONResponse(content={"username": name,
                                             "loginname": user,
                                             "home_directory": home_directory,
                                             "csrf_token": gw.ensure_csrf(request),
                                             "stateless_mode": gw.STATELESS_MODE})
            else:
                raise RuntimeError("user not found")
        except gf.AuthenticationError as e:
            logger.error(f"login error: {str(e)}")
            request.session["error"] = "Authentication failed"
        except Exception as e:
            logger.error(f"login error: {str(e)}")
            request.session["error"] = "Failed to connect to Gfarm"
    elif gw.ALLOW_ANONYMOUS:
        name = gw.ANONYMOUS_USERNAME
        try:
            env = await gw.set_env(request, authorization)
            username = await gf.get_username(env)
            if username:
                _, _, home_directory, _ = await gf.gfuser_info(env, username)
            else:
                raise
        except Exception:
            home_directory = "/"
        return JSONResponse(content={"username": name,
                                     "loginname": user,
                                     "home_directory": home_directory,
                                     "csrf_token": gw.ensure_csrf(request),
                                     "stateless_mode": gw.STATELESS_MODE})

    raise HTTPException(status_code=401, detail="Failed to get user info")


@router.get("/csrf_token")
async def csrf_token(request: Request) -> JSONResponse:
    """Return the current session CSRF token (generating one if needed)."""
    return JSONResponse(content={"csrf_token": gw.ensure_csrf(request)})


@router.get("/login")
async def login_page(request: Request,
                     redirect: str | None = None) -> Any:
    csrf_token = gw.gen_csrf(request)
    error = request.session.get("error", "")
    request.session.pop("error", None)
    request.session["next_url"] = redirect
    return gw.template_response(
        request,
        "login.html",
        {
            "error": error,
            "csrf_token": csrf_token,
            "oidc_providers": gw.OIDC_PROVIDERS,
            "login_type": gw.LOGIN_TYPE,
            "app_name": gw.UI_CONFIG.name,
            "app_short_name": gw.UI_CONFIG.short_name,
            "app_description": gw.UI_CONFIG.description,
            "login_title": gw.UI_CONFIG.login_title,
            "login_logo_url": gw.resolve_ui_asset_url("login-logo"),
            "favicon_url": gw.resolve_ui_asset_url("favicon"),
            "apple_touch_icon_url": gw.resolve_ui_asset_url(
                "apple-touch-icon"
            ),
        },
    )


@router.get("/login_oidc")
async def login_oidc(request: Request,
                     username: str | None = Query(None),
                     provider: Annotated[str | None, Query()] = None) -> Any:
    """
    start OIDC login
    """
    if gw.LOGIN_TYPE != "oidc":
        raise HTTPException(status_code=403, detail="OIDC login is disabled")
    if provider:
        if provider not in gw.OIDC_PROVIDERS_BY_ID:
            raise HTTPException(
                status_code=400, detail=f"Unknown OIDC provider: {provider}"
            )
        selected = gw.OIDC_PROVIDERS_BY_ID[provider]
        request.session[gw.OIDC_PROVIDER_SESSION_KEY] = selected.id
    else:
        selected = gw.get_default_oidc_provider()
        request.session.pop(gw.OIDC_PROVIDER_SESSION_KEY, None)

    if not selected.allow_gfarm_username:
        request.session.pop(gw.GFARM_USERNAME_SESSION_KEY, None)
    elif username is not None:
        username = username.strip()
        if not username:
            request.session.pop(gw.GFARM_USERNAME_SESSION_KEY, None)
        elif (
            selected.allowed_gfarm_usernames
            and username not in selected.allowed_gfarm_usernames
        ):
            raise HTTPException(
                status_code=400, detail=f"Invalid Gfarm username: {username}"
            )
        else:
            request.session[gw.GFARM_USERNAME_SESSION_KEY] = username
    override_uri = (
        gw.OIDC_OVERRIDE_REDIRECT_URI
        if selected.id == gw.DEFAULT_OIDC_PROVIDER_ID
        else selected.override_redirect_uri
    )
    redirect_page = (
        gw.OIDC_REDIRECT_URI_PAGE
        if selected.id == gw.DEFAULT_OIDC_PROVIDER_ID
        else selected.redirect_uri_page
    )
    if override_uri:
        redirect_uri = override_uri
    else:
        redirect_uri = str(request.url_for(redirect_page))
    try:
        return await gw._get_oauth_client(selected.id).authorize_redirect(
            request, redirect_uri
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/auth")
async def auth(request: Request,
               code: str | None = None) -> Any:
    """
    get OIDC authorization code
    """
    return await gw.oidc_auth_common(request)


def _clear_logout_session(request: Request) -> None:
    gw.delete_token(request)
    gw.delete_user_passwd(request)
    request.session.pop(gw.GFARM_USERNAME_SESSION_KEY, None)
    request.session.pop(gw.OIDC_PROVIDER_SESSION_KEY, None)
    request.session.pop("error", None)
    request.session.pop("csrf", None)


@router.get("/logout")
async def logout(request: Request,
                 state: str | None = Query(None, description="CSRF token")) -> Any:
    if (
        gw.get_user_passwd(request) is not None
        or request.session.get("token") is not None
    ):
        gw.check_csrf(request, state)
    _clear_logout_session(request)
    url = request.url_for("login_page")
    return RedirectResponse(url=url)


@router.post("/logout")
async def logout_post(request: Request,
                      x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token=x_csrf_token)
    _clear_logout_session(request)
    return JSONResponse(content={"status": "ok"})


class AccessToken(BaseModel):
    access_token: str

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "access_token": "abcdefg",
                }
            ]
        }
    }


@router.get("/access_token")
async def access_token(request: Request,
                       x_csrf_token: str | None = Header(default=None)
                       ) -> AccessToken:
    gw.check_csrf(request, x_csrf_token)
    access_token = await gw.get_access_token(request)
    if not access_token:
        raise HTTPException(
            status_code=401,
            detail="Not logged in"
        )
    return AccessToken.parse_obj({"access_token": access_token})


@router.post("/login_passwd")
async def login_passwd(request: Request,
                       username: str = Form(),
                       password: str = Form(),
                       csrf_token: str | None = Form(None)) -> Any:
    if gw.LOGIN_TYPE != "password":
        raise HTTPException(status_code=403, detail="Password login is disabled")
    gw.check_csrf(request, csrf_token)
    gw.delete_token(request)
    gw.set_user_passwd(request, username, password)
    env = await gw.set_env(request, None)
    p = await gf.gfwhoami(env)
    url = await gw.get_next_url(request, env)
    try:
        await gfarm_command_standard_response(env, p, "gfwhoami")
        # OK
        gw.log_login(request, username, "password")
    except Exception as e:
        gw.delete_user_passwd(request)
        err = str(e)
        request.session["error"] = err
        gw.log_login_error(request, username, "password", err)
    return RedirectResponse(url=url, status_code=303)


#############################################################################
def get_content_type(filename: str) -> Any:
    mime_type, _ = mimetypes.guess_type(filename)
    return mime_type or 'application/octet-stream'


def fullpath(path: str) -> Any:
    validate_gfarm_path(path)
    if path.startswith(".gfarm/"):
        return f"{gw.GFARM_PREFIX}://{path[len('.gfarm/'):]}"
    if path.startswith(gw.GFARM_PREFIX + ":"):
        return path
    return "/" + path


def gfarm_http_error(
    command: Any, code: Any, message: Any, stdout: Any, elist: Any
) -> Any:
    detail = {
        "command": command,
        "message": message,
        "stdout": stdout,
        "stderr": elist,
    }
    return HTTPException(
        status_code=code,
        detail=detail,
    )


EXC_TO_STATUS = {
    FileNotFoundError: status.HTTP_404_NOT_FOUND,
    PermissionError: status.HTTP_403_FORBIDDEN,
    ConnectionRefusedError: status.HTTP_403_FORBIDDEN,
    RuntimeError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    gf.AuthenticationError: status.HTTP_401_UNAUTHORIZED
}

# Disallow NUL (\x00: C/POSIX path terminator) and CR/LF (\r, \n: HTTP/CRLF injection,
# NDJSON corruption, and Starlette PathConvertor 404).
# Keep in sync with CONTROL_CHARS_RE in server/frontend/app/react-app/src/utils/func.js.
CONTROL_CHARS_RE = re.compile(r"[\x00\r\n]")


def validate_gfarm_path(path: str) -> str:
    if CONTROL_CHARS_RE.search(path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Control characters are not allowed in path",
        )
    return path


def raise_gfarm_http_error(
    command: Any, err: Exception, stdout: Any = "", elist: Any = None
) -> NoReturn:
    if elist is None:
        elist = []
    # Select HTTP code depending on exception class (undefined is 500)
    code = next(
        (code for exc, code in EXC_TO_STATUS.items() if isinstance(err, exc)),
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
    stderr = getattr(err, "stderr", [])
    stderr = stderr if isinstance(stderr, list) else [stderr]
    error_list = stderr if len(stderr) > 0 else elist
    message = f"{str(err)}"
    raise gfarm_http_error(command, code, message, stdout, error_list)


async def gfarm_command_standard_response(env: Any, proc: Any, command: Any) -> Any:
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    elist: list[str] = []
    stderr_task = asyncio.create_task(gf.log_stderr(command, proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        try:
            last_e = gf.last_emsg(elist)
            logger.opt(depth=1).debug(
                f"{ipaddr}:0 user={user}, cmd={command}, return={return_code},"
                f" last_emsg={last_e}")
            raise gf.classify_gfarm_error(elist)
        except Exception as err:
            raise_gfarm_http_error(command, err, stdout, elist)
    if gw.DEBUG:
        if gf.is_utf8(stdout):
            out = stdout.strip()
        else:
            out = "(binary data)"
        logger.opt(depth=1).debug(
            f"{ipaddr}:0 user={user}, cmd={command}, stdout={out}")
    return PlainTextResponse(content=stdout)


@router.get("/conf/me")
async def whoami(request: Request,
                 authorization: str | None = Header(default=None)) -> Any:
    opname = "gfwhoami"
    apiname = "/conf/me"
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname, None)
    p = await gf.gfwhoami(env)
    return await gfarm_command_standard_response(env, p, opname)


@router.get(
    "/dir/{gfarm_path:path}",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "application/x-ndjson": {
                    "schema": {"type": "string"},
                },
                "text/plain": {
                    "schema": {"type": "string"},
                },
            },
        },
    },
)
async def dir_list(gfarm_path: str,
                   request: Request,
                   show_hidden: bool = False,
                   effperm: bool = False,
                   recursive: bool = False,
                   long_format: bool = True,  # noqa: E741
                   time_format: Literal['full', 'short'] = 'full',
                   output_format: Literal['json', 'plain'] = 'json',
                   ign_err: bool = False,
                   authorization: str | None = Header(default=None)) -> Any:
    opname = "gfls"
    apiname = "/dir"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    try:
        info = await gf.get_file_info(env, gfarm_path)
    except Exception as err:
        raise_gfarm_http_error(opname, err)

    output_data: list[Any] = []

    async def list_generator() -> Any:
        try:
            async for entry in gf.gfls_generator(
                    env, gfarm_path, info.is_file,
                    show_hidden=show_hidden,
                    recursive=recursive,
                    long_format=long_format,
                    time_format=time_format,
                    effperm=effperm,
                    ign_err=ign_err):
                if isinstance(entry, gf.Gfls_Entry):
                    if output_format == 'json':
                        # output_data.append(entry.json_dump())
                        # print(entry.json_dump())
                        yield json.dumps(entry.json_dump()) + "\n"
                    else:
                        # output_data.append(entry.line_dump())
                        yield entry.line_dump() + "\n"
                else:
                    if output_format == 'json':
                        yield json.dumps({"name": entry}) + "\n"
                    else:
                        yield entry + "\n"
        except RuntimeError as e:
            err = gf.classify_gfarm_error([str(e)])
            message = f"Failed to execute gfls: path={gfarm_path} : {str(e)}"
            if isinstance(err, PermissionError):
                err_code = status.HTTP_403_FORBIDDEN
            else:
                err_code = status.HTTP_500_INTERNAL_SERVER_ERROR
            if output_format == 'json':
                yield json.dumps(
                    {"error": message, "err_code": err_code}) + "\n"
            else:
                yield message + "\n"
            logger.error(
                f"{ipaddr}:0 user={user}, cmd={opname}, {message}")
            # raise gfarm_http_error(opname, code, message, str(e), elist)

    logger.debug(f"{ipaddr}:0 user={user}, cmd={opname}, stdout={output_data}")
    if output_format == 'json':
        return StreamingResponse(content=list_generator(),
                                 media_type='application/x-ndjson')
        # return JSONResponse(content=output_data)

    return StreamingResponse(content=list_generator(),
                             media_type='text/plain')
    # return PlainTextResponse(content="\n".join(output_data))


@router.get("/symlink/{gfarm_path:path}")
async def get_symlink(gfarm_path: str,
                      request: Request,
                      get_fullpath: bool = False,
                      authorization: str | None = Header(default=None)) -> Any:
    apiname = "/symlink"
    opname = "gfstat"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    elist: list[str] = []
    try:
        gf.log_operation(env, request.method, apiname, opname, gfarm_path)
        metadata = True
        proc = await gf.gfstat(env, gfarm_path, metadata, False)

        stdout = await gf.read_proc_output(opname, proc, elist)
        if stdout is None:
            raise gf.classify_gfarm_error(elist)
        st = gf.parse_gfstat(stdout)
        logger.debug("Stat=\n" + pf(st.model_dump()))
        if st.Filetype == "regular file" and not get_fullpath:
            return JSONResponse(content={
                "name": gfarm_path,
                "path": gfarm_path,
                "is_file": True,
                "is_dir": False,
                "is_sym": True
            })

        opname = "gfls"
        gf.log_operation(env, request.method, apiname, opname, gfarm_path)

        lastentry = await gf.get_lsinfo(
            env, gfarm_path, 0, gw.RECURSIVE_MAX_DEPTH
        )
        logger.debug(f"{ipaddr}:0 user={user}, cmd={opname}," +
                     f"stdout={lastentry.json_dump()}")
        return JSONResponse(content=lastentry.json_dump())
    except Exception as e:
        raise raise_gfarm_http_error(opname, e, elist=elist) from e


class FileOperation(BaseModel):
    source: str
    destination: str

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "source": "/tmp/testfile1",
                    "destination": "/tmp/testfile2",
                }
            ]
        }
    }


@router.post("/symlink")
async def symlink_create(
        symlink_data: FileOperation,
        request: Request,
        symlink: bool = True,
        authorization: str | None = Header(default=None),
        x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token=x_csrf_token)
    opname = "gfln"
    apiname = "/symlink"
    gfarm_path = validate_gfarm_path(symlink_data.source)
    symlink_path = validate_gfarm_path(symlink_data.destination)
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    proc = await gf.gfln(env, gfarm_path, symlink_path, symlink)
    return await gfarm_command_standard_response(env, proc, opname)


@router.put("/dir/{gfarm_path:path}")
async def dir_create(gfarm_path: str,
                     request: Request,
                     p: bool = False,
                     authorization: str | None = Header(default=None),
                     x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    opname = "gfmkdir"
    apiname = "/dir"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    proc = await gf.gfmkdir(env, gfarm_path, p)
    return await gfarm_command_standard_response(env, proc, opname)


@router.delete("/dir/{gfarm_path:path}")
async def dir_remove(gfarm_path: str,
                     request: Request,
                     authorization: str | None = Header(default=None),
                     x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    opname = "gfrmdir"
    apiname = "/dir"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    p = await gf.gfrmdir(env, gfarm_path)
    return await gfarm_command_standard_response(env, p, opname)


# BUFSIZE = 1
# BUFSIZE = 65536
BUFSIZE = 1024 * 1024
ZIP_BUFSIZE = 1024 * 1024


def _format_content_disposition(filename: str) -> str:
    ascii_fallback = (
        filename.encode("ascii", "ignore")
        .decode()
        .replace("\\", "\\\\")
        .replace('"', '\\"')
    )
    encoded = urllib.parse.quote(filename, encoding="utf-8")
    # RFC 5987,8187
    return (
        f'attachment; filename="{ascii_fallback}"; '
        f"filename*=UTF-8''{encoded}"
    )


def _build_file_response_headers(
    gfarm_path: str, size: int, action: str
) -> tuple[str, dict[str, str]]:
    ct = get_content_type(gfarm_path)
    headers = {"content-length": str(size)}
    if action == "download":
        filename = os.path.basename(gfarm_path).strip()
        headers.update(
            {"content-disposition": _format_content_disposition(filename)}
        )
    return ct, headers


@router.get(
    "/file/{gfarm_path:path}",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "*/*": {
                    "schema": {"type": "string", "format": "binary"},
                },
            },
        },
    },
)
async def file_export(gfarm_path: str,
                      request: Request,
                      action: str = 'view',
                      authorization: str | None = Header(default=None)) -> Any:
    opname = "gfexport"
    apiname = "/file"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    try:
        info = await gf.get_file_info(env, gfarm_path)
    except Exception as err:
        raise_gfarm_http_error(opname, err)
    if not info.is_file:
        code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        message = "The requested URL does not represent a file."
        stdout = ""
        elist: list[str] = []
        raise gfarm_http_error(opname, code, message, stdout, elist)

    if int(info.size) <= 0:
        ct, headers = _build_file_response_headers(gfarm_path, 0, action)
        return Response(content=b"", status_code=200, media_type=ct, headers=headers)

    env = await gw.set_env(request, authorization)  # may refresh
    if gw.ASYNC_GFEXPORT:
        p, args = await gf.gfexport(env, gfarm_path)
        elist = []
        stderr_task = asyncio.create_task(gf.log_stderr(opname, p, elist))
    else:
        # stderr is not supported
        p, args = gf.sync_gfexport(env, gfarm_path)

    # size > 0
    if gw.ASYNC_GFEXPORT:
        first_byte = await p.stdout.read(1)
    else:
        first_byte = p.stdout.read(1)
    if not first_byte:
        if gw.ASYNC_GFEXPORT:
            await stderr_task
        if not await gf.can_access(env, gfarm_path, "r"):
            code = status.HTTP_403_FORBIDDEN
            message = f"Cannot read: path={gfarm_path}"
        else:
            code = status.HTTP_500_INTERNAL_SERVER_ERROR
            message = f"Failed to execute: gfexport {' '.join(args)}"
        stdout = ""
        raise gfarm_http_error(opname, code, message, stdout, elist)

    async def generate() -> Any:
        yield first_byte

        while True:
            if gw.ASYNC_GFEXPORT:
                d = await p.stdout.read(BUFSIZE)
            else:
                d = p.stdout.read(BUFSIZE)
            if not d:
                break
            yield d
        if gw.ASYNC_GFEXPORT:
            await stderr_task
            return_code = await p.wait()
        else:
            return_code = p.wait()
        if return_code != 0:
            # network error? disk error?
            logger.warning(
                f"{ipaddr}:0 user={user}, cmd={opname}, path={gfarm_path},"
                f" return={return_code}, stderr={str(elist)}")

    ct, headers = _build_file_response_headers(gfarm_path, int(info.size), action)
    return StreamingResponse(content=generate(),
                             media_type=ct,
                             headers=headers,
                             )


class ZipStreamWriter:
    """
    Stream-like writer for ZipFile that supports async chunk consumption.
    """
    def __init__(self, chunk_size: int = ZIP_BUFSIZE,
                 loop: asyncio.AbstractEventLoop | None = None,
                 flush_immediately: bool = False) -> None:
        self._buffer: deque[bytes] = deque()  # A queue for storing byte chunks
        self._closed = False
        self._chunk_size = chunk_size
        self._current_chunk = bytearray()
        self._condition = asyncio.Condition()
        self._lock = threading.Lock()
        self._loop = loop or asyncio.get_running_loop()
        self._flush_immediately = flush_immediately

    def write(self, data: bytes) -> int:
        if self._closed:
            raise ValueError("I/O operation on closed file.")
        self._current_chunk.extend(data)
        appended = False
        with self._lock:
            while len(self._current_chunk) >= self._chunk_size:
                self._buffer.append(
                    bytes(self._current_chunk[:self._chunk_size]))
                del self._current_chunk[:self._chunk_size]
                appended = True
            if self._flush_immediately and self._current_chunk:
                self._buffer.append(bytes(self._current_chunk))
                self._current_chunk.clear()
                appended = True
        if appended:
            self._notify()

        return len(data)

    def _notify(self) -> None:
        async def notify() -> None:
            async with self._condition:
                self._condition.notify_all()
        asyncio.run_coroutine_threadsafe(notify(), self._loop)

    async def get_chunks(self) -> AsyncGenerator[bytes, None]:
        while not self._closed or self._buffer:
            async with self._condition:
                if not self._buffer:
                    await self._condition.wait()
                with self._lock:
                    while self._buffer:
                        yield self._buffer.popleft()
        # Flush remaining data on exit
        if self._current_chunk:
            with self._lock:
                data = bytes(self._current_chunk)
                self._current_chunk.clear()
                yield data

    def close(self) -> None:
        self._closed = True
        self._notify()

    def flush(self) -> None:
        pass


@router.post("/zip")
async def zip_export(request: Request,
                     paths: list[str] = Form(...),
                     csrf_token: str | None = Form(default=None),
                     authorization: str | None = Header(default=None),
                     x_csrf_token: str | None = Header(default=None)) -> Any:
    if gw.STATELESS_MODE:
        raise HTTPException(
            status_code=403,
            detail="POST /zip is disabled in stateless mode",
        )
    gw.check_csrf(request, x_csrf_token=x_csrf_token or csrf_token)
    opname = "gfexport"
    apiname = "/zip"
    paths = [validate_gfarm_path(p) for p in paths]
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, paths)
    filedatas = []
    for filepath in paths:
        try:
            env = await gw.set_env(request, authorization)
            info = await gf.get_file_info(env, filepath)
        except Exception as err:
            raise_gfarm_http_error(opname, err)
        filedatas.append((filepath, info.is_file))

    async def add_entry_to_zip(zipf: zipfile.ZipFile, entry: gf.Gfls_Entry,
                               loop: Any, executor: Any) -> None:
        rel_path = os.path.join(entry.dirname, entry.name or "")
        rel_path = os.path.normpath(rel_path)
        logger.debug(f"{rel_path}: zipping")

        zipinfo = zipfile.ZipInfo(filename=rel_path)
        zipinfo.date_time = time.localtime(entry.mtime)[:6]
        zipinfo.compress_type = zipfile.ZIP_DEFLATED
        zipinfo.external_attr = ((entry.mode or 0) & 0xFFFF) << 16

        if entry.is_sym:
            zipinfo.create_system = 3  # Unix
            zipinfo.external_attr |= 0xA000 << 16  # symlink bit
            await loop.run_in_executor(
                executor,
                lambda: zipf.writestr(zipinfo, (entry.linkname or "").encode()))
        elif entry.is_dir:
            zipinfo.external_attr |= 0x4000 << 16  # directory bit
            if not rel_path.endswith('/'):
                zipinfo.filename += '/'
            await loop.run_in_executor(
                executor, lambda: zipf.writestr(zipinfo, b''))
        else:
            proc = None
            stderr_task = None
            dest = None
            try:
                env_e = await gw.set_env(request, authorization)
                proc, _ = await gf.gfexport(env_e, entry.path)
                elist: list[str] = []
                stderr_task = asyncio.create_task(
                    gf.log_stderr(opname, proc, elist))

                dest = await loop.run_in_executor(
                    executor, lambda: zipf.open(zipinfo, 'w'))
                if dest:
                    while True:
                        # Async read from subprocess without blocking the loop
                        chunk = await asyncio.wait_for(
                            proc.stdout.read(BUFSIZE), timeout=180)
                        if not chunk:
                            break
                        # Blocking compression/write -> thread
                        await loop.run_in_executor(executor, dest.write, chunk)
                    await loop.run_in_executor(executor, dest.close)
                dest = None
                logger.debug(f"{rel_path}: done")
                await stderr_task
                return_code = await proc.wait()
                if return_code != 0:
                    raise gf.classify_gfarm_error(elist)
            except Exception as e:
                message = f"zip create error: path={entry.path}: {str(e)}"
                logger.error(
                    f"{ipaddr}:0 user={user}, cmd={opname}, "
                    f" message={message}")
                raise
            finally:
                # stop the process if still alive
                if proc and proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                # stop stderr task
                if stderr_task:
                    stderr_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await stderr_task
                # close entry handle if left open
                if dest:
                    with contextlib.suppress(Exception):
                        await loop.run_in_executor(executor, dest.close)
                # wait for process to collect (avoid zombies)
                if proc and proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError,
                                             ChildProcessError):
                        await proc.wait()
                logger.debug("zip_export: add_entry_to_zip close")

    async def create_zip(zip_writer: Any) -> None:
        # ZipFile is NOT thread-safe; restrict writes to a single thread
        executor = getattr(request.app.state,
                           "zip_executor",
                           ThreadPoolExecutor(max_workers=1))
        loop = asyncio.get_running_loop()

        # Pipeline: gfls -> (Queue) -> add_entry_to_zip
        gfls_queue: asyncio.Queue[gf.Gfls_Entry | None] = asyncio.Queue(
            maxsize=ZIP_QUEUE_MAXSIZE)

        stop_evt = asyncio.Event()
        build_error: BaseException | None = None

        async def producer() -> None:
            """
            Traverse filedatas and push entries produced
            by gfls_generator to the queue.
            """
            nonlocal build_error
            try:
                for filepath, is_file in filedatas:
                    parent = os.path.dirname(filepath)
                    env_p = await gw.set_env(request, authorization)
                    async for entry in gf.gfls_generator(
                            env_p, filepath, is_file, recursive=True):
                        if await request.is_disconnected():
                            stop_evt.set()
                        if stop_evt.is_set():
                            raise asyncio.CancelledError
                        if not isinstance(entry, gf.Gfls_Entry):
                            continue
                        if entry.name in (".", ".."):
                            continue
                        dirname = entry.dirname
                        if dirname.startswith(parent):
                            dirname = dirname.replace(parent, "", 1)
                        if dirname.startswith("/"):
                            dirname = dirname[1:]
                        entry.dirname = os.path.normpath(dirname)
                        put_task = asyncio.create_task(gfls_queue.put(entry))
                        stop_task = asyncio.create_task(stop_evt.wait())
                        done, pending = await asyncio.wait(
                            {put_task, stop_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for t in pending:
                            t.cancel()
                        if stop_evt.is_set() or stop_task in done:
                            raise asyncio.CancelledError
                        logger.debug(f"add {entry.name} to "
                                     f"gfls_queue {gfls_queue.qsize()}")
            except asyncio.CancelledError:
                stop_evt.set()
            except Exception as e:
                if build_error is None:
                    build_error = e
                stop_evt.set()
                logger.exception("zip build failed")
            finally:
                # Signal completion without blocking if consumer stops early.
                if not stop_evt.is_set():
                    put_task = asyncio.create_task(gfls_queue.put(None))
                    stop_task = asyncio.create_task(stop_evt.wait())
                    _, pending = await asyncio.wait(
                        {put_task, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for t in pending:
                        t.cancel()
                if stop_evt.is_set():
                    with contextlib.suppress(asyncio.QueueFull):
                        gfls_queue.put_nowait(None)
                logger.debug("zip_export: producer close")

        async def consumer() -> None:
            """
            Pop entries from the queue and write them into the Zip.
            """
            nonlocal build_error
            zf: zipfile.ZipFile | None = None
            try:
                zf = await loop.run_in_executor(
                    executor,
                    lambda: zipfile.ZipFile(zip_writer, "w",
                                            compression=zipfile.ZIP_DEFLATED)
                )
                while True:
                    if await request.is_disconnected():
                        stop_evt.set()
                    if stop_evt.is_set():
                        raise asyncio.CancelledError
                    item = await gfls_queue.get()
                    if item is None:
                        gfls_queue.task_done()
                        break
                    try:
                        await add_entry_to_zip(zf, item, loop, executor)
                    finally:
                        gfls_queue.task_done()
            except asyncio.CancelledError:
                stop_evt.set()
            except Exception as e:
                if build_error is None:
                    build_error = e
                stop_evt.set()
                logger.exception("zip build failed")
            finally:
                if zf is not None:
                    if build_error is None and not stop_evt.is_set():
                        try:
                            await loop.run_in_executor(executor, zf.close)
                        except Exception as e:
                            if build_error is None:
                                build_error = e
                            stop_evt.set()
                            logger.exception("zip close failed")
                    else:
                        zf.fp = None
                with contextlib.suppress(Exception):
                    zip_writer.close()
                logger.debug("zip_export: comsumer close")

        try:
            # Run producer and consumer concurrently
            prod_task = asyncio.create_task(producer())
            cons_task = asyncio.create_task(consumer())
            await asyncio.wait({prod_task, cons_task})
        except Exception:
            stop_evt.set()
            logger.debug("zip_export: create_zip close1")
        finally:
            logger.debug("zip_export: create_zip close")
        if build_error is not None:
            raise build_error

    async def generate() -> Any:
        zip_writer = ZipStreamWriter(loop=asyncio.get_running_loop(),
                                     flush_immediately=True)
        task = asyncio.create_task(create_zip(zip_writer))
        try:
            async for chunk in zip_writer.get_chunks():
                logger.debug("zip: generate(): yield")
                yield chunk
            await task
        except asyncio.CancelledError:
            logger.info(
                f"{ipaddr}:0 user={user}, cmd={opname}, "
                "zip export cancelled: client disconnected")
        except Exception:
            logger.exception(
                f"{ipaddr}:0 user={user}, cmd={opname},"
                " zip export failed")
            raise
        finally:
            with contextlib.suppress(Exception):
                await task
            logger.debug("zip_export done")

    date_str = datetime.now().strftime('%Y%m%d-%H%M%S')
    target_dir = filedatas[0][0].rstrip("/")
    base_folder_name = os.path.basename(target_dir) or "download"
    zipname = f"{base_folder_name}_{date_str}.zip"
    headers = {"Content-Disposition": _format_content_disposition(zipname)}
    return StreamingResponse(
        content=generate(),
        media_type="application/zip",
        headers=headers)


@router.put(
    "/file/{gfarm_path:path}",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
async def file_import(gfarm_path: str,
                      request: Request,
                      x_file_timestamp:
                      str | None = Header(default=None),
                      authorization: str | None = Header(default=None),
                      x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    # TODO overwrite=1, default 0
    opname = "gfreg"
    apiname = "/file"
    gfarm_path = fullpath(gfarm_path)
    filename = os.path.basename(gfarm_path)
    dirname = os.path.dirname(gfarm_path)
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)

    # NOTE: MAXNAMLEN == 255
    filename_prefix = filename[:128]

    choices = string.ascii_letters + string.digits
    randstr = ''.join(random.choices(choices, k=8))
    tmpname = "gfarm-http.upload." + filename_prefix + "." + randstr
    tmppath = os.path.join(dirname, tmpname)

    p, args = await gf.gfreg(env, tmppath, x_file_timestamp)
    elist: list[str] = []
    stderr_task = asyncio.create_task(gf.log_stderr(opname, p, elist))
    error = None
    try:
        async for chunk in request.stream():
            p.stdin.write(chunk)
            await p.stdin.drain()  # speedup
    except Exception as e:
        logger.exception(f"{ipaddr}:0 user={user}, cmd={opname},"
                         f" path={tmppath}")
        error = e

    p.stdin.close()
    await stderr_task
    return_code = await p.wait()
    logger.debug(f"{ipaddr}:0 user={user}, cmd={opname}, path={tmppath},"
                 f" return={return_code}")

    if return_code == 0 and error is None:
        env = await gw.set_env(request, authorization)  # may refresh
        gfmv_cmd = "gfmv"
        p2 = await gf.gfmv(env, tmppath, gfarm_path)
        stderr_task2 = asyncio.create_task(gf.log_stderr(gfmv_cmd, p2, elist))
        await stderr_task2
        return_code = await p2.wait()
        logger.debug(f"{ipaddr}:0 user={user}, cmd={gfmv_cmd}, src={tmppath},"
                     f" dest={gfarm_path}, return={return_code}")
        if return_code == 0:
            return Response(status_code=200)

    # error case
    env = await gw.set_env(request, authorization)  # may refresh
    p3 = await gf.gfrm(env, tmppath, force=True)
    gfrm_cmd = "gfrm"
    stderr_task3 = asyncio.create_task(gf.log_stderr(gfrm_cmd, p3, elist))
    await stderr_task3
    # ignore error
    return_code = await p3.wait()
    logger.debug(f"{ipaddr}:0 user={user}, cmd={gfrm_cmd}, path={tmppath},"
                 f" return={return_code}")

    code = status.HTTP_500_INTERNAL_SERVER_ERROR
    if error:
        message = f"I/O error({str(error)}): path={gfarm_path}"
    else:
        message = f"Failed to execute: gfreg {' '.join(args)}"
    stdout = ""
    raise gfarm_http_error(opname, code, message, stdout, elist)


@router.delete("/file/{gfarm_path:path}")
async def file_remove(gfarm_path: str,
                      request: Request,
                      force: bool = False,
                      recursive: bool = False,
                      authorization: str | None = Header(default=None),
                      x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    opname = "gfrm"
    apiname = "/file"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    p = await gf.gfrm(env, gfarm_path, force, recursive)
    return await gfarm_command_standard_response(env, p, opname)


@router.put("/copy")
async def file_copy(copy_data: FileOperation,
                    request: Request,
                    authorization: str | None = Header(default=None),
                    x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token=x_csrf_token)
    opname = "gfexport"
    apiname = "/copy"
    gfarm_path = validate_gfarm_path(copy_data.source)
    dest_path = validate_gfarm_path(copy_data.destination)
    dest_dir = os.path.dirname(dest_path)
    dest_filename = os.path.basename(dest_path)

    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    elist: list[str] = []

    gf.log_operation(env, request.method, apiname, opname, gfarm_path)

    try:
        info = await gf.get_file_info(env, gfarm_path)
    except Exception as err:
        raise_gfarm_http_error(opname, err)
    if not info.is_file:
        code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        message = "The requested URL does not represent a file."
        stdout = ""
        elist = []
        raise gfarm_http_error(opname, code, message, stdout, elist)

    filename_prefix = dest_filename[:128]
    randstr = ''.join(
        random.choices(string.ascii_letters + string.digits, k=8))
    tmpname = f"gfarm-http.copy.{filename_prefix}.{randstr}"
    tmppath = os.path.join(dest_dir, tmpname)

    # Starlette keeps cancelling the response after a client disconnect, so the
    # cleanup helpers shield their (time-limited) awaits to run to the end.
    async def _stop_proc(proc: Any, stderr_task: Any, cmd: str) -> bool:
        with anyio.CancelScope(shield=True):
            if proc is not None and getattr(proc, "returncode", None) is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
            if stderr_task is not None:
                try:
                    await asyncio.wait_for(stderr_task, timeout=5.0)
                except (Exception, asyncio.CancelledError) as exc:
                    logger.warning(
                        f"{ipaddr}:0 user={user}, cmd={cmd}-stderr, "
                        f"abort wait error: {exc}"
                    )
            if proc is not None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except (Exception, asyncio.CancelledError) as exc:
                    logger.warning(
                        f"{ipaddr}:0 user={user}, cmd={cmd}, "
                        f"abort wait error: {exc}"
                    )
                    if getattr(proc, "returncode", None) is None:
                        with contextlib.suppress(ProcessLookupError):
                            proc.kill()
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                        except (Exception, asyncio.CancelledError) as kill_exc:
                            logger.error(
                                f"{ipaddr}:0 user={user}, cmd={cmd}, "
                                f"abort kill wait error: {kill_exc}"
                            )
                return getattr(proc, "returncode", None) is not None
        return True

    async def _cleanup_tmppath(target_env: Any) -> None:
        with anyio.CancelScope(shield=True):
            p_clean: Any = None
            stderr_clean: Any = None
            try:
                p_clean = await gf.gfrm(target_env, tmppath, force=True)
                stderr_clean = asyncio.create_task(
                    gf.log_stderr("gfrm", p_clean, elist)
                )
                await asyncio.wait_for(stderr_clean, timeout=5.0)
                rc_clean = await asyncio.wait_for(p_clean.wait(), timeout=5.0)
                if rc_clean != 0:
                    logger.error(
                        f"{ipaddr}:0 user={user}, cmd=gfrm, "
                        f"cleanup failed rc={rc_clean} path={tmppath}"
                    )
            except (Exception, asyncio.CancelledError) as exc:
                logger.error(
                    f"{ipaddr}:0 user={user}, cmd=gfrm, "
                    f"cleanup error path={tmppath}: {exc}"
                )
                if p_clean is not None:
                    await _stop_proc(p_clean, stderr_clean, "gfrm")

    p_export: Any = None
    stderr_export: Any = None
    p_reg: Any = None
    stderr_reg: Any = None
    handed_off: bool = False
    try:
        p_export, args = await gf.gfexport(env, gfarm_path)
        stderr_export = asyncio.create_task(
            gf.log_stderr("gfexport", p_export, elist))
        first_byte = await p_export.stdout.read(1)
        if not first_byte:
            await stderr_export
            rc_export = await p_export.wait()
            if rc_export != 0 or info.size != 0:
                if not await gf.can_access(env, gfarm_path, "r"):
                    code = status.HTTP_403_FORBIDDEN
                    message = f"Cannot read: {gfarm_path}"
                else:
                    code = status.HTTP_500_INTERNAL_SERVER_ERROR
                    message = f"Failed to execute: gfexport {' '.join(args)}"
                stdout = ""
                raise gfarm_http_error(opname, code, message, stdout, elist)

        p_reg, _ = await gf.gfreg(env, tmppath, info.mtime)
        stderr_reg = asyncio.create_task(gf.log_stderr("gfreg", p_reg, elist))
        handed_off = True
    finally:
        if not handed_off:
            await _stop_proc(p_reg, stderr_reg, "gfreg")
            await _stop_proc(p_export, stderr_export, "gfexport")

    opname = "gfreg"
    gf.log_operation(env, request.method, apiname, opname, gfarm_path)
    current_status: dict[str, Any] = {"copied": 0,
                      "total": info.size,
                      "warn": None,
                      "error": None,
                      "done": False}

    async def progress_generator() -> Any:
        committed: bool = False
        p_mv: Any = None
        stderr_mv: Any = None

        async def _abort_copy() -> None:
            nonlocal committed
            with anyio.CancelScope(shield=True):
                with contextlib.suppress(Exception):
                    p_reg.stdin.close()
                await _stop_proc(p_export, stderr_export, "gfexport")
                reg_stopped = await _stop_proc(p_reg, stderr_reg, "gfreg")
                if p_mv is not None:
                    mv_stopped = await _stop_proc(p_mv, stderr_mv, "gfmv")
                    if not mv_stopped:
                        logger.error(
                            f"{ipaddr}:0 user={user}, cmd=gfmv, "
                            f"process still running; skipping gfrm path={tmppath}"
                        )
                        return
                    if getattr(p_mv, "returncode", None) == 0:
                        committed = True
                        return
                if not reg_stopped:
                    logger.error(
                        f"{ipaddr}:0 user={user}, cmd=gfreg, "
                        f"process still running; skipping gfrm path={tmppath}"
                    )
                    return
                await _cleanup_tmppath(env)

        copied = 0
        try:
            try:
                if first_byte:
                    p_reg.stdin.write(first_byte)
                    await p_reg.stdin.drain()
                    copied = len(first_byte)
                    current_status["copied"] = copied
                    yield json.dumps(current_status) + "\n"
                while True:
                    chunk = await p_export.stdout.read(BUFSIZE)
                    if not chunk:
                        break
                    p_reg.stdin.write(chunk)
                    await p_reg.stdin.drain()
                    copied += len(chunk)
                    # yield JSON line
                    current_status["copied"] = copied
                    yield json.dumps(current_status) + "\n"
            except Exception:
                await _abort_copy()
                committed = True
                yield json.dumps({"error": "I/O error", "done": True}) + "\n"
                raise
            p_reg.stdin.close()

            await stderr_export
            await stderr_reg
            return_code_export = await p_export.wait()
            return_code_reg = await p_reg.wait()

            if return_code_reg == 0:
                ok, error_message = await gf.match_checksum(
                    env, request.method, apiname, gfarm_path, tmppath, elist)
                if ok is None:
                    current_status["warn"] = error_message
                    yield json.dumps(current_status) + "\n"
                elif not ok:
                    # cleanup
                    await _cleanup_tmppath(env)
                    committed = True
                    current_status["error"] = error_message
                    current_status["done"] = True
                    yield json.dumps(current_status) + "\n"
                    return

            if return_code_export != 0 or return_code_reg != 0:
                logger.debug(f"{ipaddr}:0 user={user}, cmd=",
                             "gfexport" if return_code_export != 0 else "gfreg"
                             f", path={tmppath}, "
                             f"return={return_code_export | return_code_reg}")
                # cleanup
                await _cleanup_tmppath(env)
                committed = True
                current_status["error"] = "copy failed"
                current_status["done"] = True
                yield json.dumps(current_status) + "\n"
                return

            # final move
            try:
                fresh_env = await gw.set_env(request, authorization)
                p_mv = await gf.gfmv(fresh_env, tmppath, dest_path)
                stderr_mv = asyncio.create_task(gf.log_stderr("gfmv", p_mv, elist))
                mv_opname = "gfmv"
                gf.log_operation(fresh_env, request.method,
                              apiname, mv_opname, gfarm_path)
                await stderr_mv
                return_code_mv = await p_mv.wait()

                if return_code_mv != 0:
                    raise RuntimeError(f"gfmv failed: rc={return_code_mv}")
                committed = True
            except Exception as e:
                with anyio.CancelScope(shield=True):
                    mv_stopped = True
                    if p_mv is not None:
                        mv_stopped = await _stop_proc(p_mv, stderr_mv, "gfmv")
                    if mv_stopped and getattr(p_mv, "returncode", None) == 0:
                        committed = True
                    elif mv_stopped:
                        try:
                            fresh_env = await gw.set_env(request, authorization)
                            await _cleanup_tmppath(fresh_env)
                        except Exception as exc:
                            logger.error(
                                f"{ipaddr}:0 user={user}, cmd=gfrm, "
                                f"cleanup env error path={tmppath}: {exc}"
                            )
                        committed = True
                    else:
                        logger.error(
                            f"{ipaddr}:0 user={user}, cmd=gfmv, "
                            f"process still running; skipping gfrm path={tmppath}"
                        )
                        committed = True
                current_status["error"] = str(e)
                current_status["done"] = True
                yield json.dumps(current_status) + "\n"
                return

            try:
                ok, error_message = await gf.match_checksum(
                    fresh_env, request.method, apiname,
                    gfarm_path, dest_path, elist)
                current_status["warn"] = error_message if ok is None else None
                current_status["error"] = None if ok is None else error_message
                current_status["done"] = True
                yield json.dumps(current_status) + "\n"
            except Exception as e:
                current_status["error"] = str(e)
                current_status["done"] = True
                yield json.dumps(current_status) + "\n"
        finally:
            if not committed:
                await _abort_copy()

    return StreamingResponse(progress_generator(),
                             media_type="application/x-ndjson")


@router.post("/move")
async def move_rename(request: Request,
                      move_data: FileOperation,
                      authorization: str | None = Header(default=None),
                      x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    opname = "gfmv"
    apiname = "/move"
    src = validate_gfarm_path(move_data.source)
    dest = validate_gfarm_path(move_data.destination)
    env = await gw.set_env(request, authorization)
    gf.log_operation(env, request.method, apiname, opname,
                  {"src": src, "dest": dest})
    p = await gf.gfmv(env, src, dest)
    return await gfarm_command_standard_response(env, p, opname)


@router.get("/attr/{gfarm_path:path}")
async def get_attr(gfarm_path: str,
                   request: Request,
                   check_sum: bool = False,
                   check_symlink: bool = False,
                   authorization: str | None = Header(default=None)
                   ) -> Any:
    opname = "gfstat"
    apiname = "/attr"
    gfarm_path = fullpath(gfarm_path)
    result_json = {}
    stdout = ""
    elist: list[str] = []
    try:
        env = await gw.set_env(request, authorization)
        user = gf.get_user_from_env(env)
        ipaddr = gf.get_client_ip_from_env(env)
        gf.log_operation(env, request.method, apiname, opname, gfarm_path)
        logger.debug(f"{ipaddr}:0 user={user}, "
                     f"cmd={opname}, path={gfarm_path}")
        metadata = True
        proc = await gf.gfstat(env, gfarm_path, metadata, check_symlink)

        stdout = await gf.read_proc_output(opname, proc, elist)
        if stdout is None:
            raise Exception(str(elist))
        st = gf.parse_gfstat(stdout)
        logger.debug("Stat=\n" + pf(st.model_dump()))
        result_json = st.model_dump()

        if check_symlink and st.Filetype == "symbolic link":
            try:
                opname = "gfls"
                gf.log_operation(env, request.method, apiname, opname, gfarm_path)
                logger.debug(
                    f"{ipaddr}:0 user={user}, cmd={opname}, path={gfarm_path}")
                env = await gw.set_env(request, authorization)  # may refresh
                lastentry = await gf.get_lsinfo(
            env, gfarm_path, 0, gw.RECURSIVE_MAX_DEPTH
        )
                result_json["LinkPath"] = lastentry.path
            except FileNotFoundError as err:
                result_json["LinkPath"] = str(err)
            except Exception as err:
                logger.debug(
                    f"{ipaddr}:0 user={user}, cmd={opname}, {str(err)}")

        if check_sum:
            opname = "gfcksum"
            env = await gw.set_env(request, authorization)  # may refresh
            gf.log_operation(env, request.method, apiname, opname, gfarm_path)
            logger.debug(
                f"{ipaddr}:0 user={user}, cmd={opname}, path={gfarm_path}")
            proc_cksum, args = await gf.gfcksum(env, paths=[gfarm_path])

            stdout = await gf.read_proc_output(opname, proc_cksum, elist)
            if stdout is None:
                raise Exception(' '.join(args))
            cksums = gf.parse_gfcksum(stdout)
            if len(cksums) > 0:
                result_json["Cksum"] = cksums[0]["cksum"]
                result_json["CksumType"] = cksums[0]["cksum_type"]
            else:
                result_json["Cksum"] = ""
                result_json["CksumType"] = ""

        return JSONResponse(content=result_json)

    except Exception as err:
        if "authentication error" in str(elist):
            code = status.HTTP_401_UNAUTHORIZED
            message = "Authentication error"
            raise gfarm_http_error(opname, code, message, stdout, elist) from err
        else:
            code = status.HTTP_500_INTERNAL_SERVER_ERROR
            message = f"Internal Server Error ({opname} {str(err)})"
            raise gfarm_http_error(opname, code, message, stdout, elist) from err


async def _reject_if_symlink(env: Any, gfarm_path: str, opname: str) -> None:
    """Reject mode/ACL modification requests targeting a symbolic link."""
    proc = await gf.gfstat(env, gfarm_path, metadata=False, check_symlink=True)
    elist: list[str] = []
    stderr_task = asyncio.create_task(gf.log_stderr("gfstat", proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        err = gf.classify_gfarm_error(elist)
        raise raise_gfarm_http_error(opname, err, elist=elist)
    st = gf.parse_gfstat(stdout)
    if st.Filetype == "symbolic link":
        raise gfarm_http_error(
            opname,
            status.HTTP_400_BAD_REQUEST,
            f"Cannot access or modify symbolic link: {gfarm_path}",
            "",
            elist,
        )


@router.put("/attr/{gfarm_path:path}")
async def change_attr(gfarm_path: str,
                      stat: gf.UpdateStat,
                      request: Request,
                      authorization: str | None = Header(default=None),
                      x_csrf_token: str | None = Header(default=None)) -> Any:
    gw.check_csrf(request, x_csrf_token)
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    response = None
    opname = None
    apiname = "/attr"
    if stat.Mode:
        opname = "gfchmod"
        await _reject_if_symlink(env, gfarm_path, opname)
        gf.log_operation(env, request.method, apiname, opname,
                      (stat.Mode, gfarm_path))
        proc = await gf.gfchmod(env, gfarm_path, stat.Mode)
        response = await gfarm_command_standard_response(env, proc, opname)
    if response:
        return response
    else:
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
        message = "No input data (unsupported fields)"
        stdout = None
        elist = None
        raise gfarm_http_error(opname, code, message, stdout, elist)


@router.get("/acl/{gfarm_path:path}")
async def get_acl(gfarm_path: str,
                  request: Request,
                  authorization: str | None = Header(default=None)) -> Any:
    opname = "gfgetfacl"
    apiname = "/acl"
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    await _reject_if_symlink(env, gfarm_path, opname)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, "")
    logger.debug(f"{ipaddr}:0 user={user}, cmd={opname}, path={gfarm_path}")
    proc, args = await gf.gfgetfacl(env, gfarm_path)
    elist: list[str] = []
    stderr_task = asyncio.create_task(gf.log_stderr("gfgetfacl", proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()
    if return_code != 0:
        code = status.HTTP_500_INTERNAL_SERVER_ERROR
        message = f"Failed to execute: gfgetfacl {' '.join(args)}"
        raise gfarm_http_error(opname, code, message, stdout, elist)
    acl = gf.parse_gfgetfacl(stdout)
    if acl is None:
        code = status.HTTP_500_INTERNAL_SERVER_ERROR
        message = f"Failed to parse {stdout}"
        raise gfarm_http_error(opname, code, message, stdout, elist)
    return JSONResponse(content=acl.model_dump())


@router.put("/acl/{gfarm_path:path}")
async def set_acl(gfarm_path: str,
                  acl: gf.ACList,
                  request: Request,
                  authorization: str | None = Header(default=None),
                  x_csrf_token: str | None = Header(default=None)) -> Any:
    opname = "gfsetfacl"
    apiname = "/acl"
    gw.check_csrf(request, x_csrf_token)
    gfarm_path = fullpath(gfarm_path)
    env = await gw.set_env(request, authorization)
    await _reject_if_symlink(env, gfarm_path, opname)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    logger.debug(f"{ipaddr}:0 user={user}, cmd={opname}, path={gfarm_path}")
    gf.log_operation(env, request.method, apiname, opname, acl)
    acl_str = acl.make_acl_str("\n") + "\n"
    proc, args = await gf.gfsetfacl(env, gfarm_path, _b=True, acl_file="-")
    stdout, _ = await proc.communicate(input=acl_str.encode())
    elist: list[str] = []
    stdout = stdout.decode()
    return_code = await proc.wait()
    if return_code != 0:
        code = status.HTTP_500_INTERNAL_SERVER_ERROR
        message = f"Failed to execute: gfsetfacl {' '.join(args)}"
        raise gfarm_http_error(opname, code, message, stdout, elist)
    return PlainTextResponse(content=stdout)


async def get_name_list(request: Request,
                        authorization: str | None,
                        x_csrf_token: str | None,
                        opname: str,
                        apiname: str,
                        exec_func: Callable[..., Any],
                        command: str | None = None,
                        username: str | None = None) -> Any:
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    logger.debug(f"{ipaddr}:0 user={user}, cmd={opname},")
    gf.log_operation(env, request.method, apiname, opname, "")

    proc, args = await exec_func(env, username, command)
    elist: list[str] = []
    stderr_task = asyncio.create_task(gf.log_stderr(opname, proc, elist))
    data = await proc.stdout.read()
    stdout = data.decode()
    await stderr_task
    return_code = await proc.wait()

    if return_code != 0:
        code = status.HTTP_500_INTERNAL_SERVER_ERROR
        message = f"Failed to execute: {opname} {' '.join(args)}"
        raise gfarm_http_error(opname, code, message, stdout, elist)

    items = [line.strip() for line in stdout.splitlines() if line.strip()]
    return items


@router.get("/users")
async def get_usernames(request: Request,
                        long_format: bool = False,
                        authorization: str | None = Header(default=None),
                        x_csrf_token: str | None = Header(default=None)) -> Any:
    opname = "gfuser"
    apiname = "/users"
    command = "l" if long_format else None
    name_list = await get_name_list(request=request,
                                    authorization=authorization,
                                    x_csrf_token=x_csrf_token,
                                    opname=opname, apiname=apiname,
                                    exec_func=gf.gfuser, command=command)

    if long_format:
        name_entries = []
        for entry in name_list:
            parts = entry.split(':')
            if len(parts) < 4:
                continue
            entry_dict = {
                'id': parts[0],
                'name': parts[1],
                'home_directory': parts[2],
                'identifier': parts[3]
            }
            name_entries.append(entry_dict)
        return JSONResponse(content={"list": name_entries})
    else:
        return JSONResponse(content={"list": name_list})


@router.get("/groups")
async def get_groups(request: Request,
                     long_format: bool = False,
                     authorization: str | None = Header(default=None),
                     x_csrf_token: str | None = Header(default=None)) -> Any:
    opname = "gfgroup"
    apiname = "/groups"
    command = "l" if long_format else None
    name_list = await get_name_list(request=request,
                                    authorization=authorization,
                                    x_csrf_token=x_csrf_token,
                                    opname=opname, apiname=apiname,
                                    exec_func=gf.gfgroup, command=command)
    if long_format:
        name_entries = []
        for entry in name_list:
            parts = entry.split(':')
            if len(parts) < 2:
                continue
            entry_dict = {
                'group': parts[0],
                'members': parts[1]
            }
            name_entries.append(entry_dict)
        return JSONResponse(content={"list": name_entries})
    else:
        return JSONResponse(content={"list": name_list})


class Tar(BaseModel):
    command: str
    basedir: str
    source: list[str]
    outdir: str
    options: list[str] | None

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "command": "c",
                    "basedir": "/",
                    "source": ["./tmp"],
                    "outdir": "/tmp2",
                    "options": ["--jobs=4"]

                }
            ]
        }
    }


@router.post("/gfptar")
async def archive_files(
        request: Request,
        tar_data: Tar,
        authorization: str | None = Header(default=None),
        x_csrf_token: str | None = Header(default=None)) -> Any:
    if gw.STATELESS_MODE:
        raise HTTPException(
            status_code=403,
            detail="POST /gfptar is disabled in stateless mode",
        )
    gw.check_csrf(request, x_csrf_token=x_csrf_token)
    opname = "gfptar"
    apiname = "/gfptar"
    tar_dict = tar_data.model_dump()
    if tar_dict.get("basedir") is not None:
        validate_gfarm_path(tar_dict["basedir"])
    if tar_dict.get("outdir") is not None:
        validate_gfarm_path(tar_dict["outdir"])
    for item in tar_dict.get("source") or []:
        validate_gfarm_path(item)
    env = await gw.set_env(request, authorization)
    user = gf.get_user_from_env(env)
    ipaddr = gf.get_client_ip_from_env(env)
    gf.log_operation(env, request.method, apiname, opname, tar_data)
    cmd = tar_dict.get("command", None)
    if cmd == "create" or cmd == "update":
        cmd = cmd[0]
    elif cmd == "extract":
        cmd = "x"
    elif cmd == "list":
        cmd = "t"
    elif cmd == "append":
        cmd = "r"

    basedir = tar_dict.get("basedir", None)
    src = tar_dict.get("source", None)
    outdir = tar_dict.get("outdir", None)
    options = tar_dict.get("options", None)

    try:
        info = await gf.get_file_info(env, basedir if cmd == 't' else outdir)
    except Exception as err:
        if cmd != 'c' and cmd != 'x':
            raise_gfarm_http_error(opname, err)
        info = gf.FileInfo(exists=False, is_file=False, size=0, mtime=0)
    if cmd == 'c' or cmd == 'x':
        if info.exists:
            code = status.HTTP_403_FORBIDDEN
            message = f"Output directory already exists : path={outdir}"
            stdout = ""
            raise gfarm_http_error(opname, code, message, stdout, [])

    # Set the token file path in env for long-term exec
    # (updated in progress_generator())
    tokenfilepath, env, expire = await gw.update_token_file(request, env)

    def _cleanup_token_file() -> None:
        try:
            if tokenfilepath:
                os.remove(tokenfilepath)
        except Exception as e:
            logger.error(
                f"{ipaddr}:0 user={user}, cmd={opname},"
                f"os.remove({tokenfilepath}) error: {e}")

    p: Any = None
    stderr_task: asyncio.Task[Any] | None = None
    handed_off: bool = False
    try:
        p, args = await gf.gfptar(
            env,
            cmd or "",
            outdir,
            basedir,
            src or [],
            options,
            workdir=gw.TMPDIR_TARTMP,
        )
        elist: list[str] = []
        stderr_task = asyncio.create_task(gf.log_stderr(opname, p, elist))
        first_byte = await p.stdout.read(1)
        if not first_byte and cmd != "t":
            await stderr_task
            code = status.HTTP_500_INTERNAL_SERVER_ERROR
            error = elist[-1] if len(elist) > 0 else ""
            message = f"Failed to execute: gfptar {' '.join(args)} : {error}"
            stdout = ""
            raise gfarm_http_error(opname, code, message, stdout, elist)
        handed_off = True
    finally:
        if not handed_off:
            if p is not None and getattr(p, "returncode", None) is None:
                with contextlib.suppress(ProcessLookupError):
                    p.terminate()
                with contextlib.suppress(BaseException):
                    await p.wait()
            if stderr_task is not None and not stderr_task.done():
                stderr_task.cancel()
                with contextlib.suppress(BaseException):
                    await stderr_task
            _cleanup_token_file()

    async def progress_generator() -> Any:
        try:
            exp = expire
            buffer = first_byte
            if b"\r" in buffer or b"\n" in buffer:
                yield json.dumps({"message": ""}) + '\n'
                buffer = b""
            while True:
                chunk = await p.stdout.read(1)
                if not chunk:
                    break
                buffer += chunk
                if b"\r" in buffer or b"\n" in buffer:
                    logger.debug(f"buffer:{buffer}")
                    msg = buffer.decode("utf-8", errors="replace").strip()
                    buffer = b""
                    j_line = json.dumps({"message": msg})
                    yield j_line + '\n'
                    logger.debug(
                        f"{ipaddr}:0 user={user}, cmd={opname}, json={j_line}")
                    # Update access_token
                    _, _, exp = await gw.update_token_file(
                        request, env, tokenfilepath, exp)
            await stderr_task
            return_code = await p.wait()
            if return_code != 0:
                stdout = buffer.decode("utf-8", errors="replace").strip()
                logger.error(
                    f"{ipaddr}:0 user={user}, cmd={opname}, "
                    f"stdout={stdout}, elist={elist}")
                j_line = json.dumps({"message": stdout,
                                     "error": elist})
                yield j_line + '\n'
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                p.terminate()
            logger.error(
                f"{ipaddr}:0 user={user}, cmd={opname}, Client disconnected")
        finally:
            _cleanup_token_file()

    return StreamingResponse(content=progress_generator(),
                             media_type='application/x-ndjson')
