CONTAINER_TOOL ?= $(shell command -v docker >/dev/null 2>&1 && echo docker || echo podman)
COMPOSE_CMD ?= $(CONTAINER_TOOL) compose
FORCE ?= 0

.PHONY: help build setup certs up down logs clean

help:
	@echo "Targets:"
	@echo "  make build   Build local gfarm-http-gateway:latest image (via ../Makefile)"
	@echo "  make setup   Download HPCI config/CA and generate local config & TLS certs"
	@echo "  make up      Start Compose services in the background"
	@echo "  make down    Stop Compose services"
	@echo "  make logs    Follow Compose service logs"
	@echo "  make clean   Remove downloaded and generated files (asks confirmation)"

build:
	$(MAKE) -C .. image CONTAINER_TOOL=$(CONTAINER_TOOL)

setup:
	./setup.sh

certs:
	./gen-certs.sh --force

up:
	$(COMPOSE_CMD) up -d

down:
	$(COMPOSE_CMD) down

logs:
	$(COMPOSE_CMD) logs -f

clean:
	@if [ "$(FORCE)" = "1" ]; then \
		ans="y"; \
	else \
		printf "Remove downloaded/generated files (config/, nginx/, redis/, get_gfarm2conf.sh)? [y/N] "; \
		read ans; \
	fi; \
	case "$$ans" in \
		[yY]|[yY][eE][sS]) \
			rm -rf config nginx redis get_gfarm2conf.sh; \
			echo "Cleaned generated files."; \
			;; \
		*) \
			echo "Aborted."; \
			exit 1; \
			;; \
	esac
