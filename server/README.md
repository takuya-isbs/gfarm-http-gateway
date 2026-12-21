# Set up gfarm-http-gateway

## Prerequisites

To run gfarm-http-gateway, you need:
- **Gfarm server** with SASL XOAUTH2 enabled
  - See: <http://oss-tsukuba.org/gfarm/share/doc/gfarm/html/en/user/auth-sasl.html>
- **OpenID Connect provider** (e.g., Keycloak) with client ID, secret, and valid redirect URIs


## Configuration variables

### Gfarm username for OpenID Connect login

By default, the Gfarm username is taken from the OpenID Connect token claim configured by `token_user_claim` in `[[oidc]]`.

Requirements for `token_user_claim`:
- Use a unique, stable claim that users cannot modify themselves.
- Keep the default `sub` unless your IdP guarantees another immutable, unique user identifier claim.
- If using an IdP-specific claim (such as `preferred_username`), verify that the IdP prevents users from changing or reassigning it.

To allow users to specify a shared Gfarm account (called a group user, configured with `xoauth2_group_user`), enable `allow_gfarm_username = true` on the corresponding `[[oidc]]` provider (disabled by default). You can also set `allowed_gfarm_usernames` to restrict selection to a dropdown list, or leave it empty for free-text input. If left blank at login, the username from the OIDC token is used.

> NOTE (Security model): Specifying a Gfarm username on gfarm-http-gateway only selects the requested `GFARM_SASL_USER`; authorization is enforced by the Gfarm servers. Unless that group user is permitted for the token's `issuer` in the Gfarm server-side SASL configuration, a user cannot become that Gfarm user.
>
> For `xoauth2_group_user` and server-side SASL setup details, see:
> - [Gfarm SASL Authentication](https://oss-tsukuba.org/share/doc/gfarm/html/en/user/auth-sasl.html)
> - [cyrus-sasl-xoauth2-idp configuration guide](https://github.com/oss-tsukuba/cyrus-sasl-xoauth2-idp/blob/feature/keycloak/doc/configuration.md#xoauth2_group_user-optional)

### gfarm-http-gateway
`gfarm-http-gateway.toml` (or legacy `gfarm-http-gateway.conf`) is required to run gfarm-http-gateway.
A configuration template is provided in [`gfarm-http-gateway.toml.sample`](./gfarm-http-gateway.toml.sample) (and legacy [`gfarm-http-gateway.conf.sample`](./gfarm-http-gateway.conf.sample)).
Built-in defaults for optional settings are defined in `server/api/config-default.toml`; commented-out keys in `gfarm-http-gateway.toml.sample` only need to be uncommented when overriding those defaults.
When `GFARM_HTTP_CONFIG_FILE` is not set, `gfarm-http-gateway.toml` is loaded if it exists, falling back to `gfarm-http-gateway.conf`. Files ending in `.toml` are parsed as TOML; other files use the legacy `KEY=value` format.

The configuration file is organized into the following sections:

- **Basic** - Basic settings (Gfarm config, CORS, temp directory)
- **Sessions** - Session management and security
- **Authentication** - TLS and SASL authentication
- **OpenID Connect** - OIDC settings (`[[oidc]]`)
- **Tokens** - Token verification and validation
- **Database (Redis)** - Refresh token storage settings
- **Performance** - Performance-related settings
- **Logging** - Local log file output and rotation settings
- **Development & Debug** - Debug settings (keep defaults for production)

#### How to configure

1. Copy the template file

```bash
cp gfarm-http-gateway.toml.sample gfarm-http-gateway.toml
```

2. Edit `gfarm-http-gateway.toml` and update variables for your environment

> NOTE: To support multiple OpenID Connect providers on a single instance, define multiple `[[oidc]]` blocks in `gfarm-http-gateway.toml` (each provider's `issuer` is automatically verified against its `meta_url` metadata unless overridden by `[[oidc]].issuers`; see [`gfarm-http-gateway-for-HPCI.toml.sample`](./gfarm-http-gateway-for-HPCI.toml.sample) and [HPCI Setup Example](#hpci-setup-example-single-container--multiple-openid-connect-providers)).


### Redis

gfarm-http-gateway uses **Redis as a Token Store**.  
Create a working copy and edit as needed:

```bash
cp redis.conf.sample ./redis/redis.conf
```

> NOTE: Keep Redis TLS settings consistent with `gfarm-http-gateway.toml` / `gfarm-http-gateway.conf` (`[redis]` / Database (Redis) section).

#### Stateless mode (`stateless_mode = true` / `GFARM_HTTP_STATELESS_MODE=true`)

- **Default (`false`, Redis)**
  - **Pros**: Serializes token refresh via a Redis lock; keeps the refresh token in Redis to reduce session cookie size; supports `POST /zip` and `POST /gfptar`.
  - **Cons**: Requires a Redis server.
- **Stateless (`true`, Encrypted Cookie, requires `[session].encrypt = true`)**
  - **Pros**: No Redis required; lightweight deployment; supports tokens > 4KB via automatic cookie chunking.
  - **Cons**: Higher per-request HTTP header traffic (tokens sent in cookies on every request; reverse proxy header size limits still apply even with chunked cookies); parallel refresh races across tabs; `POST /zip` and `POST /gfptar` disabled (`403`).
  - The Web UI offers downloads for single regular files and hides the archive action.

To run without Redis using the Compose sample, remove the `redis` service and
the gateway's `depends_on` entry for it from your copy of `compose.yaml`.
Skip the Redis setup steps.

Stateless mode can work with the default NGINX settings. Token and header
sizes depend on the identity provider's signing algorithm and the number and
size of token claims. (In one development Keycloak environment, a normal
login issued a single 2.4 KiB session cookie and about 2.6 KiB of response
headers in total.)

If your identity provider issues larger tokens and the resulting headers exceed
the NGINX limits, check the affected direction:

- **Gateway to browser:** Size `proxy_buffer_size` for the full upstream
  response header, especially the login callback's `Location` and
  `Set-Cookie` fields. This limit applies even with `proxy_buffering off`.
  If the upstream header exceeds this buffer, NGINX returns HTTP 502 and
  logs `upstream sent too big header`. If you raise `proxy_buffer_size`,
  check that `proxy_busy_buffers_size` and `proxy_buffers` remain compatible,
  then run `nginx -t`.
- **Browser to gateway:** Check `large_client_header_buffers` if NGINX
  rejects a request containing the combined `Cookie` header. Each header
  field must fit within one buffer.

Raise these limits only when the headers observed in your deployment require it.


## Quick Start (example using Docker)

Choose one of the following options depending on your environment.

- **Option 1: Run with Docker** - single container, HTTP only.
- **Option 2: Run Behind NGINX (HTTPS)** - recommended for production (TLS at NGINX).
- **Option 3: Run Under a Subpath** - host gfarm-http-gateway at a URL prefix (e.g., `/gfarm`).

> NOTE: If your account is in the `docker` group, run Docker/Compose commands without root; otherwise use `sudo`.  
> With **rootless Docker**, privileged ports (<1024) can't be bound (e.g., `-p 443:443`); use high ports or a reverse proxy instead.


### Requirements

- Docker (23.0 or later)
- Docker Compose (for Option 2 and Option 3)

### Option 1: Run with Docker

> NOTE: This example uses HTTP and is not recommended for production use.  
> For secure deployments, place gfarm-http-gateway behind a reverse proxy with HTTPS enabled.

#### 1. Build the Docker Image

```bash
git clone https://github.com/oss-tsukuba/gfarm-http-gateway.git
cd gfarm-http-gateway/server
docker build -t gfarm-http-gateway .
```

#### 2. Prepare Configuration

Create directories and files in your current working directory:
```
config/
├── gfarm2.conf              # Gfarm client configuration (required)
├── gfarm-http-gateway.toml  # gfarm-http-gateway configuration (required; legacy .conf also supported)
├── certs/                   # Gfarm CA certificates (required)
└── dev_ca.crt               # (Optional) Custom CA certificate (for development)

redis/
├── redis.conf               # Redis configuration (required)
└── certs/                   # (Optional) certificates for TLS settings
```

- gfarm-http-gateway.toml (or gfarm-http-gateway.conf)
  - Refer to **[Configuration variables > gfarm-http-gateway](#gfarm-http-gateway)** above
- redis.conf
  - Refer to **[Configuration variables > Redis](#redis)** above
- gfarm2.conf
  - Configure the Gfarm client to use SASL only. For example:

    ```text
    auth enable sasl *
    auth disable sasl_auth *
    auth disable gsi *
    auth disable gsi_auth *
    auth disable tls_sharedsecret *
    auth disable tls_client_certificate *
    auth disable kerberos *
    auth disable kerberos_auth *
    auth disable sharedsecret *
    ```

  - Do not set `sasl_mechanisms` or `sasl_user` in `gfarm2.conf`; gfarm-http-gateway
    sets the SASL mechanism and user for each request.

#### 3. Run the Redis container

```bash
docker network create gfarm-net

docker run -d --name gfarm-redis --network gfarm-net \
  -v $(pwd)/redis/redis.conf:/config/redis.conf:ro \
  -v redis-data:/data \
  redis \
  redis-server /config/redis.conf
```
> NOTE: To create the volume, run `docker volume create redis-data` once.
> If you bind-mount a host dir instead, ensure it's writable by the Redis user (`chown` to the Redis UID/GID).

#### 4. Run the gfarm-http-gateway container

```bash
docker run --rm --network gfarm-net \
  -v $(pwd)/config:/config \
  -p 127.0.0.1:8000:8000 \
  gfarm-http-gateway --host 0.0.0.0
```

By default, **gfarm-http-gateway** listens on port 8000 inside the container.  
To change ports:
```bash
docker run --rm --network gfarm-net \
  -v $(pwd)/config:/config \
  -p 127.0.0.1:8080:8080 \
  gfarm-http-gateway --host 0.0.0.0 --port 8080
```

> NOTE:  
> Port binding:  
> - `-p 127.0.0.1:8000:8000` - bind to localhost only
> - `-p 192.168.1.100:8000:8000` - bind to a specific host IP
> - `-p 8000:8000` - bind to all interfaces
>   - Prohibited for production use (exposes unencrypted HTTP to all network clients).
>
> `--host 0.0.0.0`:  
> This makes gfarm-http-gateway listen on all interfaces inside the container. Which interfaces are exposed externally is then controlled by the -p option above.

#### 5. Stop containers

To stop gfarm-http-gateway, press `Ctrl + C` if it's running in the foreground.  
If you ran it in the background (with `-d`), stop it with:

```bash
docker ps            # find the container ID or name
docker stop <id-or-name>
```


### Option 2: Run Behind NGINX (HTTPS)

Use NGINX as a reverse proxy. This example uses Docker Compose.

#### 1. Fetch gfarm-http-gateway

```bash
git clone https://github.com/oss-tsukuba/gfarm-http-gateway.git
cd gfarm-http-gateway/server
```

#### 2. Prepare Configuration

Build the local image from `server/` first (so `compose.yaml` can be placed in any working directory without depending on a build context):

```bash
make image
# or with Podman:
# make image CONTAINER_TOOL=podman
# or directly:
# docker build -t gfarm-http-gateway:latest .
# podman build -t gfarm-http-gateway:latest .
```

Follow **[Option 1 > 2. Prepare Configuration](#2-prepare-configuration)** for `config/`.

Place the TLS certificate and key files for NGINX (used for HTTPS termination), e.g.:
```bash
nginx/certs/
├── cert.pem   # your server certificate
└── key.pem    # your private key
```

> NOTE: These are different from the **Gfarm CA certificates** in `config/certs/`.
>
> - `config/certs/` → for gfarm-http-gateway to trust Gfarm
> - `nginx/certs/` → for NGINX to serve HTTPS to clients

Copy samples and edit (you can place these files and `compose.yaml` in any directory):
```bash
mkdir -p ./nginx ./redis
cp compose.yaml.sample compose.yaml
cp nginx.conf.sample ./nginx/gfarm.conf
cp redis.conf.sample ./redis/redis.conf
```

Edit `compose.yaml`:
- Set `--forwarded-allow-ips` to the gfarm-http-gateway container command, e.g.:
  - `command: --host 0.0.0.0 --port 8000 --forwarded-allow-ips '<REVERSE_PROXY_IP>'`
- Mount Redis files to Redis container, e.g.:
  - `./redis/redis.conf:/config/redis.conf:ro`
- Mount NGINX files to NGINX container, e.g.:
  - `./nginx/gfarm.conf:/etc/nginx/conf.d/default.conf:ro`
  - `./nginx/certs:/etc/nginx/certs:ro`

> NOTE: `<REVERSE_PROXY_IP>`  
> IP address(es) of all proxies that adds `X-Forwarded-*` headers to the request.
> - Single tier: specify that one IP
> - Multiple tiers: list them comma-separated, e.g., `10.0.0.5,172.22.0.10`
> If gfarm-http-gateway is never reachable directly (e.g., docker network only), you may use `'*'` (ensure gfarm-http-gateway port is not exposed).

Edit `nginx/gfarm.conf`:
- Point TLS to your NGINX certificates, e.g.:
  - `ssl_certificate     /etc/nginx/certs/cert.pem;`
  - `ssl_certificate_key /etc/nginx/certs/key.pem;`

Edit `./redis/redis.conf` as needed (e.g., AOF settings). For detailed options and recommended values, consult the official Redis documentation and adjust settings to your requirements.

#### 3. Launch with Docker Compose

```bash
docker compose up -d
```

#### 4. Stop the Container

```bash
docker compose down
```

### Option 3: Run Under a Subpath

Serve gfarm-http-gateway under a URL prefix (e.g., `/gfarm/`).  
This is useful when you share a domain with other apps behind the same reverse proxy.

#### 1. Set up gfarm-http-gateway

Follow **[Option 1 > 1. Build the Docker Image and 2. Prepare Configuration](#1-build-the-docker-image)**.

(If you're using Docker Compose, instead follow **[Option 2 > 1. Fetch gfarm-http-gateway and 2. Prepare Configuration](#1-fetch-gfarm-http-gateway)**.)

#### 2. Start gfarm-http-gateway with a root path

- **Docker:**

```bash
  docker run --rm \
    -v $(pwd)/config:/config \
    -p 127.0.0.1:8000:8000 \
    gfarm-http-gateway --host 0.0.0.0 --port 8000 --root-path /gfarm
```

- **Docker Compose:** update command

  ```yaml
  services:
    gfarm-http-gateway:
      command: --host 0.0.0.0 --port 8000 --root-path /gfarm
  ```

> NOTE: `--root-path /gfarm` tells Uvicorn/FastAPI that the app lives under `/gfarm`.

If you use NGINX as a reverse proxy, add a `location /gfarm/` block that preserves `/gfarm` when forwarding:
```
...
  location /gfarm/ {
    ...
}
```

#### 3. Stop the container

- **Docker:**
```bash
docker ps            # find the container ID or name
docker stop <id-or-name>
```

- **Docker Compose:**
```bash
docker compose down
```


## HPCI Setup Example (Single Container / Multiple OpenID Connect Providers)

This example targets HPCI Shared Storage using the unified `compose.yaml.sample` and `gfarm-http-gateway-for-HPCI.toml.sample`.
Adjust IPs/hostnames and secrets for your environment.

### 1. Prepare Configuration

Build the local image from `server/` first:

```bash
docker build -t gfarm-http-gateway:latest .
```

Create working copies and download HPCI-specific `gfarm2.conf` and CA certificate (these files and `compose.yaml` can be placed in any directory):

```bash
mkdir -p ./nginx ./redis
cp compose.yaml.sample compose.yaml
cp nginx.conf.sample ./nginx/gfarm.conf
cp redis.conf.sample ./redis/redis.conf
cp gfarm-http-gateway-for-HPCI.toml.sample ./config/gfarm-http-gateway.toml
./download-HPCI-config.sh
```

Place the TLS certificate and key files for NGINX under `nginx/certs/` (`cert.pem`, `key.pem`), or remove `nginx-proxy` from `compose.yaml` if using an existing reverse proxy.

In `./config/gfarm-http-gateway.toml` (see [gfarm-http-gateway-for-HPCI.toml.sample](gfarm-http-gateway-for-HPCI.toml.sample) for the full configuration):

- Uncomment and set `origins` for your host.
- Uncomment and set `[session].secret` (`openssl rand -base64 32 | tr '+/' '-_'`).
- Both HPCI (`metis.hpci.nii.ac.jp`) and HPCI Secondary (`metis-c.hpci.nii.ac.jp`) `[[oidc]]` blocks are enabled by default (comment out `hpci-secondary` if unused).
- When two or more `[[oidc]]` blocks are configured, `/login` shows a provider dropdown (`<select name="provider">`) in configuration-file order, and `/login_oidc?provider=<id>` targets a specific provider (omitting `provider` uses the first entry).
- `GFARM_HTTP_OIDC_*` environment variable overrides apply only to the first `[[oidc]]` entry.

### 2. Launch and Stop with Docker Compose

```bash
docker compose up -d
docker compose down
```


## Update gfarm-http-gateway and Gfarm client with Docker

### Update gfarm-http-gateway

#### Git pull then Docker build

```bash
# Update gfarm-http-gateway repository
git pull

# Rebuild local image
make image
# or with Podman:
# make image CONTAINER_TOOL=podman
# Then recreate containers if using Compose:
# docker compose up -d
```

> NOTE: If you need a clean rebuild ignoring cache, add `--no-cache`:  
> `docker build --no-cache -t gfarm-http-gateway:latest .`

### Update Gfarm client on gfarm-http-gateway

Choose the source from which the Gfarm client in the image will be built:

#### Build with Gfarm source from a release archive

```bash
docker build \
  --build-arg GFARM_VER=2.8.11 \
  -t gfarm-http-gateway:gfarm-2.8.11 .
```

#### Build with Gfarm source from a Git repository

```bash
docker build \
  --build-arg GFARM_SRC_URL='' \
  --build-arg GFARM_SRC_GIT_URL='https://github.com/oss-tsukuba/gfarm.git' \
  --build-arg GFARM_SRC_GIT_BRANCH='2.8' \
  -t gfarm-http-gateway:gfarm-2.8-git .
```

#### Build with Gfarm source from a local tree

```bash
docker build \
  --build-arg GFARM_SRC_LOCAL='./vendor/gfarm' \
  --build-arg GFARM_SRC_URL='' \
  --build-arg GFARM_SRC_GIT_URL='' \
  -t gfarm-http-gateway:gfarm-local .
```

#### Using Docker Compose

```yaml
services:
  gfarm-http-gateway:
    build:
      context: .
      args:
        # Gfarm source from a release archive
        GFARM_VER: "2.8.11"

        # Gfarm source from a Git repository (leave GFARM_SRC_URL empty)
        # GFARM_SRC_URL: ""
        # GFARM_SRC_GIT_URL: "https://github.com/oss-tsukuba/gfarm.git"
        # GFARM_SRC_GIT_BRANCH: "2.8"
        
        # Gfarm source from a local tree (leave GFARM_SRC_URL and GFARM_SRC_GIT_URL empty)
        # GFARM_SRC_LOCAL: ./vendor/gfarm
        # GFARM_SRC_URL: ""
        # GFARM_SRC_GIT_URL: ""
```

### Restart the container

Restart after rebuilding:

```bash
# Docker
docker stop <container_id_or_name>
docker run --rm ...   # run again with your original args

# Docker Compose
docker compose down
docker compose up -d
```

## Manual Installation (example without Docker)

### Requirements

- Gfarm (clients) 2.8.8 or later
- Python 3.12 or later
- venv (python3-venv)
- GNU Make
- Node.js v26 or later
- Redis 7 or later

### Set up the environment

- **Gfarm server environment**
  - Configure SASL XOAUTH2 on the gfarm server.
  - In `$(pkg-config --variable=libdir libsasl2)/sasl2/gfarm.conf`:
    - `mech_list: XOAUTH2`  
  - See also: [http://oss-tsukuba.org/gfarm/share/doc/gfarm/html/en/user/auth-sasl.html](http://oss-tsukuba.org/gfarm/share/doc/gfarm/html/en/user/auth-sasl.html)

- **Gfarm client environment on gfarm-http-gateway**
  - Prepare the Gfarm environment **on the same host where gfarm-http-gateway runs**.
  - Ensure `gf*` commands and a valid `gfarm2.conf` are available.
  - Create and use a dedicated user for gfarm-http-gateway (e.g., `gfhg`), and configure that user's Gfarm configuration file (e.g., `/home/gfhg/.gfarm2rc`).
    - Follow [Option 1 > Prepare Configuration](#2-prepare-configuration) for the Gfarm authentication configuration.

- **gfarm-http-gateway requirements**
  - To install Python and Node.js packages and build the Web UI, run:
    ```bash
    python3 -m venv venv
    venv/bin/pip install -r requirements.txt

    npm --prefix frontend/app/react-app ci
    npm --prefix frontend/app/react-app run build
    ```

  - When using **Pyenv** instead of the system Python:
    - Install and configure Pyenv ([https://github.com/pyenv/pyenv](https://github.com/pyenv/pyenv))
    - Example:
      ```bash
      pyenv install -v 3.12
      cd gfarm-http-gateway
      make clear-venv # this runs `rm -rf ./venv`
      pyenv local 3.12
      ...
      (install Python and Node.js packages)
      ```

- **OpenID Connect provider**
  - Prepare the following values from your IdP (e.g., Keycloak):
    - Client ID and client secret
  - Register the gfarm-http-gateway browser-facing callback URI in the client's **Valid Redirect URIs**. Use the public URL that users enter in their browsers, including the scheme, hostname, port, and any reverse-proxy path prefix. Do not use an internal container hostname unless that is also the browser-facing URL.
  - With the example public base URL `https://gateway.example.org/gfarm`:

    | gfarm-http-gateway setting | Callback URI to register |
    |---|---|
    | `GFARM_HTTP_OIDC_REDIRECT_URI_PAGE=index` (default) | `https://gateway.example.org/gfarm/` |
    | `GFARM_HTTP_OIDC_REDIRECT_URI_PAGE=auth` | `https://gateway.example.org/gfarm/auth` |
    | Non-empty `GFARM_HTTP_OIDC_OVERRIDE_REDIRECT_URI` | The exact URI configured in this variable |

  - The post-logout redirect is separate from the login callback. It returns the browser to the gfarm-http-gateway `/logout` endpoint after the identity provider completes logout; gfarm-http-gateway then clears its local session and returns to the login page. For the example base URL, register `https://gateway.example.org/gfarm/logout` in **Valid Post Logout Redirect URIs**. gfarm-http-gateway adds a changing `state` query parameter to this URI, so register the stable URI path without a query string.
  - In Keycloak, open the target realm, select **Clients**, open the gfarm-http-gateway client, and add the login callback to **Valid Redirect URIs** and the post-logout URI to **Valid Post Logout Redirect URIs**. Save the client settings. Use exact host and path entries in production; avoid broad wildcards such as `*`.
  - Token refresh retries:
    - `oidc_max_attempts` (default `3`, including the initial request) and `oidc_retry_interval` control retries for transient errors (`408`/`429`/`5xx` and network errors).
    - Non-retriable errors such as `invalid_grant` are not retried.
    - Any refresh failure clears the session token so the user re-authenticates.
    - If a token response omits `refresh_token` (in either Redis `database` or `stateless_mode` cookie storage):
      - On refresh, `gfarm-http-gateway` keeps using the previous refresh token.
      - On login, it deletes any stale stored refresh token, uses the issued `access_token` while valid, and clears the session to prompt re-authentication once it expires.
    - When refresh token rotation is enabled (e.g., Keycloak `Revoke Refresh Token`), align `oidc_max_attempts` with the IdP reuse policy (e.g., `Refresh Token Max Reuse`).

### Prepare Configuration

See **Configuration variables** above.

### Start Redis

#### Replace the system default config
- Ubuntu/Debian:

  ```bash
  sudo apt-get update
  sudo apt-get install -y redis-server
  sudo cp ./redis/redis.conf /etc/redis/redis.conf
  sudo chown root:root /etc/redis/redis.conf
  sudo chmod 644 /etc/redis/redis.conf
  sudo systemctl restart redis-server
  ```

- RHEL family:

  ```bash
  sudo dnf install -y redis
  sudo mkdir -p /etc/redis
  sudo cp ./redis/redis.conf /etc/redis/redis.conf
  sudo chown root:root /etc/redis/redis.conf
  sudo chmod 644 /etc/redis/redis.conf
  sudo systemctl enable --now redis
  ```

### Start gfarm-http-gateway

#### Localhost only (127.0.0.1)

```bash
./bin/gfarm-http-gateway.sh --port 8000
```

- Accessible only from `localhost`.
- For production, run behind a reverse proxy (e.g., NGINX) with HTTPS.

> NOTE: `gfarm-http-gateway.sh` is a wrapper around **Uvicorn** to launch the FastAPI app (`gfarm_http_gateway:app`).  
> This script:  
> - Loads common paths from `gfarm-http-gateway-common.sh` (virtual environment, Uvicorn binary, app entrypoint).
> - Checks if gf* commands exist.
> - Changes to the project root directory.
> - Runs Uvicorn with `--proxy-headers` and forwards any extra arguments.

> **Security requirements for `tmpdir` (`GFARM_HTTP_TMPDIR`):**
> - The path must contain `tmp` or `temp` (case-insensitive) as a delimited component/token (e.g. `gfarm-http-gateway-tmp`, `/var/tmp/gw`; substrings like `dir-tempura` are rejected).
> - The directory must be owned by the user running the server (including when running tests) and have mode `0700`.
> - If it does not exist, the server creates it with mode `0700`; if it exists with a different owner or permissions other than `0700`, startup fails.
> - Do not point `tmpdir` / `GFARM_HTTP_TMPDIR` to a shared directory (such as `/tmp`) or a directory owned by another user; only the application subdirectories (`tokens` and `tartmp`) are cleaned up by the Python server at startup.

#### Accessible from any host (0.0.0.0)

Expose gfarm-http-gateway to all network interfaces:

```bash
./bin/gfarm-http-gateway.sh --host 0.0.0.0 --port 8000
```

- Useful for quick experiments or testing across machines.
- **Prohibited in production** (unencrypted HTTP access to everyone).

#### Developer mode

Run gfarm-http-gateway with developer settings:

```bash
make test             # run automated tests
./bin/gfarm-http-gateway-dev.sh --port 8000
```

- Debug logging, auto-reload, binds `0.0.0.0:8000`.
- Intended for development only.

> NOTE: `gfarm-http-gateway-dev.sh` is a wrapper around **Uvicorn** to launch the FastAPI app (`gfarm_http_gateway:app`) in **developer mode**.  
> This script:  
> - Loads common paths from `gfarm-http-gateway-common.sh` (virtual environment, Uvicorn binary, app entrypoint).
> - Runs with `--reload` enabled for automatic code reloading.
> - Sets log level to **debug** for detailed output.
> - Binds to all interfaces (`--host 0.0.0.0`).
> - Uses `--proxy-headers` and forwards any extra arguments.

### Reverse Proxy (required for production)

Run gfarm-http-gateway behind a reverse proxy with HTTPS termination.  
The configuration examples below are also used directly by the docker/dist integration tests.

1. Install NGINX
   - RHEL family:
     ```bash
     sudo dnf install nginx
     ```

   - Ubuntu/Debian:
     ```bash
     sudo apt-get install nginx
     sudo rm -f /etc/nginx/sites-enabled/default
     ```

2. Prepare Configuration

   - Create `/etc/nginx/conf.d/gfarm.conf`
   - Copy [`nginx.conf.sample`](./nginx.conf.sample) for a standalone or front proxy.
     Set `server_name`, the certificate paths, and the `proxy_pass` address for your deployment.
   - If serving under a path prefix, see **[Option 3: Run Under a Subpath](#option-3-run-under-a-subpath)** for configuration.

3. Restart NGINX

   ```bash
   sudo systemctl restart nginx
   ```

4. Restart gfarm-http-gateway

   - Restart gfarm-http-gateway with the `--forwarded-allow-ips` option:
     ```
     ./bin/gfarm-http-gateway.sh --host 0.0.0.0 --forwarded-allow-ips '<REVERSE_PROXY_IP>'
     ```

   > See [Quick Start > Option 2 > 2. Prepare Configuration](#2-prepare-configuration-1)
   > for the `<REVERSE_PROXY_IP>` setting.

#### Apache HTTP Server (alternative to NGINX)

An example Apache HTTP Server configuration is provided in [`apache.conf.sample`](./apache.conf.sample).

1. Enable required Apache modules:
   - Ubuntu/Debian:
     ```bash
     sudo a2enmod proxy proxy_http proxy_wstunnel headers ssl reqtimeout env
     ```
   - RHEL family: ensure `mod_proxy`, `mod_proxy_http`, `mod_proxy_wstunnel`, `mod_headers`, `mod_ssl`, `mod_reqtimeout`, and `mod_env` are loaded.

2. Prepare Configuration:
   - Copy [`apache.conf.sample`](./apache.conf.sample) (e.g., to `/etc/apache2/sites-available/gfarm.conf` or `/etc/httpd/conf.d/gfarm.conf`) and adjust `ServerName`, TLS certificate paths, and `ProxyPass` backend.
   - Use this sample for a standalone or front proxy. For a chain, use the mid-proxy sample listed below for each intermediate hop.
   - For subpath deployment (`--root-path /gfarm`), use the commented `/gfarm` `ProxyPass` / `ProxyPassReverse` directives.

3. On Ubuntu/Debian, enable the site if you saved the configuration to
   `/etc/apache2/sites-available/gfarm.conf`.

   ```bash
   sudo a2ensite gfarm
   ```

4. Restart Apache and `gfarm-http-gateway`.

#### First vs. intermediate reverse proxy (`X-Forwarded-For`)

| Role | NGINX sample | Apache HTTP Server sample |
| :--- | :--- | :--- |
| Standalone or front proxy | [`nginx.conf.sample`](./nginx.conf.sample) | [`apache.conf.sample`](./apache.conf.sample) |
| Intermediate proxy | [`nginx-mid.conf.sample`](./nginx-mid.conf.sample) | [`apache-mid.conf.sample`](./apache-mid.conf.sample) |

Point the front proxy at gfarm-http-gateway for a standalone deployment or at
the intermediate proxy for a chained deployment. The front examples use
`gfarm-proxy-upstream:8000` as the sample upstream address. For Apache, update
both `ProxyPass` and `ProxyPassReverse`. Point the intermediate proxy at
gfarm-http-gateway and restrict access to its HTTP listener to the front proxy.
The Apache mid example requires an Apache `Listen` directive for its port
(`8000` in the sample).

| Role | NGINX | Apache | Behavior |
| :--- | :--- | :--- | :--- |
| **First proxy** (internet-facing) | `proxy_set_header X-Forwarded-For $remote_addr;` | `ProxyAddHeaders Off` + `RequestHeader set X-Forwarded-For "%{REMOTE_ADDR}s"` | Overwrites client-supplied `X-Forwarded-*` headers so spoofed IPs are rejected |
| **Intermediate proxy** (behind another proxy) | `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` | `ProxyAddHeaders On` (+ conditional `X-Forwarded-Proto` / `X-Real-IP`) | Preserves the upstream `X-Forwarded-For` chain and appends the direct peer IP |

Configure `--forwarded-allow-ips` with the addresses of every trusted proxy
in the chain. For `front -> mid -> gfarm-http-gateway`, include both `front`
and `mid` so the `AUDIT` log records the original client IP. You can use a
CIDR range if it is dedicated to trusted proxies.

### Systemd

You can run gfarm-http-gateway as a **systemd service** for automatic startup and easier management.

1. Copy the source tree to a suitable location (e.g., `/opt`):

   ```bash
   cp -r gfarm-http-gateway/server /opt/gfarm-http-gateway
   ```

2. Copy the provided example service file:

   ```bash
   sudo cp gfarm-http.service /etc/systemd/system/
   ```

3. Edit `/etc/systemd/system/gfarm-http.service` to match your environment.

4. Reload systemd so it recognizes the new service:

   ```bash
   sudo systemctl daemon-reload
   ```

5. Enable the service to start automatically on boot:

   ```bash
   sudo systemctl enable gfarm-http
   ```

6. Start the service now:

   ```bash
   sudo systemctl start gfarm-http
   ```

7. Check the status and logs:

   ```bash
   sudo systemctl status gfarm-http
   ```


## Custom File Icons

gfarm-http-gateway reads `file_icons.json` to decide which icon to display for each file type.

- **How to set this file**:  
  - **Docker**: mount your `file_icons.json` into the container at `/config/file_icons.json`.
  - **Manual installation**: edit or replace `frontend/app/react-app/dist/assets/file_icons.json` after `npm --prefix frontend/app/react-app run build`.

- **Default file in the source tree**:
  - `frontend/app/react-app/public/assets/file_icons.json`

### Structure

- **category**: maps file extensions to categories
  - Example: `"image": ["jpg", "jpeg", "png", "gif"]`
  - Extensions should be lowercase and written without the dot.
- **icons**: maps categories to CSS classes for the icon to display
  - Example: `"image": "bi bi-file-earmark-image"`
- **css**: the URL of the stylesheet required to load the icons
  - Example: `"https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css"`

### Display Rules

- **Folders** always use the icon defined in `icons.folder`.
- **Symlinks** (if present) use the icon defined in `icons.symlink`.
- **Files** are matched by extension against the categories in `category`.
   - If a match is found, the corresponding icon from `icons[category]` is used.
   - If no match is found, the `icons.default` class is used.

### Example

```json
{
  "category": {
    "image": ["jpg", "jpeg", "png", "gif", "svg"],
    "video": ["mp4", "mov", "avi", "mkv"],
    "audio": ["mp3", "wav", "flac"],
    "document": ["doc", "docx", "txt"],
    "pdf": ["pdf"],
    "archive": ["zip", "rar", "tar", "gz"],
    "code": ["js", "ts", "py", "html", "css", "c", "cpp"]
  },
  "icons": {
    "folder": "bi bi-folder-fill",
    "symlink": "bi bi-link-45deg",
    "image": "bi bi-file-earmark-image",
    "video": "bi bi-file-earmark-play",
    "audio": "bi bi-file-earmark-music",
    "document": "bi bi-file-earmark-text",
    "pdf": "bi bi-file-earmark-pdf",
    "archive": "bi bi-file-earmark-zip",
    "code": "bi bi-file-earmark-code",
    "default": "bi bi-file-earmark"
  },
  "css": "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css"
}
```

## UI Customization (`[ui]`)

Configure UI text, template directory, and images under `[ui]` in
`gfarm-http-gateway.toml` or via `GFARM_HTTP_UI_*` environment variables.
Changes apply at runtime without rebuilding the frontend.

| TOML key | Environment variable | Default | Route | Purpose |
| --- | --- | --- | --- | --- |
| `name` | `GFARM_HTTP_UI_NAME` | `"Gfarm-Http-Gateway"` | — | Tab title and manifest `name` |
| `short_name` | `GFARM_HTTP_UI_SHORT_NAME` | `"Gfarm web"` | — | Manifest `short_name` |
| `description` | `GFARM_HTTP_UI_DESCRIPTION` | `"Gfarm HTTP Gateway"` | — | Meta and manifest `description` |
| `login_title` | `GFARM_HTTP_UI_LOGIN_TITLE` | `"Gfarm file system"` | — | Login heading and title prefix |
| `logo_file` / `logo_url` | `GFARM_HTTP_UI_LOGO_FILE` / `GFARM_HTTP_UI_LOGO_URL` | bundled SVG | `/assets/ui/logo` | Breadcrumb logo and fallback |
| `login_logo_file` / `login_logo_url` | `GFARM_HTTP_UI_LOGIN_LOGO_FILE` / `GFARM_HTTP_UI_LOGIN_LOGO_URL` | `logo_*` | `/assets/ui/login-logo` | Login screen logo |
| `favicon_file` / `favicon_url` | `GFARM_HTTP_UI_FAVICON_FILE` / `GFARM_HTTP_UI_FAVICON_URL` | `favicon.ico` | `/assets/ui/favicon` | Browser tab favicon |
| `apple_touch_icon_file` / `apple_touch_icon_url` | `GFARM_HTTP_UI_APPLE_TOUCH_ICON_FILE` / `GFARM_HTTP_UI_APPLE_TOUCH_ICON_URL` | `logo192.png` | `/assets/ui/apple-touch-icon` | iOS home screen icon |
| `manifest_icon_file` / `manifest_icon_url` | `GFARM_HTTP_UI_MANIFEST_ICON_FILE` / `GFARM_HTTP_UI_MANIFEST_ICON_URL` | `logo_*` | `/assets/ui/manifest-icon` | PWA manifest icon |
| `templates_dir` | `GFARM_HTTP_UI_TEMPLATES_DIR` | `""` | — | Custom Jinja2 template dir |

Image customization rules:
- `*_file`: Serves a local file from the gateway at the `Route` above.
  - Default: Serves the bundled asset at the same route when unset.
  - Reverse proxy: May serve a static file directly at that route.
- `*_url`: Emits an external or proxy URL directly in HTML and `manifest.json`.
  - Precedence: Overrides `*_file` when set.

Recommended image formats and sizes:
- `apple_touch_icon_*`: PNG, 180x180 px, opaque background recommended (iOS applies a rounded mask; SVG is not supported).
- `manifest_icon_*`: PNG, 192x192 px or 512x512 px (used for PWA install prompts).
- `favicon_*`: ICO, PNG, or SVG (square recommended).
- `logo_*` / `login_logo_*`: SVG or PNG (breadcrumb logo is rendered at roughly 30x30 px).

## Custom Login Page

The login page uses Jinja2 template `templates/login.html`.
Built-in partials hold the form (`login_form.html`) and script (`login_script.html`).
Base customizations on `server/templates/login.html`.

- Configuration:
  - Config file / env: Set `[ui].templates_dir` (`GFARM_HTTP_UI_TEMPLATES_DIR`).
  - Non-Docker / external dir: Place `login.html` in `templates_dir`.
  - Docker default: Mount your file into the container at `/config/templates/login.html`.
    - `entrypoint.sh` sets `GFARM_HTTP_UI_TEMPLATES_DIR=/config/templates` when unset.
  - Fallback: Unspecified partials load from built-in `templates/`.
  - Manual installation: Edit `templates/login.html` or set `templates_dir`.
- Overriding partial templates:
  - Scope: `login_form.html` and `login_script.html` in `templates_dir` override built-ins.
  - Recommendation: Avoid overriding them for normal layout changes.
  - Maintenance: They contain CSRF, `tojson` escaping, OIDC switching, and username logic.
- Template variables from `[ui]`:
  - `app_name`: Application name.
  - `app_short_name`: Short name for PWA manifest.
  - `app_description`: Application description.
  - `login_title`: Login heading text.
  - `login_logo_url`: Resolved login logo URL.
  - `favicon_url`: Resolved favicon URL.
  - `apple_touch_icon_url`: Resolved Apple touch icon URL.

### OIDC Login Button

If you override the login page, make sure the login button redirects to the OIDC endpoint, e.g.:
```html
<button onclick="location.href='./login_oidc'">
  Login with OpenID provider
</button>
```

Without this redirect, OIDC login will not start.

### SASL/PLAIN (Username/Password) Login Form

To support Gfarm SASL/PLAIN authentication (only available if it is enabled on the Gfarm server), provide a form that posts to `./login_passwd` with fields named `username` and `password`, e.g.:

```html
<form action="./login_passwd" method="post">
  <input type="text" name="username" placeholder="Username" required />
  <input type="password" name="password" placeholder="Password" required />
  <button type="submit">Login with Username/Password</button>
</form>
```

Both OIDC and SASL forms can coexist on the same login page.

### Error Notice

gfarm-http-gateway passes error messages to the login template as the Jinja2 variable `{{ error }}`.  
You can display this message anywhere in your custom template, e.g.:

```html
<div class="alert alert-danger">
  {{ error }}
</div>
```

## Logging

### Change log level
  Use the `--log-level` option when starting gfarm-http-gateway:

  ```bash
  ./bin/gfarm-http-gateway.sh --log-level info
  ```

  Available levels: `critical`, `error`, `warning`, `info`, `debug`, `trace`

  - See `venv/bin/uvicorn --help`
  - See: [https://www.uvicorn.org/settings/#logging](https://www.uvicorn.org/settings/#logging)

### Change log format
  Set the `LOGURU_FORMAT` environment variable before starting gfarm-http-gateway.

  ```bash
  LOGURU_FORMAT="<level>{level}</level>: <level>{message}</level>" ./bin/gfarm-http-gateway.sh
  ```

  - Cannot be specified in the configuration file.
  - Defaults are defined in [loguru/\_defaults.py](https://github.com/Delgan/loguru/blob/master/loguru/_defaults.py).

### Audit logs and statistics

`gfarm-http-gateway` emits per-request structured audit logs (`INFO` level) via `AuditMiddleware` (excluding `/static` and `/assets` prefixes):

```text
AUDIT req_id=<id> client=<ip> user=<user> auth_type=<type> method=<method> route=<route> status=<code|500> duration_ms=<ms> [error=<exc_type>]
```

- `req_id`: 8-character per-request correlation ID.
- `client`: Client IP address (reflecting `--forwarded-allow-ips`).
- `user` / `auth_type`: Authenticated username and auth type (`-` when unauthenticated).
- `route`: Matched route template (e.g. `/dir/{path:path}`), or `UNMATCHED` when no route matches.
- `duration_ms`: Elapsed time from request start until full response transmission (including streaming responses).
- Sensitive headers (`Authorization`, `Cookie`, `X-CSRF-Token`) and query parameter values are never logged.

On server shutdown, if any audited requests were handled, an aggregated per-route summary is logged at `INFO` level:

```text
AUDIT_STATS routes=<n> | <METHOD> <route>: count=<total> errors=<4xx_or_5xx> avg_ms=<ms> p95_ms=<ms> max_ms=<ms> | ...
```

To enable or disable Uvicorn HTTP access logs (`uvicorn.access`) and `AuditMiddleware` logs (`AUDIT` / `AUDIT_STATS`), set `[logging].access_log` (default: `false`) and `[logging].audit_log` (default: `true`) in `gfarm-http-gateway.toml` (or `GFARM_HTTP_ACCESS_LOG` / `GFARM_HTTP_AUDIT_LOG` in the environment). `uvicorn.access` is disabled by default and is usually unnecessary when a reverse proxy (such as NGINX) already records HTTP access logs. Neither setting affects Gfarm command operation logs (`user=..., cmd=..., args=...`).


## API Documentation

gfarm-http-gateway provides interactive API documentation via **Swagger UI**, auto-generated by FastAPI.

- Open in a browser at:

  ```
  http://<hostname>:<port>/docs
  ```


## Development

For development and testing in the Gfarm `docker/dist` environment, see `docker/dist/http-gateway/README.md` in the separate Gfarm repository. This path is available when `gfarm-http-gateway` is cloned under the Gfarm source checkout.

### Run tests

These tests do not access a real Gfarm service, so they can run outside the `docker/dist` environment.

Set up the environment in `server/` before running them:

- `make setup-latest` - create the Python virtual environment, install Python dependencies, and run `npm ci` plus the frontend build. Activate Node.js 26 first; this target does not install Node.js or system packages.
- `make setup-latest-with-sys-packages` - install system packages and Node.js 26 through nvm, then set up Python and the frontend. Activate Node.js 26 with `nvm use 26` before running tests or lint in a later shell.
- `make setup-dev` - install Python test and lint tools (`requirements-dev.txt`) into the virtual environment.
- `make setup-playwright` - install Chromium and its system dependencies for the Playwright tests.
- `make lint` - run Python ruff/mypy, React source ESLint, and ESLint/Prettier checks for JavaScript test files and Playwright configuration.

- `make test-all` - run all available tests (server + client).
  -  Requires the client to be built first (`cd ../client && make`).
- `make test` - run the following tests:
  - `make test-unit` - run API unit tests with pytest and display coverage.
  - `make test-coverage` - run API unit tests and display uncovered lines.
  - `make lint-python` (`make test-ruff`, `make test-mypy`) - run style and strict type checks with ruff and mypy.
  - `make test-unit-webui-chromium` - run the API-mocked Web UI Playwright tests in Chromium.
  - `make test-unit-webui-all` - run the API-mocked Web UI Playwright tests in all configured browsers.

#### View the Playwright HTML report

After running the tests, start the report server from the `server` directory:

```bash
npx --prefix frontend/app/react-app playwright show-report \
    frontend/app/react-app/playwright-report \
    --host 0.0.0.0 \
    --port 9323
```

When c2 is accessible through Squid, open <http://c2:9323/> in a browser. Stop
the temporary report server with `Ctrl+C` after viewing the report.

### Real-Gfarm E2E test with docker/dist

The docker/dist E2E suite is not part of `make test` above. Its purpose, commands, and case selection are documented in the repository root README under **Test against a real Gfarm**. Follow the Gfarm repository's `docker/dist/http-gateway/README.md` to prepare the services.

### To pin Python package versions

> **Note:** As a general rule, keep the implementation aligned with the latest stable and compatible library versions; do not use freezing to avoid necessary updates. If an update must be deferred, record the compatibility reason and a plan to resume updating.

Install the runtime dependencies defined in `requirements-latest.txt`, then
record the versions actually used in `requirements.txt`. Development and
test tools (`pytest`, `ruff`, `mypy`, etc.) are managed separately in
`requirements-dev.txt`.

- Edit `requirements-latest.txt` (or `requirements-dev.txt` for dev/test tools)
  - Ex.: `uvicorn>=0.34`
- DO NOT edit `requirements.txt`
- `make setup-latest` (and `make setup-dev` for running tests/lint)

### To update requirements.txt for latest

GitHub Actions freezes the latest Python packages once, runs the unit and
docker/dist integration test jobs against that frozen set, then updates
`requirements.txt` when it differs from the committed file. The update runs only
for push events and only after both test jobs succeed.
However, the recommended procedure is to update and test the file locally before
pushing:

```
make setup-latest-freeze
make setup-dev
make test
git diff -- requirements.txt
git add requirements.txt
git commit -m "build(python): update frozen requirements"
git push
```

> **Note:** `make setup-latest-freeze` recreates `venv` cleanly from `requirements-latest.txt` (running `clear-venv` and `setup-latest`) so development tools from `requirements-dev.txt` are not included in `requirements.txt`. Run `make setup-dev` afterwards before running `make test` or `make lint`.

When the locally generated `requirements.txt` is pushed with the changes, the
GitHub Actions update step should find no further changes to commit.

### To update React app dependencies

For semver-compatible Patch/Minor updates from `server/`, update `package-lock.json` and then run the verification checks (install Playwright browsers once with `make setup-playwright-all` if not installed):

```bash
make update-package-lock
make lint
make test-unit-webui-all
```

GitHub Actions runs `make update-package-lock` first, verifies all Web UI and E2E tests against the updated `package-lock.json`, and commits it automatically when all checks pass. For Major version zero (`0.x`) or Major updates (which `npm update` does not apply automatically), update packages separately after reviewing compatibility, then run `lint`, `build`, and `test-unit-webui-all` in the c2 environment with Node.js 26.

#### Update npm packages

Keep each version group in a separate change. When real-Gfarm verification is
needed, run the docker/dist E2E check below after local checks and before
committing that group.

##### Preview updates with npm-check-updates

To preview available updates, run
[npm-check-updates](https://github.com/raineorshine/npm-check-updates):

```bash
npx npm-check-updates
```

The preview command is optional; `-u` can be run without it. Preview first when
you want to inspect candidate versions before changing `package.json`.

##### Update Patch and Minor dependencies together

Use `--target minor` to select Patch and Minor updates while excluding regular
Major updates. This option also includes Minor updates to `0.x` packages, so
reject every package listed in the `Major version zero` group:

```bash
npx npm-check-updates --target minor --reject "<major-version-zero-package-names>"
```

Review the preview to confirm that it contains the intended Patch and Minor
updates only. Replace the quoted placeholder with space-separated package names
from the current `Major version zero` group. Comma-separated names are also
accepted. If there are no such packages, omit `--reject` and its value. Then
apply the same selection and install the updated dependencies:

```bash
npx npm-check-updates --target minor --reject "<major-version-zero-package-names>" -u
npm install
```

By default, npm-check-updates proposes the latest stable version for each direct
dependency in `package.json` and ignores pre-release versions. The `-u` option
writes the selected version ranges to `package.json` and preserves their range
style. `npm install` resolves the dependency tree and updates
`package-lock.json`, including transitive dependencies where allowed by their
version ranges. Do not edit the lockfile by hand.

Then verify the lockfile with a clean install, lint, and build:

```bash
npm ci
npm run lint
npm run build
```

If the update changes `@playwright/test`, install its matching Chromium browser
after `npm ci` and before running the Playwright test. From the
`gfarm-http-gateway` repository root on c2, run:

```bash
make -C server setup-playwright
```

Then run the Chromium test from `frontend/app/react-app/`:

```bash
npm run test:unit-webui:chromium
```

After the Patch and Minor update group passes, commit it separately.

##### Update Major version zero dependencies separately

Next, update only the packages in the `Major version zero` group. Replace the
quoted placeholder with space-separated package names from the current group.
Comma-separated names are also accepted. Skip this stage if the group is empty.

```bash
npx npm-check-updates --filter "<major-version-zero-package-names>" --target minor
```

Review the preview, then apply the update. The `--target minor` option keeps a
`0.x` dependency below `1.0.0` for this step.

```bash
npx npm-check-updates --filter "<major-version-zero-package-names>" --target minor -u
npm install
```

Run the same checks above and commit this update separately. Review its release
notes because a `0.x` minor update may change behavior or APIs.

##### Update regular Major dependencies last

After the Major version zero group passes and is committed, review the regular
Major candidates. Check their release notes and compatibility, then select only
the package names in the `Major` group. Replace the quoted placeholder with
space-separated names. Comma-separated names are also accepted. Skip this stage
if the group is empty.

```bash
npx npm-check-updates --filter "<major-package-names>"
```

Review the preview, then apply these updates:

```bash
npx npm-check-updates --filter "<major-package-names>" -u
npm install
```

Run the same checks above and commit these updates separately.

##### Verify an update with docker/dist real-Gfarm E2E

Run after the local checks and before committing an update group when real-Gfarm
verification is needed. The docker/dist Gfarm, Keycloak, and JWT Server
environment must already be initialized. On the Docker host, from the Gfarm
checkout root:

```bash
cd docker/dist/http-gateway
make up
GFARM_HTTP_TEST_PASSWORD='<docker-dist-test-user-password>' make test-e2e
```

Notes:

- Build: `make test-e2e` uses the running gfarm-http-gateway image. Run `make up`
  first to rebuild the image and React production bundle; `make down` is not
  required.
- Dependency cache: Changes to `package.json` or `package-lock.json` create a
  new Playwright dependency cache and run `npm ci`. Run `make clean-test-cache`
  only to remove old cache entries.
- Playwright version: Keep `@playwright/test` in
  `./server/frontend/app/react-app/package.json` and the image tag in
  `./server/e2e-test/playwright-docker-image.txt` at the same version. Both
  paths are relative to the `gfarm-http-gateway` repository root. The image
  provides the browser binaries; mismatched versions can prevent Playwright
  from finding them. See the
  [Playwright Docker documentation](https://playwright.dev/docs/docker).

##### Review dependency changes

Review both `package.json` and `package-lock.json` in the diff:

```bash
git diff -- package.json package-lock.json
```

Compare the lint output with the baseline. If a check fails, keep the failing
test and its output, then isolate the cause on a separate working branch by
restoring candidate dependencies to their previous versions, regenerating the
lockfile with `npm install`, and rerunning the failing check. Narrow the
candidates in groups; include transitive changes shown in the lockfile. If
identifying each dependency's effect is more important than doing one batch,
update compatible dependency groups in separate reviewable changes instead.

For available commands and test setup, see the [React app README](./frontend/app/react-app/README.md).

### GitHub Actions

- See: `../.github/workflows/`
- The `prepare-requirements` job runs `make setup-latest-freeze`, then uploads the frozen `requirements.txt` as the `frozen-requirements` artifact.
- The `unit-test` job waits for `prepare-requirements`, then installs the frozen `requirements.txt` with `make setup` instead of resolving the latest versions again.
- The `docker-dist-integration` job waits for `prepare-requirements` and downloads the frozen `requirements.txt` into the gfarm-http-gateway build context. The gfarm-http-gateway image installs it; the job itself does not install Python or Node.js.
- The requirements update job waits for `prepare-requirements`, `unit-test`, and `docker-dist-integration` to succeed, then commits and pushes only `server/requirements.txt` when it has changed.
- Pull request events do not commit or push the generated requirements file.
- The bot commit message contains `[skip ci]`, so the push it makes does not start another run. See [Skipping workflow runs](https://docs.github.com/ja/actions/how-tos/manage-workflow-runs/skip-workflow-runs).
- Because the skipped run leaves its checks pending, a pull request whose head is this bot commit cannot merge until a new commit is pushed to the branch.
- If the push is rejected because the branch moved after the tests started, the job fails with an error annotation. Nothing is retried; the newer push runs its own tests and update job.
- If `requirements.txt` was updated and pushed locally first, the Actions update step should make no additional change.
- `requirements.txt` may be updated, committed, and pushed automatically on GitHub, so `git pull` on your working directory may be required after `git push`.
