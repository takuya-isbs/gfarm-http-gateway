# Release note for gfarm-http-gateway 0.9

[Unreleased]

## New configuration directive

* *(TBD: to be filled with changes since 0.1)*

## Updated feature

* support `cryptography >= 51.0.0` by normalizing standard Base64
  characters (`+`, `/`) in `[session].secret` / `GFARM_HTTP_SESSION_SECRET`
  to URL-safe Base64 (`-`, `_`)

## Bug fix

* *(TBD: to be filled with changes since 0.1)*

## Documentation

* update session secret generation examples in configuration samples and
  `server/README.md` to `openssl rand -base64 32 | tr '+/' '-_'`
