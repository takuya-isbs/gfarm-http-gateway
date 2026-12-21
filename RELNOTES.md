# Release note for gfarm-http-gateway v0.9.0

[Unreleased]

## Upgrade notes (from v0.2.0)

* Ensure the gateway configuration file and `GFARM_HTTP_GFARM_CONFIG_FILE`
  exist and `GFARM_HTTP_GFARM_CONFIG_FILE` is non-empty (empty or missing
  files now fail startup).
* Ensure `GFARM_HTTP_TMPDIR` contains a delimited `tmp`/`temp` path token, is
  owned by the running user, and uses mode `0700` (validated at startup).
* Set `[auth].login_type = "password"` (`GFARM_HTTP_LOGIN_TYPE=password`) if
  using password login, as OIDC and password login are now mutually exclusive
  (default: `"oidc"`).
* If you use a custom `/config/templates/login.html`, consider recreating it
  based on the new `server/templates/login.html` (re-applying any
  customizations) to support `login_type` toggling, multiple OIDC providers,
  and Gfarm username selection.
* Custom overrides of the image's `server/templates/index.html` (debug page)
  must be renamed to `debug.html`.
* Enable `[logging].access_log = true` (`GFARM_HTTP_ACCESS_LOG=true`) if you
  still need `uvicorn.access` logs (disabled by default).
* Enable `debug = true` (`GFARM_HTTP_DEBUG=true`) if you need the `/debug`
  page (now returns `404` when `debug` is `false`).
* Set `[session].secure = false` (`GFARM_HTTP_SESSION_SECURE=false`) if running
  over plain HTTP (the `Secure` cookie attribute is now enabled by default).

## New configuration directive

* API/Auth: add TOML configuration support (`gfarm-http-gateway.toml` as default, keeping
  legacy `gfarm-http-gateway.conf` compatibility), top-level
  `oidc_max_attempts` / `oidc_retry_interval` settings, and `[[oidc]]`
  array-of-tables syntax for multiple OpenID Connect providers (`id`,
  `display_name`, `issuers`, `request_scopes`, `token_required_scopes`,
  `allow_username`, `allowed_usernames`, `token_verify`,
  `token_min_valid_time_remaining`, `token_audience`, `token_user_claim`)
* API/Auth: add `[session].secure` (`GFARM_HTTP_SESSION_SECURE`, default `true`)
  to set the `Secure` attribute on session cookies by default (breaking change
  for plain HTTP deployments; set `false` for local HTTP development/testing)
* API/Auth: add `stateless_mode` (`GFARM_HTTP_STATELESS_MODE`, default `false`)
  to run without Redis by storing refresh tokens in encrypted session cookies
  (requires `[session].encrypt = true`; disables `POST /zip` and `POST /gfptar`)
* API/Logging: add `[logging].access_log` (`GFARM_HTTP_ACCESS_LOG`, default
  `false`; `true` in `gfarm-http-gateway-for-docker-dist.toml`) to toggle
  `uvicorn.access` logs (does not affect Gfarm command operation logs)
* API/Logging: add `[logging].audit_log` (`GFARM_HTTP_AUDIT_LOG`, default
  `true`) to toggle `AuditMiddleware` (`AUDIT` / `AUDIT_STATS`) logs (does not
  affect Gfarm command operation logs)
* Web UI/Auth: add `[ui]` configuration (`GFARM_HTTP_UI_*`) for customizing
  application `name`, `short_name`, `description`, `login_title`,
  `templates_dir`, and per-location images (`logo`, `login_logo`, `favicon`,
  `apple_touch_icon`, `manifest_icon` via `*_file` or `*_url`) at runtime
  without rebuilding the frontend
* Web UI/Auth: split `templates/login.html` into built-in partials
  (`login_form.html`, `login_script.html`) and load custom overrides from
  `[ui].templates_dir` (`entrypoint.sh` defaults to `/config/templates` in
  Docker when unset) with fallback to built-in `templates/` so custom login
  pages only need to edit `login.html`

## Updated feature

* Security: add default clickjacking protection headers (`X-Frame-Options: DENY`
  and `Content-Security-Policy: frame-ancestors 'none'`) to HTTP responses
* Auth: support `cryptography >= 51.0.0` by normalizing standard Base64
  characters (`+`, `/`) in `[session].secret` / `GFARM_HTTP_SESSION_SECRET`
  to URL-safe Base64 (`-`, `_`)
* Auth: allow selecting the target Gfarm username on the login page (e.g., for
  `cyrus-sasl-xoauth2-idp` group/shared accounts), controlled per `[[oidc]]`
  provider via `allow_gfarm_username` (`GFARM_HTTP_OIDC_ALLOW_GFARM_USERNAME`)
  and `allowed_gfarm_usernames` (`GFARM_HTTP_OIDC_ALLOWED_GFARM_USERNAMES`)
* Auth: verify JWT issuers per `[[oidc]]` provider (with discovery metadata
  fallback) and support per-provider `request_scopes` for login requests and
  `token_required_scopes` for access token validation
* Auth: accept case-insensitive `Basic` and `Bearer` schemes in the
  `Authorization` header
* Auth: add `[auth].login_type` (`GFARM_HTTP_LOGIN_TYPE`, `"oidc"` by default, or
  `"password"`) to exclusively select whether the login page and login
  endpoints use OIDC (`GET /login_oidc`) or password (`POST /login_passwd`,
  returning `403 Forbidden` for the inactive method)
* Auth: add CSRF token validation alongside `SameSite=Lax` (defense in depth)
  via `X-CSRF-Token` / `csrf_token` / `/logout` `state` (`403 Forbidden` on
  mismatch) for session-cookie requests while exempting `Authorization` header
  requests
* API: expose supported API options on `/debug/` (only when `debug = true` /
  `GFARM_HTTP_DEBUG=true`; otherwise returns `404 Not Found`)
* API: reject NUL (`\x00`), CR (`\r`), and LF (`\n`) characters in API
  file/directory paths (`400 Bad Request`)
* API: return NDJSON (`{"name": ...}`) from `GET /dir` when `long_format=false`
  and `output_format=json` (fixing `gfarm-http ls -j`)
* API: return HTTP 200 (instead of 204) with `Content-Length: 0` when opening
  or downloading an empty file via `GET /file` so browsers and clients can
  open empty files consistently
* API: emit structured `AUDIT` logs (request ID, client IP, user, auth type,
  method, route template, status code, and full streaming duration) and
  shutdown `AUDIT_STATS` summaries via `AuditMiddleware`; disable
  `uvicorn.access` by default (breaking change, since reverse proxies usually
  log HTTP access; Gfarm command operation logs are unaffected)
* CLI: add `--max-time` global option and `GFARM_HTTP_CLI_MAX_TIME` environment
  variable to `gfarm-http` to configure the total HTTP request timeout
  (default: `0`, disabled, matching `curl`)
* Web UI/API/CLI: support Gfarm URL (`gfarm://servername:port/...`) symlinks
  and paths using the `.gfarm/<host>:<port>/<path>` format in URLs and API
  paths (matching `gfarm2fs` so reverse proxies do not collapse `//`), while
  keeping `gfarm://` in breadcrumbs, stat details, and legacy hash fragment
  links
* Web UI: add a reload button between the home and parent directory buttons to
  refresh the current directory listing without reloading the browser page
* Web UI: to reduce accidental taps in mobile view (list and icon views), open
  files and directories only when single-tapping the entry name and ignore taps
  elsewhere on the row (selection uses the checkbox; desktop keeps double-click)
* Web UI: show error status in the upload progress view when all files fail
  (displaying the `error` badge and `Upload failed` message instead of
  `completed`)
* Web UI: display existing Gfarm entries containing NUL (`\x00`), CR (`\r`), or
  LF (`\n`) characters as greyed out and disabled (`Unsupported name`)
* Web UI: wrap breadcrumb navigation items and long folder names across lines
  without horizontal overflow (cap breadcrumb height with vertical scroll,
  place trailing slashes after each folder name, and auto-scroll to the
  bottom on directory changes)
* Web UI: reorganize the top toolbar (`Home`, new `Parent directory` button,
  `New`, filters, actions, and user menu) above the full-width breadcrumb bar
* Web UI: support `Folder`, `Symlink`, `No extension`, and dot-prefixed file
  extensions (`.txt`, etc.) in the file type filter dropdown
* Web UI: prompt for confirmation before switching tabs in the side panel when
  the `Perms` or `ACL` tab has unsaved changes (closing the panel discards
  changes without prompting)
* Web UI: navigate to `/` and show a warning notification when clicking the
  `Home` button while no home directory is registered for the user in Gfarm
  (`gfuser`)
* Config: require non-empty `gfarm_config_file` / `GFARM_HTTP_GFARM_CONFIG_FILE`
  at startup
* Config: validate `tmpdir` / `GFARM_HTTP_TMPDIR` in the Python server at startup
  (require a delimited `tmp`/`temp` path token, ownership by the running
  user, and mode `0700`; create with `0700` if missing; and clean up
  `tokens`/`tartmp` subdirectories in Python instead of `gfarm-http-gateway.sh`)
* Build: update container images to Ubuntu 26.04 base, bundled Gfarm to
  2.8.12, and the React build environment to Node.js 26
* Build: update Python and React dependencies
* Build: unify Compose examples into `server/compose.yaml.sample`
* Docs: add Apache HTTP Server reverse-proxy sample configuration
  and document standalone and chained deployments, WebSocket, and large
  streaming transfers. The docker/dist tests use the published Apache HTTP
  Server and NGINX configuration examples.

## Bug fix

* Auth: distinguish authentication failures from Gfarm connection errors in `/user_info`
* Auth: remove the deprecated `session_state` check in the OIDC callback
* Auth: clear the stale session token when refreshing the OIDC token fails
  (either on non-retriable errors such as `invalid_grant` or after exhausting
  `oidc_max_attempts`) so users are prompted to sign in again instead of
  remaining stuck in an unrecoverable session
* Auth: renew Redis refresh locks with owner verification while token refresh
  is in progress and abort saving if lock ownership loss is detected before
  saving (transient Redis errors are retried until the lock expires)
* Auth: when a token response omits `refresh_token` (in either Redis or
  stateless cookie mode), keep the previous refresh token on refresh; on login,
  keep the session active only while the issued `access_token` remains valid and
  clear the session to prompt re-authentication once it expires
* API: reject control characters (`NUL`, `CR`, `LF`) with `400 Bad Request` on
  `/symlink`, `/zip`, `/copy`, and `/gfptar` paths as well as `/move`
* API: remove the temporary file of `PUT /copy` when the copy fails or the
  client disconnects
* API: support 0-byte files in `PUT /copy`, propagate `POST /zip` export errors
  instead of closing a partial archive, and preserve leading/trailing spaces,
  symlink targets containing `' -> '`, and `time_format=short` listings in
  `GET /dir`
* CLI: exit non-zero when an NDJSON response stream (`copy`, `gfptar`) emits an
  error line, and write downloaded files via a temporary file preserving
  existing file permissions on overwrite or applying `umask` on new files
  * If the output path is a symlink, the link is kept and its target is replaced
  * The directory of the target file must be writable
  * Overwriting a hard-linked file detaches it from its other links
  * New files are created with mode `0600` where `/proc` is unavailable
* API: rename the typoed `menbers` key to `members` in `GET /groups?long_format=true`
  responses
* API: fix inverted `can_access()` condition when `gfexport` fails in
  `GET /file/{path}` and `PUT /copy`, so unreadable files return
  `403 Forbidden` and readable files that fail export return
  `500 Internal Server Error`
* API: escape `"` and `\` and emit RFC 5987 `filename*` in
  `Content-Disposition` headers for `GET /file` and `POST /zip` downloads
* API: update the legacy `/debug/` page and Starlette/FastAPI template response
  handling for current APIs
* API/Web UI: reject mode and ACL updates (`PUT /attr/{path}` and
  `PUT /acl/{path}`) as well as direct ACL reads (`GET /acl/{path}`) targeting
  symbolic links with `400 Bad Request` so link targets are not accessed or
  modified unintentionally; in the Web UI, disable editing in the `Perms`
  (keeping RWX checked and grayed out) and `ACL` tabs for symbolic links and
  skip requesting `GET /acl/{path}` for known symbolic links
* Login: safely escape error messages on the login page to prevent script
  errors on multiline messages and harden against XSS
* Web UI: fix `UploadParallelLimit` initializing to `1` instead of the default
  `5` due to an initial empty-string write to `localStorage`
* Web UI: improve contrast of warning and info notification popups (dark text
  and visible close button) so they remain readable in dark mode
* Web UI: prevent duplicate rows in the file list when overlapping directory
  requests occur
* Web UI: fix navigation when a directory contains only one subdirectory so
  clicking it opens that directory instead of returning to the parent with the
  detail panel open
* Web UI: normalize leading zeros in file permission `Mode` on the detail panel
* Web UI: include directories in file type filtering
* Web UI: ignore `Enter` key submission during IME composition in rename and
  new-directory input modals
* Web UI: fix query parameter formatting for symlink resolution requests
  (no impact on current features; fixed for future use)
* Web UI: ensure the upload progress bar updates to the final percentage on
  completion (fixing cases where fast or empty-file uploads stayed below 100%
  due to progress update throttling)
* Web UI: disable `apiFetch` automatic retries on state-changing requests
  (`POST`, `PUT`, `DELETE`, `PATCH`), require an explicit `done: true`
  confirmation in `copy` streams, and exclude unsupported control-character
  filenames from `IconView` actions and select-all counts
* Docs: document `token_user_claim` stability and uniqueness requirements in
  `server/README.md` and `gfarm-http-gateway.toml.sample`
* Config: fail at startup when the `gfarm-http-gateway` configuration file or
  `gfarm_config_file` does not exist (`/dev/null` is allowed for
  `GFARM_HTTP_CONFIG_FILE`)

## Documentation

* Auth: update session secret generation examples in configuration samples and
  `server/README.md` to `openssl rand -base64 32 | tr '+/' '-_'`
* Config(Auth,Dev): document TOML configuration, multi-provider OIDC setup (including
  `server/gfarm-http-gateway-for-HPCI.toml.sample`), explicit Gfarm client
  configuration (`GFARM_CONFIG_FILE` and `~/.gfarm2rc` are not used),
  `GFARM_HTTP_CONFIG_FILE=/dev/null` startup, and `DEVELOPMENT.md` test/runbook
  procedures

---

# Release note for gfarm-http-gateway v0.2.0

[2026.01.26]

* initial implementation of the React Web UI and `gfarm-http` CLI client

---

# Release note for gfarm-http-gateway v0.1.0

[2025.04.01]

* initial implementation of the HTTP/REST API server
