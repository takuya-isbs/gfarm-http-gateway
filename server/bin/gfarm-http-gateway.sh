#!/bin/bash
set -eu

DIR=$(realpath $(dirname $0))
source "${DIR}/gfarm-http-gateway-common.sh"

#WORKERS="--workers $(nproc)"

if ! command -v gfwhoami >/dev/null 2>&1; then
    echo "[ERROR] gfwhoami not found. Please install gfarm and ensure it is in PATH." >&2
fi

cd "$SRC_DIR"
PYTHONPATH="$API_DIR" exec "$UVICORN" "$APP" --proxy-headers "$@"
