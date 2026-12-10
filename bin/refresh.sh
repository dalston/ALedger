#!/usr/bin/env bash
# refresh.sh — rebuild + relaunch ALedger, for fast iteration.
# Runs, in order: tests -> systemd install -> docker build -> compose up.
# Usage:
#   bin/refresh.sh                 # full refresh, compose in foreground
#   bin/refresh.sh -d              # full refresh, compose detached
#   bin/refresh.sh --tests-only    # tests only, stop after
#   bin/refresh.sh --fast          # skip tests + install, rebuild + up only
#   bin/refresh.sh --no-docker     # tests + install only
#   bin/refresh.sh --down          # `docker compose down` first
#   bin/refresh.sh --no-cache      # docker build --no-cache
#   bin/refresh.sh --logs          # with -d: follow logs after up
# Env: PYTHON (default python3), ALEDGER_DATA (default $HOME/.aledger).
# systemd unit is installed, NOT enabled on boot. Data is never touched.
set -euo pipefail
cd "$(dirname "$0")/.."

RUN_TESTS=1 RUN_INSTALL=1 RUN_DOCKER=1 DETACH=0 DOWN=0 NO_CACHE=0 LOGS=0
for arg in "$@"; do case "$arg" in
  -d|--detach) DETACH=1 ;;
  --tests-only) RUN_INSTALL=0; RUN_DOCKER=0 ;;
  --fast) RUN_TESTS=0; RUN_INSTALL=0 ;;
  --no-tests) RUN_TESTS=0 ;;
  --no-install) RUN_INSTALL=0 ;;
  --no-docker) RUN_DOCKER=0 ;;
  --down) DOWN=1 ;;
  --no-cache) NO_CACHE=1 ;;
  --logs) LOGS=1 ;;
  -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
  *) echo "refresh.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
esac; done

step() { echo; echo "==> $*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "refresh.sh: missing '$1'" >&2; exit 1; }; }

if [ "$RUN_TESTS" = 1 ]; then
  need "${PYTHON:-python3}"
  step "1/4 tests: PYTHONPATH=lib ${PYTHON:-python3} -m pytest tests_new/ -q"
  PYTHONPATH=lib "${PYTHON:-python3}" -m pytest tests_new/ -q
fi
if [ "$RUN_INSTALL" = 1 ]; then
  step "2/4 install: bin/aledger --install (unit only, NOT enabled)"
  bin/aledger --install
fi
if [ "$RUN_DOCKER" = 1 ]; then
  need docker
  [ -f .env ] || echo "refresh.sh: no .env — using defaults (see .env.example)"
  if [ "$DOWN" = 1 ]; then
    step "3/4 down: docker compose down"
    docker compose down
  fi
  BUILD_ARGS=()
  [ "$NO_CACHE" = 1 ] && BUILD_ARGS+=(--no-cache)
  step "3/4 build: docker build -t aledger:latest . ${BUILD_ARGS[*]}"
  docker build -t aledger:latest . "${BUILD_ARGS[@]}"
  if [ "$DETACH" = 1 ]; then
    step "4/4 up: docker compose up --build -d"
    docker compose up --build -d
    echo "web: http://127.0.0.1:8080"
    [ "$LOGS" = 1 ] && docker compose logs -f
  else
    step "4/4 up: docker compose up --build (foreground, Ctrl-C to stop)"
    docker compose up --build
  fi
fi
echo; echo "refresh.sh: done."
