# Build the http-gw images used by the docker/dist real-Gfarm E2E tests.

group "http-gw" {
  targets = ["http-gw-python-ver-min", "http-gw-python-ver-max", "http-gw-systemd"]
}

variable "GFARM_HTTP_PYTHON_VER_MAX" {}

variable "GFARM_HTTP_PYTHON_VER_MIN" {}

target "http-gw-python-ver-max" {
  context = "gfarm-http-gateway/server"
  tags    = ["gfarm-http-gateway-docker-dist:python${GFARM_HTTP_PYTHON_VER_MAX}"]
  args = {
    PYTHON_VERSION = GFARM_HTTP_PYTHON_VER_MAX
  }
}

target "http-gw-python-ver-min" {
  context = "gfarm-http-gateway/server"
  tags    = ["gfarm-http-gateway-docker-dist:python${GFARM_HTTP_PYTHON_VER_MIN}"]
  args = {
    PYTHON_VERSION = GFARM_HTTP_PYTHON_VER_MIN
  }
}

target "http-gw-systemd" {
  context    = "gfarm-http-gateway/server"
  dockerfile = "e2e-test/docker-dist/Dockerfile.systemd"
  tags       = ["gfarm-http-gateway-docker-dist:systemd"]
  contexts = {
    "gfarm-http-gateway-docker-dist:python${GFARM_HTTP_PYTHON_VER_MAX}" = "target:http-gw-python-ver-max"
  }
  args = {
    PYTHON_VERSION = GFARM_HTTP_PYTHON_VER_MAX
  }
}
