#!/usr/bin/env bash
set -Eeuo pipefail

workload=$1
client=$2
test_insecure=$3
workdir=$4
remote_dir=$5
big_size_bytes=$6
big_file_count=$7
small_size_bytes=$8
small_file_count=$9
parallel_jobs=${10}
export LC_NUMERIC=C

group_file="${workdir}/high-load.group"
printf '%s\n' "$$" >"${group_file}"
if [[ -e "${workdir}/high-load.cancelled" ]]; then
    exit 130
fi

cli=("${client}")
if [[ "${test_insecure}" == true ]]; then
    cli+=(-k)
fi

fixture_dir=$(mktemp -d "${workdir}/high-load.XXXXXXXX")
trap 'rm -rf -- "${fixture_dir}"' EXIT
"${cli[@]}" mkdir "${remote_dir}"

case "${workload}" in
    big)
        # ID: E2E-HIGH-LOAD-001
        client_dir=${client%/*}
        curl_flags=(--fail --silent --show-error)
        if [[ "${test_insecure}" == true ]]; then
            curl_flags+=(--insecure)
        fi
        source_file="${fixture_dir}/source"
        download_file="${fixture_dir}/download"
        head -c "${big_size_bytes}" /dev/urandom >"${source_file}"
        for ((file_index = 1; file_index <= big_file_count; file_index++)); do
            remote_file="${remote_dir}/big-${file_index}"
            file_url="${GFARM_HTTP_URL}/file/${remote_file#/}"
            echo "[UPLOAD] ${GFARM_HTTP_URL}: ${big_size_bytes} bytes, file ${file_index}/${big_file_count}"
            TIMEFORMAT="[TIMING] ${GFARM_HTTP_HIGH_LOAD_ROUTE} upload %3R"
            time "${client_dir}/jwt-curl-upload" "${source_file}" "${file_url}" "${curl_flags[@]}" >/dev/null
            echo "[DOWNLOAD] ${GFARM_HTTP_URL}: ${big_size_bytes} bytes, file ${file_index}/${big_file_count}"
            TIMEFORMAT="[TIMING] ${GFARM_HTTP_HIGH_LOAD_ROUTE} download %3R"
            time "${client_dir}/jwt-curl" "${curl_flags[@]}" --output "${download_file}" "${file_url}" >/dev/null
            cmp -- "${source_file}" "${download_file}"
            "${client_dir}/jwt-curl" "${curl_flags[@]}" --request DELETE "${file_url}" >/dev/null
        done
        ;;
    small)
        # ID: E2E-HIGH-LOAD-002
        source_file="${fixture_dir}/small"
        head -c "${small_size_bytes}" /dev/zero >"${source_file}"
        echo "[CREATE] ${GFARM_HTTP_URL}: ${small_file_count} files of ${small_size_bytes} bytes, ${parallel_jobs} workers"
        TIMEFORMAT="[TIMING] ${GFARM_HTTP_HIGH_LOAD_ROUTE} create %3R"
        time seq "${small_file_count}" | xargs -P "${parallel_jobs}" -I '{}' \
            "${cli[@]}" upload "${source_file}" "${remote_dir}/file-{}" >/dev/null
        echo "[DELETE] ${GFARM_HTTP_URL}: ${small_file_count} files, ${parallel_jobs} workers"
        TIMEFORMAT="[TIMING] ${GFARM_HTTP_HIGH_LOAD_ROUTE} delete %3R"
        time seq "${small_file_count}" | xargs -P "${parallel_jobs}" -I '{}' \
            "${cli[@]}" rm "${remote_dir}/file-{}" >/dev/null
        ;;
    *)
        echo "Unknown high-load workload: ${workload}" >&2
        exit 2
        ;;
esac

"${cli[@]}" rmdir "${remote_dir}"
rm -f -- "${group_file}"
