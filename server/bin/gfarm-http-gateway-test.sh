#!/bin/bash

DIR=$(realpath $(dirname $0))
source "${DIR}/gfarm-http-gateway-common.sh"

LOAD_FROM_ENV=1

export GFARM_HTTP_CONFIG_FILE=./gfarm-http-gateway.conf.sample

export GFARM_HTTP_GFARM_CONFIG_FILE=./gfarm2.conf-for-docker-dist
export GFARM_HTTP_ORIGINS="http://localhost:8000,http://localhost:8080"
# Keep standard base64 ('/') intentionally to verify backward compatibility at startup.
export GFARM_HTTP_SESSION_SECRET="qU70WDyIpXdSOT9/7l0hICy0597EPRs/aPb5Mj5Xniw="
export GFARM_HTTP_OIDC_CLIENT_ID=TEST_CLIENT
export GFARM_HTTP_OIDC_BASE_URL=http://keycloak.test/
export GFARM_HTTP_OIDC_META_URL=http://keycloak.test/.well-known/openid-configuration
#export GFARM_HTTP_ALLOW_ANONYMOUS=yes
export GFARM_HTTP_DEBUG=yes
export PYTHONPATH="$API_DIR"
export GFARM_HTTP_TOKEN_VERIFY=no

# Test IDs: API-CORE-*, API-CONF-*, API-AUTH-*, API-LIST-*, API-FILE-*, API-ARCH-*, API-ACL-*, API-INFRA-*
#$PYTEST "$@" "${API_DIR}/test/test_gfarm_http_gateway.py"
$PYTEST "$@"
