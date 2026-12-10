#!/usr/bin/env bash
set -Eeuo pipefail

# ID: E2E-CHAINED-PROXY-001
# Verify that both proxy chains record the originating client IP in the audit log.

if (( $# == 0 )); then
    echo "Run this test with make test-e2e-chained-proxy." >&2
    exit 1
fi
compose=("$@")
docker_dist_client=${DOCKER_DIST_CLIENT:-gfarm-c1}
docker_dist_network=${DOCKER_DIST_NETWORK:-gfarm_net}
spoofed_ip=198.51.100.99

client_ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"${docker_dist_network}\").IPAddress}}" "${docker_dist_client}")
if [[ -z "${client_ip}" ]]; then
    echo "Failed to resolve IP of ${docker_dist_client} on network ${docker_dist_network}" >&2
    exit 1
fi

http_gw_container=$("${compose[@]}" ps --status running --quiet http-gw)
if [[ -z "${http_gw_container}" ]]; then
    echo "Running http-gw container not found in the Compose project." >&2
    exit 1
fi

verify_chained_target() {
    local label=$1
    local url=$2
    local expected_status=405
    local since_ts method status logs audit_line attempt
    since_ts=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    # A unique method is visible in the audit log and produces a 405 at the gateway.
    # Encode the UUID with uppercase letters accepted by NGINX's method parser.
    method="AUDITCHECK-$(LC_ALL=C tr '0123456789abcdef' 'ABCDEFGHIJKLMNOP' </proc/sys/kernel/random/uuid)"
    status=$(docker exec --user ubuntu "${docker_dist_client}" curl -skS --noproxy '*' \
        --max-time 15 --output /dev/null --write-out '%{http_code}' \
        --request "${method}" \
        -H "X-Forwarded-For: ${spoofed_ip}" \
        -H "X-Real-IP: ${spoofed_ip}" \
        -H "X-Forwarded-Proto: http" \
        -H "X-Forwarded-Host: evil.example.invalid" \
        "${url}/openapi.json")
    if [[ "${status}" != "${expected_status}" ]]; then
        echo "[FAIL] ${label}: expected HTTP ${expected_status}, got ${status}" >&2
        return 1
    fi

    for ((attempt = 0; attempt < 20; attempt++)); do
        logs=$(docker logs --since "${since_ts}" "${http_gw_container}" 2>&1)
        audit_line=$(printf '%s\n' "${logs}" | awk -v method="${method}" '
            /AUDIT req_id=/ && index($0, " method=" method " ") { print }
        ')
        if [[ -n "${audit_line}" ]]; then
            break
        fi
        sleep 0.25
    done

    if [[ "${audit_line}" != *" client=${client_ip} "*" status=${status} "* ]]; then
        echo "[FAIL] ${label}: expected audit log with client=${client_ip} and status=${status}" >&2
        printf '%s\n' "${audit_line}" >&2
        return 1
    fi

    echo "[PASS] ${label}: real client=${client_ip} recorded in AUDIT log"
}

verify_chained_target "NGINX chained (front -> mid -> http-gw)" "https://http-gw-nginx-chained-https"
verify_chained_target "Apache chained (front -> mid -> http-gw)" "https://http-gw-apache-chained-https"
