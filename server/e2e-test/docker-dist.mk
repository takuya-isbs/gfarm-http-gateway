# Include-only targets for the docker/dist integration tests.
# docker/dist service settings are supplied by the Gfarm Makefile.
PYTHON_VERSIONS_FILE := $(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/python-versions.env)
include $(PYTHON_VERSIONS_FILE)

GFARM_HTTP_PLAYWRIGHT_CACHE_HOME ?= $(if $(XDG_CACHE_HOME),$(XDG_CACHE_HOME),$(HOME)/.cache)
DOCKER_DIST_COMPOSE_FILE ?= $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/docker-compose.yaml
DOCKER_DIST_PROJECT_DIR ?= $(abspath ../../..)
DOCKER_DIST_COMPOSE_ENV_FILES ?= --env-file .env
COMPOSE = docker compose $(DOCKER_DIST_COMPOSE_ENV_FILES) -f $(abspath $(DOCKER_DIST_COMPOSE_FILE)) --project-directory $(DOCKER_DIST_PROJECT_DIR)
# Keep the matrix runner from executing during a make dry run.
DOCKER_DIST_NESTED_MAKE := $(MAKE)
HTTP_GW_COMPOSE_READY_TIMEOUT_SECONDS = 120
HTTP_GW_COMPOSE_WAIT_FLAGS = --wait --wait-timeout $(HTTP_GW_COMPOSE_READY_TIMEOUT_SECONDS)

.PHONY: help-integration-test bake-images compose-config compose-up compose-up-nobuild compose-up-matrix-nobuild compose-up-python-ver-min-nobuild compose-up-python-ver-max-nobuild compose-up-legacy-conf-nobuild compose-up-systemd-nobuild compose-up-stateless-nobuild compose-up-apache-nobuild compose-up-chained-nobuild pull update-keycloak-config test-e2e test-e2e-matrix test-e2e-https test-e2e-apache test-e2e-chained-proxy test-e2e-high-load test-e2e-python-ver-min test-e2e-python-ver-max test-e2e-legacy-conf test-e2e-systemd test-e2e-stateless list-webui-cases test-webui clean-test-cache clean-old-playwright-images clean-baked-images

GFARM_HTTP_GATEWAY_SAMPLE_DIR := $(abspath $(GFARM_HTTP_GATEWAY_DIR)/server)
export GFARM_HTTP_GATEWAY_SAMPLE_DIR

BIG_SIZE ?= 2G
SMALL_SIZE ?= 1
BIG_NUM ?= 1
SMALL_NUM ?= 300
SMALL_JOBS ?= $(shell nproc)
ROUTES ?= apache-chain,nginx-chain

export GFARM_HTTP_WEBUI_CASE
export GFARM_HTTP_PLAYWRIGHT_CACHE_HOME
export GFARM_HTTP_PYTHON_VER_MAX GFARM_HTTP_PYTHON_VER_MIN

help-integration-test:
	@echo "make bake-images - build http-gw images with Buildx Bake"
	@echo "make test-e2e - run the CLI, Web UI login, and Web UI file tests against one running gateway (GFARM_HTTP_GATEWAY_URL)"
	@echo "make test-e2e-matrix - start the stack and run the suites assigned to each gateway variant below"
	@echo "Individual matrix targets:"
	@echo "make test-e2e-https - run the Web UI and CLI suites over HTTPS (NGINX)"
	@echo "make test-e2e-apache - run the Web UI and CLI suites over HTTPS (Apache)"
	@echo "make test-e2e-chained-proxy - verify the original client IP through both proxy chains on the running stack"
	@echo "make test-e2e-high-load BIG_SIZE=$(BIG_SIZE) BIG_NUM=$(BIG_NUM) SMALL_SIZE=$(SMALL_SIZE) SMALL_NUM=$(SMALL_NUM) SMALL_JOBS=$(SMALL_JOBS) ROUTES=$(ROUTES) - test selected routes (ROUTES=ALL runs all five)"
	@echo "make test-e2e-python-ver-min - run the CLI suite against the minimum Python gateway ($(GFARM_HTTP_PYTHON_VER_MIN))"
	@echo "make test-e2e-python-ver-max - run the CLI suite against the maximum Python gateway ($(GFARM_HTTP_PYTHON_VER_MAX))"
	@echo "make test-e2e-legacy-conf - run the CLI suite against the v0.2 legacy .conf gateway"
	@echo "make test-e2e-systemd - run the CLI suite against the systemd-managed gateway"
	@echo "make test-e2e-stateless - start stateless HTTPS and run its Web UI test"
	@echo "The matrix and its individual variants share test-e2e-matrix.log and ask before overwriting it."
	@echo "make list-webui-cases - list real-Gfarm Playwright case titles"
	@echo "make test-webui GFARM_HTTP_WEBUI_CASE='title' - run one Web UI case"
	@echo "make clean-test-cache - remove cached Playwright dependencies"
	@echo "make clean-old-playwright-images - remove Playwright Docker images other than playwright-docker-image.txt"
	@echo "make clean-baked-images - remove locally built gfarm-http-gateway-docker-dist Docker images"

compose-up: bake-images
	$(COMPOSE) up --no-build --force-recreate $(HTTP_GW_COMPOSE_WAIT_FLAGS)

bake-images:
	cd "$(DOCKER_DIST_PROJECT_DIR)" && set -a && . "$(PYTHON_VERSIONS_FILE)" && set +a && \
		docker buildx bake --load \
		-f "$(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/docker-bake.hcl)" http-gw

compose-config:
	$(COMPOSE) config --quiet

compose-up-python-ver-min-nobuild: HTTP_GW_SERVICES = http-gw-python-ver-min
compose-up-python-ver-max-nobuild: HTTP_GW_SERVICES = http-gw nginx
compose-up-legacy-conf-nobuild: HTTP_GW_SERVICES = http-gw-legacy-conf
compose-up-systemd-nobuild: HTTP_GW_SERVICES = http-gw-systemd
compose-up-stateless-nobuild: HTTP_GW_SERVICES = nginx-stateless
compose-up-apache-nobuild: HTTP_GW_SERVICES = http-gw apache
compose-up-chained-nobuild: HTTP_GW_SERVICES = http-gw nginx-mid nginx-front apache-mid apache-front

compose-up-nobuild compose-up-matrix-nobuild compose-up-python-ver-min-nobuild compose-up-python-ver-max-nobuild compose-up-legacy-conf-nobuild compose-up-systemd-nobuild compose-up-stateless-nobuild compose-up-apache-nobuild compose-up-chained-nobuild: HTTP_GW_RECREATE = --force-recreate

compose-up-nobuild compose-up-matrix-nobuild compose-up-python-ver-min-nobuild compose-up-python-ver-max-nobuild compose-up-legacy-conf-nobuild compose-up-systemd-nobuild compose-up-stateless-nobuild compose-up-apache-nobuild compose-up-chained-nobuild:
	$(COMPOSE) up --no-build $(HTTP_GW_COMPOSE_WAIT_FLAGS) $(HTTP_GW_RECREATE) $(HTTP_GW_SERVICES)

pull:
	$(COMPOSE) pull --ignore-buildable --ignore-pull-failures --quiet

update-keycloak-config:
	$(MAKE) -C ../jwt-server setup-keycloak \
		KEYCLOAK_EXTRA_CONFIG_FILE="$(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/keycloak-config-extra.yaml)"

# Test IDs: E2E-CLI-*, E2E-AUTH-*, E2E-WEB-*
test-e2e:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh"

# Test IDs: E2E-CLI-*, E2E-AUTH-*, E2E-WEB-*, E2E-HTTPS-*, E2E-APACHE-*, E2E-PYTHON-*, E2E-SYSTEMD-*, E2E-STATELESS-*
test-e2e-matrix:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" \
		-- "$(DOCKER_DIST_NESTED_MAKE)" compose-up-matrix-nobuild

# Test IDs: E2E-HTTPS-001
test-e2e-https:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-https"

# Test IDs: E2E-APACHE-001
test-e2e-apache:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-apache-https"

# Test IDs: E2E-CHAINED-PROXY-001
test-e2e-chained-proxy:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-chained-proxy-docker-dist.sh" $(COMPOSE)

# Test IDs: E2E-HIGH-LOAD-*
test-e2e-high-load: export GFARM_HTTP_TEST_INSECURE ?= true
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_BIG_SIZE = $(BIG_SIZE)
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_SMALL_SIZE = $(SMALL_SIZE)
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_BIG_NUM = $(BIG_NUM)
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_SMALL_NUM = $(SMALL_NUM)
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_SMALL_JOBS = $(SMALL_JOBS)
test-e2e-high-load: export GFARM_HTTP_HIGH_LOAD_ROUTES = $(ROUTES)
test-e2e-high-load:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --high-load

# Test IDs: E2E-PYTHON-VER-MIN-001
test-e2e-python-ver-min:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-python-ver-min"

# Test IDs: E2E-PYTHON-VER-MAX-001
test-e2e-python-ver-max:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-python-ver-max"

# Test IDs: E2E-LEGACY-CONF-001
test-e2e-legacy-conf:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-legacy-conf"

# Test IDs: E2E-SYSTEMD-001
test-e2e-systemd:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-systemd"

# Test IDs: E2E-STATELESS-001
test-e2e-stateless:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" \
		--variant "http-gw-stateless" -- "$(DOCKER_DIST_NESTED_MAKE)" compose-up-stateless-nobuild

list-webui-cases:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --list-webui-cases

# Test IDs: E2E-AUTH-*, E2E-WEB-* (selected via GFARM_HTTP_WEBUI_CASE)
test-webui:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --webui-case

clean-test-cache:
	GFARM_HTTP_PLAYWRIGHT_CACHE_HOME="$(GFARM_HTTP_PLAYWRIGHT_CACHE_HOME)" "$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --clean-cache

clean-old-playwright-images:
	@set -eu; \
	current=$$(tr -d '\r\n' < "$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/playwright-docker-image.txt"); \
	for img in $$(docker image ls --format '{{.Repository}}:{{.Tag}}' mcr.microsoft.com/playwright); do \
		case "$$img" in \
			""|"<none>:<none>"|"$$current") continue ;; \
		esac; \
		echo "Removing old Playwright image: $$img"; \
		docker rmi "$$img"; \
	done

clean-baked-images:
	@set -eu; \
	for img in $$(docker image ls --format '{{.Repository}}:{{.Tag}}' gfarm-http-gateway-docker-dist); do \
		case "$$img" in \
			""|"<none>:<none>") continue ;; \
		esac; \
		echo "Removing baked image: $$img"; \
		docker rmi "$$img"; \
	done
