# syntax=docker/dockerfile:1
# ALedger — Docker image.
# Build:  docker build -t aledger:latest .
# Run:    docker run --rm -p 127.0.0.1:8080:8080 \
#           -v "$ALEDGER_DATA":/data -e ALEDGER_DATA=/data aledger:latest
# Ollama: host Ollama is reached via host.docker.internal:11434
#         (set ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434).
#         Or run Ollama as a second service in docker-compose.yml.
FROM python:3.12-slim

# hledger binary + CA certs for HTTPS rate lookups + PyYAML (the app's
# only runtime dependency), all from Debian repos.
# NO pip/PyPI in this build, on purpose: `pip install -e .` fetched
# setuptools (build isolation) and the PyYAML wheel from PyPI, so the
# build failed on any workstation where PyPI is unreachable from the
# build container (proxy/DNS/firewall) even though apt worked. The app
# runs from its source tree via PYTHONPATH (same as bin/aledger), so
# no package install is needed at all.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      hledger ca-certificates python3-yaml \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Only the new package: legacy lib/hl is never shipped in the image.
COPY lib/aledger/ ./lib/aledger/
# share/vim runtime for the Files editor / `aledger edit`.
COPY share/ ./share/
COPY data-example/ ./data-example/
COPY docker/entrypoint.sh ./entrypoint.sh

ENV PYTHONPATH=/app/lib
# Debian's python3-yaml lands in /usr/lib/python3/dist-packages, which
# the /usr/local Python does not search. Link just the yaml package
# (pure Python; its C accelerator is version-tagged and ignored) into
# site-packages, then prove both imports work — a failure here names
# this step instead of surfacing as a runtime crash.
RUN python3 -c "import os, site; os.symlink('/usr/lib/python3/dist-packages/yaml', site.getsitepackages()[0] + '/yaml')"
RUN python3 -c "import yaml, aledger.cli; print('import ok: aledger, yaml', yaml.__version__)"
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
