test: test-unit lint-python test-unit-webui-chromium

test-all: test-unit lint-python test-unit-webui-all test-client

.PHONY: test test-all test-unit-webui-chromium test-unit-webui-coverage test-unit-webui-firefox test-unit-webui-webkit test-unit-webui-mobile-chrome test-unit-webui-mobile-safari test-unit-webui-mobile test-unit-webui-all lint lint-python lint-frontend test-ruff test-mypy image build-image

lint: lint-python lint-frontend

lint-python: test-ruff test-mypy

lint-frontend:
	npm --prefix frontend/app/react-app run lint

PYTEST_COV = --cov=api --cov-branch --cov-report=term

# Test IDs: API-CORE-*, API-CONF-*, API-AUTH-*, API-LIST-*, API-FILE-*, API-ARCH-*, API-ACL-*, API-INFRA-*
test-unit:
	./bin/gfarm-http-gateway-test.sh $(PYTEST_COV)

# Test IDs: API-CORE-*, API-CONF-*, API-AUTH-*, API-LIST-*, API-FILE-*, API-ARCH-*, API-ACL-*, API-INFRA-*
test-coverage:
	./bin/gfarm-http-gateway-test.sh \
		--cov=api --cov-branch --cov-report=term-missing

# Test IDs: API-CORE-*, API-CONF-*, API-AUTH-*, API-LIST-*, API-FILE-*, API-ARCH-*, API-ACL-*, API-INFRA-*
test-unit-verbose test-unit-v:
	./bin/gfarm-http-gateway-test.sh -s $(PYTEST_COV)

# Test IDs: E2E-CLI-*
test-client:
	../client/test/gfarm-http-test.sh /tmp

# Enforce PEP 8 blank-line rules (E301-E306), which require --preview in ruff.
test-ruff:
	./venv/bin/ruff check api
	./venv/bin/ruff check --preview --select E301,E302,E303,E304,E305,E306 api

test-mypy:
	./venv/bin/mypy api

# Test IDs: WEB-AUTH-*, WEB-LIST-*, WEB-FILE-*, WEB-XFER-*, WEB-PERM-*
test-unit-webui-chromium:
	npm --prefix frontend/app/react-app run test:unit-webui:chromium

test-unit-webui-coverage: test-unit-webui-chromium

# Test IDs: WEB-AUTH-*, WEB-LIST-*, WEB-FILE-*, WEB-XFER-*, WEB-PERM-*
test-unit-webui-firefox:
	npm --prefix frontend/app/react-app run test:unit-webui:firefox

# WebKit uses --workers=1 --retries=5 (configured in package.json) to avoid
# intermittent duplicate row rendering by virtua VList under parallel load.
# Test IDs: WEB-AUTH-*, WEB-LIST-*, WEB-FILE-*, WEB-XFER-*, WEB-PERM-*
test-unit-webui-webkit:
	npm --prefix frontend/app/react-app run test:unit-webui:webkit

# Test IDs: WEB-AUTH-*, WEB-LIST-*, WEB-FILE-*, WEB-XFER-*, WEB-PERM-* (WEB-AUTH-009 skipped on mobile)
test-unit-webui-mobile-chrome:
	npm --prefix frontend/app/react-app run test:unit-webui:mobile-chrome

# mobile-safari runs on WebKit and also uses --workers=1 --retries=5 (configured in package.json).
# Test IDs: WEB-AUTH-*, WEB-LIST-*, WEB-FILE-*, WEB-XFER-*, WEB-PERM-* (WEB-AUTH-009 skipped on mobile)
test-unit-webui-mobile-safari:
	npm --prefix frontend/app/react-app run test:unit-webui:mobile-safari

test-unit-webui-mobile: test-unit-webui-mobile-chrome test-unit-webui-mobile-safari

test-unit-webui-all: test-unit-webui-chromium test-unit-webui-firefox test-unit-webui-webkit test-unit-webui-mobile

setup setup-freezed:
	INSTALL_SYS_PACKAGES=0 ./setup.sh

setup-with-sys-packages:
	INSTALL_SYS_PACKAGES=1 ./setup.sh

setup-latest:
	INSTALL_SYS_PACKAGES=0 ./setup.sh requirements-latest.txt

setup-latest-with-sys-packages:
	INSTALL_SYS_PACKAGES=1 ./setup.sh requirements-latest.txt

setup-dev:
	./venv/bin/pip3 install --upgrade -r requirements-dev.txt

setup-playwright:
	npx --prefix frontend/app/react-app playwright install --with-deps chromium

setup-playwright-all:
	npx --prefix frontend/app/react-app playwright install --with-deps

setup-latest-freeze:
	$(MAKE) clear-venv
	$(MAKE) setup-latest
	./venv/bin/pip3 freeze > requirements.txt
	git --no-pager diff -- requirements.txt 2>/dev/null || true

update-package-lock:
	npm --prefix frontend/app/react-app update
	@pw_ver=$$(node -p "require('./frontend/app/react-app/package-lock.json').packages['node_modules/@playwright/test']?.version || ''"); \
	if [ -n "$$pw_ver" ]; then \
		sed -i -E "s|(mcr\.microsoft\.com/playwright:v)[0-9]+(\.[0-9]+)*|\1$$pw_ver|" e2e-test/playwright-docker-image.txt; \
	fi
	# Record the active Node.js version (without downloading it) when the major matches
	# and it is newer than node-version.txt (to avoid downgrades from stale caches).
	# In CI, actions/setup-node (check-latest: true) resolves the latest version first.
	@node -e '\
	  const fs = require("fs"); \
	  const file = "node-version.txt"; \
	  const active = process.versions.node; \
	  const current = fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim() : ""; \
	  const parse = (v) => v.split(".").map(Number); \
	  const a = parse(active), c = parse(current); \
	  if (a.length === 3 && c.length === 3 && a[0] === c[0] && \
	      (a[1] > c[1] || (a[1] === c[1] && a[2] > c[2]))) { \
	    fs.writeFileSync(file, active + "\n"); \
	  }'

clear-venv:
	rm -rf ./venv

CONTAINER_TOOL ?= $(shell command -v docker >/dev/null 2>&1 && echo docker || echo podman)
IMAGE_NAME ?= gfarm-http-gateway:latest
CONTAINER_BUILD_ARGS ?=

image build-image:
	DOCKER_BUILDKIT=1 $(CONTAINER_TOOL) build $(CONTAINER_BUILD_ARGS) -t $(IMAGE_NAME) .
