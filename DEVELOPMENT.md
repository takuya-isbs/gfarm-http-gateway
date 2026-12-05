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
- Install Playwright Chromium with `make -C server setup-playwright`.

GitHub Actions runs `make ci` (lint, server/client unit tests, Chromium, Firefox, and `mobile-chrome`) and a parallel `unit-test-webkit` job (`make -C server test-unit-webui-webkit` and `test-unit-webui-mobile-safari` with `--workers=1 --retries=5`). Run the same checks locally with `make ci`; Playwright uses CI mode with one worker in both environments. Direct `make test-unit-all` calls preserve the caller's CI setting and include WebKit and `mobile-safari`.

GitHub Actions also runs a real-Gfarm E2E job in parallel with `make ci`:

- Checkout: Gfarm branch `feature/docker-dist-gfarm-http-gateway` under `gfarm/`; this repository under `gfarm/gfarm-http-gateway/`.
- Services: Start the `docker/dist` Gfarm, Keycloak, JWT Server, and `gfarm-http-gateway`.
- Test: Run the same `make -C docker/dist/http-gateway test-e2e` command used locally.
- Failure logs: Upload service logs when the integration job fails.
- After the Gfarm work branch is merged, switch the workflow checkout to the default branch.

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
   make -C ../docker/dist/http-gateway up
   ```

   If the services are already configured and running, reuse them. For Redis configuration, certificate setup, or restarting the stack, see “Run with Docker Compose” in the Gfarm checkout's `docker/dist/http-gateway/README.md`.
3. Choose a test command below.

- Gfarm client command (`gfarm-http`) through a configured `gfarm-http-gateway`: Configure `GFARM_HTTP_URL` and authentication, ensure `/tmp` exists in Gfarm, then run `make -C client test`. It removes its unique test directory on exit.
- Full docker/dist suite: Run from this repository root with the Keycloak test user's password:

  ```sh
  GFARM_HTTP_TEST_PASSWORD=... make -C ../docker/dist/http-gateway test-e2e
  ```

- Python version matrix: Run the Web UI and CLI suites through `http-gw-https`, then CLI suites against Python 3.11 and 3.15:

  ```sh
  GFARM_HTTP_TEST_PASSWORD=... make -C ../docker/dist/http-gateway test-e2e-matrix
  ```

  Python versions and source checksums are managed in `server/python-versions.env` and shared by the Dockerfile, Compose, and Bake definitions.

  It prints each suite's result and elapsed time and writes detailed output to `test-e2e-matrix.log` in the current directory. It asks before overwriting an existing log.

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
| `API-CORE-*` | Config helpers, string/error helpers, tempdirs, OpenAPI schema (11) | `Src1` | `Run1, Run5` |
| `API-CONF-*` | Config loading (TOML/legacy), validation, env overrides, defaults (24) | `Src2` | `Run1, Run5` |
| `API-AUTH-*` | Login, `whoami`, `user_info`, debug actions (23) | `Src1` | `Run1, Run5` |
| `API-LIST-*` | `GET /dir/{path}` listing, options, error handling (8) | `Src1` | `Run1, Run5` |
| `API-FILE-*` | Directories, file I/O, move, copy, attr, symlink (13) | `Src1` | `Run1, Run5` |
| `API-ARCH-*` | `POST /zip` and `POST /gfptar` archives (10) | `Src1` | `Run1, Run5` |
| `API-ACL-*` | ACL, users, and groups endpoints (6) | `Src1` | `Run1, Run5` |
| `API-INFRA-*` | Redis client locks/ops and OpenAPI route coverage analyzer (10) | `Src2` | `Run1, Run5` |
| `CLI-UNIT-*` | Go client HTTP method & header redaction unit tests (4) | `Src3` | `Run2, Run5` |
| `CLI-SPEC-*` | Go client OpenAPI contract test (1) | `Src4` | `Run2, Run3, Run5` |
| `WEB-AUTH-*` | Login, logout, A2HS, 401 redirect, Settings modal (12) | `Src5` | `Run3, Run4, Run5` |
| `WEB-LIST-*` | List/icon views, virtual scroll, sort/filter, detail/URL panels (28) | `Src5` | `Run3, Run4, Run5` |
| `WEB-FILE-*` | Create dir/symlink, delete, move, rename, copy (24) | `Src5` | `Run3, Run4, Run5` |
| `WEB-XFER-*` | Upload, download, and `gfptar` archive operations (27) | `Src5` | `Run3, Run4, Run5` |
| `WEB-PERM-*` | Permissions and ACL management (11) | `Src5` | `Run3, Run4, Run5` |
| `E2E-CLI-*` | Real-Gfarm CLI operations via `gfarm-http` (21) | `Src6` | `Run6, Run7` |
| `E2E-AUTH-*` | `docker/dist` JWT Server & real Keycloak integration (2) | `Src7` | `Run7, Run8` |
| `E2E-WEB-*` | Real-Gfarm Web UI file operations (16) | `Src8` | `Run7, Run8` |

**Src (Implementation)**

- `Src1`: `server/api/test/test_gfarm_http_gateway.py`
- `Src2`: `server/api/test/test_config.py`, `server/api/test/test_redis_client.py`, `server/api/test/test_api_route_coverage.py`
- `Src3`: `client/cmd/gfarm-http/client_test.go`
- `Src4`: `client/cmd/gfarm-http/openapi_contract_test.go`
- `Src5`: `server/frontend/app/react-app/tests/*.test.js` (per-file paths listed below)
- `Src6`: `client/test/gfarm-http-test.sh`
- `Src7`: `server/frontend/app/react-app/tests/docker-dist.jwt-server.spec.js`, `docker-dist.integration.spec.js`
- `Src8`: `server/frontend/app/react-app/tests/docker-dist.operations.spec.js`

**Run (Callers)**

- `Run1`: `make -C server test-unit`
- `Run2`: `make -C client test-coverage` / `make -C client test-contract`
- `Run3`: `make test-api-coverage`
- `Run4`: `make -C server test-unit-webui-{chromium,coverage,firefox,webkit,mobile-chrome,mobile-safari,mobile,all}`
- `Run5`: `make ci` (Chromium/Firefox/`mobile-chrome`) and `make test-unit-all` (all browsers)
- `Run6`: `make -C client test`
- `Run7`: `make -C ../docker/dist/http-gateway test-e2e` / `test-e2e-matrix`
- `Run8`: `make -C ../docker/dist/http-gateway test-webui`

### Case ID list

#### `API-CORE-*` (API-CORE-001..API-CORE-011)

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

#### `API-AUTH-*` (API-AUTH-001..API-AUTH-026)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-AUTH-001`: `test_login_oidc_username_is_used_by_set_env`
- `API-AUTH-002`: `test_whoami_oidc_auth`
- `API-AUTH-003`: `test_whoami_basic_auth`
- `API-AUTH-004`: `test_whoami_anon_auth_enabled`
- `API-AUTH-005`: `test_whoami_anon_auth_disabled`
- `API-AUTH-006`: `test_whoami_oidc_session`
- `API-AUTH-007`: `test_whoami_basic_session`
- `API-AUTH-008`: `test_debug_page_api_actions`
- `API-AUTH-009`: `test_user_info_with_access_token`
- `API-AUTH-010`: `test_user_info_with_password`
- `API-AUTH-011`: `test_user_info_None`
- `API-AUTH-012`: `test_login_page_renders_provider_select_only_for_multiple_providers`
- `API-AUTH-013`: `test_login_oidc_selects_provider_and_rejects_unknown`
- `API-AUTH-014`: `test_auth_callback_and_refresh_use_session_provider`
- `API-AUTH-015`: `test_all_oidc_jwks_merges_multiple_provider_keys`
- `API-AUTH-016`: `test_verify_token_auto_fetches_issuer_from_metadata`
- `API-AUTH-017`: `test_verify_token_uses_matching_provider_jwks_and_issuer`
- `API-AUTH-018`: `test_parse_authorization_scheme_case_insensitive`
- `API-AUTH-019`: `test_index_oidc_callback_requires_only_code`
- `API-AUTH-020`: `test_oidc_client_kwargs_and_token_required_scopes`
- `API-AUTH-021`: `test_oidc_username_selection_disabled_and_allowed_list`
- `API-AUTH-022`: `test_user_info_distinguishes_auth_and_connection_error`
- `API-AUTH-023`: `test_per_provider_token_settings_in_verify_and_user_claim`
- `API-AUTH-024`: `test_csrf_required_for_session_state_changing_requests`
- `API-AUTH-025`: `test_csrf_skipped_for_authorization_header_requests`
- `API-AUTH-026`: `test_csrf_enforced_on_login_passwd_and_logout_endpoints`
- `API-AUTH-027`: `test_readonly_get_routes_do_not_call_check_csrf`

#### `API-TMPDIR-*` (API-TMPDIR-001..API-TMPDIR-006)

- `API-TMPDIR-001`: `test_prepare_tmpdir_creates_with_0700`
- `API-TMPDIR-002`: `test_prepare_tmpdir_cleans_existing_valid_dir`
- `API-TMPDIR-003`: `test_prepare_tmpdir_rejects_non_0700_permissions`
- `API-TMPDIR-004`: `test_prepare_tmpdir_rejects_different_owner`
- `API-TMPDIR-005`: `test_prepare_tmpdir_requires_tmp_or_temp_token`
- `API-TMPDIR-006`: `test_tmpdir_subdirs_match_configured_paths`

#### `API-ERR-*` (API-ERR-001)

- `API-ERR-001`: `test_raise_gfarm_http_error_exc_to_status_mapping`

#### `API-HTTP-*` (API-HTTP-001)

- `API-HTTP-001`: `test_http_request_transient_status_retry`

#### `API-LIST-*` (API-LIST-001..API-LIST-008)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-LIST-001`: `test_dir_list`
- `API-LIST-002`: `test_dir_list_a`
- `API-LIST-003`: `test_dir_list_l`
- `API-LIST-004`: `test_dir_list_R`
- `API-LIST-005`: `test_dir_list_e`
- `API-LIST-006`: `test_dir_list_json`
- `API-LIST-007`: `test_dir_list_err`
- `API-LIST-008`: `test_dir_list_ign_err`

#### `API-FILE-*` (API-FILE-001..API-FILE-013)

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

#### `API-ARCH-*` (API-ARCH-001..API-ARCH-010)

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

#### `API-ACL-*` (API-ACL-001..API-ACL-006)

Location: `server/api/test/test_gfarm_http_gateway.py`

- `API-ACL-001`: `test_get_acl`
- `API-ACL-002`: `test_set_acl`
- `API-ACL-003`: `test_get_users`
- `API-ACL-004`: `test_get_users_with_long_format`
- `API-ACL-005`: `test_get_groups`
- `API-ACL-006`: `test_get_group_with_long_format`

#### `API-INFRA-*` (API-INFRA-001..API-INFRA-010)

Location: `server/api/test/`

- `test_redis_client.py`:
  - `API-INFRA-001`: `test_connect_reuses_client_and_close_resets_it`
  - `API-INFRA-002`: `test_redis_operations_delegate_to_client`
  - `API-INFRA-003`: `test_acquire_lock_succeeds_after_retry`
  - `API-INFRA-004`: `test_acquire_lock_returns_failure_after_retries`
  - `API-INFRA-005`: `test_release_lock_returns_eval_result`
- `test_api_route_coverage.py`:
  - `API-INFRA-006`: `test_find_openapi_operation_matches_method_and_path`
  - `API-INFRA-007`: `test_find_openapi_operation_rejects_unknown_method_or_path`
  - `API-INFRA-008`: `test_analyze_coverage_counts_operations_parameters_and_values_per_client`
  - `API-INFRA-009`: `test_coverage_below_baseline_detects_new_operation_and_flag`
  - `API-INFRA-010`: `test_analyze_coverage_counts_enum_path_parameter_values`

#### `CLI-UNIT-*` (CLI-UNIT-001..CLI-UNIT-004)

Location: `client/cmd/gfarm-http/client_test.go`

- `CLI-UNIT-001`: `TestAPIChmodUsesPut`
- `CLI-UNIT-002`: `TestAPICopyUsesPut`
- `CLI-UNIT-003`: `TestAPISetfaclUsesPut`
- `CLI-UNIT-004`: `TestUnitLogRequestRedactsAuthorization`

#### `CLI-SPEC-*` (CLI-SPEC-001..CLI-SPEC-001)

Location: `client/cmd/gfarm-http/openapi_contract_test.go`

- `CLI-SPEC-001`: `TestAPIRequestsMatchServerOpenAPI`

#### `WEB-AUTH-*` (WEB-AUTH-001..WEB-AUTH-012)

Location: `server/frontend/app/react-app/tests/`

- `login.test.js`:
  - `WEB-AUTH-001`: `Should display the login title on the login page without error banner`
  - `WEB-AUTH-002`: `Should display error banner on login page when login error is present`
  - `WEB-AUTH-003`: `Should display the login button for OIDC`
  - `WEB-AUTH-004`: `Should submit a selected Gfarm group user for OIDC login`
  - `WEB-AUTH-005`: `Should log in via OIDC and show the file list`
  - `WEB-AUTH-006`: `Should log out and redirect to the login screen`
  - `WEB-AUTH-007`: `[Android] Should trigger install prompt when A2HS button is clicked`
  - `WEB-AUTH-008`: `[iOS] Should show instructions modal when A2HS button is clicked`
  - `WEB-AUTH-009`: `[Desktop] Should hide A2HS button`
  - `WEB-AUTH-010`: `Should fetch CSRF token and submit password login`
  - `WEB-AUTH-011`: `Should fetch auth state, access token, and logout`
  - `WEB-AUTH-012`: `Should serve root and debug endpoints`
- `settings.modal.test.js`:
  - `WEB-AUTH-010`: `Should toggle show hidden files and update directory listing query`
  - `WEB-AUTH-011`: `Should change date format, view mode, and upload parallel limit in Settings`
  - `WEB-AUTH-012`: `Should redirect to #auth_error when an API request returns 401`

#### `WEB-LIST-*` (WEB-LIST-001..WEB-LIST-028)

Location: `server/frontend/app/react-app/tests/`

- `filelistview.test.js`:
  - `WEB-LIST-001`: `Should display the file list when accessing an existing path`
  - `WEB-LIST-002`: `Should display files in icon view`
  - `WEB-LIST-003`: `Should show an error message when accessing a nonexistent path`
  - `WEB-LIST-004`: `Should display a long file list correctly`
  - `WEB-LIST-005`: `Should scroll to a deeply virtualized row`
  - `WEB-LIST-006`: `Should rename an off-screen virtualized row and refresh the list`
  - `WEB-LIST-007`: `Should sort files by name (ascending and descending)`
  - `WEB-LIST-008`: `Should sort files by size (ascending and descending)`
  - `WEB-LIST-009`: `Should sort files by updated date (ascending and descending)`
  - `WEB-LIST-010`: `Should filter files by extension (.txt)`
  - `WEB-LIST-011`: `Should filter folders alone and together with a file extension`
  - `WEB-LIST-012`: `Should leave a visible gap between file type checkboxes and labels`
  - `WEB-LIST-013`: `Should filter files by modified date using all available options`
  - `WEB-LIST-014`: `Should display the current directory path in breadcrumb navigation`
  - `WEB-LIST-015`: `Should open a file in a new tab when double-clicked`
  - `WEB-LIST-016`: `Should navigate into a directory when double-clicked`
  - `WEB-LIST-017`: `Should resolve symbolic links to files, directories, and report broken links`
  - `WEB-LIST-018`: `Should navigate back and forward between directories and render list contents`
  - `WEB-LIST-019`: `Should select all items via header checkbox and keyboard shortcuts`
  - `WEB-LIST-020`: `Should automatically redirect to the home directory when accessing the root URL`
- `detailview.test.js`:
  - `WEB-LIST-021`: `Should display all attributes for representative file and directory items`
  - `WEB-LIST-022`: `Should display Link target and symbolic link type in the details panel`
  - `WEB-LIST-023`: `Should display an error notification when fetching details fails`
- `url.test.js`:
  - `WEB-LIST-024`: `Should display the WebUI link in the URL tab`
  - `WEB-LIST-025`: `Should display the download link and allow access to the file via URL`
  - `WEB-LIST-026`: `Should display the API resource URL for the selected file`
  - `WEB-LIST-027`: `Should copy WebUI URL when Copy button is clicked`
  - `WEB-LIST-028`: `Should hide download and API resource URLs for directories`

#### `WEB-FILE-*` (WEB-FILE-001..WEB-FILE-024)

Location: `server/frontend/app/react-app/tests/`

- `create.dir.test.js`:
  - `WEB-FILE-001`: `Should create a new directory from the New menu`
  - `WEB-FILE-002`: `Should display an error notification when directory creation fails`
  - `WEB-FILE-003`: `Should warn and skip API request for invalid directory name`
- `create.symlink.test.js`:
  - `WEB-FILE-004`: `Should create a symbolic link to a file from the New menu`
  - `WEB-FILE-005`: `Should create a symbolic link to a directory from the context menu`
  - `WEB-FILE-006`: `Should display an error notification when symlink creation fails`
  - `WEB-FILE-007`: `Should warn and skip API request when symlink target is missing`
- `delete.test.js`:
  - `WEB-FILE-008`: `Should delete a single file from the context menu`
  - `WEB-FILE-009`: `Should delete multiple files from the actions menu`
  - `WEB-FILE-010`: `Should delete a directory recursively from the context menu`
  - `WEB-FILE-011`: `Should display an error notification when file deletion fails`
- `move.test.js`:
  - `WEB-FILE-012`: `Should move a single file from the context menu`
  - `WEB-FILE-013`: `Should move multiple files from the actions menu`
  - `WEB-FILE-014`: `Should show name conflict prompt when destination has duplicate files`
  - `WEB-FILE-015`: `Should display an error notification when move operation fails`
  - `WEB-FILE-016`: `Should warn and skip API request when moving to the same directory`
- `rename.test.js`:
  - `WEB-FILE-017`: `Should rename a file from the context menu`
  - `WEB-FILE-018`: `Should display an error notification when file rename fails`
  - `WEB-FILE-019`: `Should warn and skip API request for invalid rename input`
- `copy.test.js`:
  - `WEB-FILE-020`: `Should copy a file and display progress until completion`
  - `WEB-FILE-021`: `Should cancel an ongoing copy operation and show cancellation message`
  - `WEB-FILE-022`: `Should show error status when copy fails with HTTP error`
  - `WEB-FILE-023`: `Should show error status when copy stream emits an error payload`
  - `WEB-FILE-024`: `Should display warning message from copy stream before completion`

#### `WEB-XFER-*` (WEB-XFER-001..WEB-XFER-027)

Location: `server/frontend/app/react-app/tests/`

- `upload.test.js`:
  - `WEB-XFER-001`: `Should upload a single file using the upload dialog`
  - `WEB-XFER-002`: `Should upload multiple files using the upload dialog`
  - `WEB-XFER-003`: `Should upload a nested directory using the folder upload dialog`
  - `WEB-XFER-004`: `Should overwrite existing file on name conflict`
  - `WEB-XFER-005`: `Should skip upload and keep existing file`
  - `WEB-XFER-006`: `Should upload file with new name to avoid conflict`
  - `WEB-XFER-007`: `Should handle name conflict by canceling the upload`
  - `WEB-XFER-008`: `Should upload an empty file and complete the task`
  - `WEB-XFER-009`: `Should upload a file via drag-and-drop and confirm in the modal`
  - `WEB-XFER-010`: `Should display an error and show task status when upload fails`
  - `WEB-XFER-011`: `Should reject upload when target directory lacks write permission`
  - `WEB-XFER-012`: `Should cancel an ongoing upload and display cancellation status`
- `download.test.js`:
  - `WEB-XFER-013`: `Should download a single file from the context menu`
  - `WEB-XFER-014`: `Should download multiple selected files as a ZIP from the actions menu`
  - `WEB-XFER-015`: `Should download a single directory as a ZIP from the context menu`
  - `WEB-XFER-016`: `Should download multiple directories as a ZIP from the actions menu`
  - `WEB-XFER-017`: `Should download an empty file with 0 bytes`
  - `WEB-XFER-018`: `Should display an error when trying to download a nonexistent file`
- `gfptar.test.js`:
  - `WEB-XFER-019`: `Should create an archive from selected files with options`
  - `WEB-XFER-020`: `Should update an existing archive with selected files`
  - `WEB-XFER-021`: `Should append files to an existing archive`
  - `WEB-XFER-022`: `Should retrieve archive members for extraction`
  - `WEB-XFER-023`: `Should display an error notification when retrieving archive members fails`
  - `WEB-XFER-024`: `Should extract files from an archive to the specified directory`
  - `WEB-XFER-025`: `Should display an error and show task status when tar operation fails`
  - `WEB-XFER-026`: `Should show error status when gfptar stream emits an error array`
  - `WEB-XFER-027`: `Should cancel an ongoing gfptar operation`

#### `WEB-PERM-*` (WEB-PERM-001..WEB-PERM-011)

Location: `server/frontend/app/react-app/tests/`

- `permission.test.js`:
  - `WEB-PERM-001`: `Should update file permissions using the octal input`
  - `WEB-PERM-002`: `Should apply the sticky bit when updating a directory's permissions`
  - `WEB-PERM-003`: `Should sync checkboxes with octal input and hide sticky bit for files`
  - `WEB-PERM-004`: `Should display an error notification when permission update fails`
  - `WEB-PERM-005`: `Should normalize leading zeros in Mode returned by GET /attr after updating permissions`
- `acl.test.js`:
  - `WEB-PERM-006`: `Should display all ACL entries for a file`
  - `WEB-PERM-007`: `Should display default checkbox options for a directory ACL`
  - `WEB-PERM-008`: `Should add a new ACL entry and show user suggestions`
  - `WEB-PERM-009`: `Should add a new default ACL entry for a directory`
  - `WEB-PERM-010`: `Should remove the selected ACL entry from the list and submit updated ACL`
  - `WEB-PERM-011`: `Should display error notification when ACL update fails`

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

#### `E2E-AUTH-*` (E2E-AUTH-001..E2E-AUTH-002)

Location: `server/frontend/app/react-app/tests/`

- `docker-dist.jwt-server.spec.js`:
  - `E2E-AUTH-001`: `obtain a JWT passphrase from the docker/dist JWT Server`
- `docker-dist.integration.spec.js`:
  - `E2E-AUTH-002`: `real Keycloak login and Gfarm file sharing with gfarm-http`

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
