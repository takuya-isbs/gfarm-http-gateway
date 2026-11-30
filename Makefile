ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
API_COVERAGE_FILE ?= /tmp/gfarm-http-api-requests.jsonl
API_COVERAGE_BASELINE ?= $(ROOT_DIR)/client/api-coverage-baseline.json
REACT_APP_DIR ?= $(ROOT_DIR)/server/frontend/app/react-app
NPM ?= npm
SERVER_PYTHON ?= $(ROOT_DIR)/server/venv/bin/python
OPENAPI_FETCHER ?= $(ROOT_DIR)/server/bin/fetch-openapi-json.py
API_COVERAGE_ANALYZER ?= $(ROOT_DIR)/server/api/test/api_route_coverage.py

.PHONY: ci lint test-unit-all test-api-coverage

# Runs lint + API-{CORE,AUTH,LIST,FILE,ARCH,ACL,INFRA}-*, CLI-{UNIT,SPEC}-*, WEB-{AUTH,LIST,FILE,XFER,PERM}-* across all browsers.
ci:
	@set -u; \
	summary=""; \
	failed=0; \
	run_phase() { \
		label="$$1"; shift; \
		echo ""; \
		echo "============================================================"; \
		echo "[CI] START: $$label"; \
		echo "============================================================"; \
		start_ts=$$(date +%s); \
		if "$$@"; then \
			elapsed=$$(( $$(date +%s) - start_ts )); \
			echo "[CI] PASS: $$label ($${elapsed}s)"; \
			summary="$${summary}  PASS  $${label} ($${elapsed}s)\n"; \
		else \
			rc=$$?; \
			elapsed=$$(( $$(date +%s) - start_ts )); \
			echo "[CI] FAIL: $$label (exit $$rc, $${elapsed}s)"; \
			summary="$${summary}  FAIL  $${label} (exit $$rc, $${elapsed}s)\n"; \
			failed=1; \
			return $$rc; \
		fi; \
	}; \
	run_phase "1/7 Lint (client + server)" $(MAKE) lint && \
	run_phase "2/7 Server unit tests (pytest)" env CI=true $(MAKE) -C server test-unit && \
	run_phase "3/7 Client tests (go test)" env CI=true $(MAKE) -C client test-coverage && \
	run_phase "4/7 API coverage & WebUI (Chromium)" env CI=true $(MAKE) test-api-coverage && \
	run_phase "5/7 WebUI tests (Firefox)" env CI=true $(MAKE) -C server test-unit-webui-firefox && \
	run_phase "6/7 WebUI tests (WebKit)" env CI=true $(MAKE) -C server test-unit-webui-webkit && \
	run_phase "7/7 WebUI tests (Mobile)" env CI=true $(MAKE) -C server test-unit-webui-mobile; \
	echo ""; \
	echo "============================================================"; \
	echo "[CI] SUMMARY"; \
	echo "============================================================"; \
	printf "%b" "$$summary"; \
	echo "============================================================"; \
	exit $$failed

lint:
	$(MAKE) -C client lint
	$(MAKE) -C server lint

# Direct calls preserve the caller's CI environment; use `make ci` for Actions-mode checks.
# Runs API-*-*, CLI-*-*, WEB-*-*.
test-unit-all:
	$(MAKE) -C server test-unit
	$(MAKE) -C client test-coverage
	# test-api-coverage runs test-unit-webui-chromium to record Web UI API requests.
	$(MAKE) test-api-coverage
	$(MAKE) -C server test-unit-webui-firefox
	$(MAKE) -C server test-unit-webui-webkit
	$(MAKE) -C server test-unit-webui-mobile

# The API request test also runs in client test-coverage; it runs again here to record CLI requests.
# Runs CLI-SPEC-001 and WEB-*-*.
test-api-coverage:
	@set -eu; \
	umask 077; : > "$(API_COVERAGE_FILE)"; \
	spec="$$($(SERVER_PYTHON) $(OPENAPI_FETCHER))"; \
	cd "$(ROOT_DIR)/client"; \
	GFARM_HTTP_OPENAPI_JSON="$$spec" \
	GFARM_HTTP_API_COVERAGE_FILE="$(API_COVERAGE_FILE)" \
		go test ./cmd/gfarm-http -count=1 \
		-run '^TestAPIRequestsMatchServerOpenAPI$$' -v; \
	cd "$(REACT_APP_DIR)"; \
	GFARM_HTTP_API_COVERAGE_FILE="$(API_COVERAGE_FILE)" $(NPM) run test:unit-webui:chromium; \
	cd "$(ROOT_DIR)"; \
	GFARM_HTTP_OPENAPI_JSON="$$spec" "$(SERVER_PYTHON)" \
		"$(API_COVERAGE_ANALYZER)" "$(API_COVERAGE_FILE)" \
		--baseline "$(API_COVERAGE_BASELINE)"
