import asyncio
import base64
import bz2
import gzip
import html
import inspect
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from logging.handlers import SysLogHandler
from pprint import pformat as pf
from typing import Any

import httpx
import requests
from audit import AuditMiddleware, AuditStats
from authlib.integrations.starlette_client import OAuth
from chunked_session import ChunkedSessionMiddleware
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from gfarm_commands import (
    LOG_CLIENT_IP_KEY,
    LOG_USERNAME_KEY,
    get_username,
    gfuser_info,
)
from jinja2 import Environment, FileSystemLoader, select_autoescape

# https://github.com/mpdavis/python-jose/blob/master/jose/jwt.py
from jose import jwt
from loguru import logger
from redis_client import RedisClient

from config import (
    ConfigError,
    OidcProviderConfig,
    UiConfig,
    load_config,
)


def exit_error() -> None:
    logger.error("Exit (error)")
    sys.exit(1)


STORAGE_URL_PREFIX = "#/ui"

#############################################################################
# Configuration variables

try:
    app_config = load_config(logger_obj=logger)
except ConfigError:
    exit_error()

GFARM_HTTP_DEBUG = app_config.debug
GFARM_CONFIG_FILE = app_config.gfarm_config_file

ORIGINS = app_config.origins

# ex. openssl rand -base64 32 | tr '+/' '-_'
SESSION_SECRET = app_config.session.secret
# NOTE: In default, session in cookie is not encrypted
SESSION_ENCRYPT = app_config.session.encrypt
SESSION_SECURE = app_config.session.secure
UI_CONFIG: UiConfig = app_config.ui
# gzip or bz2
# NOTE: For token, the compression ratio of gzip is higher than bz2
SESSION_COMPRESS_TYPE = app_config.session.compress_type

OIDC_PROVIDERS: list[OidcProviderConfig] = app_config.oidc_providers
OIDC_PROVIDERS_BY_ID: dict[str, OidcProviderConfig] = {
    p.id: p for p in OIDC_PROVIDERS
}


def get_default_oidc_provider() -> OidcProviderConfig:
    """Return the default (first configured) OpenID Connect provider."""
    return OIDC_PROVIDERS[0]


DEFAULT_OIDC_PROVIDER_ID = get_default_oidc_provider().id
OIDC_PROVIDER_SESSION_KEY = "oidc_provider_id"

OIDC_REDIRECT_URI_PAGE = app_config.oidc.redirect_uri_page
OIDC_OVERRIDE_REDIRECT_URI = app_config.oidc.override_redirect_uri
OIDC_CLIENT_ID = app_config.oidc.client_id
OIDC_CLIENT_SECRET = app_config.oidc.client_secret
OIDC_META_URL = app_config.oidc.meta_url
OIDC_KEYS_URL = app_config.oidc.keys_url
OIDC_LOGOUT_URL = app_config.oidc.logout_url

VERIFY_CERT = app_config.verify_cert
SASL_MECHANISM_FOR_PASSWORD = app_config.auth.sasl_mechanism_for_password
ALLOW_ANONYMOUS = app_config.auth.allow_anonymous
LOGIN_TYPE = app_config.auth.login_type
ANONYMOUS_USERNAME = app_config.auth.anonymous_username
ASYNC_GFEXPORT = app_config.async_gfexport

SESSION_MAX_AGE = app_config.session.max_age
RECURSIVE_MAX_DEPTH = app_config.recursive_max_depth


TMPDIR_SUBDIRS = ("tokens", "tartmp")


def has_tmp_or_temp_path_component(path: str) -> bool:
    """Return True if path contains 'tmp' or 'temp' as a delimited token."""
    return bool(
        re.search(
            r"(?:^|[^a-zA-Z0-9])(?:tmp|temp)(?:[^a-zA-Z0-9]|$)",
            path,
            re.IGNORECASE,
        )
    )


def prepare_tmpdir(tmpdir: str) -> None:
    """Validate tmpdir path/ownership/mode (0700) and clean up app subdirs."""
    if not has_tmp_or_temp_path_component(tmpdir):
        raise RuntimeError(
            f"GFARM_HTTP_TMPDIR path must contain a delimited 'tmp' or 'temp' "
            f"component: {tmpdir}"
        )

    try:
        st = os.lstat(tmpdir)
    except FileNotFoundError:
        os.makedirs(tmpdir, mode=0o700, exist_ok=True)
        os.chmod(tmpdir, 0o700)
        return

    if not stat.S_ISDIR(st.st_mode):
        raise RuntimeError(f"GFARM_HTTP_TMPDIR must be a directory: {tmpdir}")
    if st.st_uid != os.geteuid():
        raise RuntimeError(
            f"GFARM_HTTP_TMPDIR must be owned by the running user "
            f"(uid {os.geteuid()}): {tmpdir}"
        )
    if stat.S_IMODE(st.st_mode) != 0o700:
        mode = oct(stat.S_IMODE(st.st_mode))
        raise RuntimeError(
            f"GFARM_HTTP_TMPDIR must have mode 0700 (got {mode}): {tmpdir}"
        )

    for subdir in TMPDIR_SUBDIRS:
        sub_path = os.path.join(tmpdir, subdir)
        if os.path.islink(sub_path):
            os.unlink(sub_path)
        elif os.path.isdir(sub_path):
            shutil.rmtree(sub_path)
        elif os.path.exists(sub_path):
            os.unlink(sub_path)


TMPDIR = app_config.tmpdir
prepare_tmpdir(TMPDIR)
TMPDIR_TOKENS = os.path.join(TMPDIR, TMPDIR_SUBDIRS[0])
TMPDIR_TARTMP = os.path.join(TMPDIR, TMPDIR_SUBDIRS[1])

STATELESS_MODE = app_config.stateless_mode
TOKEN_STORE = "session" if STATELESS_MODE else "database"  # "session" | "database"
REDIS_HOST = app_config.redis.host
REDIS_PORT = app_config.redis.port
REDIS_DB = app_config.redis.db
REDIS_SSL = app_config.redis.ssl
REDIS_SSL_CERTFILE = app_config.redis.ssl_certfile
REDIS_SSL_KEYFILE = app_config.redis.ssl_keyfile
REDIS_SSL_CA_CERTS = app_config.redis.ssl_ca_certs
REDIS_USERNAME = app_config.redis.username
REDIS_PASSWORD = app_config.redis.password
REDIS_ID_PREFIX = app_config.redis.id_prefix
REDIS_TTL = app_config.redis.ttl
REDIS_LOCK_TTL = app_config.redis.lock_ttl
REDIS_LOCK_MAX_ATTEMPTS = app_config.redis.lock_max_attempts
REDIS_LOCK_INTERVAL = app_config.redis.lock_interval

LOCAL_LOGFILE = app_config.logging.local_logfile
LOCAL_LOGFILE_ROTATION = app_config.logging.local_logfile_rotation
LOCAL_LOGFILE_RETENTION = app_config.logging.local_logfile_retention
LOCAL_LOGFILE_COMPRESSION = app_config.logging.local_logfile_compression
SYSLOG = app_config.logging.syslog
SYSLOG_FACILITY = app_config.logging.syslog_facility
SYSLOG_SOCK_TYPE = app_config.logging.syslog_sock_type
ACCESS_LOG_ENABLED = app_config.logging.access_log
AUDIT_LOG_ENABLED = app_config.logging.audit_log

HTTP_MAX_ATTEMPTS = app_config.oidc_max_attempts
HTTP_RETRY_INTERVAL = app_config.oidc_retry_interval

GFARM_PREFIX = "gfarm"


def conf_check_not_recommended() -> None:
    if not SESSION_ENCRYPT:
        logger.warning("NOT RECOMMENDED: GFARM_HTTP_SESSION_ENCRYPT=no")
    if not SESSION_SECURE:
        logger.warning("NOT RECOMMENDED: GFARM_HTTP_SESSION_SECURE=no")
    if not VERIFY_CERT:
        logger.warning("NOT RECOMMENDED: GFARM_HTTP_VERIFY_CERT=no")
        # shut up warning:
        #   InsecureRequestWarning: Unverified HTTPS request is being made
        #   to host 'HOSTNAME'. Adding certificate verification is strongly
        #   advised.
        #   See: https://urllib3.readthedocs.io/en/latest/advanced-usage.html#tls-warnings  # noqa: E501
        import urllib3
        urllib3.disable_warnings()


def conf_check_invalid() -> None:
    error = False
    for p in OIDC_PROVIDERS:
        if p.redirect_uri_page not in ("index", "auth"):
            logger.error(
                f"INVALID: redirect_uri_page for OIDC provider '{p.id}'"
            )
            error = True
    if error:
        exit_error()


#############################################################################
# logging
# using loguru: https://github.com/Delgan/loguru
# See: https://github.com/fastapi/fastapi/discussions/7533


class InterceptHandler(logging.Handler):
    # See: https://loguru.readthedocs.io/en/stable/overview.html#entirely-compatible-with-standard-logging  # noqa: E501

    def emit(self, record: Any) -> None:
        # Get corresponding Loguru level if it exists.
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # Find caller from where originated the logged message.
        frame: Any = logging.currentframe()
        depth = 0
        while frame and (depth == 0
                         or frame.f_code.co_filename == logging.__file__):
            frame = frame.f_back
            depth += 1
            # print(depth, frame.f_code.co_filename)
        # print(depth, frame.f_code.co_filename)
        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


# See: https://loguru.readthedocs.io/en/stable/api/logger.html#loguru._logger.Logger.add  # noqa: E501
# default format: '<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>'  # noqa: E501
# LOGURU_FORMAT environment variable to change the format:
#   ex. LOGURU_FORMAT="<level>{level}</level>: <level>{message}</level>"

# NOTE: log payload
# from loguru._defaults import LOGURU_FORMAT
#
# def format_record(record: dict) -> str:
#     format_string = LOGURU_FORMAT
#     if record["extra"].get("payload") is not None:
#         record["extra"]["payload"] = pf(
#             record["extra"]["payload"], indent=4, compact=True, width=88
#         )
#         format_string += "\n<level>{extra[payload]}</level>"
#     format_string += "{exception}\n"
#     return format_string

def configure_uvicorn_access_logger(
    access_logger: logging.Logger,
    enabled: bool,
    handler: logging.Handler,
) -> None:
    if enabled:
        access_logger.disabled = False
        access_logger.handlers = [handler]
    else:
        access_logger.disabled = True
        access_logger.handlers = []
        access_logger.propagate = False


# set format for uvicorn
# See: https://github.com/encode/uvicorn/blob/master/uvicorn/config.py
#   (uvicorn loggers: .error .access .asgi)
logger_uvicorn_access = logging.getLogger("uvicorn.access")
configure_uvicorn_access_logger(
    logger_uvicorn_access, ACCESS_LOG_ENABLED, InterceptHandler()
)

if GFARM_HTTP_DEBUG:
    DEBUG = True
    loglevel = logging.DEBUG
    logger_uvicorn_access.setLevel(loglevel)
else:
    loglevel = logger_uvicorn_access.getEffectiveLevel()
    DEBUG = loglevel == logging.DEBUG

logger_uvicorn = logging.getLogger("uvicorn")
logger_uvicorn.setLevel(loglevel)
logger_uvicorn.handlers = [InterceptHandler()]

# not change (duplicated messages are printed)
# logger_uvicorn_error = logging.getLogger("uvicorn.error")
# logger_uvicorn_error.setLevel(loglevel)
# logger_uvicorn_error.handlers = [InterceptHandler()]

# set format for root logger
root_logger = logging.getLogger()
root_logger.setLevel(loglevel)
root_logger.handlers = [InterceptHandler()]

if not DEBUG:
    # hide httpx.client messages
    httpx_logger = logging.getLogger("httpx")
    fltr = logging.Filter("httpx.client")
    httpx_logger.addFilter(fltr)

# set format for loguru
# See: https://loguru.readthedocs.io/en/stable/api/logger.html#loguru._logger.Logger.configure  # noqa: E501
loguru_handler = {"sink": sys.stdout, "level": loglevel}
# loguru_handler.update({"format": format_record})
loguru_handlers = [loguru_handler]

if LOCAL_LOGFILE:
    loguru_handlers.append({
        "sink": LOCAL_LOGFILE,
        "level": loglevel,
        "rotation": LOCAL_LOGFILE_ROTATION,
        "retention": LOCAL_LOGFILE_RETENTION,
        "compression": LOCAL_LOGFILE_COMPRESSION,
        "enqueue": True,
    })


if SYSLOG:
    syslog_handler = SysLogHandler(
        address=SYSLOG, facility=SYSLOG_FACILITY, socktype=SYSLOG_SOCK_TYPE)

    def syslog_sink(m: Any) -> None:
        r = m.record
        rec = logging.LogRecord(
            name=r["name"],
            level=r["level"].no,
            pathname=r["file"].path,
            lineno=r["line"],
            msg=r["message"],
            args=(),
            exc_info=None,
        )
        if r["exception"]:
            rec.msg += "\n" + str(r["exception"].traceback)
        syslog_handler.emit(rec)
    loguru_handlers.append({"sink": syslog_sink, "level": loglevel})


logger.configure(handlers=loguru_handlers)  # type: ignore[arg-type]


# Examples
#   logger.info("loguru log")
#   logging.info("logging log")
#   logger.bind(payload=dict(request.query_params)).debug("params")  # noqa: E501


def _set_audit_identity(request: Any, user: Any, auth_type: Any) -> None:
    if hasattr(request, "state"):
        request.state.audit_user = user
        request.state.audit_auth_type = auth_type


def log_login(request: Any, user: Any, login_type: Any) -> None:
    _set_audit_identity(request, user, login_type)
    ipaddr = request.client.host
    logger.opt(depth=1).info(
        f"{ipaddr}:0 user={user}, login_auth_type={login_type}")


def log_login_error(request: Any, user: Any, login_type: Any, error: Any) -> None:
    _set_audit_identity(request, user, login_type)
    ipaddr = request.client.host
    logger.opt(depth=1).error(
        f"{ipaddr}:0 user={user}, login_auth_type={login_type}, error={error}")


if DEBUG:
    logger.debug("config:\n" + pf(app_config))

conf_check_not_recommended()
conf_check_invalid()  # may exit


#############################################################################
def check_tempdir_mode() -> None:
    if os.path.exists(TMPDIR):
        st = os.stat(TMPDIR)
        mode = stat.S_IMODE(st.st_mode)
        owner = st.st_uid

        if owner != os.getuid():
            raise PermissionError(
                f"{TMPDIR} must be owned by uid {os.getuid()} "
                f"(current owner uid is {owner})"
            )

        if mode != 0o700:
            raise PermissionError(
                f"{TMPDIR} must be private (mode 0o700) "
                f"(current mode is {oct(mode)})"
            )


def manage_tempfiles() -> None:
    if os.path.exists(TMPDIR):
        check_tempdir_mode()
    else:
        os.makedirs(TMPDIR, mode=0o700, exist_ok=True)

    os.makedirs(TMPDIR_TOKENS, mode=0o700, exist_ok=True)
    os.makedirs(TMPDIR_TARTMP, mode=0o700, exist_ok=True)
    check_tempdir_mode()


manage_tempfiles()

#############################################################################


@asynccontextmanager
async def lifespan(app: FastAPI) -> Any:
    # Load
    if TOKEN_STORE.lower() == "database":
        app.state.redis = RedisClient(host=REDIS_HOST,
                                      port=REDIS_PORT,
                                      db=REDIS_DB,
                                      decode_responses=False,
                                      ssl_enable=REDIS_SSL,
                                      ssl_certfile=REDIS_SSL_CERTFILE,
                                      ssl_keyfile=REDIS_SSL_KEYFILE,
                                      ssl_ca_certs=REDIS_SSL_CA_CERTS,
                                      username=REDIS_USERNAME,
                                      password=REDIS_PASSWORD,
                                      logger=logger)
        await app.state.redis.connect()
        try:
            await app.state.redis.ping()
        except Exception as e:
            logger.error("Failed to connect to Redis at startup: {}", repr(e))
            await app.state.redis.close()
            raise
    app.state.zip_executor = ThreadPoolExecutor()
    try:
        yield
    finally:
        # Clean
        if hasattr(app.state, "redis"):
            await app.state.redis.close()
        if hasattr(app.state, "zip_executor"):
            app.state.zip_executor.shutdown(wait=True, cancel_futures=True)
        if (
            AUDIT_LOG_ENABLED
            and hasattr(app.state, "audit_stats")
            and app.state.audit_stats.snapshot()
        ):
            logger.info(app.state.audit_stats.format_summary())


app = FastAPI(lifespan=lifespan)
app.state.audit_stats = AuditStats()

api_path = os.path.abspath(__file__)
api_dir = os.path.dirname(api_path)
top_dir = os.path.dirname(api_dir)
bin_dir = f"{top_dir}/bin"


def normalize_fernet_key(secret: str | bytes) -> bytes:
    """Convert standard base64 characters ('+', '/') to URL-safe Fernet key bytes."""
    # cryptography < 51.0.0 accepted standard base64 ('+', '/') even though
    # Fernet keys are specified as URL-safe base64.  cryptography >= 51.0.0
    # rejects non-URL-safe characters, so convert existing secrets already
    # configured in the previous format (e.g. generated by
    # `openssl rand -base64 32`) to URL-safe base64 at startup.
    raw = secret.encode() if isinstance(secret, str) else secret
    return raw.replace(b"+", b"-").replace(b"/", b"_")


fer: Fernet | None
if SESSION_ENCRYPT:
    # fer = Fernet(Fernet.generate_key())
    fer = Fernet(normalize_fernet_key(SESSION_SECRET))
else:
    fer = None


def create_templates(
    custom_dir: str | None = None,
    default_dir: str = "templates",
) -> Jinja2Templates:
    """Create Jinja2Templates with optional override dir and default fallback."""
    search_paths: list[str] = []
    if custom_dir and os.path.isdir(custom_dir):
        search_paths.append(custom_dir)
    search_paths.append(default_dir)
    env = Environment(
        loader=FileSystemLoader(search_paths),
        autoescape=select_autoescape(["html", "xml"]),
    )
    return Jinja2Templates(env=env)


templates = create_templates(custom_dir=UI_CONFIG.templates_dir or None)


def template_response(request: Any, name: Any, context: Any) -> Any:
    """Create a template response on old and new Starlette versions."""
    parameters = inspect.signature(templates.TemplateResponse).parameters
    if "request" in parameters:
        # New API: Starlette 0.29.0 (FastAPI 0.108.0 and later) added
        # ``request`` as the first argument.
        return templates.TemplateResponse(request, name, context)
    else:
        # Old API: TemplateResponse(name, context).  This signature was
        # deprecated in Starlette 0.29.0 and removed in Starlette 1.0.
        context = {"request": request, **context}
        return templates.TemplateResponse(name, context)


INDEX_HTML_PATH = "frontend/app/react-app/dist/index.html"
MANIFEST_JSON_PATH = "frontend/app/react-app/dist/assets/manifest.json"
DEFAULT_UI_ASSETS_DIR = "frontend/app/react-app/dist/assets"
_TITLE_TAG_RE = re.compile(r"<title>.*?</title>", re.DOTALL | re.IGNORECASE)
_META_DESC_RE = re.compile(
    r'<meta\b[^>]*\bname\s*=\s*["\']description["\'][^>]*>',
    re.DOTALL | re.IGNORECASE,
)
_LINK_ICON_RE = re.compile(
    r'<link\b[^>]*\brel\s*=\s*["\']icon["\'][^>]*>',
    re.DOTALL | re.IGNORECASE,
)
_LINK_APPLE_ICON_RE = re.compile(
    r'<link\b[^>]*\brel\s*=\s*["\']apple-touch-icon["\'][^>]*>',
    re.DOTALL | re.IGNORECASE,
)
_UI_ASSET_SPECS: dict[str, tuple[str, str, str | None, str]] = {
    "logo": (
        "logo_file",
        "logo_url",
        None,
        os.path.join(DEFAULT_UI_ASSETS_DIR, "Gfarm_logo_tate_color.svg"),
    ),
    "login-logo": (
        "login_logo_file",
        "login_logo_url",
        "logo",
        os.path.join(DEFAULT_UI_ASSETS_DIR, "Gfarm_logo_tate_color.svg"),
    ),
    "favicon": (
        "favicon_file",
        "favicon_url",
        None,
        os.path.join(DEFAULT_UI_ASSETS_DIR, "favicon.ico"),
    ),
    "apple-touch-icon": (
        "apple_touch_icon_file",
        "apple_touch_icon_url",
        None,
        os.path.join(DEFAULT_UI_ASSETS_DIR, "logo192.png"),
    ),
    "manifest-icon": (
        "manifest_icon_file",
        "manifest_icon_url",
        "logo",
        os.path.join(DEFAULT_UI_ASSETS_DIR, "Gfarm_logo_tate_color.svg"),
    ),
}
_IMAGE_MIME_TYPES: dict[str, str] = {
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _guess_image_media_type(path_or_url: str) -> str:
    ext = os.path.splitext(path_or_url.split("?", 1)[0])[1].lower()
    if ext in _IMAGE_MIME_TYPES:
        return _IMAGE_MIME_TYPES[ext]
    guessed, _enc = mimetypes.guess_type(path_or_url)
    return guessed or "application/octet-stream"


def _resolve_ui_asset_url_and_file(surface: str) -> tuple[str, str]:
    file_attr, url_attr, fallback, default_path = _UI_ASSET_SPECS[surface]
    url_val = str(getattr(UI_CONFIG, url_attr, "") or "")
    file_val = str(getattr(UI_CONFIG, file_attr, "") or "")
    if url_val or file_val:
        return url_val, file_val
    if fallback is not None:
        return _resolve_ui_asset_url_and_file(fallback)
    return "", default_path


def resolve_ui_asset_url(
    surface: str, *, manifest_relative: bool = False
) -> str:
    """Return the configured URL or gateway route for a UI asset surface."""
    url_val, _file_val = _resolve_ui_asset_url_and_file(surface)
    if url_val:
        return url_val
    if manifest_relative:
        return f"ui/{surface}"
    return f"./assets/ui/{surface}"


def render_index_html() -> str:
    """Return dist/index.html with UI metadata and asset URLs injected."""
    with open(INDEX_HTML_PATH, encoding="utf-8") as f:
        content = f.read()
    escaped_name = html.escape(UI_CONFIG.name, quote=False)
    content = _TITLE_TAG_RE.sub(
        lambda _m: f"<title>{escaped_name}</title>", content, count=1
    )
    escaped_desc = html.escape(UI_CONFIG.description, quote=True)
    meta_tag = f'<meta name="description" content="{escaped_desc}" />'
    if _META_DESC_RE.search(content):
        content = _META_DESC_RE.sub(lambda _m: meta_tag, content, count=1)
    favicon_href = html.escape(resolve_ui_asset_url("favicon"), quote=True)
    content = _LINK_ICON_RE.sub(
        lambda _m: f'<link rel="icon" href="{favicon_href}" />',
        content,
        count=1,
    )
    apple_href = html.escape(
        resolve_ui_asset_url("apple-touch-icon"), quote=True
    )
    content = _LINK_APPLE_ICON_RE.sub(
        lambda _m: f'<link rel="apple-touch-icon" href="{apple_href}" />',
        content,
        count=1,
    )
    ui_script_json = json.dumps(
        {"logoUrl": resolve_ui_asset_url("logo")}
    ).replace("<", "\\u003c")
    ui_script = f"<script>window.__GFARM_UI__ = {ui_script_json};</script>"
    if "</head>" in content:
        content = content.replace("</head>", f"    {ui_script}\n  </head>", 1)
    return content


def build_manifest() -> dict[str, Any]:
    """Return web app manifest dict reflecting current UI_CONFIG."""
    with open(MANIFEST_JSON_PATH, encoding="utf-8") as f:
        manifest: dict[str, Any] = json.load(f)
    manifest["name"] = UI_CONFIG.name
    manifest["short_name"] = UI_CONFIG.short_name
    if UI_CONFIG.description:
        manifest["description"] = UI_CONFIG.description
    else:
        manifest.pop("description", None)
    favicon_url, favicon_file = _resolve_ui_asset_url_and_file("favicon")
    manifest_icon_url, manifest_icon_file = _resolve_ui_asset_url_and_file(
        "manifest-icon"
    )
    manifest["icons"] = [
        {
            "src": resolve_ui_asset_url("favicon", manifest_relative=True),
            "sizes": "64x64 32x32 24x24 16x16",
            "type": _guess_image_media_type(favicon_url or favicon_file),
        },
        {
            "src": resolve_ui_asset_url(
                "manifest-icon", manifest_relative=True
            ),
            "sizes": "any",
            "type": _guess_image_media_type(
                manifest_icon_url or manifest_icon_file
            ),
            "purpose": "any",
        },
    ]
    return manifest


@app.get("/assets/manifest.json", include_in_schema=False)
async def web_manifest() -> JSONResponse:
    return JSONResponse(
        content=build_manifest(),
        media_type="application/manifest+json",
    )


@app.get("/assets/ui/{surface}", include_in_schema=False)
async def ui_asset(surface: str) -> Any:
    if surface not in _UI_ASSET_SPECS:
        raise HTTPException(status_code=404, detail="Not Found")
    url_val, file_val = _resolve_ui_asset_url_and_file(surface)
    if url_val:
        return RedirectResponse(url=url_val)
    if not file_val or not os.path.isfile(file_val):
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(
        file_val,
        media_type=_guess_image_media_type(file_val),
    )


app.mount("/static", StaticFiles(directory="static"), name="static")

app.mount("/assets",
          StaticFiles(directory="frontend/app/react-app/dist/assets"),
          name="assets")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_credentials=True,
    # allow_methods=["*"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

# https://www.starlette.io/middleware/#sessionmiddleware
app.add_middleware(ChunkedSessionMiddleware, secret_key=SESSION_SECRET,
                   same_site="lax",
                   max_age=SESSION_MAX_AGE,
                   https_only=SESSION_SECURE)


class SecurityHeadersMiddleware:
    """Attach default anti-clickjacking headers to HTTP responses."""

    _DEFAULT_HEADERS: tuple[tuple[bytes, bytes], ...] = (
        (b"x-frame-options", b"DENY"),
        (b"content-security-policy", b"frame-ancestors 'none'"),
    )

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {name.lower() for name, _ in headers}
                for name, value in self._DEFAULT_HEADERS:
                    if name not in existing:
                        headers.append((name, value))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(
    AuditMiddleware,
    stats=app.state.audit_stats,
    enabled=AUDIT_LOG_ENABLED,
)
# Wrap the built middleware stack so security headers also cover responses
# generated by Starlette's outer ServerErrorMiddleware (unhandled 500 errors).
_orig_build_middleware_stack = app.build_middleware_stack


def _build_middleware_stack_with_security_headers() -> Any:
    return SecurityHeadersMiddleware(_orig_build_middleware_stack())


app.build_middleware_stack = (  # type: ignore[method-assign]
    _build_middleware_stack_with_security_headers
)


def _build_oauth_client_kwargs(oidc_cfg: OidcProviderConfig) -> dict[str, Any]:
    kwargs: dict[str, Any] = {'verify': VERIFY_CERT}
    if oidc_cfg.request_scopes:
        kwargs['scope'] = " ".join(oidc_cfg.request_scopes)
    return kwargs


# TODO disable OIDC authorization if OIDC_CLIENT_ID is None
oauth = OAuth()
oauth_clients: dict[str, Any] = {}
for oidc_cfg in OIDC_PROVIDERS:
    oauth.register(
        name=oidc_cfg.id,
        server_metadata_url=oidc_cfg.meta_url,
        client_id=oidc_cfg.client_id,
        client_secret=oidc_cfg.client_secret,
        client_kwargs=_build_oauth_client_kwargs(oidc_cfg),
    )
    oauth_clients[oidc_cfg.id] = oauth.create_client(oidc_cfg.id)
provider = oauth_clients[DEFAULT_OIDC_PROVIDER_ID]
metadata_cache: dict[str, Any] = {}


def _get_oidc_provider_config(
    provider_id: str | None = None,
) -> OidcProviderConfig:
    if provider_id and provider_id in OIDC_PROVIDERS_BY_ID:
        return OIDC_PROVIDERS_BY_ID[provider_id]
    return get_default_oidc_provider()


def _get_oauth_client(provider_id: str | None = None) -> Any:
    pid = provider_id or DEFAULT_OIDC_PROVIDER_ID
    if pid == DEFAULT_OIDC_PROVIDER_ID or pid not in oauth_clients:
        return provider
    return oauth_clients[pid]


async def oidc_metadata(provider_id: str | None = None) -> Any:
    pid = _get_oidc_provider_config(provider_id).id
    if pid not in metadata_cache:
        # cache
        metadata_cache[pid] = await _get_oauth_client(pid).load_server_metadata()
        if DEBUG:
            logger.debug(f"oidc_metadata[{pid}]:\n" + pf(metadata_cache[pid]))
    return metadata_cache[pid]


async def oidc_keys_url(provider_id: str | None = None) -> Any:
    cfg = _get_oidc_provider_config(provider_id)
    if cfg.keys_url:
        return cfg.keys_url
    try:
        meta = await oidc_metadata(cfg.id)
    except Exception as e:
        logger.error(f"oidc_keys_url error: {str(e)}")
        return None
    jwks_uri = meta.get("jwks_uri")
    if jwks_uri is None:
        logger.error("UNEXPECTED: jwks_uri is None")
    logger.debug(f"jwks_uri={jwks_uri}")
    return jwks_uri


async def oidc_logout_url(provider_id: str | None = None) -> Any:
    cfg = _get_oidc_provider_config(provider_id)
    if cfg.logout_url:
        return cfg.logout_url
    try:
        meta = await oidc_metadata(cfg.id)
    except Exception as e:
        logger.error(f"oidc_logout_url error: {str(e)}")
        return None
    logout_url = meta.get("end_session_endpoint")
    if logout_url is None:
        logger.error("UNEXPECTED: end_session_endpoint is None")
    logger.debug(f"logout_url(end_session_endpoint)={logout_url}")
    return logout_url


def compress_str_gzip(input_str: Any) -> Any:
    return gzip.compress(input_str.encode())


def decompress_str_gzip(input_bin: Any) -> Any:
    return gzip.decompress(input_bin).decode()


def compress_str_bz2(input_str: Any) -> Any:
    return bz2.compress(input_str.encode())


def decompress_str_bz2(input_bin: Any) -> Any:
    return bz2.decompress(input_bin).decode()


if SESSION_COMPRESS_TYPE == 'bz2':
    compress_str = compress_str_bz2
    decompress_str = decompress_str_bz2
else:
    compress_str = compress_str_gzip
    decompress_str = decompress_str_gzip


def encrypt_json(data: Any) -> Any:
    if fer:
        # dict -> JSON str
        s = json.dumps(data)
        # JSON str -> JSON bin (compressed)
        cb = compress_str(s)
        # JSON bin (compressed) -> encrypted bin
        eb = fer.encrypt(cb)
        # encrypted bin -> base85 str
        encrypted = base64.b85encode(eb).decode()
        logger.debug(f"encrypt_token: str_len={len(s)},"
                     f" encrypted_len={len(encrypted)}")
        return encrypted
    else:
        return data


def decrypt_json(data: Any) -> Any:
    if fer:
        try:
            # base85 str -> encrypted bin
            eb = base64.b85decode(data)
            # encrypted bin -> JSON bin (compressed)
            cb = fer.decrypt(eb)
            # JSON bin (compressed) -> JSON str
            s = decompress_str(cb)
            # JSON str -> dict
            decrypted = json.loads(s)
            return decrypted
        except Exception:
            raise
    else:
        return data


async def encrypt_token(token: Any, request: Any) -> Any:
    if TOKEN_STORE.lower() == "database":
        session_ref = request.session.get("token")
        if session_ref:
            try:
                session_ref = decrypt_json(session_ref)
            except Exception as e:
                ipaddr = get_client_ip_from_request(request)
                logger.warning(f"{ipaddr}:0 decrypt_token error=" + str(e))
                session_ref = None

        reusing_ref: bool
        if (
            not isinstance(session_ref, dict)
            or "token_id" not in session_ref
            or "key" not in session_ref
        ):
            reusing_ref = False
            session_ref = {"token_id": REDIS_ID_PREFIX + uuid.uuid4().hex,
                           "key": Fernet.generate_key().decode()}
        else:
            reusing_ref = True

        session_ref["access_token"] = token.get("access_token")

        token_id = session_ref.get("token_id")
        f_session = Fernet(str(session_ref.get("key") or "").encode())

        s = token.get("refresh_token")
        store = request.app.state.redis
        # Keep encrypt_token generic without threading lock_val; see
        # use_refresh_token() for the Redis refresh lock policy and TOCTOU limit.
        if s:
            cb = compress_str(s)
            eb = f_session.encrypt(cb)
            await store.setex(token_id, REDIS_TTL, eb)
        elif reusing_ref and token_id:
            await store.delete(token_id)
        set_data = session_ref
    else:
        set_data = token

    return encrypt_json(set_data)


async def decrypt_token(request: Any, encrypted_token: Any) -> Any:
    try:
        token = decrypt_json(encrypted_token)
    except Exception as e:
        ipaddr = get_client_ip_from_request(request)
        logger.warning(f"{ipaddr}:0 decrypt_token error=" + str(e))
        return None
    if isinstance(token, dict):
        using_db = TOKEN_STORE.lower() == "database"
        has_db_ref = "token_id" in token
        if using_db != has_db_ref:
            request.session.pop("token", None)
            return None
    return token


async def set_token(request: Request, token: Any) -> None:
    necessary_token: dict[str, Any] = {
        "access_token": token.get("access_token"),
    }
    refresh_token: Any = token.get("refresh_token")
    if refresh_token:
        necessary_token["refresh_token"] = refresh_token
    encrypted: Any = await encrypt_token(necessary_token, request)
    request.session["token"] = encrypted


USE_HTTPX = True
TRANSIENT_STATUS = {408, 429, 500, 502, 503, 504}


async def http_request(method: Any, url: Any, data: Any=None,
                       attempts: int = HTTP_MAX_ATTEMPTS) -> Any:
    if not url:
        raise RuntimeError("empty url")
    last_exc = None
    attempts = max(1, attempts)
    for attempt in range(1, attempts + 1):
        try:
            response: httpx.Response | requests.Response
            if USE_HTTPX:
                async with httpx.AsyncClient(verify=VERIFY_CERT) as client:
                    response = await client.request(method, url, data=data)
            else:
                response = requests.request(method, url, data=data,
                                            verify=VERIFY_CERT)
        except (httpx.RequestError, requests.exceptions.RequestException) as e:
            last_exc = e
            if attempt >= attempts:
                raise
            await asyncio.sleep(HTTP_RETRY_INTERVAL)
            continue
        if response.status_code in TRANSIENT_STATUS and attempt < attempts:
            await asyncio.sleep(HTTP_RETRY_INTERVAL)
            continue
        return response
    if last_exc:
        raise last_exc
    raise RuntimeError("http_request exhausted retries without response")


async def http_post(url: Any, data: Any, ) -> Any:
    if not url:
        raise RuntimeError("empty url")
    return await http_request("POST", url, data)


async def http_get(url: Any) -> Any:
    if not url:
        raise RuntimeError("empty url")
    return await http_request("GET", url)


class RedisLockError(RuntimeError):
    """Raised when acquiring the Redis refresh lock times out."""


async def acquire_lock_db(token_id: str) -> Any:
    if not token_id:
        raise RuntimeError("Redis lock failed: token_id is empty")
    store = app.state.redis
    res, val = await store.acquire_lock(key=token_id,
                                        ttl=REDIS_LOCK_TTL,
                                        retry_count=REDIS_LOCK_MAX_ATTEMPTS,
                                        retry_interval=REDIS_LOCK_INTERVAL)
    if res:
        return val
    raise RedisLockError("Redis lock acquisition failed after retries "
                         f"(token_id={token_id})")


async def release_lock_db(token_id: str, val: str) -> None:
    store = app.state.redis
    res = await store.release_lock(token_id, val)
    if not res:
        logger.exception(f"release_lock_db failed to remove {token_id}")


async def extend_lock_db(token_id: str, val: str) -> bool:
    store = app.state.redis
    return bool(
        await store.extend_lock(
            key=token_id, val=val, ttl=REDIS_LOCK_TTL, raise_on_error=True
        )
    )


async def get_rt_from_db(session_ref: Any) -> Any:
    token_id = session_ref.get("token_id")
    if token_id is None:
        return None
    token_key = session_ref.get("key")
    if token_key is None:
        raise RuntimeError("Redis fetch failed: "
                           "session_ref does not contain 'token_key'")
    store = app.state.redis
    eb = await store.get(token_id)
    if not eb:
        return None
    f_session = Fernet(token_key.encode())
    cb = f_session.decrypt(eb)
    return decompress_str(cb)


async def use_refresh_token(request: Request, token: Any) -> Any:
    logger.debug("use_refresh_token is called")
    using_db = TOKEN_STORE.lower() == "database"
    token_id = None
    lock_val = None
    lock_deadline: float = 0.0
    if using_db:
        token_id = token.get("token_id")
        try:
            lock_val = await acquire_lock_db(token_id)
            lock_deadline = time.monotonic() + REDIS_LOCK_TTL
            refresh_token = await get_rt_from_db(token)
            if not refresh_token:
                await release_lock_db(token_id, lock_val)
                return None
        except Exception:
            logger.exception("failed to get refresh_token")
            if token_id and lock_val:
                await release_lock_db(token_id, lock_val)
            raise
    else:
        refresh_token = token.get("refresh_token")
        if not refresh_token:
            return None
    heartbeat_task: asyncio.Task[None] | None = None
    lock_lost = asyncio.Event()

    async def _do_refresh() -> Any:
        provider_id = request.session.get(
            OIDC_PROVIDER_SESSION_KEY, DEFAULT_OIDC_PROVIDER_ID
        )
        provider_cfg = _get_oidc_provider_config(provider_id)
        meta = await oidc_metadata(provider_cfg.id)
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": provider_cfg.client_id,
            "client_secret": provider_cfg.client_secret,
        }
        token_endpoint_url = meta.get('token_endpoint')
        response = await http_post(token_endpoint_url, data)
        response.raise_for_status()
        new_token = response.json()
        # RFC 6749 section 6: the old refresh token stays valid when the
        # response omits a new one.
        saved_token = new_token
        if not new_token.get("refresh_token"):
            saved_token = {**new_token, "refresh_token": refresh_token}
        # Purpose: prevent concurrent refreshes or a stale worker from
        # overwriting a newer token in Redis after losing lock ownership.
        # Policy: serialize refresh via Redis lock + heartbeat extension and
        # check lock_lost before saving, rather than adding complex 2-key Lua
        # atomic save/delete; if contention times out, fail so the client can
        # retry, accepting the rare TOCTOU window past REDIS_LOCK_TTL.
        if lock_lost.is_set():
            raise RedisLockError(
                f"Redis lock lost before token save (token_id={token_id})"
            )
        await set_token(request, saved_token)
        return new_token

    refresh_task: asyncio.Task[Any] | None = None

    async def _heartbeat() -> None:
        nonlocal lock_deadline
        assert token_id is not None and lock_val is not None
        interval: float = max(0.05, REDIS_LOCK_TTL / 3)
        retry_interval: float = interval / 4
        delay: float = interval
        while True:
            await asyncio.sleep(min(delay, max(0.0, lock_deadline - time.monotonic())))
            started: float = time.monotonic()
            owned: bool = False
            if started < lock_deadline:
                try:
                    owned = await asyncio.wait_for(
                        extend_lock_db(token_id, lock_val),
                        timeout=lock_deadline - started,
                    )
                except Exception as err:
                    # The lock is still held until its TTL expires, so a
                    # transient Redis error must not abort the refresh.
                    logger.warning(f"failed to extend refresh lock: {err!r}")
                    delay = retry_interval
                    continue
            if not owned:
                lock_lost.set()
                if refresh_task is not None and not refresh_task.done():
                    refresh_task.cancel()
                return
            lock_deadline = started + REDIS_LOCK_TTL
            delay = interval

    try:
        if using_db and token_id and lock_val:
            refresh_task = asyncio.create_task(_do_refresh())
            heartbeat_task = asyncio.create_task(_heartbeat())
            try:
                return await refresh_task
            except asyncio.CancelledError as err:
                if lock_lost.is_set():
                    raise RedisLockError(
                        f"Redis lock lost during refresh (token_id={token_id})"
                    ) from err
                raise
        return await _do_refresh()
    except httpx.HTTPError:
        raise
    except requests.exceptions.RequestException:
        raise
    except Exception:
        raise
    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
        if using_db and token_id and lock_val:
            try:
                await release_lock_db(token_id, lock_val)
            except Exception:
                logger.exception("failed to release refresh_token lock")


def jwt_error(msg: Any) -> Any:
    return HTTPException(status_code=500, detail=f"JWT error: {msg}")


jwks_cache: dict[str, dict[str, Any]] = {}
jwks_cache_time: dict[str, int] = {}
jwks_cache_timeout = 600  # sec.


# caching jwks
async def oidc_jwks(provider_id: str | None = None) -> Any:
    pid = _get_oidc_provider_config(provider_id).id
    now = int(time.time())
    cached_time = jwks_cache_time.get(pid)
    if cached_time is None or now > cached_time + jwks_cache_timeout:
        # timeout
        jwks_cache_time[pid] = now
        jwks_url = await oidc_keys_url(pid)
        try:
            response = await http_get(jwks_url)
            jwks_cache[pid] = response.json()
        except Exception as e:
            logger.error(f"http_get :{str(e)}")
        return jwks_cache.get(pid)
    else:
        logger.debug("use cached jwks")
        return jwks_cache.get(pid)


async def _merge_provider_jwks(providers: list[OidcProviderConfig]) -> Any:
    if not providers:
        return None
    if len(providers) == 1 and providers == OIDC_PROVIDERS:
        return await oidc_jwks()
    if len(providers) == 1:
        return await oidc_jwks(providers[0].id)
    merged_keys: list[Any] = []
    for p in providers:
        jwks = await oidc_jwks(p.id)
        if isinstance(jwks, dict) and isinstance(jwks.get("keys"), list):
            merged_keys.extend(jwks["keys"])
    return {"keys": merged_keys} if merged_keys else None


async def _all_oidc_jwks() -> Any:
    return await _merge_provider_jwks(OIDC_PROVIDERS)


async def _provider_issuers(provider_cfg: OidcProviderConfig) -> list[str]:
    if provider_cfg.issuers:
        return provider_cfg.issuers
    try:
        meta = await oidc_metadata(provider_cfg.id)
    except Exception as e:
        logger.warning(
            f"Failed to load OIDC metadata for provider {provider_cfg.id}: {e}"
        )
        return []
    issuer = meta.get("issuer") if isinstance(meta, dict) else None
    if not isinstance(issuer, str) or not issuer.strip():
        logger.warning(
            f"OIDC metadata missing issuer for provider {provider_cfg.id}"
        )
        return []
    return [issuer]


async def _matching_oidc_providers(iss: str) -> list[OidcProviderConfig]:
    matched: list[OidcProviderConfig] = []
    for p in OIDC_PROVIDERS:
        if iss in await _provider_issuers(p):
            matched.append(p)
    return matched


async def _matching_oidc_jwks(iss: str) -> Any:
    return await _merge_provider_jwks(await _matching_oidc_providers(iss))


def _extract_token_scopes(claims: dict[str, Any]) -> set[str]:
    scopes: set[str] = set()
    for claim_key in ("scope", "scp"):
        raw = claims.get(claim_key)
        if isinstance(raw, str):
            scopes.update(raw.split())
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    scopes.update(item.split())
    return scopes


def _has_required_scopes(
    claims: dict[str, Any], providers: list[OidcProviderConfig]
) -> bool:
    if any(not p.token_required_scopes for p in providers):
        return True
    token_scopes = _extract_token_scopes(claims)
    return any(
        set(p.token_required_scopes).issubset(token_scopes)
        for p in providers
        if p.token_required_scopes
    )


def _resolve_oidc_provider_sync(
    access_token: Any = None, request: Any = None
) -> OidcProviderConfig:
    """Resolve the matching OIDC provider synchronously from token iss or session."""
    if request is not None:
        provider_id = request.session.get(OIDC_PROVIDER_SESSION_KEY)
        if provider_id:
            for p in OIDC_PROVIDERS:
                if p.id == provider_id:
                    return p

    if isinstance(access_token, str) and access_token:
        try:
            claims = jwt.get_unverified_claims(access_token)
            iss = claims.get("iss") if isinstance(claims, dict) else None
            if isinstance(iss, str) and iss.strip():
                iss_norm = iss.rstrip("/")
                for p in OIDC_PROVIDERS:
                    if p.issuers is not None and iss in p.issuers:
                        return p
                    if p.base_url.rstrip("/") == iss_norm:
                        return p
        except Exception:
            pass

    return get_default_oidc_provider()


async def _resolve_oidc_providers_for_token(
    access_token: Any, request: Any = None
) -> list[OidcProviderConfig]:
    """Resolve matching OIDC providers for a token, preferring session provider."""
    if isinstance(access_token, str) and access_token:
        try:
            claims = jwt.get_unverified_claims(access_token)
            iss = claims.get("iss") if isinstance(claims, dict) else None
            if isinstance(iss, str) and iss.strip():
                matched = await _matching_oidc_providers(iss)
                if matched:
                    if request is not None:
                        provider_id = request.session.get(OIDC_PROVIDER_SESSION_KEY)
                        if provider_id:
                            preferred = [p for p in matched if p.id == provider_id]
                            if preferred:
                                return preferred
                    return matched
        except Exception:
            pass
    return [_resolve_oidc_provider_sync(access_token, request)]


async def verify_token(access_token: Any, use_raise: Any=False) -> Any:
    try:
        header = jwt.get_unverified_header(access_token)
        if not header:
            raise jwt_error("Invalid header")
        unverified_claims = jwt.get_unverified_claims(access_token)
        iss = (
            unverified_claims.get("iss")
            if isinstance(unverified_claims, dict)
            else None
        )
        if not isinstance(iss, str) or not iss.strip():
            raise jwt_error("Missing or invalid issuer")
        matched_providers = await _matching_oidc_providers(iss)
        jwks = await _merge_provider_jwks(matched_providers)
        if not jwks:
            raise jwt_error(f"Untrusted issuer or missing JWKS: {iss}")
        alg = header.get("alg")
        last_error: Exception | None = None
        for provider_cfg in matched_providers:
            options = {'leeway': -provider_cfg.token_min_valid_time_remaining}
            try:
                claims = jwt.decode(
                    access_token,
                    jwks,
                    algorithms=alg,
                    audience=provider_cfg.token_audience,
                    issuer=iss,
                    options=options,
                )
            except Exception as exc:
                last_error = exc
                continue
            if _has_required_scopes(claims, [provider_cfg]):
                return claims
            last_error = jwt_error(f"Missing required scope(s) for issuer: {iss}")
        if last_error is not None:
            raise last_error
        raise jwt_error(f"Untrusted issuer or missing JWKS: {iss}")
    except Exception as e:
        logger.error(f"Access token verification error: {e}")
        if use_raise:
            raise
        return None


async def is_expired_token(
    token: Any, use_raise: Any=False, request: Any=None
) -> Any:
    access_token = token.get("access_token")
    providers = await _resolve_oidc_providers_for_token(access_token, request)
    if any(p.token_verify for p in providers):
        claims = await verify_token(access_token, use_raise)
        if not claims:
            return True  # expired
        exp = claims.get("exp")
        logger.debug(f"token expired time: {datetime.fromtimestamp(exp)}")
        return False
    try:
        claims = jwt.get_unverified_claims(access_token)
        exp = claims.get("exp")
        if exp is None:
            raise jwt_error("no exp claim")
        current_time = int(time.time())
        logger.debug(f"token expired time: {datetime.fromtimestamp(exp)}")
        min_remaining = providers[0].token_min_valid_time_remaining
        return (current_time + min_remaining) > exp
    except Exception as e:
        logger.exception("is_expired_token: " + str(e))
        return True  # expired


async def get_token(request: Request) -> Any:
    token = request.session.get("token")
    if not token:
        return None
    token = await decrypt_token(request, token)
    if not token:
        delete_token(request)
        return None
    if not await is_expired_token(token, request=request):
        return token
    try:
        new_token = await use_refresh_token(request, token)
        if new_token:
            if not await is_expired_token(new_token, use_raise=True, request=request):
                return new_token
    except RedisLockError:
        logger.warning("refresh lock contention; keeping existing session token")
        raise
    except Exception:
        logger.exception("failed to refresh token")
        delete_token(request)
        return None
    delete_token(request)
    return None  # not login


def delete_token(request: Request) -> None:
    request.session.pop("token", None)


async def get_access_token(request: Request) -> str | None:
    token = await get_token(request)
    if token:
        # print("token from session: " + str(token))  # for debug
        access_token = token.get("access_token")
        return str(access_token) if access_token is not None else None
    return None


def parse_access_token(access_token: Any) -> Any:
    claims = jwt.get_unverified_claims(access_token)
    header = jwt.get_unverified_header(access_token)
    return pf(header) + "\n" + pf(claims)


def get_user_from_access_token(
    access_token: Any, request: Any = None
) -> Any:
    claims = jwt.get_unverified_claims(access_token)
    provider_cfg = _resolve_oidc_provider_sync(access_token, request)
    return claims.get(provider_cfg.token_user_claim, None)


def get_csrf(request: Request) -> Any:
    return request.session.get("csrf")


def gen_csrf(request: Request) -> Any:
    csrf_token = secrets.token_urlsafe(32)
    request.session["csrf"] = csrf_token
    return csrf_token


def ensure_csrf(request: Request) -> str:
    """Return the existing session CSRF token or generate one if absent."""
    token = get_csrf(request)
    if isinstance(token, str) and token:
        return token
    return str(gen_csrf(request))


async def oidc_auth_common(request: Any) -> Any:
    try:
        provider_id = request.session.get(
            OIDC_PROVIDER_SESSION_KEY, DEFAULT_OIDC_PROVIDER_ID
        )
        client = _get_oauth_client(provider_id)
        token = await client.authorize_access_token(request)
        delete_user_passwd(request)
        await set_token(request, token)
        access_token = await get_access_token(request)
        user = get_user_from_access_token(access_token, request)
        log_login(request, user, "access_token")
    except Exception as e:
        # raise HTTPException(status_code=401, detail=str(e))
        request.session["error"] = str(e)
    url = await get_next_url(request)
    return RedirectResponse(url=url)


async def login_check(request: Request,
                      error: str = "") -> Any:
    login_ok = False
    sasl_username = ""
    try:
        access_token = await get_access_token(request)
        if access_token:
            login_ok = True
    except Exception as e:
        access_token = None
        error = f"Access token verification error: {str(e)}"

    if access_token is None and error == "":
        user_passwd = get_user_passwd(request)
        if user_passwd:
            user, _ = user_passwd
            login_ok = True
            sasl_username = user

    return login_ok, access_token, sasl_username, error


# not needed in newer browsers
# (SEE ALSO: gfarm.js:use_csrf_token)
CHECK_CSRF = True


def check_csrf(request: Any, csrf_token: Any = None, x_csrf_token: Any = None) -> None:
    """Validate CSRF tokens for session-cookie requests (defense in depth).

    SameSite=Lax already blocks cross-site state-changing requests, but we keep
    explicit token checks to defend against same-site subdomain attacks,
    top-level GET navigation (e.g. /logout), and future cookie-policy changes.
    """
    if not CHECK_CSRF:
        return

    # CLI / token-authenticated requests using Authorization header are exempt.
    if request.headers.get("authorization"):
        return

    token = csrf_token if csrf_token else x_csrf_token
    if not token:
        token = request.headers.get("x-csrf-token")
    expected = get_csrf(request)
    if (
        not isinstance(expected, str)
        or not expected
        or not isinstance(token, str)
        or not token
        or not secrets.compare_digest(expected, token)
    ):
        logger.error("CSRF token mismatch")
        raise HTTPException(status_code=403, detail="CSRF token mismatch")


def get_user_passwd(request: Any) -> Any:
    username = request.session.get("username")
    password = request.session.get("password")
    if username is None or password is None:
        return None  # not use password authentication
    if fer:
        b = base64.b85decode(password)
        password = fer.decrypt(b).decode()
    return username, password


def set_user_passwd(request: Any, username: Any, password: Any) -> None:
    request.session["username"] = username
    if fer:
        b = fer.encrypt(password.encode())
        password = base64.b85encode(b).decode()
    request.session["password"] = password


def delete_user_passwd(request: Request) -> None:
    request.session.pop("username", None)
    request.session.pop("password", None)


async def get_next_url(request: Request,
                       env: Any=None,
                       authorization: str | None = None) -> Any:
    try:
        if env is None:
            env = await set_env(request, authorization)
    except Exception as e:
        logger.error(f"{str(e)}")
        return request.url_for("index").path

    url = request.session.get("next_url", None)
    if url is None:
        username = await get_username(env)
        if username is None:
            return request.url_for("index").path
        _, _, home, _ = await gfuser_info(env, username)
        return request.url_for("index").path + STORAGE_URL_PREFIX + home
    return url


AUTHZ_KEY_BASIC = 'Basic'
AUTHZ_KEY_BEARER = 'Bearer'
AUTHZ_TYPE_PASSWORD = 'password'
AUTHZ_TYPE_OAUTH = 'OAuth'

INVALID_AUTHZ = HTTPException(
    status_code=401,
    detail="Invalid Authorization header"
)


async def parse_authorization(authz_str: str) -> Any:
    if not authz_str:
        if not ALLOW_ANONYMOUS:
            logger.error("anonymous access is not allowed")
            raise INVALID_AUTHZ
        # TODO GFARM_HTTP_REQUIRE_ANONYMOUS_HEADER
        # Authorization": Basic (base64(anonymous:))
        authz_type = None
        user = None
        passwd = None
        return authz_type, user, passwd

    # ex. Basic abcdef...
    # ex. Bearer abcdef...
    authz = authz_str.split()
    if len(authz) < 2:
        raise INVALID_AUTHZ

    # Authentication schemes are case-insensitive
    # (RFC 7235 Section 2.1 / RFC 9110 Section 11.1).
    authz_key = authz[0].lower()
    authz_token = authz[1]
    if authz_key == AUTHZ_KEY_BASIC.lower():
        authz_type = AUTHZ_TYPE_PASSWORD
        try:
            b = base64.b64decode(authz_token.encode())
            user_pass_str = b.decode()
        except Exception as e:
            logger.error(f"invalid Basic authorization: {e}")
            raise INVALID_AUTHZ from e
        # USERNAME:PASSWORD
        user_pass = user_pass_str.split(":", 1)
        if len(user_pass) >= 2:
            user = user_pass[0]
            passwd = user_pass[1]
        else:
            raise INVALID_AUTHZ
    elif authz_key == AUTHZ_KEY_BEARER.lower():
        providers = await _resolve_oidc_providers_for_token(authz_token)
        if any(p.token_verify for p in providers):
            claims = await verify_token(authz_token, use_raise=False)
            if not claims:
                raise INVALID_AUTHZ
        authz_type = AUTHZ_TYPE_OAUTH
        user = None
        passwd = authz_token
    else:
        raise INVALID_AUTHZ
    return authz_type, user, passwd


async def switch_auth_from_session(request: Any) -> Any:
    # get access token from session in cookie
    try:
        access_token = await get_access_token(request)
    except Exception as e:
        logger.error(f"login error: {str(e)}")
        access_token = None
    if access_token is not None:
        authz_type = AUTHZ_TYPE_OAUTH
        user = None
        logger.debug("switch_auth_from_session: AUTHZ_TYPE_OAUTH")
        return authz_type, user, access_token

    # get password from session in cookie
    user_passwd = get_user_passwd(request)
    if user_passwd is not None:
        authz_type = AUTHZ_TYPE_PASSWORD
        user, passwd = user_passwd
        logger.debug("switch_auth_from_session: AUTHZ_TYPE_PASSWORD,"
                     f" user={user}")
        # pass through even if empty password is specified
        return authz_type, user, passwd

    return None


GFARM_USERNAME_SESSION_KEY = "gfarm_username"


async def set_env(request: Any, authorization: Any) -> Any:
    ipaddr = get_client_ip_from_request(request)

    env = {'PATH': os.environ['PATH']}
    if GFARM_CONFIG_FILE:
        gfarm_config = os.path.expanduser(GFARM_CONFIG_FILE)
        env.update({'GFARM_CONFIG_FILE': gfarm_config})

    # prefer session
    auth_info = await switch_auth_from_session(request)
    if auth_info is not None:
        authz_type, user, passwd = auth_info
    else:
        # get access token or password from Authorization header
        authz_type, user, passwd = await parse_authorization(authorization)
        logger.debug(f"set_env: authz header / user={user}")

    if authz_type == AUTHZ_TYPE_OAUTH:
        access_token = passwd
        try:
            provider_id = request.session.get(
                OIDC_PROVIDER_SESSION_KEY, DEFAULT_OIDC_PROVIDER_ID
            )
            provider_cfg = _get_oidc_provider_config(provider_id)
            user = (
                request.session.get(GFARM_USERNAME_SESSION_KEY)
                if provider_cfg.allow_gfarm_username
                else None
            )
            if user is None:
                user = get_user_from_access_token(access_token, request)
        except Exception as e:
            logger.error(f"{ipaddr} Invalid Bearer token: error={type(e).__name__}")
            raise INVALID_AUTHZ from e
        if user is not None:
            env.update({'GFARM_SASL_USER': user})
        env.update({
            # for Gfarm 2.8.6 or later
            'GFARM_SASL_MECHANISMS': 'XOAUTH2',
            # In libgfarm, GFARM_SASL_PASSWORD is preferentially
            # used over JWT_USER_PATH
            'GFARM_SASL_PASSWORD': access_token,
            # for old libgfarm (Gfarm 2.8.5 or earlier)
            'JWT_USER_PATH': f'!{bin_dir}/GFARM_SASL_PASSWORD_STDOUT.sh',
        })
    elif authz_type == AUTHZ_TYPE_PASSWORD:
        # TODO and user != "anonymous"
        env.update({
            # for Gfarm 2.8.6 or later
            'GFARM_SASL_MECHANISMS': SASL_MECHANISM_FOR_PASSWORD,
            'GFARM_SASL_USER': user,
            'GFARM_SASL_PASSWORD': passwd,
        })
    else:  # anonymous
        user = "anonymous"
        env.update({
            # for Gfarm 2.8.6 or later
            'GFARM_SASL_MECHANISMS': 'ANONYMOUS',
            'GFARM_SASL_USER': user,
        })

    _set_audit_identity(request, user, authz_type)
    env.update({
        LOG_USERNAME_KEY: user,
        LOG_CLIENT_IP_KEY: ipaddr,
    })
    if DEBUG:
        copy_env = env.copy()
        if "GFARM_SASL_PASSWORD" in copy_env:
            copy_env["GFARM_SASL_PASSWORD"] = '*****(MASKED)'
        logger.debug("env:\n" + pf(copy_env))
    return env


def get_client_ip_from_request(request: Any) -> Any:
    # https -> Any://www.starlette.io/requests/#client-address
    return request.client.host


# Used only by archive_files()
# - Creates a token file and sets its path in env when filepath is None.
# - Updates the token file when filepath is not None.
async def update_token_file(
    request: Any, env: Any, filepath: Any = None, expire: Any = None
) -> Any:
    token_file = filepath

    if expire is not None:
        provider_cfg = _resolve_oidc_provider_sync(None, request)
        current_time = int(time.time())
        if (current_time + provider_cfg.token_min_valid_time_remaining) <= expire:
            return token_file, env, expire

    access_token = await get_access_token(request)
    if access_token is None:
        return None, env, expire

    claims = jwt.get_unverified_claims(access_token)
    exp = claims.get("exp", None)

    provider_cfg = _resolve_oidc_provider_sync(access_token, request)
    user = claims.get(provider_cfg.token_user_claim, None)
    # Create token file
    tmpdir = f"{TMPDIR_TOKENS}/{user}/" if user is not None else TMPDIR_TOKENS
    env.pop('GFARM_SASL_PASSWORD', None)
    os.makedirs(tmpdir, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(
            mode="w",
            dir=tmpdir,
            delete=False) as fp:
        # Write access_token in the token file
        fp.write(access_token)
        if token_file is None:
            # set to env
            token_file = fp.name
            env['JWT_USER_PATH'] = token_file
        else:
            # update
            os.rename(fp.name, token_file)

    ipaddr = get_client_ip_from_request(request)
    logger.debug(
        f"{ipaddr}:0 user={user}, access_token file:{token_file} updated"
    )
    return token_file, env, exp


def register_routes(application: FastAPI) -> None:
    """Register HTTP routes after gateway state and helpers are initialized."""
    from routes import router

    application.include_router(router)


register_routes(app)
