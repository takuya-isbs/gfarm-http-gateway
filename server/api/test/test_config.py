import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import config as gw_config

SERVER_DIR = Path(__file__).resolve().parents[2]
DUMMY_GFARM_CONF = str(SERVER_DIR / "gfarm2.conf-for-docker-dist")

MINIMAL_LEGACY_CONF = """\
GFARM_HTTP_DEBUG=no
GFARM_HTTP_GFARM_CONFIG_FILE="/etc/gfarm2.conf"
GFARM_HTTP_ORIGINS="http://localhost:8000,http://localhost:8080"
GFARM_HTTP_SESSION_SECRET="secret-value"
GFARM_HTTP_SESSION_ENCRYPT=yes
GFARM_HTTP_SESSION_COMPRESS_TYPE=gzip
GFARM_HTTP_SESSION_MAX_AGE=604800
GFARM_HTTP_OIDC_REDIRECT_URI_PAGE=index
GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI=""
GFARM_HTTP_OIDC_CLIENT_ID="client-1"
GFARM_HTTP_OIDC_CLIENT_SECRET="secret-1"
GFARM_HTTP_KEYCLOAK_SERVER="https://keycloak.test:8443"
GFARM_HTTP_KEYCLOAK_REALM="HPCI"
GFARM_HTTP_KEYCLOAK_RELATIVE_PATH="/auth"
GFARM_HTTP_OIDC_BASE_URL="{GFARM_HTTP_KEYCLOAK_SERVER}{GFARM_HTTP_KEYCLOAK_RELATIVE_PATH}/realms/{GFARM_HTTP_KEYCLOAK_REALM}"
GFARM_HTTP_OIDC_META_URL="{GFARM_HTTP_OIDC_BASE_URL}/.well-known/openid-configuration"
GFARM_HTTP_OIDC_KEYS_URL=""
GFARM_HTTP_OIDC_LOGOUT_URL=""
GFARM_HTTP_OIDC_MAX_ATTEMPTS=3
GFARM_HTTP_OIDC_RETRY_INTERVAL=0.5
GFARM_HTTP_TOKEN_VERIFY=yes
GFARM_HTTP_TOKEN_MIN_VALID_TIME_REMAINING=60
GFARM_HTTP_TOKEN_AUDIENCE="hpci"
GFARM_HTTP_TOKEN_ISSUERS="https://issuer1.test,https://issuer2.test"
GFARM_HTTP_TOKEN_USER_CLAIM=sub
GFARM_HTTP_VERIFY_CERT=yes
GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD=PLAIN
GFARM_HTTP_ALLOW_ANONYMOUS=no
GFARM_HTTP_ANONYMOUS_USERNAME=Guest
GFARM_HTTP_ASYNC_GFEXPORT=yes
GFARM_HTTP_RECURSIVE_MAX_DEPTH=16
GFARM_HTTP_TMPDIR="/tmp/gfarm-http-gateway"
GFARM_HTTP_REDIS_HOST=gfarm-redis
GFARM_HTTP_REDIS_PORT=6379
GFARM_HTTP_REDIS_DB=0
GFARM_HTTP_REDIS_SSL=no
GFARM_HTTP_REDIS_TTL="{GFARM_HTTP_SESSION_MAX_AGE}"
""".replace("/etc/gfarm2.conf", DUMMY_GFARM_CONF)

MINIMAL_TOML_CONF = """\
gfarm_config_file = "/etc/gfarm2.conf"
origins = ["http://localhost:8000", "http://localhost:8080"]
tmpdir = "/tmp/gfarm-http-gateway"
recursive_max_depth = 16
oidc_max_attempts = 3
oidc_retry_interval = 0.5
verify_cert = true
async_gfexport = true
debug = false

[session]
secret = "secret-value"
max_age = 604800
compress_type = "gzip"
encrypt = true

[auth]
sasl_mechanism_for_password = "PLAIN"
allow_anonymous = false
anonymous_username = "Guest"

[[oidc]]
id = "default"
display_name = "OpenID provider"
redirect_uri_page = "index"
override_redirect_uri = ""
client_id = "client-1"
client_secret = "secret-1"
base_url = "https://keycloak.test:8443/auth/realms/HPCI"
meta_url = "https://keycloak.test:8443/auth/realms/HPCI/.well-known/openid-configuration"
keys_url = ""
logout_url = ""
issuers = ["https://issuer1.test", "https://issuer2.test"]
token_verify = true
token_min_valid_time_remaining = 60
token_audience = "hpci"
token_user_claim = "sub"

[redis]
host = "gfarm-redis"
port = 6379
db = 0
ssl = false
ttl = 604800
""".replace("/etc/gfarm2.conf", DUMMY_GFARM_CONF)


# ID: API-CONF-001
def test_legacy_parser_handles_empty_values_and_comments(tmp_path: Path) -> None:
    legacy_path = tmp_path / "edge.conf"
    legacy_path.write_text(
        "# GFARM_HTTP_DEBUG=yes\n"
        'GFARM_HTTP_DEBUG="no" # trailing comment\n'
        "GFARM_HTTP_GFARM_CONFIG_FILE=\n"
        'GFARM_HTTP_LOCAL_LOGFILE_ROTATION="100 MB"\n',
        encoding="utf-8",
    )
    raw = gw_config.load_legacy_config_from_file(str(legacy_path))
    assert raw["GFARM_HTTP_DEBUG"] == "no"
    assert raw["GFARM_HTTP_GFARM_CONFIG_FILE"] == ""
    assert raw["GFARM_HTTP_LOCAL_LOGFILE_ROTATION"] == "100 MB"


# ID: API-CONF-002
def test_legacy_format_conf_expands_placeholders() -> None:
    data = {
        "GFARM_HTTP_KEYCLOAK_SERVER": "https://kc.example",
        "GFARM_HTTP_KEYCLOAK_REALM": "realm1",
        "GFARM_HTTP_OIDC_BASE_URL": (
            "{GFARM_HTTP_KEYCLOAK_SERVER}/realms/{GFARM_HTTP_KEYCLOAK_REALM}"
        ),
        "GFARM_HTTP_OIDC_META_URL": (
            "{GFARM_HTTP_OIDC_BASE_URL}/.well-known/openid-configuration"
        ),
    }
    gw_config.format_conf(
        data, ["GFARM_HTTP_OIDC_BASE_URL", "GFARM_HTTP_OIDC_META_URL"]
    )
    assert data["GFARM_HTTP_OIDC_BASE_URL"] == "https://kc.example/realms/realm1"
    assert (
        data["GFARM_HTTP_OIDC_META_URL"]
        == "https://kc.example/realms/realm1/.well-known/openid-configuration"
    )


# ID: API-CONF-003
def test_legacy_invalid_numeric_values_fallback_safely(tmp_path: Path) -> None:
    legacy_path = tmp_path / "fallback.conf"
    content = MINIMAL_LEGACY_CONF.replace(
        "GFARM_HTTP_SESSION_MAX_AGE=604800",
        "GFARM_HTTP_SESSION_MAX_AGE=bad",
    )
    content = content.replace(
        "GFARM_HTTP_RECURSIVE_MAX_DEPTH=16",
        "GFARM_HTTP_RECURSIVE_MAX_DEPTH=bad",
    )
    legacy_path.write_text(content, encoding="utf-8")

    cfg = gw_config.load_config(str(legacy_path), env={})
    assert cfg.session.max_age == 60 * 60 * 24
    assert cfg.recursive_max_depth == 16


# ID: API-CONF-004
def test_legacy_validate_conf_raises_on_missing_required_keys() -> None:
    with pytest.raises(gw_config.ConfigError, match="GFARM_HTTP_SESSION_SECRET"):
        gw_config.validate_conf(
            {"GFARM_HTTP_DEBUG": "no"},
            ["GFARM_HTTP_DEBUG", "GFARM_HTTP_SESSION_SECRET"],
        )


# ID: API-CONF-005
def test_toml_matches_legacy_app_config(tmp_path: Path) -> None:
    legacy_path = tmp_path / "gateway.conf"
    toml_path = tmp_path / "gateway.toml"
    legacy_path.write_text(MINIMAL_LEGACY_CONF, encoding="utf-8")
    toml_path.write_text(MINIMAL_TOML_CONF, encoding="utf-8")

    legacy_cfg = gw_config.load_config(str(legacy_path), env={})
    toml_cfg = gw_config.load_config(str(toml_path), env={})

    assert legacy_cfg == toml_cfg
    assert legacy_cfg.origins == ["http://localhost:8000", "http://localhost:8080"]
    assert legacy_cfg.oidc.meta_url == (
        "https://keycloak.test:8443/auth/realms/HPCI/.well-known/openid-configuration"
    )
    assert legacy_cfg.oidc_providers[0].issuers == [
        "https://issuer1.test",
        "https://issuer2.test",
    ]
    assert legacy_cfg.redis.ttl == 604800


# ID: API-CONF-006
def test_toml_does_not_expand_placeholders(tmp_path: Path) -> None:
    toml_path = tmp_path / "gateway.toml"
    old_meta = (
        'meta_url = "https://keycloak.test:8443/auth/realms/HPCI/'
        '.well-known/openid-configuration"'
    )
    new_meta = (
        'meta_url = "{GFARM_HTTP_OIDC_BASE_URL}/.well-known/openid-configuration"'
    )
    toml_path.write_text(
        MINIMAL_TOML_CONF.replace(old_meta, new_meta),
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(toml_path), env={})
    assert (
        cfg.oidc.meta_url
        == "{GFARM_HTTP_OIDC_BASE_URL}/.well-known/openid-configuration"
    )


# ID: API-CONF-007
def test_toml_syslog_parsing_variants(tmp_path: Path) -> None:
    toml_path = tmp_path / "syslog.toml"
    toml_path.write_text(
        MINIMAL_TOML_CONF
        + '\n[logging]\nsyslog = "syslog.example:514"\nsyslog_sock_type = "tcp"\n',
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(toml_path), env={})
    assert cfg.logging.syslog == ("syslog.example", 514)
    assert cfg.logging.syslog_sock_type == socket.SOCK_STREAM


# ID: API-CONF-008
def test_toml_invalid_syntax_and_multiple_oidc_validation(tmp_path: Path) -> None:
    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("debug = [unclosed", encoding="utf-8")
    with pytest.raises(gw_config.ConfigError, match="Invalid TOML syntax"):
        gw_config.load_config(str(bad_toml), env={})

    multi_oidc = tmp_path / "multi.toml"
    multi_oidc.write_text(
        MINIMAL_TOML_CONF
        + '\n[[oidc]]\nid = "second"\ndisplay_name = "Second IdP"\n'
        + 'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        + 'client_id = "c2"\nclient_secret = "s2"\n'
        + 'base_url = "https://kc2.test/realms/r2"\n'
        + 'meta_url = "https://kc2.test/realms/r2/.well-known/openid-configuration"\n'
        + 'keys_url = ""\nlogout_url = ""\n',
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(multi_oidc), env={})
    assert [p.id for p in cfg.oidc_providers] == ["default", "second"]
    assert [p.display_name for p in cfg.oidc_providers] == [
        "OpenID provider",
        "Second IdP",
    ]
    assert cfg.oidc_providers[1].client_id == "c2"
    assert cfg.oidc_max_attempts == 3
    assert cfg.oidc_retry_interval == 0.5

    dup_oidc = tmp_path / "dup.toml"
    dup_oidc.write_text(
        MINIMAL_TOML_CONF
        + '\n[[oidc]]\nid = "default"\n'
        + 'redirect_uri_page = "index"\noverride_redirect_uri = ""\n'
        + 'client_id = "c2"\nclient_secret = ""\n'
        + 'base_url = "https://kc2.test"\nmeta_url = "https://kc2.test/.well-known/openid-configuration"\n'
        + 'keys_url = ""\nlogout_url = ""\n',
        encoding="utf-8",
    )
    with pytest.raises(gw_config.ConfigError, match="Duplicate \\[\\[oidc\\]\\] id"):
        gw_config.load_config(str(dup_oidc), env={})


# ID: API-CONF-009
def test_env_overrides_legacy_and_toml_config(tmp_path: Path) -> None:
    toml_path = tmp_path / "gateway.toml"
    toml_path.write_text(MINIMAL_TOML_CONF, encoding="utf-8")

    cfg = gw_config.load_config(
        str(toml_path),
        env={
            "GFARM_HTTP_DEBUG": "yes",
            "GFARM_HTTP_ORIGINS": "https://a.example,https://b.example",
            "GFARM_HTTP_OIDC_CLIENT_ID": "env-client",
            "GFARM_HTTP_SESSION_MAX_AGE": "1200",
            "REQUESTS_CA_BUNDLE": "/etc/ssl/custom-ca.pem",
        },
    )
    assert cfg.debug is True
    assert cfg.origins == ["https://a.example", "https://b.example"]
    assert cfg.oidc.client_id == "env-client"
    assert cfg.session.max_age == 1200
    assert cfg.verify_cert == "/etc/ssl/custom-ca.pem"


# ID: API-CONF-010
def test_resolve_config_file_prefers_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "gfarm-http-gateway.conf").write_text(
        MINIMAL_LEGACY_CONF, encoding="utf-8"
    )
    assert gw_config.resolve_config_file(env={}) == "gfarm-http-gateway.conf"

    (tmp_path / "gfarm-http-gateway.toml").write_text(
        MINIMAL_TOML_CONF, encoding="utf-8"
    )
    assert gw_config.resolve_config_file(env={}) == "gfarm-http-gateway.toml"

    custom = gw_config.resolve_config_file(
        env={"GFARM_HTTP_CONFIG_FILE": "/custom/path.conf"}
    )
    assert custom == "/custom/path.conf"


# ID: API-CONF-011
def test_bundled_sample_configs_load_cleanly() -> None:
    server_dir = Path(__file__).resolve().parents[2]
    sample_conf = server_dir / "gfarm-http-gateway.conf.sample"
    sample_toml = server_dir / "gfarm-http-gateway.toml.sample"

    with pytest.raises(gw_config.ConfigError, match="REQUIRED:"):
        gw_config.load_config(str(sample_toml), env={})

    required_env = {
        "GFARM_HTTP_GFARM_CONFIG_FILE": DUMMY_GFARM_CONF,
        "GFARM_HTTP_ORIGINS": "http://localhost:8000,http://localhost:8080",
        "GFARM_HTTP_SESSION_SECRET": "test-secret",
        "GFARM_HTTP_OIDC_CLIENT_ID": "test-client-id",
        "GFARM_HTTP_OIDC_BASE_URL": "https://keycloak.test/realms/test",
        "GFARM_HTTP_OIDC_META_URL": (
            "https://keycloak.test/realms/test/.well-known/openid-configuration"
        ),
    }
    conf_cfg = gw_config.load_config(str(sample_conf), env=required_env)
    toml_cfg = gw_config.load_config(str(sample_toml), env=required_env)

    assert toml_cfg.oidc == conf_cfg.oidc
    assert toml_cfg.session == conf_cfg.session
    assert toml_cfg.auth == conf_cfg.auth
    assert toml_cfg.redis == conf_cfg.redis
    assert toml_cfg.oidc.redirect_uri_page == "index"
    assert toml_cfg.redis.host == "gfarm-redis"
    assert toml_cfg.redis.ttl == toml_cfg.session.max_age


# ID: API-CONF-012
def test_missing_default_config_file_raises_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    env = dict(gw_config.load_legacy_config_from_file(
        SERVER_DIR / "gfarm-http-gateway.conf.sample"
    ))
    env["GFARM_HTTP_DEBUG"] = "yes"
    env["GFARM_HTTP_GFARM_CONFIG_FILE"] = DUMMY_GFARM_CONF
    env["GFARM_HTTP_ORIGINS"] = "http://localhost:8000,http://localhost:8080"
    env["GFARM_HTTP_SESSION_SECRET"] = "test-secret"
    env["GFARM_HTTP_OIDC_CLIENT_ID"] = "test-client-id"
    env["GFARM_HTTP_OIDC_BASE_URL"] = "https://keycloak.test/realms/test"
    env["GFARM_HTTP_OIDC_META_URL"] = (
        "https://keycloak.test/realms/test/.well-known/openid-configuration"
    )

    with pytest.raises(
        gw_config.ConfigError,
        match=f"Config file not found: {gw_config.DEFAULT_LEGACY_CONFIG_FILE}",
    ):
        gw_config.load_config(env=env)


# ID: API-CONF-013
@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        (False, None),
        ("no", None),
        (True, "/dev/log"),
        ("yes", "/dev/log"),
        ("/run/systemd/journal/syslog", "/run/systemd/journal/syslog"),
        ("syslog.example:514", ("syslog.example", 514)),
        ("syslog.example:bad", None),
    ],
)
def test_parse_syslog_address_variants(value: object, expected: object) -> None:
    assert gw_config.parse_syslog_address(value) == expected


# ID: API-CONF-014
@pytest.mark.parametrize(
    "filename, extra_env",
    [
        (
            "gfarm-http-gateway-for-docker-dist.toml",
            {"GFARM_HTTP_GFARM_CONFIG_FILE": DUMMY_GFARM_CONF},
        ),
        (
            "gfarm-http-gateway-for-HPCI.toml.sample",
            {
                "GFARM_HTTP_GFARM_CONFIG_FILE": DUMMY_GFARM_CONF,
                "GFARM_HTTP_ORIGINS": "https://hpci.example",
                "GFARM_HTTP_SESSION_SECRET": "test-secret",
            },
        ),
    ],
)
def test_bundled_other_conf_samples_load_cleanly(
    filename: str, extra_env: dict[str, str]
) -> None:
    conf_path = Path(__file__).resolve().parents[2] / filename
    cfg = gw_config.load_config(str(conf_path), env=extra_env)
    assert cfg.tmpdir


# ID: API-CONF-015
def test_gateway_exits_on_config_error(tmp_path: Path) -> None:
    server_dir = Path(__file__).resolve().parents[2]
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(server_dir / "api"),
        "GFARM_HTTP_CONFIG_FILE": str(tmp_path / "missing.conf"),
    }
    proc = subprocess.run(
        [sys.executable, "-c", "import gfarm_http_gateway"],
        cwd=str(server_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "Config file not found:" in proc.stderr
    assert "Exit (error)" in proc.stderr


# ID: API-CONF-016
@pytest.mark.parametrize("missing_key", gw_config.CONF_REQUIRED_KEYS)
def test_missing_required_key_raises_config_error(
    tmp_path: Path, missing_key: str
) -> None:
    base_conf = tmp_path / "base.conf"
    base_conf.write_text(MINIMAL_LEGACY_CONF, encoding="utf-8")
    env = gw_config.load_legacy_config_from_file(str(base_conf))
    env.pop(missing_key)
    empty_conf = tmp_path / "empty.conf"
    empty_conf.write_text("", encoding="utf-8")

    with pytest.raises(gw_config.ConfigError, match=f"REQUIRED: {missing_key}"):
        gw_config.load_config(str(empty_conf), env=env)


# ID: API-CONF-017
def test_config_default_toml_excludes_required_keys() -> None:
    defaults = gw_config.load_toml_config_from_file(gw_config.DEFAULT_TOML_VALUES_FILE)
    overlap = set(defaults.keys()) & set(gw_config.CONF_REQUIRED_KEYS)
    assert overlap == set()


# ID: API-CONF-018
def test_env_oidc_overrides_only_first_provider(tmp_path: Path) -> None:
    multi_oidc = tmp_path / "multi_env.toml"
    multi_oidc.write_text(
        MINIMAL_TOML_CONF
        + '\n[[oidc]]\nid = "second"\ndisplay_name = "Second IdP"\n'
        + 'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        + 'client_id = "client-2"\nclient_secret = "secret-2"\n'
        + 'base_url = "https://kc2.test/realms/r2"\n'
        + 'meta_url = "https://kc2.test/realms/r2/.well-known/openid-configuration"\n'
        + 'keys_url = ""\nlogout_url = ""\n',
        encoding="utf-8",
    )
    cfg = gw_config.load_config(
        str(multi_oidc),
        env={"GFARM_HTTP_OIDC_CLIENT_ID": "env-first-client"},
    )
    assert cfg.oidc_providers[0].client_id == "env-first-client"
    assert cfg.oidc_providers[1].client_id == "client-2"


# ID: API-CONF-019
@pytest.mark.parametrize("empty_key", gw_config.CONF_NON_EMPTY_KEYS)
def test_empty_non_empty_required_key_raises_config_error(
    tmp_path: Path, empty_key: str
) -> None:
    toml_path = tmp_path / "empty_req.toml"
    toml_path.write_text(MINIMAL_TOML_CONF, encoding="utf-8")

    pattern = f"REQUIRED \\(non-empty\\): {empty_key}"
    with pytest.raises(gw_config.ConfigError, match=pattern):
        gw_config.load_config(str(toml_path), env={empty_key: ""})


# ID: API-CONF-020
def test_oidc_provider_issuers_parsing_and_env_override(tmp_path: Path) -> None:
    base_toml = MINIMAL_TOML_CONF.replace(
        'issuers = ["https://issuer1.test", "https://issuer2.test"]\n',
        "",
    )
    toml_path = tmp_path / "oidc_issuers.toml"
    toml_path.write_text(
        base_toml
        + '\n[[oidc]]\nid = "second"\ndisplay_name = "Second IdP"\n'
        + 'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        + 'client_id = "client-2"\nclient_secret = "secret-2"\n'
        + 'base_url = "https://kc2.test/realms/r2"\n'
        + 'meta_url = "https://kc2.test/realms/r2/.well-known/openid-configuration"\n'
        + 'keys_url = ""\nlogout_url = ""\n'
        + 'issuers = ["https://kc2.test/realms/r2"]\n'
        + '\n[[oidc]]\nid = "third"\ndisplay_name = "Third IdP"\n'
        + 'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        + 'client_id = "client-3"\nclient_secret = "secret-3"\n'
        + 'base_url = "https://kc3.test/realms/r3"\n'
        + 'meta_url = "https://kc3.test/realms/r3/.well-known/openid-configuration"\n'
        + 'keys_url = ""\nlogout_url = ""\n'
        + 'issuer = "https://kc3.test/realms/r3"\n',
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(toml_path))
    assert cfg.oidc_providers[0].issuers is None
    assert cfg.oidc_providers[1].issuers == ["https://kc2.test/realms/r2"]
    assert cfg.oidc_providers[2].issuers == ["https://kc3.test/realms/r3"]

    env_cfg = gw_config.load_config(
        str(toml_path),
        env={"GFARM_HTTP_OIDC_ISSUERS": "https://override1.test,https://override2.test"},
    )
    assert env_cfg.oidc_providers[0].issuers == [
        "https://override1.test",
        "https://override2.test",
    ]
    assert env_cfg.oidc_providers[1].issuers == ["https://kc2.test/realms/r2"]

    # Legacy GFARM_HTTP_TOKEN_ISSUERS falls back to single provider's issuers.
    single_toml = tmp_path / "single_oidc.toml"
    single_toml.write_text(base_toml, encoding="utf-8")
    fallback_cfg = gw_config.load_config(
        str(single_toml),
        env={"GFARM_HTTP_TOKEN_ISSUERS": "https://issuer1.test,https://issuer2.test"},
    )
    assert fallback_cfg.oidc_providers[0].issuers == [
        "https://issuer1.test",
        "https://issuer2.test",
    ]
    override_cfg = gw_config.load_config(
        str(single_toml),
        env={
            "GFARM_HTTP_TOKEN_ISSUERS": "https://issuer1.test",
            "GFARM_HTTP_OIDC_ISSUERS": "https://explicit.test",
        },
    )
    assert override_cfg.oidc_providers[0].issuers == ["https://explicit.test"]


# ID: API-CONF-021
def test_oidc_scopes_and_token_required_scopes_parsing(tmp_path: Path) -> None:
    base_toml = MINIMAL_TOML_CONF.replace(
        'issuers = ["https://issuer1.test", "https://issuer2.test"]\n',
        "",
    )
    toml_path = tmp_path / "scopes.toml"
    raw = base_toml.replace(
        'token_user_claim = "sub"\n',
        'token_user_claim = "sub"\nrequest_scopes = ["openid", "hpci"]\n'
        'token_required_scopes = ["hpci", "read"]\n',
        1,
    ) + (
        '\n[[oidc]]\nid = "second"\ndisplay_name = "Second IdP"\n'
        'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        'client_id = "client-2"\nclient_secret = "secret-2"\n'
        'base_url = "https://kc2.test/realms/r2"\n'
        'meta_url = "https://kc2.test/realms/r2/.well-known/openid-configuration"\n'
        'keys_url = ""\nlogout_url = ""\n'
        'request_scope = "openid profile"\n'
        'token_required_scopes = "gfarm:read"\n'
    )
    toml_path.write_text(raw, encoding="utf-8")

    cfg = gw_config.load_config(str(toml_path))
    assert cfg.oidc_providers[0].request_scopes == ["openid", "hpci"]
    assert cfg.oidc_providers[0].token_required_scopes == ["hpci", "read"]
    assert cfg.oidc_providers[1].request_scopes == ["openid", "profile"]
    assert cfg.oidc_providers[1].token_required_scopes == ["gfarm:read"]

    env_cfg = gw_config.load_config(
        str(toml_path),
        env={
            "GFARM_HTTP_OIDC_REQUEST_SCOPES": "openid,email",
            "GFARM_HTTP_OIDC_TOKEN_REQUIRED_SCOPES": "openid hpci",
        },
    )
    assert env_cfg.oidc_providers[0].request_scopes == ["openid", "email"]
    assert env_cfg.oidc_providers[0].token_required_scopes == ["openid", "hpci"]
    assert env_cfg.oidc_providers[1].request_scopes == ["openid", "profile"]
    assert env_cfg.oidc_providers[1].token_required_scopes == ["gfarm:read"]


# ID: API-CONF-022
def test_oidc_allow_gfarm_username_and_allowed_gfarm_usernames_parsing(
    tmp_path: Path,
) -> None:
    base_toml = MINIMAL_TOML_CONF.replace(
        'issuers = ["https://issuer1.test", "https://issuer2.test"]\n',
        "",
    )
    toml_path = tmp_path / "allow_gfarm_username.toml"
    raw = base_toml.replace(
        'token_user_claim = "sub"\n',
        'token_user_claim = "sub"\nallow_gfarm_username = true\n'
        'allowed_gfarm_usernames = ["grp1", "grp2"]\n',
        1,
    ) + (
        '\n[[oidc]]\nid = "second"\ndisplay_name = "Second IdP"\n'
        'redirect_uri_page = "auth"\noverride_redirect_uri = ""\n'
        'client_id = "client-2"\nclient_secret = "secret-2"\n'
        'base_url = "https://kc2.test/realms/r2"\n'
        'meta_url = "https://kc2.test/realms/r2/.well-known/openid-configuration"\n'
        'keys_url = ""\nlogout_url = ""\n'
    )
    toml_path.write_text(raw, encoding="utf-8")

    cfg = gw_config.load_config(str(toml_path))
    assert cfg.oidc_providers[0].allow_gfarm_username is True
    assert cfg.oidc_providers[0].allowed_gfarm_usernames == ["grp1", "grp2"]
    assert cfg.oidc_providers[1].allow_gfarm_username is False
    assert cfg.oidc_providers[1].allowed_gfarm_usernames is None

    env_cfg = gw_config.load_config(
        str(toml_path),
        env={
            "GFARM_HTTP_OIDC_ALLOW_GFARM_USERNAME": "no",
            "GFARM_HTTP_OIDC_ALLOWED_GFARM_USERNAMES": "grp3, grp4",
        },
    )
    assert env_cfg.oidc_providers[0].allow_gfarm_username is False
    assert env_cfg.oidc_providers[0].allowed_gfarm_usernames == ["grp3", "grp4"]
    assert env_cfg.oidc_providers[1].allow_gfarm_username is False


# ID: API-CONF-023
def test_oidc_per_provider_token_settings(tmp_path: Path) -> None:
    toml_path = tmp_path / "per_oidc_token.toml"
    toml_path.write_text(
        f'debug = false\ngfarm_config_file = "{DUMMY_GFARM_CONF}"\n'
        'origins = ["http://localhost:8000"]\n'
        'tmpdir = "/tmp/gw"\nrecursive_max_depth = 16\nverify_cert = true\n'
        'async_gfexport = false\n\n'
        '[session]\nsecret = "s"\nmax_age = 60\n'
        'compress_type = "gzip"\nencrypt = true\n\n'
        '[auth]\nsasl_mechanism_for_password = "PLAIN"\nallow_anonymous = false\n\n'
        '[[oidc]]\nid = "first"\ndisplay_name = "First"\n'
        'redirect_uri_page = "index"\noverride_redirect_uri = ""\n'
        'client_id = "c1"\nclient_secret = ""\n'
        'base_url = "https://idp1.test"\nmeta_url = "https://idp1.test/meta"\n'
        'keys_url = ""\nlogout_url = ""\n'
        'token_verify = false\ntoken_min_valid_time_remaining = 120\n'
        'token_audience = "hpci"\ntoken_user_claim = "hpci.id"\n\n'
        '[[oidc]]\nid = "second"\ndisplay_name = "Second"\n'
        'redirect_uri_page = "index"\noverride_redirect_uri = ""\n'
        'client_id = "c2"\nclient_secret = ""\n'
        'base_url = "https://idp2.test"\nmeta_url = "https://idp2.test/meta"\n'
        'keys_url = ""\nlogout_url = ""\n',
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(toml_path), env={})
    assert cfg.oidc_providers[0].token_verify is False
    assert cfg.oidc_providers[0].token_min_valid_time_remaining == 120
    assert cfg.oidc_providers[0].token_audience == "hpci"
    assert cfg.oidc_providers[0].token_user_claim == "hpci.id"
    assert cfg.oidc_providers[1].token_verify is True
    assert cfg.oidc_providers[1].token_min_valid_time_remaining == 60
    assert cfg.oidc_providers[1].token_audience is None
    assert cfg.oidc_providers[1].token_user_claim == "sub"

    env_cfg = gw_config.load_config(
        str(toml_path),
        env={
            "GFARM_HTTP_OIDC_TOKEN_VERIFY": "yes",
            "GFARM_HTTP_TOKEN_VERIFY": "no",
            "GFARM_HTTP_OIDC_TOKEN_MIN_VALID_TIME_REMAINING": "30",
            "GFARM_HTTP_TOKEN_AUDIENCE": "legacy-aud",
            "GFARM_HTTP_OIDC_TOKEN_USER_CLAIM": "preferred_username",
        },
    )
    assert env_cfg.oidc_providers[0].token_verify is True
    assert env_cfg.oidc_providers[0].token_min_valid_time_remaining == 30
    assert env_cfg.oidc_providers[0].token_audience == "legacy-aud"
    assert env_cfg.oidc_providers[0].token_user_claim == "preferred_username"
    assert env_cfg.oidc_providers[1].token_user_claim == "sub"


# ID: API-CONF-024
def test_empty_gfarm_config_file_raises_config_error(tmp_path: Path) -> None:
    toml_path = tmp_path / "empty_gfarm_config.toml"
    toml_path.write_text(
        MINIMAL_TOML_CONF.replace(
            f'gfarm_config_file = "{DUMMY_GFARM_CONF}"',
            'gfarm_config_file = ""',
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        gw_config.ConfigError, match="GFARM_HTTP_GFARM_CONFIG_FILE"
    ):
        gw_config.load_config(str(toml_path), env={})


# ID: API-CONF-025
def test_missing_config_file_raises_config_error(tmp_path: Path) -> None:
    missing_file = tmp_path / "missing.toml"
    gfarm_conf = tmp_path / "gfarm2.conf"
    gfarm_conf.write_text("# dummy\n", encoding="utf-8")

    env = dict(
        gw_config.load_legacy_config_from_file(
            Path(__file__).resolve().parents[2] / "gfarm-http-gateway.conf.sample"
        )
    )
    env["GFARM_HTTP_GFARM_CONFIG_FILE"] = str(gfarm_conf)
    env["GFARM_HTTP_ORIGINS"] = "http://localhost:8000"
    env["GFARM_HTTP_SESSION_SECRET"] = "test-secret"
    env["GFARM_HTTP_OIDC_CLIENT_ID"] = "test-client-id"
    env["GFARM_HTTP_OIDC_BASE_URL"] = "https://keycloak.test/realms/test"
    env["GFARM_HTTP_OIDC_META_URL"] = (
        "https://keycloak.test/realms/test/.well-known/openid-configuration"
    )

    with pytest.raises(gw_config.ConfigError, match="Config file not found"):
        gw_config.load_config(str(missing_file), env=env)


# ID: API-CONF-026
def test_missing_gfarm_config_file_raises_config_error(tmp_path: Path) -> None:
    missing_gfarm = tmp_path / "missing-gfarm2.conf"
    toml_path = tmp_path / "config.toml"
    toml_path.write_text(
        MINIMAL_TOML_CONF.replace(
            f'gfarm_config_file = "{DUMMY_GFARM_CONF}"',
            f'gfarm_config_file = "{missing_gfarm}"',
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        gw_config.ConfigError, match="Gfarm client config file not found"
    ):
        gw_config.load_config(str(toml_path), env={})


# ID: API-CONF-027
def test_dev_null_config_file_loads_env_only() -> None:
    if not os.path.exists("/dev/null"):
        pytest.skip("/dev/null is not available on this platform")

    env = dict(
        gw_config.load_legacy_config_from_file(
            SERVER_DIR / "gfarm-http-gateway.conf.sample"
        )
    )
    env["GFARM_HTTP_DEBUG"] = "yes"
    env["GFARM_HTTP_GFARM_CONFIG_FILE"] = DUMMY_GFARM_CONF
    env["GFARM_HTTP_ORIGINS"] = "http://localhost:8000"
    env["GFARM_HTTP_SESSION_SECRET"] = "test-secret"
    env["GFARM_HTTP_OIDC_CLIENT_ID"] = "test-client-id"
    env["GFARM_HTTP_OIDC_BASE_URL"] = "https://keycloak.test/realms/test"
    env["GFARM_HTTP_OIDC_META_URL"] = (
        "https://keycloak.test/realms/test/.well-known/openid-configuration"
    )

    cfg = gw_config.load_config("/dev/null", env=env)
    assert cfg.debug is True
    assert cfg.gfarm_config_file == DUMMY_GFARM_CONF


# ID: API-CONF-028
def test_login_type_config_default_override_and_validation(tmp_path: Path) -> None:
    toml_path = tmp_path / "pw.toml"
    toml_path.write_text(
        f'gfarm_config_file = "{DUMMY_GFARM_CONF}"\n'
        'tmpdir = "/tmp/gfarm-http-test"\n'
        'origins = ["http://localhost:8000"]\n'
        '[session]\nsecret = "test-secret"\n'
        '[auth]\nlogin_type = "password"\n'
        '[[oidc]]\nid = "default"\nclient_id = "cid"\n'
        'base_url = "https://keycloak.test/realms/test"\n'
        'meta_url = "https://keycloak.test/realms/test/.well-known/openid-configuration"\n',
        encoding="utf-8",
    )
    base_env = dict(
        gw_config.load_legacy_config_from_file(
            SERVER_DIR / "gfarm-http-gateway.conf.sample"
        )
    )
    base_env.update(
        {
            "GFARM_HTTP_GFARM_CONFIG_FILE": DUMMY_GFARM_CONF,
            "GFARM_HTTP_TMPDIR": "/tmp/gfarm-http-test",
            "GFARM_HTTP_ORIGINS": "http://localhost:8000",
            "GFARM_HTTP_SESSION_SECRET": "test-secret",
            "GFARM_HTTP_OIDC_CLIENT_ID": "cid",
            "GFARM_HTTP_OIDC_CLIENT_SECRET": "csec",
            "GFARM_HTTP_OIDC_BASE_URL": "https://keycloak.test/realms/test",
            "GFARM_HTTP_OIDC_META_URL": "https://keycloak.test/realms/test/.well-known/openid-configuration",
        }
    )
    cfg_default = gw_config.load_config("/dev/null", env=base_env)
    assert cfg_default.auth.login_type == "oidc"

    cfg_password = gw_config.load_config(str(toml_path), env=base_env)
    assert cfg_password.auth.login_type == "password"

    bad_env = dict(base_env)
    bad_env["GFARM_HTTP_LOGIN_TYPE"] = "invalid"
    with pytest.raises(gw_config.ConfigError, match="GFARM_HTTP_LOGIN_TYPE"):
        gw_config.load_config("/dev/null", env=bad_env)


# ID: API-CONF-029
def test_stateless_mode_config(tmp_path: Path) -> None:
    toml_path = tmp_path / "stateless.toml"
    toml_path.write_text("stateless_mode = true\n", encoding="utf-8")
    base_env = dict(os.environ)
    for k in list(base_env):
        if k.startswith("GFARM_HTTP_"):
            del base_env[k]
    base_env.update(
        {
            "GFARM_HTTP_GFARM_CONFIG_FILE": DUMMY_GFARM_CONF,
            "GFARM_HTTP_TMPDIR": "/tmp/gfarm-http-test",
            "GFARM_HTTP_ORIGINS": "http://localhost:8000",
            "GFARM_HTTP_SESSION_SECRET": "test-secret",
            "GFARM_HTTP_SESSION_ENCRYPT": "true",
            "GFARM_HTTP_SESSION_COMPRESS_TYPE": "none",
            "GFARM_HTTP_SESSION_MAX_AGE": "3600",
            "GFARM_HTTP_DEBUG": "false",
            "GFARM_HTTP_RECURSIVE_MAX_DEPTH": "100",
            "GFARM_HTTP_VERIFY_CERT": "true",
            "GFARM_HTTP_SASL_MECHANISM_FOR_PASSWORD": "plain",
            "GFARM_HTTP_ALLOW_ANONYMOUS": "false",
            "GFARM_HTTP_ASYNC_GFEXPORT": "true",
            "GFARM_HTTP_OIDC_CLIENT_ID": "cid",
            "GFARM_HTTP_OIDC_CLIENT_SECRET": "csec",
            "GFARM_HTTP_OIDC_BASE_URL": "https://keycloak.test/realms/test",
            "GFARM_HTTP_OIDC_META_URL": "https://keycloak.test/realms/test/.well-known/openid-configuration",
            "GFARM_HTTP_OIDC_KEYS_URL": "https://keycloak.test/keys",
            "GFARM_HTTP_OIDC_LOGOUT_URL": "https://keycloak.test/logout",
            "GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI": "",
            "GFARM_HTTP_OIDC_REDIRECT_URI_PAGE": "/auth",
        }
    )
    assert gw_config.load_config("/dev/null", env=base_env).stateless_mode is False
    assert gw_config.load_config(str(toml_path), env=base_env).stateless_mode is True
    env_true = dict(base_env)
    env_true["GFARM_HTTP_STATELESS_MODE"] = "true"
    env_true["GFARM_HTTP_SESSION_ENCRYPT"] = "true"
    assert gw_config.load_config("/dev/null", env=env_true).stateless_mode is True
    env_bad = dict(base_env)
    env_bad["GFARM_HTTP_STATELESS_MODE"] = "true"
    env_bad["GFARM_HTTP_SESSION_ENCRYPT"] = "false"
    with pytest.raises(gw_config.ConfigError, match="GFARM_HTTP_SESSION_ENCRYPT"):
        gw_config.load_config("/dev/null", env=env_bad)


# ID: API-CONF-030
def test_logging_access_and_audit_log_flags(tmp_path: Path) -> None:
    default_toml = tmp_path / "default.toml"
    default_toml.write_text(MINIMAL_TOML_CONF, encoding="utf-8")
    cfg_default = gw_config.load_config(str(default_toml), env={})
    assert cfg_default.logging.access_log is False
    assert cfg_default.logging.audit_log is True

    configured_toml = tmp_path / "configured.toml"
    configured_toml.write_text(
        MINIMAL_TOML_CONF
        + "\n[logging]\naccess_log = true\naudit_log = false\n",
        encoding="utf-8",
    )
    cfg_configured = gw_config.load_config(str(configured_toml), env={})
    assert cfg_configured.logging.access_log is True
    assert cfg_configured.logging.audit_log is False

    cfg_env = gw_config.load_config(
        str(configured_toml),
        env={"GFARM_HTTP_ACCESS_LOG": "false", "GFARM_HTTP_AUDIT_LOG": "yes"},
    )
    assert cfg_env.logging.access_log is False
    assert cfg_env.logging.audit_log is True


# ID: API-CONF-032
def test_legacy_conf_expands_token_issuers_placeholders(tmp_path: Path) -> None:
    sample_text = (SERVER_DIR / "gfarm-http-gateway.conf.sample").read_text(
        encoding="utf-8"
    )
    conf_path = tmp_path / "legacy.conf"
    conf_path.write_text(
        sample_text
        + "\n"
        + (
            f'GFARM_HTTP_GFARM_CONFIG_FILE="{DUMMY_GFARM_CONF}"\n'
            'GFARM_HTTP_TMPDIR="/tmp/gfarm-http-test"\n'
            'GFARM_HTTP_ORIGINS="http://localhost:8000"\n'
            'GFARM_HTTP_SESSION_SECRET="test-secret"\n'
            'GFARM_HTTP_OIDC_CLIENT_ID="hpci-pub"\n'
            'GFARM_HTTP_KEYCLOAK_SERVER="https://keycloak:8443"\n'
            'GFARM_HTTP_KEYCLOAK_REALM="HPCI"\n'
            'GFARM_HTTP_KEYCLOAK_RELATIVE_PATH="/auth"\n'
            'GFARM_HTTP_OIDC_BASE_URL='
            '"{GFARM_HTTP_KEYCLOAK_SERVER}{GFARM_HTTP_KEYCLOAK_RELATIVE_PATH}'
            '/realms/{GFARM_HTTP_KEYCLOAK_REALM}"\n'
            'GFARM_HTTP_OIDC_META_URL='
            '"{GFARM_HTTP_OIDC_BASE_URL}/.well-known/openid-configuration"\n'
            'GFARM_HTTP_TOKEN_ISSUERS="{GFARM_HTTP_OIDC_BASE_URL}"\n'
        ),
        encoding="utf-8",
    )
    cfg = gw_config.load_config(str(conf_path), env={})
    assert cfg.oidc_providers[0].issuers == [
        "https://keycloak:8443/auth/realms/HPCI"
    ]


# ID: API-CONF-033
def test_session_secure_default_toml_and_env_override(tmp_path: Path) -> None:
    default_toml = tmp_path / "default.toml"
    default_toml.write_text(MINIMAL_TOML_CONF, encoding="utf-8")
    assert gw_config.load_config(str(default_toml), env={}).session.secure is True

    insecure_toml = tmp_path / "insecure.toml"
    insecure_toml.write_text(
        MINIMAL_TOML_CONF.replace("[session]\n", "[session]\nsecure = false\n", 1),
        encoding="utf-8",
    )
    assert gw_config.load_config(str(insecure_toml), env={}).session.secure is False

    assert (
        gw_config.load_config(
            str(insecure_toml),
            env={"GFARM_HTTP_SESSION_SECURE": "yes"},
        ).session.secure
        is True
    )
    assert (
        gw_config.load_config(
            str(default_toml),
            env={"GFARM_HTTP_SESSION_SECURE": "false"},
        ).session.secure
        is False
    )


# ID: API-CONF-034
def test_ui_text_defaults_toml_and_env_override(tmp_path: Path) -> None:
    default_toml = tmp_path / "default.toml"
    default_toml.write_text(MINIMAL_TOML_CONF, encoding="utf-8")
    cfg = gw_config.load_config(str(default_toml), env={})
    assert cfg.ui.name == "Gfarm-Http-Gateway"
    assert cfg.ui.short_name == "Gfarm web"
    assert cfg.ui.description == "Gfarm HTTP Gateway"
    assert cfg.ui.login_title == "Gfarm file system"

    custom_toml = tmp_path / "custom.toml"
    custom_toml.write_text(
        MINIMAL_TOML_CONF
        + "\n[ui]\n"
        + 'name = "My Gfarm Portal"\n'
        + 'short_name = "MyGfarm"\n'
        + 'description = "Portal for My Team"\n'
        + 'login_title = "Sign In"\n',
        encoding="utf-8",
    )
    cfg_custom = gw_config.load_config(str(custom_toml), env={})
    assert cfg_custom.ui.name == "My Gfarm Portal"
    assert cfg_custom.ui.short_name == "MyGfarm"
    assert cfg_custom.ui.description == "Portal for My Team"
    assert cfg_custom.ui.login_title == "Sign In"

    cfg_env = gw_config.load_config(
        str(custom_toml),
        env={
            "GFARM_HTTP_UI_NAME": "Env Portal",
            "GFARM_HTTP_UI_SHORT_NAME": "EnvGfarm",
            "GFARM_HTTP_UI_DESCRIPTION": "",
            "GFARM_HTTP_UI_LOGIN_TITLE": "Enter",
        },
    )
    assert cfg_env.ui.name == "Env Portal"
    assert cfg_env.ui.short_name == "EnvGfarm"
    assert cfg_env.ui.description == ""
    assert cfg_env.ui.login_title == "Enter"


# ID: API-CONF-035
def test_ui_image_defaults_toml_and_env_override(tmp_path: Path) -> None:
    default_toml = tmp_path / "default.toml"
    default_toml.write_text(MINIMAL_TOML_CONF, encoding="utf-8")
    cfg = gw_config.load_config(str(default_toml), env={})
    assert cfg.ui.logo_file == ""
    assert cfg.ui.logo_url == ""
    assert cfg.ui.login_logo_file == ""
    assert cfg.ui.login_logo_url == ""
    assert cfg.ui.favicon_file == ""
    assert cfg.ui.favicon_url == ""
    assert cfg.ui.apple_touch_icon_file == ""
    assert cfg.ui.apple_touch_icon_url == ""
    assert cfg.ui.manifest_icon_file == ""
    assert cfg.ui.manifest_icon_url == ""
    assert cfg.ui.templates_dir == ""

    custom_toml = tmp_path / "custom.toml"
    custom_toml.write_text(
        MINIMAL_TOML_CONF
        + "\n[ui]\n"
        + 'logo_file = "/config/logo.svg"\n'
        + 'login_logo_url = "/brand/login.png"\n'
        + 'favicon_file = "/config/favicon.ico"\n'
        + 'apple_touch_icon_url = "https://cdn.example.com/apple.png"\n'
        + 'manifest_icon_file = "/config/pwa.png"\n'
        + 'templates_dir = "/srv/gfarm-templates"\n',
        encoding="utf-8",
    )
    cfg_custom = gw_config.load_config(str(custom_toml), env={})
    assert cfg_custom.ui.logo_file == "/config/logo.svg"
    assert cfg_custom.ui.login_logo_url == "/brand/login.png"
    assert cfg_custom.ui.favicon_file == "/config/favicon.ico"
    assert cfg_custom.ui.apple_touch_icon_url == "https://cdn.example.com/apple.png"
    assert cfg_custom.ui.manifest_icon_file == "/config/pwa.png"
    assert cfg_custom.ui.templates_dir == "/srv/gfarm-templates"

    cfg_env = gw_config.load_config(
        str(custom_toml),
        env={
            "GFARM_HTTP_UI_LOGO_URL": "/static-brand/logo.svg",
            "GFARM_HTTP_UI_LOGIN_LOGO_FILE": "/config/login-override.svg",
            "GFARM_HTTP_UI_TEMPLATES_DIR": "/opt/custom-templates",
        },
    )
    assert cfg_env.ui.logo_url == "/static-brand/logo.svg"
    assert cfg_env.ui.login_logo_file == "/config/login-override.svg"
    assert cfg_env.ui.templates_dir == "/opt/custom-templates"
