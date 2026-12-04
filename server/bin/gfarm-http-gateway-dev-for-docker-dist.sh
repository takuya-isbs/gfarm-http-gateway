#!/bin/bash
set -eu
set -x

DIR=$(dirname -- "$(realpath -- "$0")")

: "${GFARM_HTTP_CONFIG_FILE:=$(realpath -- "${DIR}/../gfarm-http-gateway-for-docker-dist.toml")}"
: "${GFARM_HTTP_GFARM_CONFIG_FILE:=$(realpath -- "${DIR}/../gfarm2.conf-for-docker-dist")}"
export GFARM_HTTP_CONFIG_FILE GFARM_HTTP_GFARM_CONFIG_FILE

exec bash -x "${DIR}/gfarm-http-gateway-dev.sh" "$@"
