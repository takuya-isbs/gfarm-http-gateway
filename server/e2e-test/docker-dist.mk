# Include-only targets for the docker/dist integration tests.
# docker/dist service settings are supplied by the Gfarm Makefile.
PYTHON_VERSIONS_FILE := $(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/python-versions.env)
include $(PYTHON_VERSIONS_FILE)

GFARM_HTTP_PLAYWRIGHT_CACHE_HOME ?= $(if $(XDG_CACHE_HOME),$(XDG_CACHE_HOME),$(HOME)/.cache)
DOCKER_DIST_COMPOSE_FILE ?= $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/docker-compose.yaml
DOCKER_DIST_PROJECT_DIR ?= $(abspath ../../..)
DOCKER_DIST_COMPOSE_ENV_FILES ?= --env-file .env
COMPOSE = docker compose $(DOCKER_DIST_COMPOSE_ENV_FILES) -f $(abspath $(DOCKER_DIST_COMPOSE_FILE)) --project-directory $(DOCKER_DIST_PROJECT_DIR)

.PHONY: help-integration-test bake-images compose-config compose-up compose-up-nobuild compose-up-python3.11-nobuild compose-up-python3.15-nobuild compose-up-systemd-nobuild pull update-keycloak-config test-e2e test-e2e-matrix test-e2e-https test-e2e-python3-11 test-e2e-python3-15 test-e2e-systemd list-webui-cases test-webui clean-test-cache

export GFARM_HTTP_WEBUI_CASE
export GFARM_HTTP_PLAYWRIGHT_CACHE_HOME
export GFARM_HTTP_PYTHON_VERSION GFARM_HTTP_PYTHON_311_VERSION

help-integration-test:
	@echo "make bake-images - build http-gw images with Buildx Bake"
	@echo "make test-e2e - run the docker/dist real-Gfarm E2E test suite"
	@echo "make test-e2e-matrix - run Web UI and CLI on http-gw-https, then CLI on Python 3.11/3.15"
	@echo "make list-webui-cases - list real-Gfarm Playwright case titles"
	@echo "make test-webui GFARM_HTTP_WEBUI_CASE='title' - run one Web UI case"
	@echo "make clean-test-cache - remove cached Playwright dependencies"

compose-up:
	$(COMPOSE) up -d --build --force-recreate

bake-images:
	cd "$(DOCKER_DIST_PROJECT_DIR)" && set -a && . "$(PYTHON_VERSIONS_FILE)" && set +a && \
		docker buildx bake --load \
		-f "$(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/docker-bake.hcl)" http-gw

compose-config:
	$(COMPOSE) config --quiet

compose-up-nobuild:
	$(COMPOSE) up -d --no-build --force-recreate

compose-up-python3.11-nobuild:
	$(COMPOSE) up -d --no-build --force-recreate http-gw-python3.11

compose-up-python3.15-nobuild:
	$(COMPOSE) up -d --no-build --force-recreate http-gw nginx

compose-up-systemd-nobuild:
	$(COMPOSE) up -d --no-build --force-recreate http-gw-systemd

pull:
	$(COMPOSE) pull --ignore-buildable --ignore-pull-failures --quiet

update-keycloak-config:
	$(MAKE) -C ../jwt-server setup-keycloak \
		KEYCLOAK_EXTRA_CONFIG_FILE="$(abspath $(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/docker-dist/keycloak-config-extra.yaml)"

# Test IDs: E2E-CLI-*, E2E-AUTH-*, E2E-WEB-*
test-e2e:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh"

# Test IDs: E2E-CLI-*, E2E-AUTH-*, E2E-WEB-*
test-e2e-matrix:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh"

# Test IDs: E2E-HTTPS-001
test-e2e-https:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-https"

# Test IDs: E2E-PYTHON-V311-001
test-e2e-python3-11:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-python3-11"

# Test IDs: E2E-PYTHON-V315-001
test-e2e-python3-15:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-python3-15"

# Test IDs: E2E-SYSTEMD-001
test-e2e-systemd:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist-matrix.sh" --variant "http-gw-systemd"

list-webui-cases:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --list-webui-cases

# Test IDs: E2E-AUTH-*, E2E-WEB-* (selected via GFARM_HTTP_WEBUI_CASE)
test-webui:
	"$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --webui-case

clean-test-cache:
	GFARM_HTTP_PLAYWRIGHT_CACHE_HOME="$(GFARM_HTTP_PLAYWRIGHT_CACHE_HOME)" "$(GFARM_HTTP_GATEWAY_DIR)/server/e2e-test/test-http-gateway-docker-dist.sh" --clean-cache
