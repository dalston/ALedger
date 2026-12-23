# syntax=docker/dockerfile:1
# ALedger — Docker image.
# Build:  docker build -t aledger:latest .
# Run:    docker run --rm -p 127.0.0.1:8080:8080 \
#           -v "$ALEDGER_DATA":/data -e ALEDGER_DATA=/data aledger:latest
# Ollama: host Ollama is reached via host.docker.internal:11434
#         (set ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434).
#         Or run Ollama as a second service in docker-compose.yml.
#
# BASE IMAGE DECISION (Dec 22, 2026): keep Debian python:3.12-slim,
# do NOT switch to openSUSE Tumbleweed. David's host is openSUSE
# Tumbleweed + default `zypper install docker`, residential wifi,
# no proxies; apt-get update in the build container ran ~360s then
# could not locate hledger/python3-yaml. That is a build-container
# bridge-network problem (DNS/IPv6: host reaches repos, container
# bridge does not; apt index never downloaded), not a distro
# problem — a Tumbleweed base would need zypper over the same
# broken bridge and fail the same way, while adding a rolling
# Python version, a much larger image, and unverified package
# names. Debian slim gives pinned Python 3.12, small image, and
# known packages (hledger, python3-yaml in bookworm). The fix is
# network escalation in bin/refresh.sh, not a base switch.
#
# BUILD NETWORK (bin/refresh.sh default, auto):
#   1. extras build on bridge network
#   2. extras build with --network=host (host DNS/wifi path —
#      the usual fix for openSUSE default Docker bridge DNS/IPv6)
#   3. network-free build (INSTALL_EXTRAS=0) + loud warning;
#      the app always runs (stdlib-only, core.yamlmini; hledger
#      binary is optional, built-in parser/reports/check are core)
# Flags: --with-hledger forces extras (fail if apt cannot),
# --no-extras skips apt, --build-network-host tries host first.
# apt timeouts below are capped (~15s, 1 retry, ForceIPv4 — the
# residential-IPv6 stall: deb.debian.org has AAAA records but the
# container bridge often has no working IPv6 route), so a dead
# network fails in seconds, never another 360s hang.
#
# MANUAL BUILDS:
#   docker build -t aledger:latest .                 # network-free
#   docker build --build-arg INSTALL_EXTRAS=1 -t aledger:latest .
#   docker build --network=host --build-arg INSTALL_EXTRAS=1 .
#   ALEDGER_INSTALL_EXTRAS=1 docker compose up --build
# Behind a proxy add --build-arg HTTP_PROXY/HTTPS_PROXY/NO_PROXY
# (declared below, passed to RUN as env, never baked into image).
# Diagnose bridge vs host repo reachability: bin/refresh.sh --diagnose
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
# Extras only (INSTALL_EXTRAS=1; refresh.sh auto-escalates
# bridge -> host -> network-free): skipped when 0, so the
# network-free build cannot fail on apt. python3-yaml lands in
# /usr/lib/python3/dist-packages, which /usr/local Python does not
# search — link the pure-Python yaml package into site-packages.
RUN if [ "$INSTALL_EXTRAS" = "1" ]; then \
      export DEBIAN_FRONTEND=noninteractive \
      && apt-get -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 -o Acquire::Retries=1 -o Acquire::ForceIPv4=true update \
      && apt-get -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 -o Acquire::Retries=1 -o Acquire::ForceIPv4=true install -y --no-install-recommends \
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
