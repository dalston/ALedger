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
#   bin/refresh.sh --with-hledger  # force apt extras (hledger +
#                                  # python3-yaml); fail if apt cannot
#                                  # install them (bridge, then host net)
#   bin/refresh.sh --no-extras     # skip apt entirely: network-free
#                                  # build (app still runs; no hledger)
#   bin/refresh.sh --build-network-host
#                                  # try --network=host FIRST for apt
#                                  # (host DNS/wifi path), then bridge
# Default build: try extras on bridge network, retry extras with
# --network=host, then fall back to network-free with a warning.
# (openSUSE default Docker: host works, build-container bridge DNS/
# IPv6 often does not — host network is the usual fix. apt timeouts
# are capped in the Dockerfile, so attempts fail in seconds.)
# Ollama: port auto-detected (ALEDGER_OLLAMA_HOST / OLLAMA_HOST
#   env, config endpoint, ss listening socket, else 11434);
#   container endpoint http://host.docker.internal:<port> via
#   compose extra_hosts host-gateway; loopback-only host bind
#   warned with exact OLLAMA_HOST=0.0.0.0 fix; after up, an
#   in-container probe prints the AI verdict + models.
# Env: PYTHON (default python3), ALEDGER_DATA (default $HOME/.aledger),
#   SSH_KEY_FINGERPRINT (key that must be loaded in the agent),
#   ALEDGER_INSTALL_EXTRAS=1 (force extras, =0 network-free,
#   unset = auto-escalate as above).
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
BUILD_NETWORK_HOST=0 EXTRAS_FLAG=""
case "${ALEDGER_INSTALL_EXTRAS:-}" in
  1) EXTRAS_MODE=force ;;
  0) EXTRAS_MODE=off ;;
  "") EXTRAS_MODE=auto ;;
  *) echo "refresh.sh: WARNING: ALEDGER_INSTALL_EXTRAS must be 0 or 1; using auto" >&2
     EXTRAS_MODE=auto ;;
esac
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
  --with-hledger|--install-extras)
    [ -n "$EXTRAS_FLAG" ] && [ "$EXTRAS_FLAG" != force ] && {
      echo "refresh.sh: --with-hledger conflicts with --no-extras" >&2; exit 2; }
    EXTRAS_FLAG=force; EXTRAS_MODE=force ;;
  --no-extras)
    [ -n "$EXTRAS_FLAG" ] && [ "$EXTRAS_FLAG" != off ] && {
      echo "refresh.sh: --no-extras conflicts with --with-hledger" >&2; exit 2; }
    EXTRAS_FLAG=off; EXTRAS_MODE=off ;;
  --build-network-host) BUILD_NETWORK_HOST=1 ;;
  --diagnose) DIAGNOSE=1 ;;
  -h|--help) sed -n '2,39p' "$0"; exit 0 ;;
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

build_attempt() {
  # $1 extras 0|1, $2 network bridge|host, $3 human label.
  local extras="$1" network="$2" label="$3"
  local args=(--build-arg "INSTALL_EXTRAS=$extras")
  [ "$NO_CACHE" = 1 ] && args+=(--no-cache)
  [ "$network" = host ] && args+=(--network=host)
  step "3/4 build ($label): docker build -t aledger:latest . ${args[*]}"
  docker build -t aledger:latest . "${args[@]}"
}

build_image() {
  # Extras = hledger + python3-yaml from Debian repos. Default
  # (auto): bridge -> host network -> network-free fallback, so
  # the app always runs. --with-hledger (force): bridge -> host,
  # fail if neither installs extras. --no-extras (off): straight
  # to network-free. --build-network-host: host attempt first.
  # Chosen mode is exported so compose matches this build.
  local first=bridge second=host
  if [ "$BUILD_NETWORK_HOST" = 1 ]; then first=host; second=bridge; fi
  if [ "$EXTRAS_MODE" != off ]; then
    if build_attempt 1 "$first" "extras via $first network"; then
      export ALEDGER_INSTALL_EXTRAS=1
      if [ "$first" = host ]; then export ALEDGER_BUILD_NETWORK=host
      else export ALEDGER_BUILD_NETWORK=default; fi
      echo "refresh.sh: build OK: extras (hledger + python3-yaml) via $first network"
      return 0
    fi
    echo "refresh.sh: extras build via $first network FAILED;" >&2
    echo "  retrying extras via $second network" >&2
    if build_attempt 1 "$second" "extras via $second network"; then
      export ALEDGER_INSTALL_EXTRAS=1
      if [ "$second" = host ]; then export ALEDGER_BUILD_NETWORK=host
      else export ALEDGER_BUILD_NETWORK=default; fi
      echo "refresh.sh: build OK: extras (hledger + python3-yaml) via $second network"
      return 0
    fi
    echo "refresh.sh: extras build via $second network FAILED too." >&2
    if [ "$EXTRAS_MODE" = force ]; then
      echo "refresh.sh: docker build FAILED: --with-hledger requires" >&2
      echo "  apt extras, and apt could not install them on either" >&2
      echo "  network. Manual tries:" >&2
      echo "    docker build --network=host --build-arg INSTALL_EXTRAS=1 -t aledger:latest ." >&2
      echo "    bin/refresh.sh --diagnose   # bridge vs host repo probe" >&2
      echo "    bin/refresh.sh -d --no-extras   # run without hledger" >&2
      return 1
    fi
    echo "refresh.sh: WARNING: apt extras unavailable on bridge AND" >&2
    echo "  host networks; falling back to the network-free build." >&2
    echo "  The app runs fully (built-in parser/reports/check);" >&2
    echo "  only the optional hledger binary is missing. Manual:" >&2
    echo "    docker build --network=host --build-arg INSTALL_EXTRAS=1 -t aledger:latest ." >&2
    echo "    bin/refresh.sh --diagnose   # bridge vs host repo probe" >&2
  fi
  if build_attempt 0 bridge "network-free, no apt/pip"; then
    export ALEDGER_INSTALL_EXTRAS=0 ALEDGER_BUILD_NETWORK=default
    echo "refresh.sh: build OK: network-free (no hledger; built-in parser/check still work)"
    return 0
  fi
  echo "refresh.sh: docker build FAILED (full error above)." >&2
  echo "  Next step: re-run the build alone with plain progress" >&2
  echo "  to see every step's output, then share that log:" >&2
  echo "    docker build --progress=plain -t aledger:latest ." >&2
  return 1
}

probe_build_network() {
  # --diagnose: can a container reach the Debian repos, on the
  # default bridge vs host network? Plain verdict, capped time.
  step "diagnose: build-network probe (Debian repos, bridge vs host)"
  echo "  (uses python:3.12-slim; pulls it first if absent)"
  local net label rc bridge_rc=1 host_rc=1
  for net in bridge host; do
    label="$net network"
    local run=(docker run --rm)
    [ "$net" = host ] && run+=(--network=host)
    run+=(python:3.12-slim sh -c '
      python3 -c "import socket; print("DNS deb.debian.org ->", socket.gethostbyname("deb.debian.org"))" || exit 3
      apt-get -o Acquire::http::Timeout=10 -o Acquire::https::Timeout=10 -o Acquire::Retries=1 -o Acquire::ForceIPv4=true update')
    echo "--- probe: $label ---"
    rc=0
    if command -v timeout >/dev/null 2>&1; then
      timeout 90 "${run[@]}" || rc=$?
    else
      "${run[@]}" || rc=$?
    fi
    if [ "$net" = bridge ]; then bridge_rc=$rc; else host_rc=$rc; fi
    if [ "$rc" = 0 ]; then echo "probe: $label OK (DNS + apt index reachable)"
    else echo "probe: $label FAILED (exit $rc)"; fi
  done
  if [ "$bridge_rc" = 0 ]; then
    echo "verdict: bridge network reaches Debian repos; extras build should work as-is."
  elif [ "$host_rc" = 0 ]; then
    echo "verdict: bridge cannot reach Debian repos but host network can"
    echo "  (typical openSUSE default Docker bridge DNS/IPv6 issue)."
    echo "  bin/refresh.sh already retries extras with --network=host."
  else
    echo "verdict: neither bridge nor host network reaches Debian repos."
    echo "  Check wifi/DNS on the host; meanwhile the network-free"
    echo "  build still runs the app: bin/refresh.sh -d --no-extras"
  fi
}

ollama_port_from() {
  # $1 URL or host:port -> port digits or empty.
  local v="$1"
  v="${v#*://}"; v="${v%%/*}"; v="${v##*:}"
  case "$v" in ''|*[!0-9]*) echo "" ;; *) echo "$v" ;; esac
}

detect_ollama() {
  # Auto-detect host Ollama port + bind so the container can
  # reach it: ALEDGER_OLLAMA_HOST env, OLLAMA_HOST env, config
  # file endpoint, listening socket (ss), else 11434. Exports
  # ALEDGER_OLLAMA_HOST=http://host.docker.internal:<port>
  # (compose extra_hosts maps that to host-gateway). Inside
  # the container 127.0.0.1 is the container itself, never
  # the host — that mismatch is why "AI is not available".
  OLLAMA_PORT=""; OLLAMA_BIND=""; OLLAMA_SOURCE=""
  if [ -n "${ALEDGER_OLLAMA_HOST:-}" ]; then
    OLLAMA_PORT="$(ollama_port_from "$ALEDGER_OLLAMA_HOST")"
    OLLAMA_SOURCE="ALEDGER_OLLAMA_HOST env (respected as-is)"
  elif [ -n "${OLLAMA_HOST:-}" ]; then
    OLLAMA_PORT="$(ollama_port_from "$OLLAMA_HOST")"
    OLLAMA_SOURCE="OLLAMA_HOST env"
  fi
  local cfg="${ALEDGER_DATA:-$HOME/.aledger}/config/aledger.yaml"
  if [ -z "$OLLAMA_PORT" ] && [ -f "$cfg" ]; then
    local ep
    ep="$(grep -E '^[[:space:]]*endpoint:' "$cfg" 2>/dev/null | head -1 | sed 's/.*endpoint:[[:space:]]*//; s/["'\'']//g' || true)"
    OLLAMA_PORT="$(ollama_port_from "$ep")"
    [ -n "$OLLAMA_PORT" ] && OLLAMA_SOURCE="config $cfg"
  fi
  local ss_out=""
  if command -v ss >/dev/null 2>&1; then
    ss_out="$(ss -ltnp 2>/dev/null | grep -E 'ollama|:11434([[:space:]]|$)' || true)"
  fi
  if [ -n "$ss_out" ]; then
    local local_addr
    local_addr="$(echo "$ss_out" | head -1 | awk '{print $4}')"
    OLLAMA_BIND="${local_addr%:*}"
    if [ -z "$OLLAMA_PORT" ]; then
      OLLAMA_PORT="$(ollama_port_from "$local_addr")"
      OLLAMA_SOURCE="listening socket (ss)"
    fi
  fi
  [ -z "$OLLAMA_PORT" ] && { OLLAMA_PORT=11434; OLLAMA_SOURCE="default"; }
  OLLAMA_MODEL="${ALEDGER_OLLAMA_MODEL:-}"
  if [ -z "$OLLAMA_MODEL" ] && [ -f "$cfg" ]; then
    OLLAMA_MODEL="$(grep -E '^[[:space:]]*model:' "$cfg" 2>/dev/null | head -1 | sed 's/.*model:[[:space:]]*//; s/["'\'']//g' || true)"
  fi
  [ -z "$OLLAMA_MODEL" ] && OLLAMA_MODEL="qwen3:8b"
  export OLLAMA_PORT OLLAMA_BIND OLLAMA_MODEL
  if [ -z "${ALEDGER_OLLAMA_HOST:-}" ]; then
    export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
  fi
  echo "refresh.sh: ollama: port $OLLAMA_PORT ($OLLAMA_SOURCE), model $OLLAMA_MODEL"
  echo "refresh.sh: ollama: container endpoint $ALEDGER_OLLAMA_HOST"
  if [ -n "$OLLAMA_BIND" ]; then
    echo "refresh.sh: ollama: host bind $OLLAMA_BIND:$OLLAMA_PORT"
    case "$OLLAMA_BIND" in
      127.0.0.1|"[::1]"|::1)
        echo "refresh.sh: WARNING: Ollama binds host loopback only;" >&2
        echo "  the container reaches the host via host-gateway IP," >&2
        echo "  so AI will be unreachable until Ollama binds wider:" >&2
        echo "    OLLAMA_HOST=0.0.0.0:$OLLAMA_PORT ollama serve" >&2
        echo "  systemd: sudo systemctl edit ollama  # add:" >&2
        echo "    [Service]" >&2
        echo "    Environment=OLLAMA_HOST=0.0.0.0:$OLLAMA_PORT" >&2
        echo "  then: sudo systemctl daemon-reload && sudo systemctl restart ollama" >&2
        echo "  Note: 0.0.0.0 exposes Ollama to your LAN; firewall" >&2
        echo "  port $OLLAMA_PORT or bind the docker bridge IP instead" >&2
        echo "  (ip -4 addr show docker0). refresh.sh never changes" >&2
        echo "  your Ollama service for you." >&2
        ;;
    esac
  elif [ -z "$ss_out" ]; then
    echo "refresh.sh: ollama: no listening socket seen on host" \
      "(is Ollama running? ss -ltnp | grep $OLLAMA_PORT;" \
      "curl http://127.0.0.1:$OLLAMA_PORT/api/tags)"
  fi
}

probe_ollama_container() {
  # After up: probe Ollama FROM INSIDE the container and print
  # a plain verdict. Never fails the refresh (AI is optional).
  step "ollama probe: from inside container ($ALEDGER_OLLAMA_HOST)"
  local out rc=0
  out="$(docker exec aledger python3 -c '
import json, os, urllib.request
url = os.environ.get("ALEDGER_OLLAMA_HOST", "http://host.docker.internal:11434").rstrip("/") + "/api/tags"
try:
    with urllib.request.urlopen(url, timeout=3) as r:
        data = json.loads(r.read())
    print("MODELS:" + ",".join(m.get("name","") for m in data.get("models", [])))
except Exception as e:
    print("ERROR:" + str(e))
' 2>&1)" || rc=$?
  echo "refresh.sh: ollama probe: $out"
  case "$out" in
    MODELS:*"$OLLAMA_MODEL"*)
      echo "refresh.sh: AI verdict: Ollama reachable from container; model $OLLAMA_MODEL present" ;;
    MODELS:*)
      echo "refresh.sh: AI verdict: Ollama reachable from container but model $OLLAMA_MODEL missing" >&2
      echo "  fix: ollama pull $OLLAMA_MODEL  (fallback: ollama pull qwen2.5:3b)" >&2 ;;
    *)
      echo "refresh.sh: AI verdict: Ollama UNREACHABLE from container at $ALEDGER_OLLAMA_HOST" >&2
      case "${OLLAMA_BIND:-}" in
        127.0.0.1|"[::1]"|::1)
          echo "  cause: Ollama binds host loopback only (see WARNING above);" >&2
          echo "  fix: OLLAMA_HOST=0.0.0.0:$OLLAMA_PORT ollama serve" >&2 ;;
        *)
          echo "  check on host: ss -ltnp | grep $OLLAMA_PORT;" >&2
          echo "    curl http://127.0.0.1:$OLLAMA_PORT/api/tags" >&2
          echo "  check in container: docker exec aledger python3 -c \"import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:$OLLAMA_PORT/api/tags', timeout=3).read())\"" >&2 ;;
      esac
      ;;
  esac
  return 0
}

diagnose() {
  step "diagnose: docker + web status (no rebuild)"
  need docker
  # Distinguish "never built" (build kept failing, so no image,
  # no container, nothing on :8080 — David's Dec 22 state, data
  # ownership fine) from "built but stopped/crashed".
  echo "--- image / container existence ---"
  local have_image=0 have_container=0
  if docker image inspect aledger:latest >/dev/null 2>&1; then
    have_image=1; echo "image aledger:latest: present"
  else
    echo "image aledger:latest: MISSING (never built successfully)"
  fi
  if docker container inspect aledger >/dev/null 2>&1; then
    have_container=1; echo "container aledger: present"
  else
    echo "container aledger: MISSING (never started)"
  fi
  if [ "$have_image" = 0 ] && [ "$have_container" = 0 ]; then
    echo "verdict: NEVER BUILT — no image and no container exist yet,"
    echo "  so nothing can listen on :8080 and health/token curls"
    echo "  will refuse/000. This is a build problem, not a runtime"
    echo "  or ownership problem. Next step (first successful"
    echo "  build + up + health):"
    echo "    bin/refresh.sh -d"
    echo "  It auto-escalates apt extras bridge -> host network ->"
    echo "  network-free, so the app comes up even if apt cannot."
  elif [ "$have_container" = 0 ]; then
    echo "verdict: image built but container never started; run: bin/refresh.sh -d"
  fi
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
  step "diagnose: ollama detect + container probe"
  detect_ollama
  if [ "$have_container" = 1 ]; then
    probe_ollama_container
  else
    echo "refresh.sh: ollama: no container to probe from yet"
  fi
  probe_build_network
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
  detect_ollama
  take_container_down
  # build_image escalates bridge -> host -> network-free (auto)
  # and exports the chosen ALEDGER_INSTALL_EXTRAS /
  # ALEDGER_BUILD_NETWORK so compose matches. Compose `up` below
  # deliberately has no --build: the image was just built here,
  # and a compose rebuild would use bridge networking again.
  if ! build_image; then
    exit 1
  fi
  if [ "$DETACH" = 1 ]; then
    step "4/4 up: docker compose up -d (image built above)"
    docker compose up -d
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
    probe_ollama_container
    [ "$LOGS" = 1 ] && docker compose logs -f
  else
    step "4/4 up: docker compose up (foreground, Ctrl-C to stop; image built above)"
    docker compose up
  fi
fi
echo; echo "refresh.sh: done."
