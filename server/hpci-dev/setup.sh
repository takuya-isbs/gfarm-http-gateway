#!/bin/bash
set -eu

cd "$(dirname "$0")"

SERVER_DIR="${GFARM_HTTP_GATEWAY_SERVER_DIR:-..}"

if [ ! -f "${SERVER_DIR}/gfarm-http-gateway-for-HPCI.toml.sample" ]; then
    echo "Error: server files not found in '${SERVER_DIR}'." >&2
    echo "Set GFARM_HTTP_GATEWAY_SERVER_DIR to the path of gfarm-http-gateway/server." >&2
    exit 1
fi

mkdir -p config/certs nginx/certs redis

# 1. Download HPCI gfarm2.conf and CA certificate if not already present.
if [ ! -f config/gfarm2.conf ] || [ ! -f config/certs/21d9c8b3.0 ]; then
    "${SERVER_DIR}/download-HPCI-config.sh"
else
    echo "Keeping existing config/gfarm2.conf and config/certs/21d9c8b3.0."
fi

# 2. Generate gfarm-http-gateway.toml with developer-local origins and session secret.
if [ ! -f config/gfarm-http-gateway.toml ]; then
    SECRET="$(openssl rand -base64 32 | tr '+/' '-_')"
    python3 - "${SERVER_DIR}/gfarm-http-gateway-for-HPCI.toml.sample" "config/gfarm-http-gateway.toml" "${SECRET}" <<'EOF'
import sys

src, dst, secret = sys.argv[1], sys.argv[2], sys.argv[3]
with open(src, encoding="utf-8") as f:
    content = f.read()

content = content.replace(
    '#origins = ["https://your-host.example"]',
    'origins = ["https://localhost", "http://localhost:8080"]',
    1,
)
content = content.replace(
    '#secret = "PASTE_GENERATED_SECRET_HERE"',
    f'secret = "{secret}"',
    1,
)
content = content.replace(
    'override_redirect_uri = ""',
    'override_redirect_uri = "http://localhost:8080/"',
)

with open(dst, "w", encoding="utf-8") as f:
    f.write(content)
EOF
    echo "Created config/gfarm-http-gateway.toml."
else
    echo "Keeping existing config/gfarm-http-gateway.toml."
fi

# 3. Copy Redis and NGINX sample configs.
if [ ! -f redis/redis.conf ]; then
    cp "${SERVER_DIR}/redis.conf.sample" redis/redis.conf
    echo "Created redis/redis.conf."
fi

if [ ! -f nginx/gfarm.conf ]; then
    sed -e 's/server_name http-gw\.gfarm\.test;/server_name localhost;/' \
        -e 's/gfarm-proxy-upstream:8000/http-gw:8000/g' \
        "${SERVER_DIR}/nginx.conf.sample" > nginx/gfarm.conf
    echo "Created nginx/gfarm.conf."
fi

# 4. Generate self-signed TLS key pair for NGINX.
./gen-certs.sh

echo ""
echo "Setup complete. Next steps:"
echo "  1. Build the local image from ${SERVER_DIR}:"
echo "       docker build -t gfarm-http-gateway:latest ${SERVER_DIR}"
echo "  2. Start the services:"
echo "       docker compose up -d"
