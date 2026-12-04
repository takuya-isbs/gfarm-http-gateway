# Release note for gfarm-http-gateway 0.9

[Unreleased]

## New configuration directive

* *(TBD: to be filled with changes since 0.1)*

## Updated feature

* support `cryptography >= 51.0.0` by normalizing standard Base64
  characters (`+`, `/`) in `[session].secret` / `GFARM_HTTP_SESSION_SECRET`
  to URL-safe Base64 (`-`, `_`)
* require non-empty `gfarm_config_file` / `GFARM_HTTP_GFARM_CONFIG_FILE` at startup

## Bug fix

* fail at startup when the gateway configuration file or `gfarm_config_file`
  does not exist (`/dev/null` is allowed for `GFARM_HTTP_CONFIG_FILE`)
* fix Web UI navigation when a directory contains only one subdirectory so
  clicking it opens that directory instead of returning to the parent with the
  detail panel open

## Documentation

* update session secret generation examples in configuration samples and
  `server/README.md` to `openssl rand -base64 32 | tr '+/' '-_'`
