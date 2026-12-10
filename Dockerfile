# syntax=docker/dockerfile:1
# ALedger — Docker image.
# Build:  docker build -t aledger:latest .
# Run:    docker run --rm -p 127.0.0.1:8080:8080 \
#           -v "$ALEDGER_DATA":/data -e ALEDGER_DATA=/data aledger:latest
# Ollama: host Ollama is reached via host.docker.internal:11434
#         (set ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434).
#         Or run Ollama as a second service in docker-compose.yml.
FROM python:3.12-slim

# hledger binary (Debian package) + CA certs for HTTPS rate lookups.
RUN apt-get update \
 && apt-get install -y --no-install-recommends hledger ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY lib/ ./lib/
COPY data-example/ ./data-example/
COPY docker/entrypoint.sh ./entrypoint.sh
RUN pip install --no-cache-dir -e . \
 && python3 -m compileall -q lib/aledger \
 && useradd --create-home --uid 1000 aledger \
 && chmod +x ./entrypoint.sh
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
# NOTE: ?household=... is the current param. A parallel slice is
# renaming household -> organization; update this to ?organization=...
# when that lands (health itself never depends on the journal existing).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health?organization=organization-1', timeout=3)" || exit 1
CMD ["aledger", "web"]
