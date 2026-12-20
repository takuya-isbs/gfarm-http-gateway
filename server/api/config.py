"""Configuration loading, validation, and typed dataclasses for gfarm-http-gateway."""

from __future__ import annotations

import os
import shlex
import socket
import tomllib
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NoReturn

CONFIG_KEY_PREFIX = "GFARM_HTTP_"
DEFAULT_TOML_VALUES_FILE = Path(__file__).resolve().with_name("config-default.toml")
DEFAULT_TOML_CONFIG_FILE = "gfarm-http-gateway.toml"
DEFAULT_LEGACY_CONFIG_FILE = "gfarm-http-gateway.conf"

# Required keys (presence checked by validate_conf). Built-in defaults for optional
# keys are defined in server/api/config-default.toml rather than here.
CONF_REQUIRED_KEYS: tuple[str, ...] = (
    "GFARM_HTTP_DEBUG",
    "GFARM_HTTP_GFARM_CONFIG_FILE",
    "GFARM_HTTP_ORIGINS",
    "GFARM_HTTP_SESSION_SECRET",
    "GFARM_HTTP_SESSION_ENCRYPT",
    "GFARM_HTTP_SESSION_COMPRESS_TYPE",
    "GFARM_HTTP_OIDC_REDIRECT_URI_PAGE",
    "GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI",
    "GFARM_HTTP_OIDC_CLIENT_ID",
    "GFARM_HTTP_OIDC_CLIENT_SECRET",
    "GFARM_HTTP_OIDC_BASE_URL",
    "GFARM_HTTP_OIDC_META_URL",
    "GFARM_HTTP_OIDC_KEYS_URL",
    "GFARM_HTTP_OIDC_LOGOUT_URL",
    "GFARM_HTTP_VERIFY_CERT",
    "GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD",
    "GFARM_HTTP_ALLOW_ANONYMOUS",
    "GFARM_HTTP_ASYNC_GFEXPORT",
    "GFARM_HTTP_SESSION_MAX_AGE",
    "GFARM_HTTP_RECURSIVE_MAX_DEPTH",
    "GFARM_HTTP_TMPDIR",
)

# Required keys where "" or [] is meaningful as an explicit disabled/auto value.
CONF_EMPTY_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI",
        "GFARM_HTTP_OIDC_CLIENT_SECRET",
        "GFARM_HTTP_OIDC_KEYS_URL",
        "GFARM_HTTP_OIDC_LOGOUT_URL",
    }
)

CONF_NON_EMPTY_KEYS: tuple[str, ...] = tuple(
    key for key in CONF_REQUIRED_KEYS if key not in CONF_EMPTY_ALLOWED_KEYS
)

# Mapping from TOML section/key path to legacy GFARM_HTTP_* key name.
_TOML_TOP_LEVEL_MAP: dict[str, str] = {
    "gfarm_config_file": "GFARM_HTTP_GFARM_CONFIG_FILE",
    "origins": "GFARM_HTTP_ORIGINS",
    "tmpdir": "GFARM_HTTP_TMPDIR",
    "recursive_max_depth": "GFARM_HTTP_RECURSIVE_MAX_DEPTH",
    "verify_cert": "GFARM_HTTP_VERIFY_CERT",
    "async_gfexport": "GFARM_HTTP_ASYNC_GFEXPORT",
    "stateless_mode": "GFARM_HTTP_STATELESS_MODE",
    "oidc_max_attempts": "GFARM_HTTP_OIDC_MAX_ATTEMPTS",
    "oidc_retry_interval": "GFARM_HTTP_OIDC_RETRY_INTERVAL",
    "debug": "GFARM_HTTP_DEBUG",
}

_TOML_SECTION_MAPS: dict[str, dict[str, str]] = {
    "session": {
        "secret": "GFARM_HTTP_SESSION_SECRET",
        "max_age": "GFARM_HTTP_SESSION_MAX_AGE",
        "compress_type": "GFARM_HTTP_SESSION_COMPRESS_TYPE",
        "encrypt": "GFARM_HTTP_SESSION_ENCRYPT",
        "secure": "GFARM_HTTP_SESSION_SECURE",
    },
    "ui": {
        "name": "GFARM_HTTP_UI_NAME",
        "short_name": "GFARM_HTTP_UI_SHORT_NAME",
        "description": "GFARM_HTTP_UI_DESCRIPTION",
        "login_title": "GFARM_HTTP_UI_LOGIN_TITLE",
        "logo_file": "GFARM_HTTP_UI_LOGO_FILE",
        "logo_url": "GFARM_HTTP_UI_LOGO_URL",
        "login_logo_file": "GFARM_HTTP_UI_LOGIN_LOGO_FILE",
        "login_logo_url": "GFARM_HTTP_UI_LOGIN_LOGO_URL",
        "favicon_file": "GFARM_HTTP_UI_FAVICON_FILE",
        "favicon_url": "GFARM_HTTP_UI_FAVICON_URL",
        "apple_touch_icon_file": "GFARM_HTTP_UI_APPLE_TOUCH_ICON_FILE",
        "apple_touch_icon_url": "GFARM_HTTP_UI_APPLE_TOUCH_ICON_URL",
        "manifest_icon_file": "GFARM_HTTP_UI_MANIFEST_ICON_FILE",
        "manifest_icon_url": "GFARM_HTTP_UI_MANIFEST_ICON_URL",
        "templates_dir": "GFARM_HTTP_UI_TEMPLATES_DIR",
    },
    "auth": {
        "sasl_mechanism_for_password": "GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD",
        "allow_anonymous": "GFARM_HTTP_ALLOW_ANONYMOUS",
        "login_type": "GFARM_HTTP_LOGIN_TYPE",
        "anonymous_username": "GFARM_HTTP_ANONYMOUS_USERNAME",
    },
    "redis": {
        "host": "GFARM_HTTP_REDIS_HOST",
        "port": "GFARM_HTTP_REDIS_PORT",
        "db": "GFARM_HTTP_REDIS_DB",
        "ssl": "GFARM_HTTP_REDIS_SSL",
        "ssl_certfile": "GFARM_HTTP_REDIS_SSL_CERTFILE",
        "ssl_keyfile": "GFARM_HTTP_REDIS_SSL_KEYFILE",
        "ssl_ca_certs": "GFARM_HTTP_REDIS_SSL_CA_CERTS",
        "id_prefix": "GFARM_HTTP_REDIS_ID_PREFIX",
        "ttl": "GFARM_HTTP_REDIS_TTL",
        "username": "GFARM_HTTP_REDIS_USERNAME",
        "password": "GFARM_HTTP_REDIS_PASSWORD",
        "lock_ttl": "GFARM_HTTP_REDIS_LOCK_TTL",
        "lock_max_attempts": "GFARM_HTTP_REDIS_LOCK_MAX_ATTEMPTS",
        "lock_interval": "GFARM_HTTP_REDIS_LOCK_INTERVAL",
    },
    "logging": {
        "local_logfile": "GFARM_HTTP_LOCAL_LOGFILE",
        "local_logfile_rotation": "GFARM_HTTP_LOCAL_LOGFILE_ROTATION",
        "local_logfile_retention": "GFARM_HTTP_LOCAL_LOGFILE_RETENTION",
        "local_logfile_compression": "GFARM_HTTP_LOCAL_LOGFILE_COMPRESSION",
        "syslog": "GFARM_HTTP_SYSLOG",
        "syslog_facility": "GFARM_HTTP_SYSLOG_FACILITY",
        "syslog_sock_type": "GFARM_HTTP_SYSLOG_SOCK_TYPE",
        "access_log": "GFARM_HTTP_ACCESS_LOG",
        "audit_log": "GFARM_HTTP_AUDIT_LOG",
    },
}

_TOML_OIDC_MAP: dict[str, str] = {
    "redirect_uri_page": "GFARM_HTTP_OIDC_REDIRECT_URI_PAGE",
    "override_redirect_uri": "GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI",
    "client_id": "GFARM_HTTP_OIDC_CLIENT_ID",
    "client_secret": "GFARM_HTTP_OIDC_CLIENT_SECRET",
    "base_url": "GFARM_HTTP_OIDC_BASE_URL",
    "meta_url": "GFARM_HTTP_OIDC_META_URL",
    "keys_url": "GFARM_HTTP_OIDC_KEYS_URL",
    "logout_url": "GFARM_HTTP_OIDC_LOGOUT_URL",
    "issuers": "GFARM_HTTP_OIDC_ISSUERS",
    "request_scopes": "GFARM_HTTP_OIDC_REQUEST_SCOPES",
    "token_required_scopes": "GFARM_HTTP_OIDC_TOKEN_REQUIRED_SCOPES",
    "allow_gfarm_username": "GFARM_HTTP_OIDC_ALLOW_GFARM_USERNAME",
    "allowed_gfarm_usernames": "GFARM_HTTP_OIDC_ALLOWED_GFARM_USERNAMES",
    "token_verify": "GFARM_HTTP_OIDC_TOKEN_VERIFY",
    "token_min_valid_time_remaining": "GFARM_HTTP_OIDC_TOKEN_MIN_VALID_TIME_REMAINING",
    "token_audience": "GFARM_HTTP_OIDC_TOKEN_AUDIENCE",
    "token_user_claim": "GFARM_HTTP_OIDC_TOKEN_USER_CLAIM",
}


class ConfigError(ValueError):
    """Raised when configuration loading or validation fails."""


def _raise_config_error(message: str, logger_obj: Any = None) -> NoReturn:
    """Log a configuration error when a logger is available and raise ConfigError."""
    if logger_obj is not None:
        logger_obj.error(message)
    raise ConfigError(message)


def _require_existing_file(
    path: str, label: str, logger_obj: Any = None
) -> None:
    """Ensure that a required configuration file path exists and is not a directory."""
    # Allow character devices such as /dev/null (os.path.isfile returns False
    # for them) so callers can run with env vars alone while rejecting dirs.
    if not os.path.exists(path) or os.path.isdir(path):
        _raise_config_error(f"{label} not found: {path}", logger_obj=logger_obj)


@dataclass(frozen=True)
class SessionConfig:
    secret: str
    max_age: int
    compress_type: str
    encrypt: bool
    secure: bool = True


@dataclass(frozen=True)
class UiConfig:
    name: str = "Gfarm-Http-Gateway"
    short_name: str = "Gfarm web"
    description: str = "Gfarm HTTP Gateway"
    login_title: str = "Gfarm file system"
    logo_file: str = ""
    logo_url: str = ""
    login_logo_file: str = ""
    login_logo_url: str = ""
    favicon_file: str = ""
    favicon_url: str = ""
    apple_touch_icon_file: str = ""
    apple_touch_icon_url: str = ""
    manifest_icon_file: str = ""
    manifest_icon_url: str = ""
    templates_dir: str = ""


@dataclass(frozen=True)
class AuthConfig:
    sasl_mechanism_for_password: str
    allow_anonymous: bool
    anonymous_username: str
    login_type: str = "oidc"


@dataclass(frozen=True)
class OidcProviderConfig:
    id: str
    display_name: str
    redirect_uri_page: str
    override_redirect_uri: str
    client_id: str
    client_secret: str | None
    base_url: str
    meta_url: str
    keys_url: str | None
    logout_url: str | None
    issuers: list[str] | None = None
    request_scopes: list[str] | None = None
    token_required_scopes: list[str] | None = None
    allow_gfarm_username: bool = False
    allowed_gfarm_usernames: list[str] | None = None
    token_verify: bool = True
    token_min_valid_time_remaining: int = 60
    token_audience: str | None = None
    token_user_claim: str = "sub"


@dataclass(frozen=True)
class RedisConfig:
    host: str
    port: int
    db: int
    ssl: bool
    ssl_certfile: str | None
    ssl_keyfile: str | None
    ssl_ca_certs: str | None
    id_prefix: str
    ttl: int
    username: str | None
    password: str | None
    lock_ttl: int
    lock_max_attempts: int
    lock_interval: float


@dataclass(frozen=True)
class LoggingConfig:
    local_logfile: str | None
    local_logfile_rotation: str
    local_logfile_retention: str
    local_logfile_compression: str | None
    syslog: str | tuple[str, int] | None
    syslog_facility: str | int
    syslog_sock_type: socket.SocketKind
    access_log: bool = False
    audit_log: bool = True


@dataclass(frozen=True)
class AppConfig:
    debug: bool
    gfarm_config_file: str | None
    origins: list[str]
    tmpdir: str
    recursive_max_depth: int
    verify_cert: bool | str
    async_gfexport: bool
    stateless_mode: bool
    oidc_max_attempts: int
    oidc_retry_interval: float
    session: SessionConfig
    ui: UiConfig
    auth: AuthConfig
    oidc_providers: list[OidcProviderConfig]
    redis: RedisConfig
    logging: LoggingConfig

    @property
    def oidc(self) -> OidcProviderConfig:
        """Return the first (default) OpenID Connect provider."""
        return self.oidc_providers[0]


def str2bool(s: Any) -> bool:
    if isinstance(s, bool):
        return s
    return str(s).lower() in ("1", "yes", "true", "on", "enable")


def str2list(s: Any) -> list[str]:
    if isinstance(s, list):
        return [str(item) for item in s]
    return str(s).split(",")


def str2none(s: Any) -> str | None:
    if not s:  # "" or None or False or not 0
        return None
    if not isinstance(s, str):
        return None
    if s.lower() == "none":
        return None
    return s


def parse_syslog_address(val: Any) -> str | tuple[str, int] | None:
    if not val:
        return None
    if isinstance(val, bool):
        return "/dev/log" if val else None
    text = str(val).strip()
    if text.startswith("/"):
        return text
    if ":" in text:
        host, port = text.rsplit(":", 1)
        try:
            return (host, int(port))
        except ValueError:
            pass
    return "/dev/log" if str2bool(text) else None


def resolve_config_file(env: Mapping[str, str] | None = None) -> str:
    env_map = os.environ if env is None else env
    explicit = env_map.get("GFARM_HTTP_CONFIG_FILE")
    if explicit:
        return explicit
    if os.path.exists(DEFAULT_TOML_CONFIG_FILE):
        return DEFAULT_TOML_CONFIG_FILE
    return DEFAULT_LEGACY_CONFIG_FILE


def load_legacy_config_from_file(fpath: str | os.PathLike[str]) -> dict[str, str]:
    data: dict[str, str] = {}
    prefix = CONFIG_KEY_PREFIX
    with open(fpath, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and "=" in line:
                key, value = line.split("=", 1)
                if not key.startswith(prefix):
                    continue
                try:
                    # Convert:
                    #    "VALUE" # comment
                    # -> VALUE
                    value = shlex.split(f"{value}")[0]
                except Exception:
                    pass
                data[key] = value
    return data


def _extract_toml_section(
    raw_toml: Mapping[str, Any],
    section: str,
    key_map: Mapping[str, str],
    dest: MutableMapping[str, Any],
) -> None:
    if section not in raw_toml:
        return
    section_data = raw_toml[section]
    if not isinstance(section_data, Mapping):
        raise ConfigError(f"TOML section [{section}] must be a table")
    for toml_key, legacy_key in key_map.items():
        if toml_key in section_data:
            dest[legacy_key] = section_data[toml_key]


def _extract_oidc_entry(oidc_entry: Mapping[str, Any]) -> dict[str, Any]:
    extracted: dict[str, Any] = {}
    for toml_key, legacy_key in _TOML_OIDC_MAP.items():
        if toml_key in oidc_entry:
            extracted[legacy_key] = oidc_entry[toml_key]
    if "GFARM_HTTP_OIDC_ISSUERS" not in extracted and "issuer" in oidc_entry:
        extracted["GFARM_HTTP_OIDC_ISSUERS"] = oidc_entry["issuer"]
    if (
        "GFARM_HTTP_OIDC_REQUEST_SCOPES" not in extracted
        and "request_scope" in oidc_entry
    ):
        extracted["GFARM_HTTP_OIDC_REQUEST_SCOPES"] = oidc_entry["request_scope"]
    if "id" in oidc_entry:
        extracted["_OIDC_ID"] = str(oidc_entry["id"])
    if "display_name" in oidc_entry:
        extracted["_OIDC_DISPLAY_NAME"] = str(oidc_entry["display_name"])
    return extracted


def load_toml_config_from_file(fpath: str | os.PathLike[str]) -> dict[str, Any]:
    try:
        with open(fpath, "rb") as f:
            raw_toml = tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML syntax in {fpath}: {exc}") from exc

    data: dict[str, Any] = {}
    for toml_key, legacy_key in _TOML_TOP_LEVEL_MAP.items():
        if toml_key in raw_toml:
            data[legacy_key] = raw_toml[toml_key]

    if "token" in raw_toml:
        raise ConfigError(
            "TOML section [token] is no longer supported; move token_verify, "
            "token_min_valid_time_remaining, token_audience, and token_user_claim "
            "into [[oidc]]"
        )

    for section, key_map in _TOML_SECTION_MAPS.items():
        _extract_toml_section(raw_toml, section, key_map, data)

    oidc_entries = raw_toml.get("oidc")
    if oidc_entries is not None:
        if not isinstance(oidc_entries, list) or not all(
            isinstance(item, Mapping) for item in oidc_entries
        ):
            raise ConfigError("TOML [[oidc]] must be an array of tables")
        if len(oidc_entries) == 0:
            raise ConfigError("TOML [[oidc]] must contain at least one provider")
        provider_dicts = [_extract_oidc_entry(entry) for entry in oidc_entries]
        data["_OIDC_PROVIDERS"] = provider_dicts
        # Populate top-level GFARM_HTTP_OIDC_* from the first provider so
        # GFARM_HTTP_OIDC_* env overrides and validation apply uniformly.
        data.update(provider_dicts[0])

    return data


def load_config_from_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    env_map = os.environ if env is None else env
    config: dict[str, str] = {}
    prefix = CONFIG_KEY_PREFIX
    for key, value in env_map.items():
        if key.startswith(prefix):
            config[key] = value
    return config


def validate_conf(
    data: Mapping[str, Any],
    required_keys: Sequence[str],
    logger_obj: Any = None,
    non_empty_keys: Sequence[str] = (),
) -> None:
    non_empty_set = set(non_empty_keys)
    last_err: str | None = None
    for key in required_keys:
        if key not in data:
            last_err = f"REQUIRED: {key}"
            if logger_obj is not None:
                logger_obj.error(last_err)
        elif key in non_empty_set and data[key] in ("", None, []):
            last_err = f"REQUIRED (non-empty): {key}"
            if logger_obj is not None:
                logger_obj.error(last_err)
    if last_err:
        raise ConfigError(last_err)


def format_conf(data: MutableMapping[str, Any], required_keys: Sequence[str]) -> None:
    for key in required_keys:
        val = data[key]
        if isinstance(val, str):
            data[key] = val.format(**data)


def _parse_int_or_fallback(
    value: Any,
    fallback: int,
    warn_label: str,
    logger_obj: Any = None,
) -> int:
    try:
        return int(value)
    except Exception as exc:
        if logger_obj is not None:
            logger_obj.warning(f"Invalid value for {warn_label}: {exc}")
        return fallback


_OIDC_REQUIRED_KEYS: tuple[str, ...] = tuple(
    key for key in CONF_REQUIRED_KEYS if key.startswith("GFARM_HTTP_OIDC_")
)
_OIDC_NON_EMPTY_KEYS: tuple[str, ...] = tuple(
    key for key in CONF_NON_EMPTY_KEYS if key.startswith("GFARM_HTTP_OIDC_")
)


def _parse_str_list(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        items = [str(item).strip() for item in raw if str(item).strip()]
        return items or None
    text = str2none(raw)
    return str2list(text) if text else None


def _parse_scope_list(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        items = [
            part
            for item in raw
            for part in str(item).replace(",", " ").split()
            if part
        ]
        return items or None
    text = str2none(raw)
    if not text:
        return None
    items = [part for part in text.replace(",", " ").split() if part]
    return items or None


def _build_oidc_provider(
    data: Mapping[str, Any],
    logger_obj: Any = None,
) -> OidcProviderConfig:
    validate_conf(
        data,
        _OIDC_REQUIRED_KEYS,
        logger_obj=logger_obj,
        non_empty_keys=_OIDC_NON_EMPTY_KEYS,
    )
    provider_id = str(data["_OIDC_ID"]).strip()
    if not provider_id:
        raise ConfigError("[[oidc]].id must not be empty")
    return OidcProviderConfig(
        id=provider_id,
        display_name=str(data["_OIDC_DISPLAY_NAME"]),
        redirect_uri_page=str(data["GFARM_HTTP_OIDC_REDIRECT_URI_PAGE"]),
        override_redirect_uri=str(data["GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI"]),
        client_id=str(data["GFARM_HTTP_OIDC_CLIENT_ID"]),
        client_secret=str2none(data["GFARM_HTTP_OIDC_CLIENT_SECRET"]),
        base_url=str(data["GFARM_HTTP_OIDC_BASE_URL"]),
        meta_url=str(data["GFARM_HTTP_OIDC_META_URL"]),
        keys_url=str2none(data["GFARM_HTTP_OIDC_KEYS_URL"]),
        logout_url=str2none(data["GFARM_HTTP_OIDC_LOGOUT_URL"]),
        issuers=_parse_str_list(data.get("GFARM_HTTP_OIDC_ISSUERS")),
        request_scopes=_parse_scope_list(data.get("GFARM_HTTP_OIDC_REQUEST_SCOPES")),
        token_required_scopes=_parse_scope_list(
            data.get("GFARM_HTTP_OIDC_TOKEN_REQUIRED_SCOPES")
        ),
        allow_gfarm_username=str2bool(
            data.get("GFARM_HTTP_OIDC_ALLOW_GFARM_USERNAME", False)
        ),
        allowed_gfarm_usernames=_parse_scope_list(
            data.get("GFARM_HTTP_OIDC_ALLOWED_GFARM_USERNAMES")
        ),
        token_verify=str2bool(data.get("GFARM_HTTP_OIDC_TOKEN_VERIFY", True)),
        token_min_valid_time_remaining=int(
            data.get("GFARM_HTTP_OIDC_TOKEN_MIN_VALID_TIME_REMAINING", 60)
        ),
        token_audience=str2none(data.get("GFARM_HTTP_OIDC_TOKEN_AUDIENCE")),
        token_user_claim=str(data.get("GFARM_HTTP_OIDC_TOKEN_USER_CLAIM", "sub")),
    )


def _build_oidc_providers(
    data: Mapping[str, Any],
    default_oidc_template: Mapping[str, Any],
    logger_obj: Any = None,
) -> list[OidcProviderConfig]:
    # First provider reflects top-level data (including GFARM_HTTP_OIDC_* overrides).
    providers = [_build_oidc_provider(data, logger_obj=logger_obj)]
    raw_extra = data.get("_OIDC_PROVIDERS", [])[1:]
    for entry in raw_extra:
        merged_entry = dict(default_oidc_template)
        merged_entry.update(entry)
        providers.append(_build_oidc_provider(merged_entry, logger_obj=logger_obj))

    seen_ids: set[str] = set()
    for p in providers:
        if p.id in seen_ids:
            raise ConfigError(f"Duplicate [[oidc]] id: {p.id}")
        seen_ids.add(p.id)
    return providers


def _build_app_config(
    data: Mapping[str, Any],
    env_map: Mapping[str, str],
    default_oidc_template: Mapping[str, Any],
    logger_obj: Any = None,
) -> AppConfig:
    debug = str2bool(data["GFARM_HTTP_DEBUG"])
    gfarm_config_file = str2none(data["GFARM_HTTP_GFARM_CONFIG_FILE"])
    origins = str2list(data["GFARM_HTTP_ORIGINS"])
    tmpdir = str(data["GFARM_HTTP_TMPDIR"])

    session_secret = str(data["GFARM_HTTP_SESSION_SECRET"])
    session_encrypt = str2bool(data["GFARM_HTTP_SESSION_ENCRYPT"])
    session_secure = str2bool(data.get("GFARM_HTTP_SESSION_SECURE", True))
    ui_cfg = UiConfig(
        name=str(data.get("GFARM_HTTP_UI_NAME", "Gfarm-Http-Gateway")),
        short_name=str(data.get("GFARM_HTTP_UI_SHORT_NAME", "Gfarm web")),
        description=str(data.get("GFARM_HTTP_UI_DESCRIPTION", "Gfarm HTTP Gateway")),
        login_title=str(data.get("GFARM_HTTP_UI_LOGIN_TITLE", "Gfarm file system")),
        logo_file=str(data.get("GFARM_HTTP_UI_LOGO_FILE", "")),
        logo_url=str(data.get("GFARM_HTTP_UI_LOGO_URL", "")),
        login_logo_file=str(data.get("GFARM_HTTP_UI_LOGIN_LOGO_FILE", "")),
        login_logo_url=str(data.get("GFARM_HTTP_UI_LOGIN_LOGO_URL", "")),
        favicon_file=str(data.get("GFARM_HTTP_UI_FAVICON_FILE", "")),
        favicon_url=str(data.get("GFARM_HTTP_UI_FAVICON_URL", "")),
        apple_touch_icon_file=str(data.get("GFARM_HTTP_UI_APPLE_TOUCH_ICON_FILE", "")),
        apple_touch_icon_url=str(data.get("GFARM_HTTP_UI_APPLE_TOUCH_ICON_URL", "")),
        manifest_icon_file=str(data.get("GFARM_HTTP_UI_MANIFEST_ICON_FILE", "")),
        manifest_icon_url=str(data.get("GFARM_HTTP_UI_MANIFEST_ICON_URL", "")),
        templates_dir=str(data.get("GFARM_HTTP_UI_TEMPLATES_DIR", "")),
    )
    session_compress_type = str(data["GFARM_HTTP_SESSION_COMPRESS_TYPE"])
    session_max_age = _parse_int_or_fallback(
        data["GFARM_HTTP_SESSION_MAX_AGE"],
        60 * 60 * 24,
        warn_label="SESSION_MAX_AGE",
        logger_obj=logger_obj,
    )

    recursive_max_depth = _parse_int_or_fallback(
        data["GFARM_HTTP_RECURSIVE_MAX_DEPTH"],
        16,
        warn_label="RECURSIVE_MAX_DEPTH",
        logger_obj=logger_obj,
    )

    verify_cert: bool | str = str2bool(data["GFARM_HTTP_VERIFY_CERT"])
    verify_path = env_map.get("REQUESTS_CA_BUNDLE")
    if verify_path is not None:
        verify_cert = verify_path

    async_gfexport = str2bool(data["GFARM_HTTP_ASYNC_GFEXPORT"])
    stateless_mode = str2bool(data.get("GFARM_HTTP_STATELESS_MODE", False))
    if stateless_mode and not session_encrypt:
        _raise_config_error(
            "GFARM_HTTP_STATELESS_MODE=true requires GFARM_HTTP_SESSION_ENCRYPT=true",
            logger_obj=logger_obj,
        )

    login_type = str(data["GFARM_HTTP_LOGIN_TYPE"]).strip().lower()
    if login_type not in ("oidc", "password"):
        _raise_config_error(
            f"Invalid GFARM_HTTP_LOGIN_TYPE: {data['GFARM_HTTP_LOGIN_TYPE']} "
            "(expected 'oidc' or 'password')",
            logger_obj=logger_obj,
        )

    auth = AuthConfig(
        sasl_mechanism_for_password=str(data["GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD"]),
        allow_anonymous=str2bool(data["GFARM_HTTP_ALLOW_ANONYMOUS"]),
        anonymous_username=str(data["GFARM_HTTP_ANONYMOUS_USERNAME"]),
        login_type=login_type,
    )

    oidc_providers = _build_oidc_providers(
        data, default_oidc_template, logger_obj=logger_obj
    )

    token_issuers = _parse_str_list(data.get("GFARM_HTTP_TOKEN_ISSUERS"))
    # Legacy .conf fallback: apply GFARM_HTTP_TOKEN_ISSUERS to the single OIDC
    # provider when [[oidc]].issuers / GFARM_HTTP_OIDC_ISSUERS is not set.
    if (
        token_issuers is not None
        and len(oidc_providers) == 1
        and oidc_providers[0].issuers is None
    ):
        oidc_providers = [replace(oidc_providers[0], issuers=token_issuers)]

    redis_ttl = session_max_age
    if "GFARM_HTTP_REDIS_TTL" in data:
        try:
            redis_ttl = int(data["GFARM_HTTP_REDIS_TTL"])
        except Exception:
            redis_ttl = session_max_age

    redis = RedisConfig(
        host=str(data["GFARM_HTTP_REDIS_HOST"]),
        port=int(data["GFARM_HTTP_REDIS_PORT"]),
        db=int(data["GFARM_HTTP_REDIS_DB"]),
        ssl=str2bool(data["GFARM_HTTP_REDIS_SSL"]),
        ssl_certfile=str2none(data["GFARM_HTTP_REDIS_SSL_CERTFILE"]),
        ssl_keyfile=str2none(data["GFARM_HTTP_REDIS_SSL_KEYFILE"]),
        ssl_ca_certs=str2none(data["GFARM_HTTP_REDIS_SSL_CA_CERTS"]),
        id_prefix=str(data["GFARM_HTTP_REDIS_ID_PREFIX"]),
        ttl=redis_ttl,
        username=str2none(data["GFARM_HTTP_REDIS_USERNAME"]),
        password=str2none(data["GFARM_HTTP_REDIS_PASSWORD"]),
        lock_ttl=int(data["GFARM_HTTP_REDIS_LOCK_TTL"]),
        lock_max_attempts=int(data["GFARM_HTTP_REDIS_LOCK_MAX_ATTEMPTS"]),
        lock_interval=float(data["GFARM_HTTP_REDIS_LOCK_INTERVAL"]),
    )

    raw_compression = data["GFARM_HTTP_LOCAL_LOGFILE_COMPRESSION"]
    local_logfile_compression = str(raw_compression) if raw_compression else None

    raw_sock_type = str(data["GFARM_HTTP_SYSLOG_SOCK_TYPE"]).lower()
    syslog_sock_type = (
        socket.SOCK_STREAM if raw_sock_type == "tcp" else socket.SOCK_DGRAM
    )

    logging_cfg = LoggingConfig(
        local_logfile=str2none(data["GFARM_HTTP_LOCAL_LOGFILE"]),
        local_logfile_rotation=str(data["GFARM_HTTP_LOCAL_LOGFILE_ROTATION"]),
        local_logfile_retention=str(data["GFARM_HTTP_LOCAL_LOGFILE_RETENTION"]),
        local_logfile_compression=local_logfile_compression,
        syslog=parse_syslog_address(
            data["GFARM_HTTP_SYSLOG"]
            if isinstance(data["GFARM_HTTP_SYSLOG"], bool)
            else str2none(data["GFARM_HTTP_SYSLOG"])
        ),
        syslog_facility=data["GFARM_HTTP_SYSLOG_FACILITY"],
        syslog_sock_type=syslog_sock_type,
        access_log=str2bool(data.get("GFARM_HTTP_ACCESS_LOG", False)),
        audit_log=str2bool(data.get("GFARM_HTTP_AUDIT_LOG", True)),
    )

    return AppConfig(
        debug=debug,
        gfarm_config_file=gfarm_config_file,
        origins=origins,
        tmpdir=tmpdir,
        recursive_max_depth=recursive_max_depth,
        verify_cert=verify_cert,
        async_gfexport=async_gfexport,
        stateless_mode=stateless_mode,
        oidc_max_attempts=int(data["GFARM_HTTP_OIDC_MAX_ATTEMPTS"]),
        oidc_retry_interval=float(data["GFARM_HTTP_OIDC_RETRY_INTERVAL"]),
        session=SessionConfig(
            secret=session_secret,
            max_age=session_max_age,
            compress_type=session_compress_type,
            encrypt=session_encrypt,
            secure=session_secure,
        ),
        ui=ui_cfg,
        auth=auth,
        oidc_providers=oidc_providers,
        redis=redis,
        logging=logging_cfg,
    )


_LEGACY_TOKEN_KEY_MAP: dict[str, str] = {
    "GFARM_HTTP_TOKEN_VERIFY": "GFARM_HTTP_OIDC_TOKEN_VERIFY",
    "GFARM_HTTP_TOKEN_MIN_VALID_TIME_REMAINING": (
        "GFARM_HTTP_OIDC_TOKEN_MIN_VALID_TIME_REMAINING"
    ),
    "GFARM_HTTP_TOKEN_AUDIENCE": "GFARM_HTTP_OIDC_TOKEN_AUDIENCE",
    "GFARM_HTTP_TOKEN_USER_CLAIM": "GFARM_HTTP_OIDC_TOKEN_USER_CLAIM",
}


def _apply_legacy_token_fallback(
    merged_dict: MutableMapping[str, Any], source: Mapping[str, Any]
) -> None:
    for legacy_key, new_key in _LEGACY_TOKEN_KEY_MAP.items():
        if new_key not in source and legacy_key in source:
            merged_dict[new_key] = source[legacy_key]


def load_config(
    conf_file: str | None = None,
    env: Mapping[str, str] | None = None,
    logger_obj: Any = None,
    default_file: str | os.PathLike[str] | None = None,
) -> AppConfig:
    env_map = os.environ if env is None else env
    resolved_file = resolve_config_file(env_map) if conf_file is None else conf_file

    _require_existing_file(resolved_file, "Config file", logger_obj=logger_obj)

    # First load built-in defaults, then overlay user config and environment variables.
    defaults_path = DEFAULT_TOML_VALUES_FILE if default_file is None else default_file
    merged_dict: dict[str, Any] = load_toml_config_from_file(defaults_path)
    default_oidc_template = dict(merged_dict.get("_OIDC_PROVIDERS", [{}])[0])

    suffixes = {s.lower() for s in Path(resolved_file).suffixes}
    is_toml = ".toml" in suffixes
    user_dict = (
        load_toml_config_from_file(resolved_file)
        if is_toml
        else load_legacy_config_from_file(resolved_file)
    )
    merged_dict.update(user_dict)
    _apply_legacy_token_fallback(merged_dict, user_dict)

    env_dict = load_config_from_env(env_map)
    merged_dict.update(env_dict)
    _apply_legacy_token_fallback(merged_dict, env_dict)
    validate_conf(
        merged_dict,
        CONF_REQUIRED_KEYS,
        logger_obj=logger_obj,
        non_empty_keys=CONF_NON_EMPTY_KEYS,
    )
    if not is_toml:
        format_keys = [
            *CONF_REQUIRED_KEYS,
            *(
                k
                for k in ("GFARM_HTTP_TOKEN_ISSUERS", "GFARM_HTTP_OIDC_ISSUERS")
                if k in merged_dict
            ),
        ]
        format_conf(merged_dict, format_keys)
    app_config = _build_app_config(
        merged_dict, env_map, default_oidc_template, logger_obj=logger_obj
    )
    if app_config.gfarm_config_file is None:
        _raise_config_error(
            "REQUIRED (non-empty): GFARM_HTTP_GFARM_CONFIG_FILE",
            logger_obj=logger_obj,
        )
    _require_existing_file(
        app_config.gfarm_config_file,
        "Gfarm client config file",
        logger_obj=logger_obj,
    )
    return app_config
