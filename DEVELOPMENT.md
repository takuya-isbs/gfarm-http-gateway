# Development

## Run a source development server on docker/dist c2

Use this setup to run the checkout directly on c2 with debug logging and automatic reload, without building the Docker image.

- Gfarm cluster and JWT Server setup: Follow `docker/dist/README.md` in the Gfarm checkout.
- Web UI login on c2: See [Configure authentication and access the Web UI](#configure-authentication-and-access-the-web-ui).
- Clone this repository into the Gfarm source checkout if needed:

  ```sh
  cd (Gfarm source checkout)
  git clone https://github.com/oss-tsukuba/gfarm-http-gateway.git
  ```

- From the Docker host, run `make` in `docker/dist` to enter c1, then run `ssh c2` there.
- Install development dependencies on c2:

  ```sh
  cd ~/gfarm/gfarm-http-gateway/server
  make setup-latest-with-sys-packages
  make setup-dev
  ```

  This installs Python 3.12+, Node.js 26 via nvm, and the Redis server package.
- Start Redis and confirm it is ready:

  ```sh
  redis-server ./redis-for-docker-dist.conf
  redis-cli -h 127.0.0.1 -p 6379 ping  # PONG
  ```

  Stop Redis with `redis-cli -h 127.0.0.1 -p 6379 shutdown`.
- Start the development server from `server/`:

  ```sh
  bin/gfarm-http-gateway-dev-for-docker-dist.sh --port 8000
  ```

  The script defaults `GFARM_HTTP_CONFIG_FILE` and `GFARM_HTTP_GFARM_CONFIG_FILE` to `server/gfarm-http-gateway-for-docker-dist.toml` and `server/gfarm2.conf-for-docker-dist` when unset or empty, and the server validates that both files exist.
  To start the server using environment variables only (without a config file), set `GFARM_HTTP_CONFIG_FILE=/dev/null`.
- To use c3, repeat the dependency and Redis setup there before starting the server.
- Debug page (`/debug`):
  - Access: enabled only when `debug = true` (`GFARM_HTTP_DEBUG=true`); otherwise returns `404 Not Found`.
  - Side effects of `debug = true`:
    - Log level: `logging.DEBUG` with tracebacks.
    - Dumps: `app_config`, OIDC metadata, and command `env`.
  - `--log-level debug`: enables debug logs only and does not expose `/debug`.

## Development tests

Run the Gfarm-independent test suites and coverage reports from the repository root:

```sh
make test-unit-all
```

This runs the server Python tests and coverage, Go client API/unit statement coverage, and CLI/Web UI OpenAPI request coverage. The Web UI tests use API mocks. No live Gfarm is required. OpenAPI coverage reports CLI, Web UI, and combined rates for operations, path/query parameters, and enum/boolean values; it lists missing items and fails below the checked-in baseline. API and code coverage remain separate metrics.

`test-api-coverage` runs one Go OpenAPI request test to record CLI requests, then directly runs the same API-mocked Chromium Playwright suite as `make -C server test-unit-webui-chromium` to record Web UI requests. `test-unit-all` runs `client test-coverage` and then the complete `test-api-coverage` target. The focused Go request test is repeated once to collect CLI request evidence; the Playwright suite runs once.

The Go coverage target selects tests named with the `TestAPI` and `TestUnit` prefixes. Keep new Go tests in one of these categories so `test-unit-all` includes them. To run the complete Go suite without category filtering, use `make -C client test-contract`.

Prerequisites:

- Node.js and project setup:
  - If Node.js 26 is already installed, activate it (for example, `nvm use 26`) and run `make -C server setup-latest` followed by `make -C server setup-dev`. This target uses `INSTALL_SYS_PACKAGES=0`; it creates the Python environment, installs runtime and dev/test tools, and runs `npm ci` plus the frontend build, but does not install Node.js.
  - If Node.js 26 and system packages are needed, run `make -C server setup-latest-with-sys-packages` followed by `make -C server setup-dev`. This sets `INSTALL_SYS_PACKAGES=1`, installs Node.js 26 through nvm, and performs the Python and frontend setup. Activate Node.js 26 in your shell with `nvm use 26` before running `make ci`.
- Playwright browsers:
  - Install: `make -C server setup-playwright` (Chromium) or `make -C server setup-playwright-all` (all browsers).
  - OS requirement: `--with-deps` uses `apt-get` (Ubuntu/Debian only).
  - RHEL/Rocky Linux: run `npx --prefix server/frontend/app/react-app playwright install` without `--with-deps`, or use the Playwright Docker image.

CI and local test runs:

- GitHub Actions:
  - `unit-test`: runs `make ci` (lint, server/client unit tests, API coverage, and Web UI tests on Chromium).
  - `unit-test-browsers`: runs the Web UI tests on WebKit, `mobile-safari`, Firefox, and `mobile-chrome` in separate jobs. WebKit and `mobile-safari` use `--workers=1 --retries=5`.
- Local `make ci`: runs the same checks as `unit-test`, with one Playwright worker. It does not cover the other browsers.
  - Web UI tests require Ubuntu/Debian or the Playwright Docker image.
- Local `make test-unit-all`: preserves the caller's `CI` setting and runs the Web UI tests on all browsers.

GitHub Actions also runs real-Gfarm E2E jobs (minimum Python, maximum Python over HTTPS, and systemd) in parallel with `make ci`:

- Checkout: the default branch of `oss-tsukuba/gfarm` under `gfarm/`; this repository under `gfarm/gfarm-http-gateway/`.
- Services: Start the `docker/dist` Gfarm, Keycloak, JWT Server, and `gfarm-http-gateway`.
- Test: Run the same `make -C docker/dist/http-gateway test-e2e` command used locally.
- Failure logs: Upload service logs when the integration job fails.

Run only the local lint checks with `make lint`: Go formatting and `go vet`, Python `ruff` and `mypy`, React source ESLint, and ESLint/Prettier for JavaScript test files and their Playwright configuration.

### Run one test while developing

| Component | Run from | Command |
| --- | --- | --- |
| Go client | `client/` | `go test ./cmd/gfarm-http -run '^TestAPIChmodUsesPut$' -v` |
| Server Python | `server/` | `./bin/gfarm-http-gateway-test.sh api/test/test_api_route_coverage.py -k test_analyze_coverage_counts_operations_parameters_and_values_per_client` |
| Web UI | `server/frontend/app/react-app/` | `npm run test:unit-webui:chromium -- tests/download.test.js` |

### Test against a real Gfarm

These checks use a real Gfarm. (The Web UI suite in `make test-unit-all` uses API mocks and does not require a live Gfarm.)

For React app npm package updates and their verification steps, see the
[dependency update procedure in `server/README.md`](server/README.md#to-update-react-app-dependencies).

> **Important:** Every `make test-e2e` run stops c1's existing `jwt-agent`, obtains a new passphrase from the JWT Server, and starts the agent again with it.

Before running the full suite, the matrix, or a single Web UI case:

1. Initialize the Gfarm cluster and start Keycloak and the JWT Server. Follow “Explore on virtual clusters” and “For OAuth authentication” in the Gfarm checkout's `docker/dist/README.md`.
2. From this repository root on the Docker host, prepare the Gfarm CA certificates and start the Compose services:

   ```sh
   make -C ../docker/dist/http-gateway setup
   make -C ../docker/dist/http-gateway update-keycloak-config
   make -C ../docker/dist/http-gateway up
   ```

   If the services are already configured and running, reuse them. Local and GitHub Actions startup targets use the same Compose health checks, which request `/openapi.json` from each gateway and HTTPS proxy. For Redis configuration, certificate setup, or restarting the stack, see “Run with Docker Compose” in the Gfarm checkout's `docker/dist/http-gateway/README.md`.
3. Choose a test command below.

- Gfarm client command (`gfarm-http`) through a configured `gfarm-http-gateway`: Configure `GFARM_HTTP_URL` and authentication, ensure `/tmp` exists in Gfarm, then run `make -C client test`. It removes its unique test directory on exit.
- Full docker/dist suite against one running gateway: Run from this repository root with the Keycloak test user's password:

  ```sh
  GFARM_HTTP_TEST_PASSWORD=... make -C ../docker/dist/http-gateway test-e2e
  ```

- Docker/dist matrix: Start the stack and run the assigned suites for HTTPS, Python 3.11, Python 3.15, systemd, and stateless mode:

  ```sh
  GFARM_HTTP_TEST_PASSWORD=... make -C ../docker/dist/http-gateway test-e2e-matrix
  ```

  Python versions and source checksums are managed in `server/python-versions.env` and shared by the Dockerfile, Compose, and Bake definitions.

  The Node.js version for `server/Dockerfile` is managed in `server/node-version.txt` (`--build-arg NODE_VERSION=...` overrides it).
  `make -C server update-package-lock` records the active Node.js version when the major matches (latest for `NODE_VERSION` in CI).

  The matrix and its individual targets share `test-e2e-matrix.log`. The matrix and stateless targets ask before starting containers if that log exists. After approval, startup must succeed before the log is overwritten.

- Stateless HTTPS only: After registering the Keycloak redirect URLs with `update-keycloak-config`, run `make -C ../docker/dist/http-gateway test-e2e-stateless` with the test user's password and an existing gateway image.

  In the docker/dist Keycloak environment, a regular login issued one 2,451-byte session cookie containing both tokens. The response headers totaled 2,667 bytes, which fit the smaller 4 KiB Nginx default.

  The test pads the post-login destination with 3,200 characters to force cookie splitting independently of token size. The callback's long `Location` and multiple `Set-Cookie` fields exceeded an 8 KiB response buffer. The dedicated example in `server/e2e-test/docker-dist/nginx-stateless.conf` uses `proxy_buffer_size 16k` with `proxy_buffering off` and the default request-header limits and timeouts.

- One docker/dist Web UI case:
  - List case titles with `make -C ../docker/dist/http-gateway list-webui-cases`. Listing does not require the docker/dist services or a password.
  - Run one listed title with the Keycloak test user's password:

    ```sh
    GFARM_HTTP_TEST_PASSWORD=... \
    GFARM_HTTP_WEBUI_CASE='<exact title from the list>' \
    make -C ../docker/dist/http-gateway test-webui
    ```

    This runs only the selected Web UI case.
- Cache cleanup: Run `make -C ../docker/dist/http-gateway clean-test-cache` to remove the per-user Playwright dependency cache.

A single Web UI case reuses a valid credential or refreshes it if needed. Each test run removes its unique temporary Gfarm directory. Runner implementation and fixture details are in `server/e2e-test/test-http-gateway-docker-dist.sh`; matrix orchestration is in `server/e2e-test/test-http-gateway-docker-dist-matrix.sh`.

### Run a component test suite

- Server Python tests: `make -C server test-unit`.
- Complete Go test suite with OpenAPI request checks: `make -C client test-contract`.
- Go client statement coverage: `make -C client test-coverage`.
- Web UI JavaScript coverage (Chromium V8 -> `coverage/` HTML + stdout summary): `make -C server test-unit-webui-coverage` (also runs automatically during `make -C server test-unit-webui-chromium` and `make ci`; pass `GFARM_HTTP_UI_COVERAGE=0` to disable).
- CLI and Web UI API coverage: `make test-api-coverage` from the repository root.
- Go, Python, React source, and JavaScript test lint: `make lint` from the repository root.

## docker/dist test settings

These settings adapt the test runner to the docker/dist layout. Defaults for the docker/dist layout are in `docker/dist/http-gateway/Makefile` in the Gfarm checkout.

| Variable | Purpose |
|---|---|
| `GFARM_HTTP_TEST_PASSWORD` | Keycloak `user1` password required by the E2E suite. See “For OAuth authentication” in the Gfarm checkout’s `docker/dist/README.md` and `docker/dist/init-jwt.sh`. |
| `DOCKER_DIST_USER` | c1 user that runs `jwt-agent` (same as the `login` target) |
| `DOCKER_DIST_CLIENT` | Container that runs the Gfarm client and `jwt-agent` |
| `DOCKER_DIST_NETWORK` | Compose network used by the test containers |
| `DOCKER_DIST_CHECKOUT_ROOT` | docker/dist checkout path inside the client container |
| `DOCKER_DIST_WORKDIR` | docker/dist working directory inside the client container |
| `GFARM_HTTP_GATEWAY_DIR` | Path to the `gfarm-http-gateway` checkout |
| `GFARM_HTTP_GATEWAY_URL` | `http-gw` URL reachable from docker/dist and test containers |
| `JWT_SERVER_URL` | JWT Server URL used by the test login and `jwt-agent` |

## Common procedures

### Configure authentication and access the Web UI

The Compose `http-gw` HTTP and HTTPS redirect patterns are applied to the `hpci-pub` client by `make init`; their values are in `docker/dist/jwt-server/setup-keycloak/keycloak-config.yaml`. The login callback uses the `http-gw` `/` endpoint by default. After OIDC logout, the identity provider returns the browser to the `http-gw` `/logout` endpoint; `http-gw` adds a changing `state` query parameter and then clears its local session.

For a browser outside the Docker environment, configure its HTTP proxy by following “Use http proxy instead of remote desktop” in the Gfarm checkout’s `docker/dist/README.md`. A browser in the remote desktop environment does not need this proxy setting.

1. For a non-Compose URL such as c2, open the Keycloak admin console at `https://keycloak:8443/auth/admin/master/console/#/HPCI/` and log in (`admin/admin` in the docker/dist example).
2. Select the **HPCI** realm, open **Clients**, and edit **`hpci-pub`**.
3. Add the URL's Redirect URI pattern to both **Valid Redirect URIs** and **Valid Post Logout Redirect URIs**, then save.
4. Open the corresponding URL in a browser, click **Login**, then sign in as `user1` with the password described in “For OAuth authentication” in the Gfarm checkout’s `docker/dist/README.md` when redirected to Keycloak. The landing page includes API usage examples.

For the c2 source development server, use `http://c2:8000/` and register `http://c2:8000/*` in both Keycloak URI fields.

The login flow is the same for Compose `http-gw` and the c2 development server; use the URL and matching Redirect URI pattern for your endpoint. The `/*` suffix permits paths below that host and port, including the login callback and `/logout`. These wildcard entries are for this isolated `docker/dist` test setup. For production, register the specific public callback and post-logout URIs instead of broad wildcard patterns.

### Use the command-line client from c1

1. Prepare OAuth authentication in c1 by following “For OAuth authentication” in the Gfarm checkout’s `docker/dist/README.md`. Run `jwt-agent` and `sh edconf.sh oauth2` as the same user that will run the client. The client reads the token saved for that user.
2. Build and install the client into the user's home directory:

   ```sh
   cd ~/gfarm/gfarm-http-gateway/client
   make
   make PREFIX="$HOME/.local" install
   export PATH="$HOME/.local/bin:$PATH"
   ```

3. Set `GFARM_HTTP_URL` to the `http-gw` instance you want to use, then run read-only commands:

   ```sh
   # Docker Compose http-gw
   export GFARM_HTTP_URL=http://http-gw:8000
   # Or, development server on c2
   # export GFARM_HTTP_URL=http://c2:8000

   gfarm-http whoami
   gfarm-http ls -la /
   ```

   The Compose hostname is available to c1 on `gfarm_net`. Uncomment the c2 URL instead when using the development server.

4. To use the built client without installing it, run it from the checkout:

   ```sh
   cd ~/gfarm/gfarm-http-gateway/client
   make
   export GFARM_HTTP_URL=http://http-gw:8000
   # Or, for the development server on c2:
   # export GFARM_HTTP_URL=http://c2:8000
   ./gfarm-http whoami
   ./gfarm-http ls -la /
   ```

The installed and checkout-based commands were tested in c1 against Compose `http-gw`; `whoami` returned `user1` and the root listing succeeded. The c2 URL is the alternative when using the development server.

### Local HPCI verification (`server/hpci-dev`)

For developer-local verification against the HPCI OpenID Connect providers (`metis.hpci.nii.ac.jp` and `metis-c.hpci.nii.ac.jp`) using `override_redirect_uri = "http://localhost:8080/"` and self-signed TLS certificates, see [server/hpci-dev/README.md](server/hpci-dev/README.md).

From `server/hpci-dev`:

```sh
make build   # build local gfarm-http-gateway:latest image (CONTAINER_TOOL=podman for Podman)
make setup   # fetch HPCI config/CA via ../download-HPCI-config.sh and generate local config & TLS certs
make up      # start Compose services
make down    # stop Compose services
make clean   # remove downloaded/generated files (prompts for confirmation)
```

## Test suite inventory and IDs

All automated tests use multi-level hierarchical IDs in `<LAYER>-<CATEGORY>-<NNN>` format so new tests can be added within a functional group without renumbering unrelated suites. Each test definition carries an `ID:` comment above it, and Makefiles and runner scripts annotate the ID patterns they invoke. When adding, removing, or renaming a test case, update the `ID:` comment in the test file, any affected caller comments, and the category counts and Case ID list in this section.

| Category | Scope | Src | Run |
|---|---|---|---|
| `API-CORE-*` | Config helpers, string/error helpers, tempdirs, OpenAPI schema, security headers, UI metadata/assets (15) | `Src1` | `Run1, Run5` |
| `API-CONF-*` | Config loading (TOML/legacy), validation, env overrides, defaults (32) | `Src1, Src2` | `Run1, Run5` |
| `API-AUTH-*` | Login, `whoami`, `user_info`, debug actions, session cookies (35) | `Src1, Src2` | `Run1, Run5` |
| `API-LIST-*` | `GET /dir/{path}` listing, options, error handling (14) | `Src1` | `Run1, Run5` |
| `API-FILE-*` | Directories, file I/O, move, copy, attr, symlink (23) | `Src1` | `Run1, Run5` |
| `API-ARCH-*` | `POST /zip` and `POST /gfptar` archives (15) | `Src1` | `Run1, Run5` |
| `API-ACL-*` | ACL, users, and groups endpoints (9) | `Src1` | `Run1, Run5` |
| `API-REDIS-*` | Redis client locks and operations (8) | `Src2` | `Run1, Run5` |
| `API-COV-*` | OpenAPI route coverage analyzer (6) | `Src2` | `Run1, Run5` |
| `API-AUDIT-*` | Audit middleware logging and statistics aggregation (8) | `Src2` | `Run1, Run5` |
| `CLI-UNIT-*` | Go client HTTP method, timeout, path encoding & header redaction unit tests (12) | `Src3` | `Run2, Run5` |
| `CLI-SPEC-*` | Go client OpenAPI contract test (1) | `Src4` | `Run2, Run3, Run5` |
| `WEB-AUTH-*` | Login, logout, A2HS, 401 redirect, Settings modal (12) | `Src5` | `Run3, Run4, Run5` |
| `WEB-LIST-*` | List/icon views, virtual scroll, sort/filter, detail/URL panels (32) | `Src5` | `Run3, Run4, Run5` |
| `WEB-FILE-*` | Create dir/symlink, delete, move, rename, copy (24) | `Src5` | `Run3, Run4, Run5` |
| `WEB-XFER-*`, `WEB-FLV-012` | Upload, download, and `gfptar` archive operations (28) | `Src5` | `Run3, Run4, Run5` |
| `WEB-PERM-*` | File and directory permissions (8) | `Src5` | `Run3, Run4, Run5` |
| `WEB-ACL-*` | ACL management (9) | `Src5` | `Run3, Run4, Run5` |
| `E2E-CLI-*` | Real-Gfarm CLI operations via `gfarm-http` (21) | `Src6` | `Run6, Run7` |
| `E2E-AUTH-*` | `docker/dist` JWT Server & real Keycloak integration (3) | `Src7` | `Run7, Run8` |
| `E2E-WEB-*` | Real-Gfarm Web UI file operations (16) | `Src8` | `Run7, Run8` |
| `E2E-APACHE-*` | Apache HTTP Server HTTPS CLI and Web UI suites (1) | `Src9` | `Run7, Run9` |
| `E2E-CHAINED-PROXY-*` | Original client IP in audit logs through NGINX and Apache HTTP Server proxy chains (1) | `Src10` | `Run10` |
| `E2E-HIGH-LOAD-*` | Large transfers and parallel file operations through both proxy chains (2) | `Src11` | `Run11` |

**Src (Implementation)**

- `Src1`: `server/api/test/test_gfarm_http_gateway.py`
- `Src2`: `server/api/test/test_config.py`, `server/api/test/test_chunked_session.py`, `server/api/test/test_redis_client.py`, `server/api/test/test_api_route_coverage.py`
- `Src3`: `client/cmd/gfarm-http/client_test.go`
- `Src4`: `client/cmd/gfarm-http/openapi_contract_test.go`
- `Src5`: `server/frontend/app/react-app/tests/*.test.js` (per-file paths listed below)
- `Src6`: `client/test/gfarm-http-test.sh`
- `Src7`: `server/frontend/app/react-app/tests/docker-dist.jwt-server.spec.js`, `docker-dist.integration.spec.js`
- `Src8`: `server/frontend/app/react-app/tests/docker-dist.operations.spec.js`
- `Src9`: `server/e2e-test/test-http-gateway-docker-dist-matrix.sh`
- `Src10`: `server/e2e-test/test-chained-proxy-docker-dist.sh`
- `Src11`: `server/e2e-test/test-high-load-docker-dist.sh`

**Run (Callers)**

- `Run1`: `make -C server test-unit`
- `Run2`: `make -C client test-coverage` / `make -C client test-contract`
- `Run3`: `make test-api-coverage`
- `Run4`: `make -C server test-unit-webui-{chromium,coverage,firefox,webkit,mobile-chrome,mobile-safari,mobile,all}`
- `Run5`: `make ci` (Chromium) and `make test-unit-all` (all browsers)
- `Run6`: `make -C client test`
- `Run7`: `make -C ../docker/dist/http-gateway test-e2e` / `test-e2e-matrix`
- `Run8`: `make -C ../docker/dist/http-gateway test-webui`
- `Run9`: `make -C ../docker/dist/http-gateway test-e2e-apache`
- `Run10`: `make -C ../docker/dist/http-gateway test-e2e-chained-proxy`
- `Run11`: `make -C ../docker/dist/http-gateway test-e2e-high-load`

### Case ID list

#### `API-CORE-*` (API-CORE-001..API-CORE-015)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-CORE-001`: `test_openapi_documents_streaming_response_content_types`
- `API-CORE-002`: `test_str2bool`
- `API-CORE-003`: `test_str2list`
- `API-CORE-004`: `test_str2none`
- `API-CORE-005`: `test_raise_gfarm_http_error_maps_exception_status`
- `API-CORE-006`: `test_load_config_from_file_filters_and_unquotes`
- `API-CORE-007`: `test_load_config_from_env_filters_keys`
- `API-CORE-008`: `test_manage_tempfiles_creates_private_directories`
- `API-CORE-009`: `test_check_tempdir_mode_rejects_insecure_directory`
- `API-CORE-010`: `test_classify_gfarm_error`
- `API-CORE-011`: `test_normalize_fernet_key_converts_standard_base64`
- `API-CORE-012`: `test_security_headers_prevent_clickjacking`
- `API-CORE-013`: `test_security_headers_attached_to_unhandled_500_response`
- `API-CORE-014`: `test_index_and_manifest_reflect_ui_text_config`
- `API-CORE-015`: `test_ui_assets_serve_custom_files_urls_and_fallbacks`

#### `API-CONF-*` (API-CONF-001..API-CONF-024)

Location: `server/api/test/test_config.py`

- `API-CONF-001`: `test_legacy_parser_handles_empty_values_and_comments`
- `API-CONF-002`: `test_legacy_format_conf_expands_placeholders`
- `API-CONF-003`: `test_legacy_invalid_numeric_values_fallback_safely`
- `API-CONF-004`: `test_legacy_validate_conf_raises_on_missing_required_keys`
- `API-CONF-005`: `test_toml_matches_legacy_app_config`
- `API-CONF-006`: `test_toml_does_not_expand_placeholders`
- `API-CONF-007`: `test_toml_syslog_parsing_variants`
- `API-CONF-008`: `test_toml_invalid_syntax_and_multiple_oidc_rejected`
- `API-CONF-009`: `test_env_overrides_legacy_and_toml_config`
- `API-CONF-010`: `test_resolve_config_file_prefers_toml`
- `API-CONF-011`: `test_bundled_sample_configs_load_cleanly`
- `API-CONF-012`: `test_env_only_without_config_file`
- `API-CONF-013`: `test_parse_syslog_address_variants`
- `API-CONF-014`: `test_bundled_other_conf_samples_load_cleanly`
- `API-CONF-015`: `test_gateway_exits_on_config_error`
- `API-CONF-016`: `test_missing_required_key_raises_config_error`
- `API-CONF-017`: `test_config_default_toml_excludes_required_keys`
- `API-CONF-018`: `test_env_oidc_overrides_only_first_provider`
- `API-CONF-019`: `test_empty_non_empty_required_key_raises_config_error`
- `API-CONF-020`: `test_oidc_provider_issuers_parsing_and_env_override`
- `API-CONF-021`: `test_oidc_scopes_and_token_required_scopes_parsing`
- `API-CONF-022`: `test_oidc_allow_gfarm_username_and_allowed_gfarm_usernames_parsing`
- `API-CONF-023`: `test_oidc_per_provider_token_settings`
- `API-CONF-024`: `test_empty_gfarm_config_file_raises_config_error`
- `API-CONF-029`: `test_stateless_mode_config`
- `API-CONF-030`: `test_logging_access_and_audit_log_flags`
- `API-CONF-031`: `test_decrypt_token_clears_session_on_store_mismatch`
- `API-CONF-032`: `test_legacy_conf_expands_token_issuers_placeholders`
- `API-CONF-033`: `test_session_secure_default_toml_and_env_override`
- `API-CONF-034`: `test_ui_text_defaults_toml_and_env_override`
- `API-CONF-035`: `test_ui_image_defaults_toml_and_env_override`
- `API-CONF-036`: `test_lifespan_exits_when_redis_ping_fails`

#### `API-AUTH-*` (API-AUTH-001..API-AUTH-036)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-AUTH-001`: `test_whoami_oidc_auth`
- `API-AUTH-002`: `test_whoami_basic_auth`
- `API-AUTH-003`: `test_whoami_anon_auth_enabled`
- `API-AUTH-004`: `test_whoami_anon_auth_disabled`
- `API-AUTH-005`: `test_whoami_oidc_session`
- `API-AUTH-006`: `test_whoami_basic_session`
- `API-AUTH-007`: `test_debug_page_api_actions`
- `API-AUTH-008`: `test_user_info_with_access_token`
- `API-AUTH-009`: `test_user_info_with_password`
- `API-AUTH-010`: `test_user_info_None`
- `API-AUTH-011`: `test_user_info_distinguishes_auth_and_connection_error`
- `API-AUTH-012`: `test_parse_authorization_scheme_case_insensitive`
- `API-AUTH-035`: `test_user_info_handles_get_access_token_exception`
- `API-AUTH-036`: `test_set_env_invalid_bearer_does_not_log_token`

Location: `server/api/test/test_chunked_session.py`

- `API-AUTH-026`: `test_chunked_session_splits_and_reassembles_large_session`
- `API-AUTH-027`: `test_chunked_session_accepts_multiple_cookie_headers`
- `API-AUTH-028`: `test_login_page_escapes_error_message_with_tojson`
- `API-AUTH-029`: `test_debug_page_returns_404_when_debug_disabled`
- `API-AUTH-030`: `test_session_cookie_sets_secure_attribute_when_enabled`
- `API-AUTH-031`: `test_custom_login_template_includes_partials_with_fallback`
- `API-AUTH-032`: `test_login_page_reflects_ui_text_config`
- `API-AUTH-033`: `test_login_page_reflects_custom_ui_images`
- `API-AUTH-034`: `test_chunked_session_handles_three_chunks_and_clear`

#### `API-OIDC-*` (API-OIDC-001..API-OIDC-016)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-OIDC-001`: `test_login_oidc_username_is_used_by_set_env`
- `API-OIDC-002`: `test_per_provider_token_settings_in_verify_and_user_claim`
- `API-OIDC-003`: `test_login_page_renders_provider_select_only_for_multiple_providers`
- `API-OIDC-004`: `test_login_oidc_selects_provider_and_rejects_unknown`
- `API-OIDC-005`: `test_auth_callback_uses_session_provider`
- `API-OIDC-006`: `test_refresh_token_uses_session_provider`
- `API-OIDC-007`: `test_all_oidc_jwks_merges_multiple_provider_keys`
- `API-OIDC-008`: `test_verify_token_auto_fetches_issuer_from_metadata`
- `API-OIDC-009`: `test_verify_token_uses_matching_provider_jwks_and_issuer`
- `API-OIDC-010`: `test_index_oidc_callback_requires_only_code`
- `API-OIDC-011`: `test_oidc_build_oauth_client_kwargs_includes_scope_when_configured`
- `API-OIDC-012`: `test_verify_token_enforces_token_required_scopes`
- `API-OIDC-013`: `test_oidc_username_selection_disabled_rejects_username`
- `API-OIDC-014`: `test_oidc_username_selection_allowed_list_enforces_whitelist`
- `API-OIDC-015`: `test_refresh_token_retry_and_stale_session_cleanup`
- `API-OIDC-016`: `test_use_refresh_token_extends_lock_and_aborts_on_loss`

#### `API-CSRF-*` (API-CSRF-001..API-CSRF-005)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-CSRF-001`: `test_csrf_required_for_session_state_changing_requests`
- `API-CSRF-002`: `test_csrf_skipped_for_authorization_header_requests`
- `API-CSRF-003`: `test_csrf_enforced_on_login_passwd_and_logout_endpoints`
- `API-CSRF-004`: `test_readonly_get_routes_do_not_call_check_csrf`
- `API-CSRF-005`: `test_state_changing_endpoints_require_csrf_without_auth_header`

#### `API-TMPDIR-*` (API-TMPDIR-001..API-TMPDIR-006)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-TMPDIR-001`: `test_prepare_tmpdir_creates_with_0700`
- `API-TMPDIR-002`: `test_prepare_tmpdir_cleans_existing_valid_dir`
- `API-TMPDIR-003`: `test_prepare_tmpdir_rejects_non_0700_permissions`
- `API-TMPDIR-004`: `test_prepare_tmpdir_rejects_different_owner`
- `API-TMPDIR-005`: `test_prepare_tmpdir_requires_tmp_or_temp_token`
- `API-TMPDIR-006`: `test_tmpdir_subdirs_match_configured_paths`

#### `API-ERR-*` (API-ERR-001)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-ERR-001`: `test_raise_gfarm_http_error_exc_to_status_mapping`

#### `API-HTTP-*` (API-HTTP-001)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-HTTP-001`: `test_http_request_transient_status_retry`

#### `API-LIST-*` (API-LIST-001..API-LIST-014)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-LIST-001`: `test_dir_list`
- `API-LIST-002`: `test_dir_list_a`
- `API-LIST-003`: `test_dir_list_l`
- `API-LIST-004`: `test_dir_list_R`
- `API-LIST-005`: `test_dir_list_e`
- `API-LIST-006`: `test_dir_list_json`
- `API-LIST-007`: `test_dir_list_err`
- `API-LIST-008`: `test_dir_list_ign_err`
- `API-LIST-009`: `test_gfls_generator_merges_newline_in_filename`
- `API-LIST-010`: `test_dir_list_long_format_false_respects_output_format`
- `API-LIST-011`: `test_gfls_generator_defaults_to_non_recursive`
- `API-LIST-012`: `test_can_access_checks_target_without_recursion`
- `API-LIST-013`: `test_dir_list_time_format_and_effperm_matrix`
- `API-LIST-014`: `test_gfls_generator_limits_diagnostic_seen_lines_bytes`

#### `API-FILE-*` (API-FILE-001..API-FILE-023)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-FILE-001`: `test_dir_create`
- `API-FILE-002`: `test_dir_remove`
- `API-FILE-003`: `test_file_export`
- `API-FILE-004`: `test_file_import`
- `API-FILE-005`: `test_file_import_err`
- `API-FILE-006`: `test_file_remove`
- `API-FILE-007`: `test_file_remove_with_args`
- `API-FILE-008`: `test_move_rename`
- `API-FILE-009`: `test_get_attr`
- `API-FILE-010`: `test_change_attr`
- `API-FILE-011`: `test_create_symlink`
- `API-FILE-012`: `test_get_symlink`
- `API-FILE-013`: `test_file_copy`
- `API-FILE-014`: `test_attr_with_japanese_and_space_path`
- `API-FILE-015`: `test_routes_reject_control_characters_in_path`
- `API-FILE-016`: `test_file_download_empty_file_returns_200`
- `API-FILE-017`: `test_fullpath_restores_dot_gfarm_prefix`
- `API-FILE-018`: `test_change_attr_rejects_symlink`
- `API-FILE-019`: `test_gfexport_failure_maps_status_from_can_access`
- `API-FILE-020`: `test_match_checksum_cases`
- `API-FILE-021`: `test_get_lsinfo_cases`
- `API-FILE-022`: `test_get_symlink_regular_file_and_missing`
- `API-FILE-023`: `test_file_copy_cleans_up_temp_file_on_failure`

#### `API-ARCH-*` (API-ARCH-001..API-ARCH-016)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-ARCH-001`: `test_zip_export_file_and_directory`
- `API-ARCH-002`: `test_zip_export_nest_directory`
- `API-ARCH-003`: `test_zip_export_file`
- `API-ARCH-004`: `test_zip_export_file_not_found`
- `API-ARCH-005`: `test_zip_export_gfls_error`
- `API-ARCH-006`: `test_zip_export_gfexport_error`
- `API-ARCH-007`: `test_gfptar_create`
- `API-ARCH-008`: `test_gfptar_update`
- `API-ARCH-009`: `test_gfptar_append`
- `API-ARCH-010`: `test_gfptar_error`
- `API-ARCH-012`: `test_stateless_mode_disables_zip_and_gfptar`
- `API-ARCH-013`: `test_zip_export_escapes_content_disposition_filename`
- `API-ARCH-014`: `test_gfptar_builds_expected_arguments`
- `API-ARCH-015`: `test_zip_export_stops_when_client_disconnects`
- `API-ARCH-016`: `test_zip_export_queue_bounded_under_slow_consumer`

#### `API-ACL-*` (API-ACL-001..API-ACL-009)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-ACL-001`: `test_get_acl`
- `API-ACL-002`: `test_set_acl`
- `API-ACL-003`: `test_get_users`
- `API-ACL-004`: `test_get_users_with_long_format`
- `API-ACL-005`: `test_get_groups`
- `API-ACL-006`: `test_get_group_with_long_format`
- `API-ACL-007`: `test_set_acl_rejects_symlink`
- `API-ACL-008`: `test_get_groupuser_cases`
- `API-ACL-009`: `test_get_acl_rejects_symlink`

#### `API-REDIS-*` (API-REDIS-001..API-REDIS-008)

Location: `server/api/test/test_redis_client.py`

- `API-REDIS-001`: `test_connect_reuses_client_and_close_resets_it`
- `API-REDIS-002`: `test_redis_operations_delegate_to_client`
- `API-REDIS-003`: `test_acquire_lock_succeeds_after_retry`
- `API-REDIS-004`: `test_acquire_lock_returns_failure_after_retries`
- `API-REDIS-005`: `test_release_lock_returns_eval_result`
- `API-REDIS-006`: `test_ping_logs_error_and_reraises_on_connection_failure`
- `API-REDIS-007`: `test_redis_client_propagates_errors`
- `API-REDIS-008`: `test_extend_lock_returns_eval_result`

#### `API-COV-*` (API-COV-001..API-COV-006)

Location: `server/api/test/test_api_route_coverage.py`

- `API-COV-001`: `test_find_openapi_operation_matches_method_and_path`
- `API-COV-002`: `test_find_openapi_operation_rejects_unknown_method_or_path`
- `API-COV-003`: `test_analyze_coverage_counts_operations_parameters_and_values_per_client`
- `API-COV-004`: `test_coverage_below_baseline_detects_new_operation_and_flag`
- `API-COV-005`: `test_analyze_coverage_counts_enum_path_parameter_values`
- `API-COV-006`: `test_analyze_coverage_extracts_non_trailing_path_parameter`

#### `API-AUDIT-*` (API-AUDIT-001..API-AUDIT-008)

Location: `server/api/test/test_audit.py`

- `API-AUDIT-001`: `test_audit_middleware_logs_route_template_user_and_duration`
- `API-AUDIT-002`: `test_audit_middleware_measures_full_streaming_duration`
- `API-AUDIT-003`: `test_audit_middleware_never_logs_sensitive_headers_or_query`
- `API-AUDIT-004`: `test_audit_middleware_records_unhandled_exception_as_500`
- `API-AUDIT-005`: `test_audit_middleware_skips_excluded_prefixes_and_normalizes_404`
- `API-AUDIT-006`: `test_audit_stats_summary_aggregation`
- `API-AUDIT-007`: `test_gateway_app_registers_audit_middleware_and_stats`
- `API-AUDIT-008`: `test_audit_middleware_disabled_and_uvicorn_access_logger_toggle`

#### `CLI-UNIT-*` (CLI-UNIT-001..CLI-UNIT-012)

Location: `client/cmd/gfarm-http/client_test.go`

- `CLI-UNIT-001`: `TestAPIChmodUsesPut`
- `CLI-UNIT-002`: `TestAPICopyUsesPut`
- `CLI-UNIT-003`: `TestAPISetfaclUsesPut`
- `CLI-UNIT-004`: `TestUnitLogRequestRedactsAuthorization`
- `CLI-UNIT-005`: `TestEncodePathWithJapaneseSpaceAndNewline`
- `CLI-UNIT-006`: `TestUnitParseGlobalTimeout`
- `CLI-UNIT-007`: `TestUnitMakeHTTPRequestTimeoutExceeded`
- `CLI-UNIT-008`: `TestUnitMakeHTTPRequestTimeoutDisabled`
- `CLI-UNIT-009`: `TestUnitEncodePathMapsGfarmURLToDotGfarm`
- `CLI-UNIT-010`: `TestUnitParseACLText`
- `CLI-UNIT-011`: `TestUnitHandleResponseNDJSONError`
- `CLI-UNIT-012`: `TestUnitHandleResponseTempFileProtection`

#### `CLI-SPEC-*` (CLI-SPEC-001..CLI-SPEC-001)

Location: `client/cmd/gfarm-http/openapi_contract_test.go`

- `CLI-SPEC-001`: `TestAPIRequestsMatchServerOpenAPI`

#### `WEB-AUTH-*` (WEB-AUTH-001..WEB-AUTH-017)

Location: `server/frontend/app/react-app/tests/login.test.js`

- `WEB-AUTH-001`: `Displays the login title on the login page without error banner`
- `WEB-AUTH-002`: `Displays error banner on login page when login error is present`
- `WEB-AUTH-003` (retired): merged into `WEB-AUTH-004` / `WEB-AUTH-005` (button visibility already verified during login flow)
- `WEB-AUTH-004`: `Submits a selected Gfarm group user for OIDC login`
- `WEB-AUTH-005`: `Logs in via OIDC and show the file list`
- `WEB-AUTH-006`: `Logs out and redirect to the login screen`
- `WEB-AUTH-007`: `[Android] Triggers install prompt when A2HS button is clicked`
- `WEB-AUTH-008`: `[iOS] Shows instructions modal when A2HS button is clicked`
- `WEB-AUTH-009`: `[Desktop] Hides A2HS button`
- `WEB-AUTH-010` (retired): removed mock-only `page.evaluate(fetch)` check; covered by API tests (`API-CSRF-003` etc.)
- `WEB-AUTH-011` (retired): removed mock-only `page.evaluate(fetch)` check; server OIDC callback endpoint
- `WEB-AUTH-012` (retired): removed mock-only `page.evaluate(fetch)` check; server access token endpoint
- `WEB-AUTH-013` (retired): removed mock-only `page.evaluate(fetch)` check; covered by API tests (`API-CSRF-003` etc.)
- `WEB-AUTH-014` (retired): removed mock-only `page.goto` check against fixed 200 mock
- `WEB-AUTH-015` (retired): removed mock-only `page.evaluate(fetch)` check; debug page endpoint
- `WEB-AUTH-016`: `Retries transient HTTP statuses in apiFetch and skips non-transient statuses`
- `WEB-AUTH-017`: `Attaches X-CSRF-Token only for state-changing methods in apiFetch`

#### `WEB-SET-*` (WEB-SET-001..WEB-SET-005)

Location: `server/frontend/app/react-app/tests/settings.modal.test.js`

- `WEB-SET-001`: `Toggles show hidden files and update directory listing query`
- `WEB-SET-002`: `Changes date format in Settings`
- `WEB-SET-003`: `Switches view mode between icon and list in Settings`
- `WEB-SET-004`: `Updates and reset upload parallel limit in Settings`
- `WEB-SET-005`: `Redirects to #auth_error when an API request returns 401`

#### `WEB-LIST-*` (WEB-LIST-001..WEB-LIST-011)

Location: `server/frontend/app/react-app/tests/filelistview.test.js`

- `WEB-LIST-001`: `Displays the file list when accessing an existing path`
- `WEB-LIST-002`: `Displays files in icon view`
- `WEB-LIST-003`: `Shows an error message when accessing a nonexistent path`
- `WEB-LIST-004`: `Displays a long file list correctly`
- `WEB-LIST-005`: `Scrolls to a deeply virtualized row`
- `WEB-LIST-006`: `Renames an off-screen virtualized row and refresh the list`
- `WEB-LIST-007`: `Selects all items via header checkbox and keyboard shortcuts`
- `WEB-LIST-008`: `Displays unsupported name badge and disables controls for filenames with newline`
- `WEB-LIST-009`: `Displays unsupported name badge and disables controls on mobile for filenames with newline`
- `WEB-LIST-010`: `Scrolls file list to the last item on short viewports`
- `WEB-LIST-011`: `Does not duplicate file rows when overlapping directory fetches occur`

#### `WEB-SORT-*` (WEB-SORT-001..WEB-SORT-008)

Location: `server/frontend/app/react-app/tests/filelistview.test.js`

- `WEB-SORT-001`: `Sorts files by name (ascending and descending)`
- `WEB-SORT-002`: `Sorts files by size (ascending and descending)`
- `WEB-SORT-003`: `Sorts files by updated date (ascending and descending)`
- `WEB-SORT-004`: `Filters files by extension (.txt)`
- `WEB-SORT-005`: `Filters folders alone and together with a file extension`
- `WEB-SORT-006`: `Leaves a visible gap between file type checkboxes and labels`
- `WEB-SORT-007`: `Filters files by modified date using all available options`
- `WEB-SORT-008`: `Filters by Symlink, No extension, and dotfile .folder without colliding with Folder`

#### `WEB-NAV-*` (WEB-NAV-001..WEB-NAV-016)

Location: `server/frontend/app/react-app/tests/filelistview.test.js`

- `WEB-NAV-001`: `Displays the current directory path in breadcrumb navigation`
- `WEB-NAV-002`: `Opens a file in a new tab when double-clicked`
- `WEB-NAV-003`: `Navigates into a directory when double-clicked`
- `WEB-NAV-004`: `Opens target file when double-clicking a file symbolic link`
- `WEB-NAV-005`: `Navigates to target directory when double-clicking a directory symbolic link`
- `WEB-NAV-006`: `Shows 404 notification when double-clicking a broken symbolic link`
- `WEB-NAV-007`: `Navigates back and forward between directories and render list contents`
- `WEB-NAV-008`: `Automatically redirects to the home directory when accessing the root URL`
- `WEB-NAV-009`: `Navigates into the sole directory when a directory has only one subdirectory`
- `WEB-NAV-010`: `Wraps breadcrumb items onto multiple lines when path has many segments`
- `WEB-NAV-011`: `Wraps a long folder name inside the breadcrumb and list without horizontal overflow`
- `WEB-NAV-012`: `Caps breadcrumb height with vertical scroll so file list remains visible`
- `WEB-NAV-013`: `Navigates to parent directory with parent-dir-button and disables it at root`
- `WEB-NAV-014`: `Navigates to root and warns on home-button click when home_directory is not set`
- `WEB-NAV-015`: `Reloads the current directory using the reload button between home and parent buttons`
- `WEB-NAV-015`: `Falls back to root with warning on initial visit and home-button click when home_directory does not exist`
- `WEB-NAV-016`: `Reloads the current directory using the reload button between home and parent buttons`
- `WEB-NAV-016`: `Displays warning, error, and badge contrast classes as expected in dark mode`

#### `WEB-DETAIL-*` (WEB-DETAIL-001..WEB-DETAIL-003)

Location: `server/frontend/app/react-app/tests/detailview.test.js`

- `WEB-DETAIL-001`: `Displays all attributes for representative file and directory items`
- `WEB-DETAIL-002`: `Displays Link target and symbolic link type in the details panel`
- `WEB-DETAIL-003`: `Displays an error notification when fetching details fails`

#### `WEB-URL-*` (WEB-URL-001..WEB-URL-006)

Location: `server/frontend/app/react-app/tests/url.test.js`

- `WEB-URL-001`: `Displays the WebUI link in the URL tab`
- `WEB-URL-002`: `Displays the download link and allow access to the file via URL`
- `WEB-URL-003`: `Displays the API resource URL for the selected file`
- `WEB-URL-004`: `Copies WebUI URL when Copy button is clicked`
- `WEB-URL-005`: `Hides download and API resource URLs for directories`
- `WEB-URL-006`: `Supports gfarm://host:port/... paths in breadcrumbs and URL tab`

#### `WEB-COPY-*` (WEB-COPY-001..WEB-COPY-006)

Location: `server/frontend/app/react-app/tests/copy.test.js`

- `WEB-COPY-001`: `Copies a file and display progress until completion`
- `WEB-COPY-002`: `Cancels an ongoing copy operation and show cancellation message`
- `WEB-COPY-003`: `Shows error status when copy fails with HTTP error`
- `WEB-COPY-004`: `Shows error status when copy stream emits an error payload`
- `WEB-COPY-005`: `Displays warning message from copy stream before completion`
- `WEB-COPY-006`: `Reports error on missing done confirmation / malformed NDJSON`

#### `WEB-MOVE-*` (WEB-MOVE-001..WEB-MOVE-005)

Location: `server/frontend/app/react-app/tests/move.test.js`

- `WEB-MOVE-001`: `Moves a single file from the context menu`
- `WEB-MOVE-002`: `Moves multiple files from the actions menu`
- `WEB-MOVE-003`: `Shows name conflict prompt when destination has duplicate files`
- `WEB-MOVE-004`: `Displays an error notification when move operation fails`
- `WEB-MOVE-005`: `Warns and skip API request when moving to the same directory`

#### `WEB-RENAME-*` (WEB-RENAME-001..WEB-RENAME-004)

Location: `server/frontend/app/react-app/tests/rename.test.js`

- `WEB-RENAME-001`: `Renames a file from the context menu`
- `WEB-RENAME-002`: `Displays an error notification when file rename fails`
- `WEB-RENAME-003`: `Warns and skip API request for invalid rename input`
- `WEB-RENAME-004`: `Does not submit rename on Enter while IME composition is active`

#### `WEB-DEL-*` (WEB-DEL-001..WEB-DEL-004)

Location: `server/frontend/app/react-app/tests/delete.test.js`

- `WEB-DEL-001`: `Deletes a single file from the context menu`
- `WEB-DEL-002`: `Deletes multiple files from the actions menu`
- `WEB-DEL-003`: `Deletes a directory recursively from the context menu`
- `WEB-DEL-004`: `Displays an error notification when file deletion fails`

#### `WEB-MKDIR-*` (WEB-MKDIR-001..WEB-MKDIR-003)

Location: `server/frontend/app/react-app/tests/create.dir.test.js`

- `WEB-MKDIR-001`: `Creates a new directory from the New menu`
- `WEB-MKDIR-002`: `Displays an error notification when directory creation fails`
- `WEB-MKDIR-003`: `Warns and skip API request for invalid directory name`

#### `WEB-LINK-*` (WEB-LINK-001..WEB-LINK-005)

Location: `server/frontend/app/react-app/tests/create.symlink.test.js`

- `WEB-LINK-001`: `Creates a symbolic link to a file from the New menu`
- `WEB-LINK-002`: `Creates a symbolic link to a directory from the context menu`
- `WEB-LINK-003`: `Displays an error notification when symlink creation fails`
- `WEB-LINK-004`: `Warns and skip API request when symlink target is missing`
- `WEB-LINK-005`: `Sends get_fullpath query parameter in getSymlink`

#### `WEB-UL-*` (WEB-UL-001..WEB-UL-012)

Location: `server/frontend/app/react-app/tests/upload.test.js`

- `WEB-UL-001`: `Uploads a single file using the upload dialog`
- `WEB-UL-002`: `Uploads multiple files using the upload dialog`
- `WEB-UL-003`: `Uploads a nested directory using the folder upload dialog`
- `WEB-UL-004`: `Overwrites existing file on name conflict`
- `WEB-UL-005`: `Skips upload and keep existing file`
- `WEB-UL-006`: `Uploads file with new name to avoid conflict`
- `WEB-UL-007`: `Handles name conflict by canceling the upload`
- `WEB-UL-008` (retired): merged into `WEB-UL-013` (stronger empty-file upload assertions including 100% progress bar and completion text)
- `WEB-UL-009`: `Uploads a file via drag-and-drop and confirm in the modal`
- `WEB-UL-010`: `Displays an error and show task status when upload fails`
- `WEB-UL-011`: `Rejects upload when target directory lacks write permission`
- `WEB-UL-012`: `Cancels an ongoing upload and display cancellation status`
- `WEB-UL-013`: `Sets progress bar to 100% when uploading an empty file`

#### `WEB-DL-*` (WEB-DL-001..WEB-DL-008)

Location: `server/frontend/app/react-app/tests/download.test.js`

- `WEB-DL-001`: `Downloads a single file from the context menu`
- `WEB-DL-002`: `Downloads multiple selected files as a ZIP from the actions menu`
- `WEB-DL-003`: `Downloads a single directory as a ZIP from the context menu`
- `WEB-DL-004`: `Downloads multiple directories as a ZIP from the actions menu`
- `WEB-DL-005`: `Downloads an empty file with 0 bytes`
- `WEB-DL-006`: `Displays an error when trying to download a nonexistent file`
- `WEB-DL-007`: `Downloads a file with Japanese and space in its name via ZIP`
- `WEB-DL-008` (retired): merged into `WEB-URL-002` (verifies the same `#download` route including response body content)

#### `WEB-GFPTAR-*` (WEB-GFPTAR-001..WEB-GFPTAR-010)

Location: `server/frontend/app/react-app/tests/gfptar.test.js`

- `WEB-GFPTAR-001`: `Creates an archive from selected files with options`
- `WEB-GFPTAR-002`: `Updates an existing archive with selected files`
- `WEB-GFPTAR-003`: `Appends files to an existing archive`
- `WEB-GFPTAR-004`: `Retrieves archive members for extraction`
- `WEB-GFPTAR-005`: `Displays an error notification when retrieving archive members fails`
- `WEB-GFPTAR-006`: `Extracts files from an archive to the specified directory`
- `WEB-GFPTAR-007`: `Displays an error and show task status when tar operation fails`
- `WEB-GFPTAR-008`: `Shows error status when gfptar stream emits an error array`
- `WEB-GFPTAR-009`: `Cancels an ongoing gfptar operation`
- `WEB-GFPTAR-010`: `Shows error status when gfptar stream emits an error string`

#### `WEB-PERM-*` (WEB-PERM-001..WEB-PERM-008)

Location: `server/frontend/app/react-app/tests/permission.test.js`

- `WEB-PERM-001`: `Updates file permissions using the octal input`
- `WEB-PERM-002`: `Applies the sticky bit when updating a directory's permissions`
- `WEB-PERM-003`: `Syncs checkboxes with octal input and hide sticky bit for files`
- `WEB-PERM-004`: `Displays an error notification when permission update fails`
- `WEB-PERM-005`: `Toggles individual permission checkboxes and reflect the octal value`
- `WEB-PERM-006`: `Confirms before switching tabs with unsaved permission changes`
- `WEB-PERM-007`: `Closes SidePanel without confirmation even with unsaved permission changes`
- `WEB-PERM-008`: `Disables mode and ACL editing for symbolic links without requesting GET /acl`

#### `WEB-ACL-*` (WEB-ACL-001..WEB-ACL-009)

Location: `server/frontend/app/react-app/tests/acl.test.js`

- `WEB-ACL-001`: `Displays all ACL entries for a file`
- `WEB-ACL-002`: `Adds a new ACL entry for a user`
- `WEB-ACL-003`: `Modifies an existing ACL entry`
- `WEB-ACL-004`: `Deletes an ACL entry`
- `WEB-ACL-005`: `Toggles default ACL entries for a directory`
- `WEB-ACL-006`: `Displays an error notification when ACL update fails`
- `WEB-ACL-007`: `Confirms before switching tabs with unsaved ACL changes`
- `WEB-ACL-008`: `Closes SidePanel without confirmation even with unsaved ACL changes`
- `WEB-ACL-009`: `Displays error notification when fetching ACL fails`

#### `E2E-CLI-*` (E2E-CLI-001..E2E-CLI-021)

Location: `client/test/gfarm-http-test.sh`

- `E2E-CLI-001`: `test_whoami`
- `E2E-CLI-002`: `test_mkdir`
- `E2E-CLI-003`: `test_ls`
- `E2E-CLI-004`: `test_ls_a`
- `E2E-CLI-005`: `test_ls_e`
- `E2E-CLI-006`: `test_ls_l`
- `E2E-CLI-007`: `test_ls_R`
- `E2E-CLI-008`: `test_ls_j`
- `E2E-CLI-009`: `test_upload_download`
- `E2E-CLI-010`: `test_zip_download`
- `E2E-CLI-011`: `test_chmod_stat`
- `E2E-CLI-012`: `test_getfacl_setfacl`
- `E2E-CLI-013`: `test_mv`
- `E2E-CLI-014`: `test_copy`
- `E2E-CLI-015`: `test_ln`
- `E2E-CLI-016`: `test_userinfo`
- `E2E-CLI-017`: `test_tar_create_and_extract`
- `E2E-CLI-018`: `test_rm`
- `E2E-CLI-019`: `test_rmdir`
- `E2E-CLI-020`: `test_gfuser`
- `E2E-CLI-021`: `test_gfgroup`

#### `E2E-AUTH-*` (E2E-AUTH-001..E2E-AUTH-003)

Location: `server/frontend/app/react-app/tests/`

- `docker-dist.jwt-server.spec.js`:
  - `E2E-AUTH-001`: `obtain a JWT passphrase from the docker/dist JWT Server`
- `docker-dist.integration.spec.js`:
  - `E2E-AUTH-002`: `real Keycloak login and Gfarm file sharing with gfarm-http`
  - `E2E-AUTH-003`: `stateless HTTPS login uses chunked cookies and disables archives`

#### `E2E-WEB-*` (E2E-WEB-001..E2E-WEB-016)

Location: `server/frontend/app/react-app/tests/docker-dist.operations.spec.js`

- `E2E-WEB-001`: `GET /user_info and GET /dir/{path}: list Gfarm directory`
- `E2E-WEB-002`: `PUT /dir/{path}: create a Gfarm directory`
- `E2E-WEB-003`: `DELETE /file/{path} (recursive=on): delete a Gfarm directory through the Web UI`
- `E2E-WEB-004`: `PUT /file/{path}: upload a file to Gfarm`
- `E2E-WEB-005`: `GET /file/{path}: download a Gfarm file`
- `E2E-WEB-006`: `POST /zip: download multiple Gfarm files as a ZIP`
- `E2E-WEB-007`: `POST /zip: download a Gfarm directory as a ZIP`
- `E2E-WEB-008`: `PUT /copy: copy a Gfarm file`
- `E2E-WEB-009`: `POST /move: move a Gfarm file to another directory`
- `E2E-WEB-010`: `POST /move: rename a Gfarm file`
- `E2E-WEB-011`: `DELETE /file/{path}: delete a Gfarm file`
- `E2E-WEB-012`: `POST /symlink and GET /symlink/{path}: create and browse a symbolic link`
- `E2E-WEB-013`: `GET /attr/{path}: show Gfarm file details`
- `E2E-WEB-014`: `GET and PUT /attr/{path}: change Gfarm file permissions`
- `E2E-WEB-015`: `GET and PUT /acl/{path}, GET /users, GET /groups: read and update an ACL`
- `E2E-WEB-016`: `POST /gfptar: create a Gfarm archive`

#### Matrix Environment Variants (`E2E-HTTPS-001`, `E2E-APACHE-001`, `E2E-PYTHON-V311-001`, `E2E-PYTHON-V315-001`, `E2E-SYSTEMD-001`, `E2E-STATELESS-001`)

Location: `server/e2e-test/test-http-gateway-docker-dist-matrix.sh`, `server/e2e-test/docker-dist/Dockerfile.systemd`

- `E2E-HTTPS-001`: Run the E2E CLI and Web UI suites against the HTTPS `nginx` reverse proxy (`test-e2e-https`)
- `E2E-APACHE-001`: Run the E2E CLI and Web UI suites over HTTPS through Apache HTTP Server (`test-e2e-apache`)
- `E2E-PYTHON-VER-MIN-001`: Run the E2E CLI suite on the minimum supported Python version (`test-e2e-python-ver-min`)
- `E2E-PYTHON-VER-MAX-001`: Run the E2E CLI suite on the maximum supported Python version (`test-e2e-python-ver-max`)
- `E2E-SYSTEMD-001`: Start `gfarm-http.service` via `systemd` in the `http-gw-systemd` container and run the E2E CLI suite (`test-e2e-systemd`)
- `E2E-STATELESS-001`: Run Keycloak login and file sharing, verify split session cookies, and check that both archive endpoints return 403 through the stateless HTTPS proxy (`test-e2e-stateless`).

#### `E2E-CHAINED-PROXY-*`

Location: `server/e2e-test/test-chained-proxy-docker-dist.sh`

- `E2E-CHAINED-PROXY-001`: Start with the running docker/dist Compose stack.
  The test checks that each two-hop proxy chain records the originating client
  IP in the audit log after receiving a spoofed `X-Forwarded-For` header.
  The standalone and chained front proxies mount the same Apache HTTP Server
  and NGINX samples from `server/`. The `gfarm-proxy-upstream` network alias
  resolves to the gateway for standalone proxies and to the corresponding
  mid proxy on each private chain network.

#### `E2E-HIGH-LOAD-*`

Location: `server/e2e-test/test-high-load-docker-dist.sh`

- `E2E-HIGH-LOAD-001`: Upload a large file with `jwt-curl-upload`, download it
  with `jwt-curl` over the same route, and compare the contents.
- `E2E-HIGH-LOAD-002`: Upload all small files in parallel, then remove them
  in parallel. Removing the empty workload directory verifies that no files
  remain.

Start the docker/dist stack for the selected routes and set the same
`GFARM_HTTP_TEST_PASSWORD` as for `test-e2e`:

```sh
make -C ../docker/dist/http-gateway test-e2e-high-load
```

- `ROUTES`: Select a comma-separated list. Routes run in the order listed.
  - Default: `apache-chain,nginx-chain`.
  - Route names:
    - Chained proxies: `apache-chain`, `nginx-chain`.
    - Standalone proxies: `apache`, `nginx`.
    - Direct gateway: `direct`.
  - All five routes: `ROUTES=ALL`.

| Setting | Default | What it controls |
|---|---|---|
| `BIG_SIZE` | `2G` (2 GiB) | Size of each large file |
| `BIG_NUM` | `1` | Large files per route, transferred one at a time |
| `SMALL_SIZE` | `1` (1 byte) | Size of each small file |
| `SMALL_NUM` | `300` | Small files created and deleted per route |
| `SMALL_JOBS` | `nproc` on the Make host | Parallel jobs for each small-file batch |
| `GFARM_HTTP_TEST_INSECURE` | `true` | Set to `false` to verify TLS certificates |

Sizes accept bytes or binary suffixes such as `4K` and `8M`. For a small run:

```sh
make -C ../docker/dist/http-gateway test-e2e-high-load \
  BIG_SIZE=8M BIG_NUM=2 SMALL_SIZE=4K SMALL_NUM=20 SMALL_JOBS=2
```

- Free space: The client must fit two `BIG_SIZE` files during large transfers
  and one `SMALL_SIZE` fixture during small-file operations.
- Report: Compares phase times by route and shows the workload settings.
- Ctrl-C: Stops test jobs before cleanup and reports paths it could not remove
  safely.
