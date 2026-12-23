# syntax=docker/dockerfile:1
# ALedger — Docker image.
# Build:  docker build -t aledger:latest .
# Run:    docker run --rm -p 127.0.0.1:8080:8080 \
#           -v "$ALEDGER_DATA":/data -e ALEDGER_DATA=/data aledger:latest
# Ollama: host Ollama is reached via host.docker.internal:11434
#         (set ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434).
#         Or run Ollama as a second service in docker-compose.yml.
#
# NETWORK: the default build needs NO network beyond pulling the
# python:3.12-slim base image (which already ships python3 +
# ca-certificates). No apt, no pip/PyPI: both failed on David's
# workstation (PyPI unreachable from the build container, then
# apt-get update ran ~360s and still could not locate hledger /
# python3-yaml — apt sources/mirror unreachable or incomplete in
# that build environment, not a Dockerfile syntax issue). The app
# is stdlib-only (core.yamlmini replaces PyYAML) and runs from its
# source tree via PYTHONPATH, same as bin/aledger.
#
# OPT-IN EXTRAS (only where apt actually works):
#   docker build --build-arg INSTALL_EXTRAS=1 -t aledger:latest .
#   bin/refresh.sh --with-hledger        # same, via refresh.sh
#   ALEDGER_INSTALL_EXTRAS=1 docker compose up --build
# installs hledger (optional; built-in parser/reports/check are
# the core, MCP hledger_query degrades to a coded error without
# it) + python3-yaml (full-YAML fallback for out-of-subset files).
#
# If apt cannot reach its mirrors in your build environment, the
# usual Docker fixes, in order:
#   docker build --network=host --build-arg INSTALL_EXTRAS=1 .
#       Build on the host network (host DNS/proxy/VPN apply).
#   docker build --build-arg INSTALL_EXTRAS=1 \
#     --build-arg HTTP_PROXY=http://proxy:3128 \
#     --build-arg HTTPS_PROXY=http://proxy:3128 \
#     --build-arg NO_PROXY=localhost,127.0.0.1 .
#       Behind a corporate proxy. (Predefined proxy build args are
#       passed to RUN steps as environment; apt honours them.)
#   Daemon DNS: /etc/docker/daemon.json {"dns": ["1.1.1.1"]} then
#       restart docker — fixes builds that cannot resolve mirrors.
#   Check the base image's apt sources:
#       docker run --rm python:3.12-slim cat /etc/apt/sources.list.d/debian.sources
#       docker run --rm python:3.12-slim apt-get update
#     If that fails too, it is the environment, not this file —
#     and the default build above still works with zero network.
FROM python:3.12-slim

ARG INSTALL_EXTRAS=0
# Predefined proxy args: declared so they reach the apt RUN below
# as environment. Empty by default; never baked into image ENV.
ARG HTTP_PROXY=
ARG HTTPS_PROXY=
ARG NO_PROXY=
ARG http_proxy=
ARG https_proxy=
ARG no_proxy=
# Opt-in only (INSTALL_EXTRAS=1): skipped entirely by default, so
# the default build cannot fail on apt. python3-yaml lands in
# /usr/lib/python3/dist-packages, which /usr/local Python does not
# search — link the pure-Python yaml package into site-packages.
RUN if [ "$INSTALL_EXTRAS" = "1" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends \
           hledger ca-certificates python3-yaml \
      && rm -rf /var/lib/apt/lists/* \
      && python3 -c "import os, site; os.symlink('/usr/lib/python3/dist-packages/yaml', site.getsitepackages()[0] + '/yaml')"; \
    else \
      echo "INSTALL_EXTRAS=0: skipping apt (network-free build)"; \
    fi

WORKDIR /app
# Only the new package: legacy lib/hl is never shipped in the image.
COPY lib/aledger/ ./lib/aledger/
# share/vim runtime for the Files editor / `aledger edit`.
COPY share/ ./share/
COPY data-example/ ./data-example/
COPY docker/entrypoint.sh ./entrypoint.sh

ENV PYTHONPATH=/app/lib
# Prove the app imports with NO yaml package and round-trips its
# config YAML through core.yamlmini — a failure here names this
# step instead of surfacing as a runtime crash.
RUN python3 -c "import aledger.cli; from aledger.core import yamlmini; assert yamlmini.load(yamlmini.dump({'web': {'port': 8080}})) == {'web': {'port': 8080}}; print('import ok: aledger (stdlib only)')"
RUN python3 -m compileall -q lib/aledger
# Console entry point (replaces the pip-installed `aledger` script).
RUN printf '%s\n' '#!/bin/sh' 'exec python3 -m aledger.cli "$@"' \
      > /usr/local/bin/aledger \
 && chmod +x /usr/local/bin/aledger
RUN id aledger >/dev/null 2>&1 \
 || useradd --create-home --uid 1000 aledger \
 || useradd --create-home aledger
RUN chmod +x ./entrypoint.sh
# No USER here on purpose: entrypoint.sh runs as root, fixes /data
# ownership to ALEDGER_UID/ALEDGER_GID, then drops to `aledger`.
# (A bare `USER aledger` cannot chown a host-owned /data volume —
# that was the /data/config PermissionError crash on first boot.)
ENTRYPOINT ["/app/entrypoint.sh"]
ENV ALEDGER_DATA=/data
# Bind all interfaces INSIDE the container: Docker port-mapping forwards
# to the container's eth0, not its loopback, so the 127.0.0.1 default
# resets proxied connections (curl (56) Recv failure). Host exposure is
# still limited by the -p mapping (127.0.0.1:8080:8080 in compose).
ENV ALEDGER_IN_DOCKER=1
ENV ALEDGER_WEB_HOST=0.0.0.0
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health?organization=organization-1', timeout=3)" || exit 1
CMD ["aledger", "web"]
