#!/usr/bin/env bash
# refresh.sh — rebuild + relaunch ALedger, for fast iteration.
# Runs, in order: ssh-agent/key -> git pull -> tests -> systemd
# install -> take running container down -> docker build -> compose up.
# Usage:
#   bin/refresh.sh                 # full refresh, compose in foreground
#   bin/refresh.sh -d              # full refresh, compose detached
#   bin/refresh.sh --tests-only    # ssh/pull + tests only, stop after
#   bin/refresh.sh --fast          # skip tests + install, rebuild + up only
#   bin/refresh.sh --no-docker     # ssh/pull + tests + install only
#   bin/refresh.sh --down          # force `docker compose down` first
#                                  # (a running aledger container is
#                                  # taken down automatically anyway)
#   bin/refresh.sh --no-ssh        # skip ssh-agent / ssh-add steps
#   bin/refresh.sh --no-pull       # skip git pull
#   bin/refresh.sh --no-cache      # docker build --no-cache
#   bin/refresh.sh --logs          # with -d: follow logs after up
#   bin/refresh.sh --diagnose      # docker/web status only, no rebuild,
#                                  # no ssh/pull/down
#   bin/refresh.sh --single-user   # testing only: container bypasses
#                                  # user management + token auth
#   bin/refresh.sh --with-hledger  # opt-in apt extras in image build
#                                  # (hledger + python3-yaml); default
#                                  # build is network-free, no apt/pip
#   bin/refresh.sh --build-network-host
#                                  # docker build --network=host (apt
#                                  # mirrors via host DNS/proxy/VPN)
# Env: PYTHON (default python3), ALEDGER_DATA (default $HOME/.aledger),
#   SSH_KEY_FINGERPRINT (key that must be loaded in the agent),
#   ALEDGER_INSTALL_EXTRAS=1 (same as --with-hledger).
# systemd unit is installed, NOT enabled on boot. Data is never touched.
set -euo pipefail
echo "refresh.sh: starting (args: $*)"
cd "$(dirname "$0")/.." || { echo "refresh.sh: FAILED: cannot cd to repo root" >&2; exit 1; }
echo "refresh.sh: repo: $PWD"

# Every early exit prints WHERE it failed — a silent exit must be
# impossible. (The ERR trap does not fire for commands guarded by
# `if`/`||`, which print their own failure line instead.)
trap 'echo "refresh.sh: FAILED at line $LINENO while running: $BASH_COMMAND" >&2' ERR

RUN_TESTS=1 RUN_INSTALL=1 RUN_DOCKER=1 DETACH=0 DOWN=0 NO_CACHE=0 LOGS=0
DIAGNOSE=0 SINGLE_USER=0 RUN_SSH=1 RUN_PULL=1
INSTALL_EXTRAS="${ALEDGER_INSTALL_EXTRAS:-0}" BUILD_NETWORK_HOST=0
SSH_KEY_FINGERPRINT="${SSH_KEY_FINGERPRINT:-SHA256:uTb6p6ANbEQsdCIzAAcUuNdd3JryAk86PDhkSy2ZKJQ}"
for arg in "$@"; do case "$arg" in
  -d|--detach) DETACH=1 ;;
  --tests-only) RUN_INSTALL=0; RUN_DOCKER=0 ;;
  --fast) RUN_TESTS=0; RUN_INSTALL=0 ;;
  --no-tests) RUN_TESTS=0 ;;
  --no-install) RUN_INSTALL=0 ;;
  --no-docker) RUN_DOCKER=0 ;;
  --down) DOWN=1 ;;
  --no-ssh) RUN_SSH=0 ;;
  --no-pull) RUN_PULL=0 ;;
  --no-cache) NO_CACHE=1 ;;
  --logs) LOGS=1 ;;
  --single-user) SINGLE_USER=1 ;;
  --with-hledger|--install-extras) INSTALL_EXTRAS=1 ;;
  --build-network-host) BUILD_NETWORK_HOST=1 ;;
  --diagnose) DIAGNOSE=1 ;;
  -h|--help) sed -n '2,31p' "$0"; exit 0 ;;
  *) echo "refresh.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
esac; done

step() { echo; echo "==> $*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "refresh.sh: missing '$1'" >&2; exit 1; }; }

ensure_ssh() {
  # ssh-agent accessible? `ssh-add -l` exits 2 when it cannot
  # connect to an agent, 1 when the agent has no keys, 0 with keys.
  step "0/4 ssh: agent + key $SSH_KEY_FINGERPRINT"
  if ! command -v ssh-add >/dev/null 2>&1; then
    echo "refresh.sh: WARNING: no ssh-add found; skipping ssh steps" >&2
    return 0
  fi
  local rc=0
  ssh-add -l >/dev/null 2>&1 || rc=$?
  if [ "$rc" = 2 ] || [ -z "${SSH_AUTH_SOCK:-}" ]; then
    echo "refresh.sh: ssh-agent not running/accessible; starting one"
    # shellcheck disable=SC1090
    . <(ssh-agent)
    echo "refresh.sh: note: this agent's env lives only in this"
    echo "  script run; your shell will not inherit SSH_AUTH_SOCK"
  else
    echo "refresh.sh: ssh-agent already running and accessible"
  fi
  if ssh-add -l 2>/dev/null | grep -Fq "$SSH_KEY_FINGERPRINT"; then
    echo "refresh.sh: SSH key already loaded in agent"
  else
    echo "refresh.sh: SSH key not in agent; running ssh-add"
    echo "  (enter your key passphrase if prompted)"
    ssh-add || echo "refresh.sh: WARNING: ssh-add failed; git pull" \
      "may still work via another key or https" >&2
  fi
}

git_pull() {
  step "0/4 git pull"
  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "refresh.sh: WARNING: not a git work tree; skipping pull" >&2
    return 0
  fi
  if [ -n "$(git status --porcelain)" ]; then
    echo "refresh.sh: WARNING: working tree is dirty; skipping" >&2
    echo "  git pull so local work is never clobbered." >&2
    echo "  Commit/stash, or re-run with --no-pull to silence this." >&2
    return 0
  fi
  git pull --ff-only
}

take_container_down() {
  # Detect a running aledger container and take it down before the
  # rebuild, so the old container never serves stale code or holds
  # the port. --down forces this even when nothing is running.
  local running=""
  running="$(docker compose ps --status running -q aledger \
    2>/dev/null || true)"
  if [ -z "$running" ]; then
    running="$(docker ps -q --filter 'name=^aledger$' \
      --filter 'status=running' 2>/dev/null || true)"
  fi
  if [ -n "$running" ]; then
    step "3/4 down: aledger container is up; taking it down"
    docker compose down aledger 2>/dev/null \
      || { docker compose stop aledger \
           && docker compose rm -f aledger; }
  elif [ "$DOWN" = 1 ]; then
    step "3/4 down: docker compose down (--down forced)"
    docker compose down
  else
    echo "refresh.sh: aledger container is not running; nothing to take down"
  fi
}

diagnose() {
  step "diagnose: docker + web status (no rebuild)"
  need docker
  echo "--- data dir ownership (must match you: $(id -u):$(id -g)) ---"
  ls -ld "${ALEDGER_DATA:-$HOME/.aledger}" 2>&1 \
    || echo "refresh.sh: no data dir yet"
  echo "--- docker compose ps ---"
  docker compose ps || echo "refresh.sh: 'docker compose ps' failed (see above)"
  echo "--- docker ps (aledger container) ---"
  docker ps --filter name=aledger \
    --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' \
    || echo "refresh.sh: 'docker ps' failed"
  echo "--- container logs (last 50) ---"
  docker compose logs --tail 50 aledger 2>&1 \
    || docker logs --tail 50 aledger 2>&1 \
    || echo "refresh.sh: no container logs available (is the container running?)"
  echo "--- listener on host :8080 ---"
  if command -v ss >/dev/null 2>&1; then
    ss -ltnp '( sport = :8080 )' || echo "refresh.sh: nothing listening on :8080"
  elif command -v lsof >/dev/null 2>&1; then
    lsof -i :8080 || echo "refresh.sh: nothing listening on :8080"
  else
    echo "refresh.sh: no ss/lsof available to check :8080"
  fi
  echo "--- curl -v http://127.0.0.1:8080/api/health ---"
  curl -sv --max-time 5 \
    "http://127.0.0.1:8080/api/health?household=household-1" \
    || echo "refresh.sh: health curl failed (see above)"
  echo "--- curl / with token (token itself is never printed) ---"
  TOKEN="${ALEDGER_WEB_TOKEN:-}"
  if [ -z "$TOKEN" ]; then
    TOKEN_FILE="${ALEDGER_DATA:-$HOME/.aledger}/config/.web-token"
    [ -f "$TOKEN_FILE" ] && TOKEN="$(cat "$TOKEN_FILE")"
  fi
  if [ -n "$TOKEN" ]; then
    curl -s -o /dev/null -w "GET / -> HTTP %{http_code}\n" --max-time 5 \
      -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8080/" \
      || echo "refresh.sh: token curl to / failed (see above)"
  else
    echo "refresh.sh: no token found (ALEDGER_WEB_TOKEN unset and no .web-token file); skipping token curl"
  fi
  echo "refresh.sh: diagnose done."
}

if [ "$DIAGNOSE" = 1 ]; then
  diagnose
  exit 0
fi

[ "$RUN_SSH" = 1 ] && ensure_ssh
[ "$RUN_PULL" = 1 ] && git_pull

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
  # Bind-mount permissions: container must write ~/.aledger as YOU.
  # Export your real uid/gid (compose ${UID}/${GID} never worked:
  # UID is unexported in bash, GID is not a bash variable).
  export ALEDGER_UID="$(id -u)" ALEDGER_GID="$(id -g)"
  DATA_DIR="${ALEDGER_DATA:-$HOME/.aledger}"
  mkdir -p "$DATA_DIR"
  OWNER="$(stat -c '%u:%g' "$DATA_DIR" 2>/dev/null || echo '?')"
  if [ "$OWNER" != "$ALEDGER_UID:$ALEDGER_GID" ]; then
    echo "refresh.sh: WARNING: $DATA_DIR is owned by $OWNER, not" >&2
    echo "  $ALEDGER_UID:$ALEDGER_GID (you). The container entrypoint" >&2
    echo "  will fix ownership on startup. To fix it now:" >&2
    echo "    sudo chown -R $ALEDGER_UID:$ALEDGER_GID $DATA_DIR" >&2
  fi
  if [ "$SINGLE_USER" = 1 ]; then
    export ALEDGER_SINGLE_USER=1
    echo "refresh.sh: WARNING: --single-user: container bypasses user "
    echo "  management + token auth (testing only, localhost only)"
  fi
  [ -f .env ] || echo "refresh.sh: no .env — using defaults (see .env.example)"
  take_container_down
  BUILD_ARGS=()
  [ "$NO_CACHE" = 1 ] && BUILD_ARGS+=(--no-cache)
  # Opt-in apt extras; exported so `docker compose up --build`
  # below rebuilds with the same build arg (compose reads it).
  export ALEDGER_INSTALL_EXTRAS="$INSTALL_EXTRAS"
  [ "$INSTALL_EXTRAS" = 1 ] && BUILD_ARGS+=(--build-arg INSTALL_EXTRAS=1)
  [ "$BUILD_NETWORK_HOST" = 1 ] && BUILD_ARGS+=(--network=host)
  step "3/4 build: docker build -t aledger:latest . ${BUILD_ARGS[*]}"
  if ! docker build -t aledger:latest . "${BUILD_ARGS[@]}"; then
    echo "refresh.sh: docker build FAILED (full error above)." >&2
    echo "  Next step: re-run the build alone with plain progress" >&2
    echo "  to see every step's output, then share that log:" >&2
    echo "    docker build --progress=plain -t aledger:latest ." >&2
    echo "  Default build needs no network; if you used" >&2
    echo "  --with-hledger and apt could not locate packages, apt" >&2
    echo "  sources/mirrors are unreachable from the build" >&2
    echo "  environment — try --build-network-host, or" >&2
    echo "  --build-arg HTTP_PROXY/HTTPS_PROXY (see Dockerfile)." >&2
    exit 1
  fi
  if [ "$DETACH" = 1 ]; then
    step "4/4 up: docker compose up --build -d"
    docker compose up --build -d
    echo "web: http://127.0.0.1:8080"
    step "status: docker compose ps + last 20 log lines"
    docker compose ps || echo "refresh.sh: 'docker compose ps' failed (see above)"
    docker compose logs --tail 20 aledger \
      || echo "refresh.sh: could not read container logs (see above)"
    step "health check: polling /api/health (up to 15s)"
    HEALTH_OK=0
    for _ in $(seq 1 15); do
      if curl -fsS --max-time 2 \
          "http://127.0.0.1:8080/api/health?household=household-1" >/dev/null 2>&1; then
        HEALTH_OK=1
        break
      fi
      sleep 1
    done
    if [ "$HEALTH_OK" = 1 ]; then
      echo "refresh.sh: /api/health OK"
    else
      echo "refresh.sh: WARNING: /api/health did not answer within 15s — run: bin/refresh.sh --diagnose" >&2
    fi
    [ "$LOGS" = 1 ] && docker compose logs -f
  else
    step "4/4 up: docker compose up --build (foreground, Ctrl-C to stop)"
    docker compose up --build
  fi
fi
echo; echo "refresh.sh: done."
