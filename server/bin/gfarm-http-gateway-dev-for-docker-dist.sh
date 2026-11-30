#!/bin/bash
set -eu
set -x

DIR=$(dirname -- "$(realpath -- "$0")")

CONF_FILE="${DIR}/../gfarm-http-gateway-for-docker-dist.toml"
[ -f "$CONF_FILE" ] || { echo "Config not found: $CONF_FILE" >&2; exit 1; }
GFARM_HTTP_CONFIG_FILE=$(realpath -- "$CONF_FILE")
export GFARM_HTTP_CONFIG_FILE

GFARM_HTTP_GFARM_CONFIG_FILE="${DIR}/../gfarm2.conf-for-docker-dist"
[ -f "$GFARM_HTTP_GFARM_CONFIG_FILE" ] || {
    echo "Gfarm client config not found: $GFARM_HTTP_GFARM_CONFIG_FILE" >&2
    exit 1
}
GFARM_HTTP_GFARM_CONFIG_FILE=$(realpath -- "$GFARM_HTTP_GFARM_CONFIG_FILE")
export GFARM_HTTP_GFARM_CONFIG_FILE

exec bash -x "${DIR}/gfarm-http-gateway-dev.sh" "$@"
