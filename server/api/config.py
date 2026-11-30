"""Configuration loading, validation, and typed dataclasses for gfarm-http-gateway."""

from __future__ import annotations

import logging
import logging.handlers
import os
import shlex
import socket
import tomllib
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_KEY_PREFIX = "GFARM_HTTP_"
DEFAULT_TOML_VALUES_FILE = Path(__file__).resolve().with_name("config-default.toml")
DEFAULT_TOML_CONFIG_FILE = "gfarm-http-gateway.toml"
DEFAULT_LEGACY_CONFIG_FILE = "gfarm-http-gateway.conf"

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
    "GFARM_HTTP_TOKEN_VERIFY",
    "GFARM_HTTP_TOKEN_MIN_VALID_TIME_REMAINING",
    "GFARM_HTTP_TOKEN_AUDIENCE",
    "GFARM_HTTP_TOKEN_ISSUERS",
    "GFARM_HTTP_TOKEN_USER_CLAIM",
    "GFARM_HTTP_VERIFY_CERT",
    "GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD",
    "GFARM_HTTP_ALLOW_ANONYMOUS",
    "GFARM_HTTP_ASYNC_GFEXPORT",
    "GFARM_HTTP_SESSION_MAX_AGE",
    "GFARM_HTTP_RECURSIVE_MAX_DEPTH",
    "GFARM_HTTP_TMPDIR",
)

# Mapping from TOML section/key path to legacy GFARM_HTTP_* key name.
_TOML_TOP_LEVEL_MAP: dict[str, str] = {
    "gfarm_config_file": "GFARM_HTTP_GFARM_CONFIG_FILE",
    "origins": "GFARM_HTTP_ORIGINS",
    "tmpdir": "GFARM_HTTP_TMPDIR",
    "recursive_max_depth": "GFARM_HTTP_RECURSIVE_MAX_DEPTH",
    "verify_cert": "GFARM_HTTP_VERIFY_CERT",
    "async_gfexport": "GFARM_HTTP_ASYNC_GFEXPORT",
    "debug": "GFARM_HTTP_DEBUG",
}

_TOML_SECTION_MAPS: dict[str, dict[str, str]] = {
    "session": {
        "secret": "GFARM_HTTP_SESSION_SECRET",
        "max_age": "GFARM_HTTP_SESSION_MAX_AGE",
        "compress_type": "GFARM_HTTP_SESSION_COMPRESS_TYPE",
        "encrypt": "GFARM_HTTP_SESSION_ENCRYPT",
    },
    "auth": {
        "sasl_mechanism_for_password": "GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD",
        "allow_anonymous": "GFARM_HTTP_ALLOW_ANONYMOUS",
        "anonymous_username": "GFARM_HTTP_ANONYMOUS_USERNAME",
    },
    "token": {
        "verify": "GFARM_HTTP_TOKEN_VERIFY",
        "min_valid_time_remaining": "GFARM_HTTP_TOKEN_MIN_VALID_TIME_REMAINING",
        "audience": "GFARM_HTTP_TOKEN_AUDIENCE",
        "issuers": "GFARM_HTTP_TOKEN_ISSUERS",
        "user_claim": "GFARM_HTTP_TOKEN_USER_CLAIM",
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
    "max_attempts": "GFARM_HTTP_OIDC_MAX_ATTEMPTS",
    "retry_interval": "GFARM_HTTP_OIDC_RETRY_INTERVAL",
}


class ConfigError(ValueError):
    """Raised when configuration loading or validation fails."""


@dataclass(frozen=True)
class SessionConfig:
    secret: str
    max_age: int
    compress_type: str
    encrypt: bool


@dataclass(frozen=True)
class AuthConfig:
    sasl_mechanism_for_password: str
    allow_anonymous: bool
    anonymous_username: str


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
    max_attempts: int
    retry_interval: float


@dataclass(frozen=True)
class TokenConfig:
    verify: bool
    min_valid_time_remaining: int
    audience: str | None
    issuers: list[str] | None
    user_claim: str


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


@dataclass(frozen=True)
class AppConfig:
    debug: bool
    gfarm_config_file: str | None
    origins: list[str]
    tmpdir: str
    recursive_max_depth: int
    verify_cert: bool | str
    async_gfexport: bool
    session: SessionConfig
    auth: AuthConfig
    oidc: OidcProviderConfig
    token: TokenConfig
    redis: RedisConfig
    logging: LoggingConfig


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
        if len(oidc_entries) > 1:
            raise ConfigError("Multiple [[oidc]] providers are not supported yet")
        oidc_entry = oidc_entries[0]
        for toml_key, legacy_key in _TOML_OIDC_MAP.items():
            if toml_key in oidc_entry:
                data[legacy_key] = oidc_entry[toml_key]
        if "id" in oidc_entry:
            data["_OIDC_ID"] = str(oidc_entry["id"])
        if "display_name" in oidc_entry:
            data["_OIDC_DISPLAY_NAME"] = str(oidc_entry["display_name"])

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
) -> None:
    last_err: str | None = None
    for key in required_keys:
        if key not in data:
            last_err = f"REQUIRED: {key}"
            if logger_obj is not None:
                logger_obj.error(last_err)
    if last_err:
        raise ConfigError(last_err)


def format_conf(data: MutableMapping[str, Any], required_keys: Sequence[str]) -> None:
    for key in required_keys:
        val = data[key]
        if isinstance(val, str):
            data[key] = val.format(**data)


def _get_int(
    data: Mapping[str, Any],
    key: str,
    default: int,
    warn_label: str | None = None,
    logger_obj: Any = None,
) -> int:
    if key not in data:
        return default
    try:
        return int(data[key])
    except Exception as exc:
        if warn_label and logger_obj is not None:
            logger_obj.warning(f"Invalid value for {warn_label}: {exc}")
        return default


def _get_float(data: Mapping[str, Any], key: str, default: float) -> float:
    if key not in data:
        return default
    try:
        return float(data[key])
    except Exception:
        return default


def _build_app_config(
    data: Mapping[str, Any],
    env_map: Mapping[str, str],
    logger_obj: Any = None,
) -> AppConfig:
    debug = str2bool(data["GFARM_HTTP_DEBUG"])
    gfarm_config_file = str2none(data["GFARM_HTTP_GFARM_CONFIG_FILE"])
    origins = str2list(data["GFARM_HTTP_ORIGINS"])
    tmpdir = str(data["GFARM_HTTP_TMPDIR"])

    session_secret = str(data["GFARM_HTTP_SESSION_SECRET"])
    session_encrypt = str2bool(data["GFARM_HTTP_SESSION_ENCRYPT"])
    session_compress_type = str(data["GFARM_HTTP_SESSION_COMPRESS_TYPE"])
    session_max_age = _get_int(
        data,
        "GFARM_HTTP_SESSION_MAX_AGE",
        60 * 60 * 24,
        warn_label="SESSION_MAX_AGE",
        logger_obj=logger_obj,
    )

    recursive_max_depth = _get_int(
        data,
        "GFARM_HTTP_RECURSIVE_MAX_DEPTH",
        16,
        warn_label="SESSION_MAX_AGE",
        logger_obj=logger_obj,
    )

    verify_cert: bool | str = str2bool(data["GFARM_HTTP_VERIFY_CERT"])
    verify_path = env_map.get("REQUESTS_CA_BUNDLE")
    if verify_path is not None:
        verify_cert = verify_path

    async_gfexport = str2bool(data["GFARM_HTTP_ASYNC_GFEXPORT"])

    auth = AuthConfig(
        sasl_mechanism_for_password=str(data["GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD"]),
        allow_anonymous=str2bool(data["GFARM_HTTP_ALLOW_ANONYMOUS"]),
        anonymous_username=str(data.get("GFARM_HTTP_ANONYMOUS_USERNAME", "Guest")),
    )

    oidc = OidcProviderConfig(
        id=str(data.get("_OIDC_ID", "default")),
        display_name=str(data.get("_OIDC_DISPLAY_NAME", "OpenID provider")),
        redirect_uri_page=str(data["GFARM_HTTP_OIDC_REDIRECT_URI_PAGE"]),
        override_redirect_uri=str(data["GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI"]),
        client_id=str(data["GFARM_HTTP_OIDC_CLIENT_ID"]),
        client_secret=str2none(data["GFARM_HTTP_OIDC_CLIENT_SECRET"]),
        base_url=str(data["GFARM_HTTP_OIDC_BASE_URL"]),
        meta_url=str(data["GFARM_HTTP_OIDC_META_URL"]),
        keys_url=str2none(data["GFARM_HTTP_OIDC_KEYS_URL"]),
        logout_url=str2none(data["GFARM_HTTP_OIDC_LOGOUT_URL"]),
        max_attempts=_get_int(data, "GFARM_HTTP_OIDC_MAX_ATTEMPTS", 3),
        retry_interval=_get_float(data, "GFARM_HTTP_OIDC_RETRY_INTERVAL", 0.5),
    )

    raw_issuers = data["GFARM_HTTP_TOKEN_ISSUERS"]
    token_issuers: list[str] | None
    if isinstance(raw_issuers, list):
        token_issuers = [str(item) for item in raw_issuers] if raw_issuers else None
    else:
        issuers_str = str2none(raw_issuers)
        token_issuers = str2list(issuers_str) if issuers_str else None

    token = TokenConfig(
        verify=str2bool(data["GFARM_HTTP_TOKEN_VERIFY"]),
        min_valid_time_remaining=int(data["GFARM_HTTP_TOKEN_MIN_VALID_TIME_REMAINING"]),
        audience=str2none(data["GFARM_HTTP_TOKEN_AUDIENCE"]),
        issuers=token_issuers,
        user_claim=str(data["GFARM_HTTP_TOKEN_USER_CLAIM"]),
    )

    redis = RedisConfig(
        host=str(data.get("GFARM_HTTP_REDIS_HOST", "gfarm-redis")),
        port=_get_int(data, "GFARM_HTTP_REDIS_PORT", 6379),
        db=_get_int(data, "GFARM_HTTP_REDIS_DB", 0),
        ssl=str2bool(data.get("GFARM_HTTP_REDIS_SSL", False)),
        ssl_certfile=str2none(data.get("GFARM_HTTP_REDIS_SSL_CERTFILE")),
        ssl_keyfile=str2none(data.get("GFARM_HTTP_REDIS_SSL_KEYFILE")),
        ssl_ca_certs=str2none(data.get("GFARM_HTTP_REDIS_SSL_CA_CERTS")),
        id_prefix=str(data.get("GFARM_HTTP_REDIS_ID_PREFIX", "")),
        ttl=_get_int(data, "GFARM_HTTP_REDIS_TTL", session_max_age),
        username=str2none(data.get("GFARM_HTTP_REDIS_USERNAME")),
        password=str2none(data.get("GFARM_HTTP_REDIS_PASSWORD")),
        lock_ttl=_get_int(data, "GFARM_HTTP_REDIS_LOCK_TTL", 5),
        lock_max_attempts=_get_int(data, "GFARM_HTTP_REDIS_LOCK_MAX_ATTEMPTS", 10),
        lock_interval=_get_float(data, "GFARM_HTTP_REDIS_LOCK_INTERVAL", 1.0),
    )

    raw_compression = data.get("GFARM_HTTP_LOCAL_LOGFILE_COMPRESSION")
    local_logfile_compression = str(raw_compression) if raw_compression else None

    raw_sock_type = str(data.get("GFARM_HTTP_SYSLOG_SOCK_TYPE", "udp")).lower()
    syslog_sock_type = (
        socket.SOCK_STREAM if raw_sock_type == "tcp" else socket.SOCK_DGRAM
    )

    logging_cfg = LoggingConfig(
        local_logfile=str2none(data.get("GFARM_HTTP_LOCAL_LOGFILE")),
        local_logfile_rotation=str(
            data.get("GFARM_HTTP_LOCAL_LOGFILE_ROTATION", "100 MB")
        ),
        local_logfile_retention=str(
            data.get("GFARM_HTTP_LOCAL_LOGFILE_RETENTION", "10 days")
        ),
        local_logfile_compression=local_logfile_compression,
        syslog=parse_syslog_address(
            data.get("GFARM_HTTP_SYSLOG")
            if isinstance(data.get("GFARM_HTTP_SYSLOG"), bool)
            else str2none(data.get("GFARM_HTTP_SYSLOG"))
        ),
        syslog_facility=data.get(
            "GFARM_HTTP_SYSLOG_FACILITY",
            logging.handlers.SysLogHandler.LOG_LOCAL0,
        ),
        syslog_sock_type=syslog_sock_type,
    )

    return AppConfig(
        debug=debug,
        gfarm_config_file=gfarm_config_file,
        origins=origins,
        tmpdir=tmpdir,
        recursive_max_depth=recursive_max_depth,
        verify_cert=verify_cert,
        async_gfexport=async_gfexport,
        session=SessionConfig(
            secret=session_secret,
            max_age=session_max_age,
            compress_type=session_compress_type,
            encrypt=session_encrypt,
        ),
        auth=auth,
        oidc=oidc,
        token=token,
        redis=redis,
        logging=logging_cfg,
    )


def load_config(
    conf_file: str | None = None,
    env: Mapping[str, str] | None = None,
    logger_obj: Any = None,
    default_file: str | os.PathLike[str] | None = None,
) -> AppConfig:
    env_map = os.environ if env is None else env
    resolved_file = resolve_config_file(env_map) if conf_file is None else conf_file

    # First load built-in defaults, then overlay user config and environment variables.
    defaults_path = DEFAULT_TOML_VALUES_FILE if default_file is None else default_file
    merged_dict: dict[str, Any] = load_toml_config_from_file(defaults_path)

    suffixes = {s.lower() for s in Path(resolved_file).suffixes}
    is_toml = ".toml" in suffixes
    if os.path.exists(resolved_file):
        user_dict = (
            load_toml_config_from_file(resolved_file)
            if is_toml
            else load_legacy_config_from_file(resolved_file)
        )
        merged_dict.update(user_dict)

    merged_dict.update(load_config_from_env(env_map))
    validate_conf(merged_dict, CONF_REQUIRED_KEYS, logger_obj=logger_obj)
    if not is_toml:
        format_conf(merged_dict, CONF_REQUIRED_KEYS)
    return _build_app_config(merged_dict, env_map, logger_obj=logger_obj)
