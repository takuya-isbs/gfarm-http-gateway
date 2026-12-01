#!/bin/bash
set -eu

cd "$(dirname "$0")"

FORCE=0
if [ "${1:-}" = "--force" ]; then
    FORCE=1
fi

CERT_DIR="nginx/certs"
CERT_FILE="${CERT_DIR}/cert.pem"
KEY_FILE="${CERT_DIR}/key.pem"

mkdir -p "${CERT_DIR}"

if [ "${FORCE}" -eq 0 ] && [ -f "${CERT_FILE}" ] && [ -f "${KEY_FILE}" ]; then
    echo "Keeping existing TLS certificate/key in ${CERT_DIR}/ (use --force to regenerate)."
    exit 0
fi

openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
    -keyout "${KEY_FILE}" \
    -out "${CERT_FILE}" \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

chmod 600 "${KEY_FILE}"
chmod 644 "${CERT_FILE}"

echo "Generated self-signed TLS certificate and key in ${CERT_DIR}/."
