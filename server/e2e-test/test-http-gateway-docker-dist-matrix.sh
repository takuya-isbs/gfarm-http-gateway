#!/usr/bin/env bash
set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
runner="${script_dir}/test-http-gateway-docker-dist.sh"
log_file=test-e2e-matrix.log
current_label=
current_started=0
matrix_started=false
variant_filter=
start_command=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        --variant)
            variant_filter=${2:?Missing value for --variant}
            shift 2
            ;;
        --)
            shift
            start_command=("$@")
            break
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

warn_client_auth_side_effects() {
    local phase=$1
    local client=${DOCKER_DIST_CLIENT:-gfarm-c1}
    local user=${DOCKER_DIST_USER:-${USER}}
    printf '\n[NOTICE] !!!!! %s (%s): %s - E2E tests update ~/.gfarm2rc (edconf.sh oauth2), map SASL user via gfuser -A, and restart jwt-agent; these settings remain active after the run. !!!!!\n' \
        "${client}" "${user}" "${phase}" >&2
}

trap '
    if [[ "${matrix_started}" == true ]]; then
        warn_client_auth_side_effects "client auth state was modified"
    fi
' EXIT
trap '
    if [[ -n "${current_label}" ]]; then
        elapsed_seconds=$((SECONDS - current_started))
        printf "INTERRUPTED (%ss)\n" "${elapsed_seconds}" >&2
    fi
    exit 130
' INT
trap 'exit 143' TERM

if [[ -e "${log_file}" ]]; then
    if [[ ! -t 0 ]]; then
        echo "Refusing to overwrite ${log_file} without interactive confirmation." >&2
        exit 2
    fi
    read -r -p "Overwrite ${log_file}? [y/N] " answer
    case "${answer,,}" in
        y|yes) ;;
        *) echo "Cancelled; kept existing ${log_file}." >&2; exit 1 ;;
    esac
fi
if (("${#start_command[@]}" > 0)); then
    "${start_command[@]}"
fi
: >"${log_file}"
printf 'Detailed test output: %s\n' "${log_file}" >&2
matrix_started=true
warn_client_auth_side_effects "modifying client auth state"

variants=(
    # ID: E2E-HTTPS-001
    "http-gw-https (Web UI)|https://http-gw-https|true|webui-only"
    "http-gw-https (CLI)|https://http-gw-https|true|cli-only"
    # ID: E2E-APACHE-001
    "http-gw-apache-https (Web UI)|https://http-gw-apache-https|true|webui-only"
    "http-gw-apache-https (CLI)|https://http-gw-apache-https|true|cli-only"
    "http-gw-python-ver-min (CLI)|http://http-gw-python-ver-min:8000|false|cli-only"
    "http-gw-python-ver-max (CLI)|http://http-gw-python-ver-max:8000|false|cli-only"
    "http-gw-legacy-conf (CLI)|http://http-gw-legacy-conf:8000|false|cli-only"
    "http-gw-systemd (CLI)|http://http-gw-systemd:8000|false|cli-only"
    "http-gw-stateless (Web UI)|https://http-gw-stateless-https|true|stateless"
)
status=0

for variant in "${variants[@]}"; do
    IFS='|' read -r label url insecure mode <<<"${variant}"
    if [[ -n "${variant_filter}" && "${label}" != *"${variant_filter}"* ]]; then
        continue
    fi
    current_label=${label}
    current_started=$SECONDS

    printf '%s ... ' "${label}" >&2
    printf '===== %s: %s =====\n' "${label}" "${url}" >>"${log_file}"
    runner_args=()
    case "${mode}" in
        cli-only) runner_args+=(--cli-only) ;;
        webui-only) runner_args+=(--webui-only) ;;
        stateless)
            GFARM_HTTP_WEBUI_CASE="stateless HTTPS login uses chunked cookies and disables archives"
            export GFARM_HTTP_WEBUI_CASE
            runner_args+=(--webui-case)
            ;;
    esac
    if GFARM_HTTP_GATEWAY_URL="${url}" GFARM_HTTP_TEST_INSECURE="${insecure}" \
        "${runner}" "${runner_args[@]}" >>"${log_file}" 2>&1; then
        result=PASS
    else
        result=FAIL
        status=1
    fi
    elapsed_seconds=$((SECONDS - current_started))
    printf '%s (%ss)\n' "${result}" "${elapsed_seconds}" >&2
    current_label=
done

exit "${status}"
