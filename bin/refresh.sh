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
#   bin/refresh.sh --diagnose      # container/journal/AI/build-network
#                                  # verdicts + one next command;
#                                  # no rebuild, no ssh/pull/down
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
#   bin/refresh.sh --ollama-host-network
#                                  # fallback if the Ollama bridge
#                                  # proxy cannot start: container
#                                  # shares host network (web stays
#                                  # 127.0.0.1:8080, Ollama loopback)
# Default build: try extras on bridge network, retry extras with
# --network=host, then fall back to network-free with a warning.
# (openSUSE default Docker: host works, build-container bridge DNS/
# IPv6 often does not — host network is the usual fix. apt timeouts
# are capped in the Dockerfile, so attempts fail in seconds.)
# Ollama: port/bind auto-detected (ALEDGER_OLLAMA_HOST /
#   OLLAMA_HOST env, config endpoint, ss listening socket —
#   IPv4/IPv6/wildcard, process column optional — else 11434,
#   curl /api/tags loopback fallback when ss misses it). Loopback-only host bind (the usual case) is fixed
#   automatically: a bridge-only proxy (bin/aledger-ollama-proxy)
#   binds ONLY the docker bridge gateway IP :11435 and forwards
#   to 127.0.0.1:<port> — never 0.0.0.0, never LAN-exposed;
#   container endpoint http://host.docker.internal:11435 via
#   compose extra_hosts host-gateway. Ollama bound wider ->
#   direct :<port>, no proxy. Proxy state/log:
#   ~/.cache/aledger/ollama-proxy.* (reused if healthy, stopped
#   on --down, reported by --diagnose). After up, an
#   in-container /api/tags probe prints the AI verdict + models.
#   Configured non-local AI endpoints (Settings -> AI, e.g.
#   Steve Z2 tailnet 100.79.108.89:11435) get the same
#   treatment per endpoint: the container is bridge-NATed, not
#   on the tailnet, so tailnet/LAN/loopback endpoints are
#   proxied on deterministic ports 11440+ (bridge gateways
#   only, fixed target, never LAN) and mapped in
#   $ALEDGER_DATA/config/ai-endpoint-routes.json; public
#   endpoints stay direct unless the in-container probe fails
#   while the workstation probe succeeds. --diagnose prints
#   workstation/container-direct/via-proxy/model per endpoint.
# Env: PYTHON (default python3), ALEDGER_DATA (default $HOME/.aledger),
#   SSH_KEY_FINGERPRINT (key that must be loaded in the agent),
#   ALEDGER_INSTALL_EXTRAS=1 (force extras, =0 network-free,
#   unset = auto-escalate as above), ALEDGER_OLLAMA_PROXY=0
#   (disable proxy), ALEDGER_OLLAMA_PROXY_PORT (default 11435),
#   ALEDGER_OLLAMA_PROXY_DIR (default ~/.cache/aledger).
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
BUILD_NETWORK_HOST=0 EXTRAS_FLAG="" OLLAMA_HOST_NETWORK=0
# Diagnose verdict state (filled by the diagnose probes).
DIAG_CONTAINER="unknown" DIAG_JOURNAL="unknown" DIAG_AI="unknown"
DIAG_BUILD="unknown" DIAG_NEXT="" DIAG_PROXY_MISMATCH=0 CONTAINER_GATEWAY_IP="" BUILD_PROBE_BRIDGE="" BUILD_PROBE_HOST=""
AI_VERDICT="" OLLAMA_SS_LINE="" OLLAMA_DETECT_DETAIL="" OLLAMA_TARGET_HOST="127.0.0.1"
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
  --ollama-host-network) OLLAMA_HOST_NETWORK=1 ;;
  --diagnose) DIAGNOSE=1 ;;
  -h|--help) sed -n '2,58p' "$0"; exit 0 ;;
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
  # --down also stops the Ollama bridge proxy (a following up in
  # this same refresh re-ensures it; a plain auto-down of a
  # running container keeps/reuses it).
  if [ "$DOWN" = 1 ]; then
    stop_ollama_proxy "--down"
    ai_endpoint_proxy stop-all
  fi
}

ai_endpoint_proxy() {
  # Per-endpoint bridge proxies for configured tailnet/LAN/
  # public-but-container-unreachable AI endpoints. AI is
  # optional: never fail the refresh for this.
  if [ "$OLLAMA_HOST_NETWORK" = 1 ] && [ "$1" != stop-all ]; then
    echo "refresh.sh: ai endpoint proxy: host-network mode;" \
      "container dials endpoints as the workstation, no proxy"
    return 0
  fi
  PYTHONPATH=lib "${PYTHON:-python3}" \
    -m aledger.services.ai_proxy_manager "$1" \
    || echo "refresh.sh: WARNING: ai endpoint proxy $1" \
      "failed; AI endpoints may be unreachable from the" \
      "container (bin/refresh.sh --diagnose)" >&2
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
  # default bridge vs host network? The probe is a real Python
  # file (bin/aledger-build-network-probe.py) whose text is
  # passed via python3 -c — NO shell-quoted inline code. (Dec 24
  # bug: nested quotes inside sh -c were eaten, Python died with
  # SyntaxError, and the verdict falsely blamed the network.)
  # Exit codes: 0 ok, 3 DNS, 4 apt, 5 probe-script error; the
  # verdict keys off those + PROBE-* markers only.
  step "diagnose: build-network probe (Debian repos, bridge vs host)"
  echo "  (uses python:3.12-slim; pulls it first if absent)"
  local probe_script=""
  probe_script="$(cat bin/aledger-build-network-probe.py 2>/dev/null || true)"
  if [ -z "$probe_script" ]; then
    echo "probe: SCRIPT-ERROR bin/aledger-build-network-probe.py missing"
    BUILD_PROBE_BRIDGE="script-error"; BUILD_PROBE_HOST="script-error"
    DIAG_BUILD="probe script missing (not a network verdict)"
    echo "verdict: build-network probe script missing; this says"
    echo "  nothing about the network. git pull, then re-run diagnose."
    return 0
  fi
  local net label rc out state
  BUILD_PROBE_BRIDGE=""; BUILD_PROBE_HOST=""
  for net in bridge host; do
    label="$net network"
    local run=(docker run --rm)
    [ "$net" = host ] && run+=(--network=host)
    run+=(python:3.12-slim python3 -c "$probe_script")
    echo "--- probe: $label ---"
    rc=0
    if command -v timeout >/dev/null 2>&1; then
      out="$(timeout 90 "${run[@]}" 2>&1)" || rc=$?
    else
      out="$("${run[@]}" 2>&1)" || rc=$?
    fi
    [ -n "$out" ] && printf '%s\n' "$out"
    case "$rc" in
      0) state="ok" ;;
      3) state="dns-failed" ;;
      4) state="apt-failed" ;;
      5) state="script-error" ;;
      *) if printf '%s' "$out" | grep -q 'PROBE-SCRIPT-ERROR\|SyntaxError'; then
           state="script-error"
         else state="failed(exit $rc)"; fi ;;
    esac
    if [ "$net" = bridge ]; then BUILD_PROBE_BRIDGE="$state"
    else BUILD_PROBE_HOST="$state"; fi
    echo "probe: $label $state (exit $rc)"
  done
  if [ "$BUILD_PROBE_BRIDGE" = "script-error" ] \
      || [ "$BUILD_PROBE_HOST" = "script-error" ]; then
    DIAG_BUILD="probe script error (not a network verdict)"
    echo "verdict: build-network PROBE SCRIPT ERROR — this is a"
    echo "  probe bug, not evidence about Debian-repo reachability."
    echo "  git pull and re-run: bin/refresh.sh --diagnose"
  elif [ "$BUILD_PROBE_BRIDGE" = ok ]; then
    DIAG_BUILD="bridge reaches Debian repos"
    echo "verdict: bridge network reaches Debian repos; extras build should work as-is."
  elif [ "$BUILD_PROBE_HOST" = ok ]; then
    DIAG_BUILD="bridge fails ($BUILD_PROBE_BRIDGE), host reaches Debian repos"
    echo "verdict: bridge cannot reach Debian repos but host network can"
    echo "  (typical openSUSE default Docker bridge DNS/IPv6 issue)."
    echo "  bin/refresh.sh already retries extras with --network=host."
  else
    DIAG_BUILD="neither bridge ($BUILD_PROBE_BRIDGE) nor host ($BUILD_PROBE_HOST) reaches Debian repos"
    echo "verdict: neither bridge nor host network reaches Debian repos"
    echo "  (bridge: $BUILD_PROBE_BRIDGE, host: $BUILD_PROBE_HOST)."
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

ss_local_addr() {
  # $1 ss line, $2 port -> local bind address (no port), or empty.
  # Column positions vary (Netid column present or not, process
  # column blank without permission), so scan fields: the local
  # address is the FIRST field ending in :<port> (peer follows).
  # Handles 127.0.0.1:11434, 0.0.0.0:11434, [::1]:11434,
  # [::]:11434, *:11434.
  printf '%s\n' "$1" | awk -v port=":$2" '{
    for (i = 1; i <= NF; i++) {
      if (substr($i, length($i) - length(port) + 1) == port) {
        print substr($i, 1, length($i) - length(port)); exit
      }
    }
  }'
}

ss_lines_for_port() {
  # $1 ss output, $2 port -> lines whose LOCAL addr is :<port>.
  local line
  printf '%s\n' "$1" | while IFS= read -r line; do
    [ -n "$(ss_local_addr "$line" "$2")" ] && printf '%s\n' "$line"
    true  # no match is a result, not a set -e failure
  done
  return 0
}

ollama_tags_ok() {
  # $1 base URL (http://127.0.0.1:11434 or http://[::1]:11434):
  # true iff GET /api/tags answers with a models list. Active
  # fallback when ss parsing/permissions miss a running Ollama.
  local url="$1/api/tags" body=""
  if command -v curl >/dev/null 2>&1; then
    body="$(curl -fsS --max-time 2 "$url" 2>/dev/null || true)"
  else
    body="$("${PYTHON:-python3}" -c '
import sys, urllib.request
try:
    print(urllib.request.urlopen(sys.argv[1], timeout=2)
          .read().decode("utf-8", "replace"))
except Exception:
    pass
' "$url" 2>/dev/null || true)"
  fi
  printf '%s' "$body" | grep -q '"models"'
}

# --- Ollama bridge proxy lifecycle ---------------------------------
# Host Ollama usually binds loopback only (127.0.0.1:11434); the
# container reaches the host via the docker bridge gateway IP, so
# loopback Ollama is unreachable from the container directly.
# Fix (automatic, no LAN exposure): bin/aledger-ollama-proxy
# binds ONLY the bridge gateway IP (docker0 addr, else docker
# network inspect bridge, else 172.17.0.1) on :11435 and forwards
# TCP to 127.0.0.1:<ollama-port>. The proxy itself refuses any
# bind outside loopback + 172.16.0.0/12, so it can never bind
# 0.0.0.0/LAN. State: ${XDG_CACHE_HOME:-~/.cache}/aledger/
# ollama-proxy.{pid,state,log} (override dir:
# ALEDGER_OLLAMA_PROXY_DIR, port: ALEDGER_OLLAMA_PROXY_PORT).
# Ollama bound 0.0.0.0/bridge directly -> no proxy needed.
# --ollama-host-network is the documented fallback if the proxy
# cannot start (container shares host net; web stays loopback).

proxy_dir() {
  echo "${ALEDGER_OLLAMA_PROXY_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/aledger}"
}

proxy_pid() {
  local pid=""
  [ -f "$(proxy_dir)/ollama-proxy.pid" ] \
    && pid="$(cat "$(proxy_dir)/ollama-proxy.pid" 2>/dev/null || true)"
  case "$pid" in ''|*[!0-9]*) echo "" ;; *) echo "$pid" ;; esac
}

proxy_pid_is_ours() {
  # $1 pid: alive AND (where /proc exists) really our proxy, so a
  # recycled pid is never killed or trusted.
  local pid="$1"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  if [ -r "/proc/$pid/cmdline" ]; then
    tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null \
      | grep -q 'aledger-ollama-proxy' || return 1
  fi
  return 0
}

proxy_listening() {
  # $1 bind, $2 port: TCP accept probe (proxy up, regardless of
  # whether Ollama itself answers behind it).
  "${PYTHON:-python3}" bin/aledger-ollama-proxy \
    --probe "$1:$2" >/dev/null 2>&1
}

stop_ollama_proxy() {
  # $1 reason. Stops only a verified-ours pid; clears stale files.
  local dir pid; dir="$(proxy_dir)"; pid="$(proxy_pid)"
  if [ -z "$pid" ]; then
    rm -f "$dir/ollama-proxy.pid" "$dir/ollama-proxy.state"
    return 0
  fi
  if proxy_pid_is_ours "$pid"; then
    kill "$pid" 2>/dev/null || true
    local i
    for i in $(seq 1 30); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.1
    done
    kill -9 "$pid" 2>/dev/null || true
    echo "refresh.sh: ollama proxy: stopped pid $pid ($1)"
  else
    echo "refresh.sh: ollama proxy: pid $pid is stale/not ours;" \
      "not killing it, clearing state ($1)"
  fi
  rm -f "$dir/ollama-proxy.pid" "$dir/ollama-proxy.state"
}

container_host_gateway_ip() {
  # What host.docker.internal resolves to INSIDE the running
  # aledger container: the gateway of the network it is on.
  # Compose creates its own bridge network, so this is usually
  # NOT docker0 (172.17.0.1) — e.g. 172.18.0.1. Binding the
  # proxy only to docker0 therefore refuses container traffic.
  command -v docker >/dev/null 2>&1 || return 0
  docker exec aledger python3 -c \
    'import socket; print(socket.gethostbyname("host.docker.internal"))' \
    2>/dev/null | grep -E '^[0-9]+(\.[0-9]+){3}$' | head -1 || true
}

bridge_gateway_ips() {
  # Every docker bridge gateway the container might dial:
  # docker0 + compose br-* interfaces, bridge-network gateways
  # from docker inspect, and the running container's own
  # host.docker.internal resolution. Space-separated, deduped.
  {
    if command -v ip >/dev/null 2>&1; then
      ip -4 -o addr show 2>/dev/null | awk \
        '$2 == "docker0" || $2 ~ /^br-/ \
         {split($4, a, "/"); print a[1]}'
    fi
    if command -v docker >/dev/null 2>&1; then
      local net
      for net in $(docker network ls -q 2>/dev/null); do
        docker network inspect "$net" --format \
          '{{.Driver}} {{range .IPAM.Config}}{{.Gateway}} {{end}}' \
          2>/dev/null | awk '$1 == "bridge" \
            {for (i=2;i<=NF;i++) print $i}'
      done
    fi
    container_host_gateway_ip
  } | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u | tr '\n' ' '
  echo
}

bridge_gateway_ip() {
  # First bridge gateway (compat / messages).
  local ips; ips="$(bridge_gateway_ips)"
  set -- $ips
  echo "${1:-172.17.0.1}"
}

proxy_fallback_guidance() {
  echo "refresh.sh: ollama: fallback options (no LAN exposure):" >&2
  echo "    bin/refresh.sh -d --ollama-host-network" >&2
  echo "      # container shares host network; web stays" >&2
  echo "      # on 127.0.0.1:8080, Ollama via 127.0.0.1:$OLLAMA_PORT" >&2
  echo "    bin/refresh.sh --diagnose   # full proxy/bridge detail" >&2
  echo "  Last resort only: OLLAMA_HOST=0.0.0.0:$OLLAMA_PORT" \
    "ollama serve (exposes Ollama to your LAN; firewall it)." >&2
}

ensure_ollama_proxy() {
  # Start or reuse the bridge proxy for loopback Ollama, bound
  # to EVERY docker bridge gateway (docker0 + compose network
  # gateway + any extra binds passed as arguments, e.g. the
  # container's host.docker.internal IP learned after up).
  # Sets OLLAMA_PROXY_BINDS (comma list)/BIND/PORT/PID.
  local dir; dir="$(proxy_dir)"
  OLLAMA_PROXY_PORT="${ALEDGER_OLLAMA_PROXY_PORT:-11435}"
  case "$OLLAMA_PROXY_PORT" in ''|*[!0-9]*)
    echo "refresh.sh: ollama proxy: bad" \
      "ALEDGER_OLLAMA_PROXY_PORT='$OLLAMA_PROXY_PORT'" >&2
    return 1 ;;
  esac
  if [ "$OLLAMA_PROXY_PORT" = "$OLLAMA_PORT" ]; then
    echo "refresh.sh: ollama proxy: listen port $OLLAMA_PROXY_PORT" \
      "equals Ollama port; set ALEDGER_OLLAMA_PROXY_PORT" >&2
    return 1
  fi
  local candidates="" b valid=""
  candidates="$(bridge_gateway_ips) $* ${OLLAMA_PROXY_EXTRA_BINDS:-}"
  candidates="$(printf '%s' "$candidates" | tr ', ' '\n\n' \
    | grep -v '^$' | sort -u | tr '\n' ' ')"
  for b in $candidates; do
    if "${PYTHON:-python3}" bin/aledger-ollama-proxy \
        --validate-bind "$b" >/dev/null 2>&1; then
      valid="$valid$b "
    else
      echo "refresh.sh: ollama proxy: skipping bind $b" \
        "(not a docker bridge address in 172.16.0.0/12;" \
        "never binding 0.0.0.0/LAN)" >&2
    fi
  done
  if [ -z "$valid" ]; then
    echo "refresh.sh: ollama proxy: refusing bind" \
      "${candidates% } (no docker bridge address in" \
      "172.16.0.0/12; never binding 0.0.0.0/LAN)" >&2
    return 1
  fi
  OLLAMA_PROXY_BINDS="$(printf '%s' "${valid% }" | tr ' ' ',')"
  OLLAMA_PROXY_BIND="${valid%% *}"
  local pid; pid="$(proxy_pid)"
  local state_binds=""
  [ -f "$dir/ollama-proxy.state" ] && state_binds="$(sed -n \
    's/^binds=//p' "$dir/ollama-proxy.state" | head -1)"
  [ -z "$state_binds" ] && [ -f "$dir/ollama-proxy.state" ] \
    && state_binds="$(sed -n 's/^bind=//p' \
         "$dir/ollama-proxy.state" | head -1)"
  local listening_all=1
  for b in $valid; do
    proxy_listening "$b" "$OLLAMA_PROXY_PORT" || listening_all=0
  done
  if proxy_pid_is_ours "$pid" \
      && [ "$state_binds" = "$OLLAMA_PROXY_BINDS" ] \
      && grep -qx "listen_port=$OLLAMA_PROXY_PORT" \
           "$dir/ollama-proxy.state" 2>/dev/null \
      && grep -qx "target_port=$OLLAMA_PORT" \
           "$dir/ollama-proxy.state" 2>/dev/null \
      && grep -qx "target_host=${OLLAMA_TARGET_HOST:-127.0.0.1}" \
           "$dir/ollama-proxy.state" 2>/dev/null \
      && [ "$listening_all" = 1 ]; then
    OLLAMA_PROXY_PID="$pid"
    echo "refresh.sh: ollama proxy: reusing pid $pid on" \
      "$OLLAMA_PROXY_BINDS:$OLLAMA_PROXY_PORT ->" \
      "${OLLAMA_TARGET_HOST:-127.0.0.1}:$OLLAMA_PORT (bridge only, no LAN)"
    return 0
  fi
  [ -n "$pid" ] && stop_ollama_proxy "stale or config changed"
  mkdir -p "$dir"
  echo "--- $(date '+%Y-%m-%d %H:%M:%S') refresh.sh starting" \
    "proxy $OLLAMA_PROXY_BINDS:$OLLAMA_PROXY_PORT ->" \
    "${OLLAMA_TARGET_HOST:-127.0.0.1}:$OLLAMA_PORT ---" >> "$dir/ollama-proxy.log"
  local bind_args=""
  for b in $valid; do bind_args="$bind_args --bind $b"; done
  # bind_args is validated IPs only; word-splitting intended.
  if command -v setsid >/dev/null 2>&1; then
    nohup setsid "${PYTHON:-python3}" bin/aledger-ollama-proxy \
      $bind_args \
      --listen-port "$OLLAMA_PROXY_PORT" \
      --target-host "${OLLAMA_TARGET_HOST:-127.0.0.1}" --target-port "$OLLAMA_PORT" \
      --pidfile "$dir/ollama-proxy.pid" \
      --state-file "$dir/ollama-proxy.state" \
      >> "$dir/ollama-proxy.log" 2>&1 < /dev/null &
  else
    nohup "${PYTHON:-python3}" bin/aledger-ollama-proxy \
      $bind_args \
      --listen-port "$OLLAMA_PROXY_PORT" \
      --target-host "${OLLAMA_TARGET_HOST:-127.0.0.1}" --target-port "$OLLAMA_PORT" \
      --pidfile "$dir/ollama-proxy.pid" \
      --state-file "$dir/ollama-proxy.state" \
      >> "$dir/ollama-proxy.log" 2>&1 < /dev/null &
  fi
  local i
  for i in $(seq 1 30); do
    listening_all=1
    for b in $valid; do
      proxy_listening "$b" "$OLLAMA_PROXY_PORT" \
        || listening_all=0
    done
    if [ "$listening_all" = 1 ]; then
      OLLAMA_PROXY_PID="$(proxy_pid)"
      echo "refresh.sh: ollama proxy: started pid" \
        "${OLLAMA_PROXY_PID:-?} on" \
        "$OLLAMA_PROXY_BINDS:$OLLAMA_PROXY_PORT ->" \
        "${OLLAMA_TARGET_HOST:-127.0.0.1}:$OLLAMA_PORT (bridge only, no LAN;" \
        "log $dir/ollama-proxy.log)"
      return 0
    fi
    sleep 0.1
  done
  echo "refresh.sh: ollama proxy: FAILED to listen on" \
    "$OLLAMA_PROXY_BINDS:$OLLAMA_PROXY_PORT; last log lines:" >&2
  tail -5 "$dir/ollama-proxy.log" >&2 2>/dev/null || true
  stop_ollama_proxy "failed start"
  return 1
}

reconcile_ollama_proxy_gateway() {
  # After compose up: learn the gateway the container actually
  # dials (host.docker.internal inside it). If the proxy is not
  # bound there (compose network gateway != docker0), restart
  # it bound to every bridge gateway including that one, BEFORE
  # probing. This is the Dec 25 failure: proxy healthy on
  # 172.17.0.1, container dialing its compose gateway, refused.
  [ "${OLLAMA_MODE:-}" = proxy ] || return 0
  CONTAINER_GATEWAY_IP="$(container_host_gateway_ip)"
  if [ -z "$CONTAINER_GATEWAY_IP" ]; then
    echo "refresh.sh: ollama: container host.docker.internal" \
      "resolution unknown (proxy binds ${OLLAMA_PROXY_BINDS:-?})"
    return 0
  fi
  echo "refresh.sh: ollama: container host.docker.internal ->" \
    "$CONTAINER_GATEWAY_IP (proxy binds ${OLLAMA_PROXY_BINDS:-?})"
  case ",${OLLAMA_PROXY_BINDS:-}," in
    *",$CONTAINER_GATEWAY_IP,"*) return 0 ;;
  esac
  echo "refresh.sh: ollama: gateway mismatch: container dials" \
    "$CONTAINER_GATEWAY_IP but proxy binds" \
    "${OLLAMA_PROXY_BINDS:-none}; rebinding proxy to all" \
    "bridge gateways including $CONTAINER_GATEWAY_IP"
  if ensure_ollama_proxy "$CONTAINER_GATEWAY_IP"; then
    export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PROXY_PORT"
  else
    OLLAMA_MODE="proxy-failed"
    echo "refresh.sh: ollama proxy: gateway rebind failed;" \
      "AI will be unreachable until a fallback is used" >&2
    proxy_fallback_guidance
  fi
}

proxy_status() {
  # Diagnose only: report, never start/stop.
  local dir pid; dir="$(proxy_dir)"; pid="$(proxy_pid)"
  echo "--- ollama bridge proxy ($dir) ---"
  if [ -f "$dir/ollama-proxy.state" ]; then
    sed 's/^/  /' "$dir/ollama-proxy.state"
  else
    echo "  no state file (proxy not started by refresh yet)"
  fi
  if proxy_pid_is_ours "$pid"; then
    echo "  pid $pid: running (ours)"
    local bind binds port
    binds="$(sed -n 's/^binds=//p' "$dir/ollama-proxy.state" 2>/dev/null | head -1)"
    [ -z "$binds" ] && binds="$(sed -n 's/^bind=//p' "$dir/ollama-proxy.state" 2>/dev/null | head -1)"
    bind="${binds%%,*}"
    port="$(sed -n 's/^listen_port=//p' "$dir/ollama-proxy.state" 2>/dev/null | head -1)"
    echo "  proxy binds: ${binds:-unknown}"
    if [ -n "$bind" ] && [ -n "$port" ] \
        && proxy_listening "$bind" "$port"; then
      echo "  listening: $binds:$port accepts TCP"
      if "${PYTHON:-python3}" bin/aledger-ollama-proxy \
          --probe-http "$bind:$port" >/dev/null 2>&1; then
        echo "  end-to-end: GET /api/tags via proxy -> 200" \
          "(Ollama answering behind proxy)"
      else
        echo "  end-to-end: /api/tags via proxy NOT answering" \
          "(Ollama down behind proxy?)"
      fi
    else
      echo "  listening: NO (pid alive but not accepting)"
    fi
  elif [ -n "$pid" ]; then
    echo "  pid $pid: stale/not ours (next refresh clears it)"
  else
    echo "  pid: none (loopback Ollama gets a proxy on refresh)"
  fi
  [ -f "$dir/ollama-proxy.log" ] && {
    echo "  log tail ($dir/ollama-proxy.log):"
    tail -5 "$dir/ollama-proxy.log" | sed 's/^/    /'
  }
  return 0
}

proxy_gateway_status() {
  # Diagnose: container's host.docker.internal IP vs proxy
  # binds, mismatch named plainly (Dec 25: proxy on docker0
  # 172.17.0.1, container dialing compose gateway, refused).
  local dir; dir="$(proxy_dir)"
  CONTAINER_GATEWAY_IP="$(container_host_gateway_ip)"
  local state_binds=""
  [ -f "$dir/ollama-proxy.state" ] && state_binds="$(sed -n \
    's/^binds=//p' "$dir/ollama-proxy.state" | head -1)"
  [ -z "$state_binds" ] && [ -f "$dir/ollama-proxy.state" ] \
    && state_binds="$(sed -n 's/^bind=//p' \
         "$dir/ollama-proxy.state" | head -1)"
  echo "--- ollama gateway check ---"
  echo "  container host.docker.internal -> ${CONTAINER_GATEWAY_IP:-unknown}"
  echo "  proxy binds: ${state_binds:-none (not started)}"
  DIAG_PROXY_MISMATCH=0
  if [ -n "$CONTAINER_GATEWAY_IP" ] && [ -n "$state_binds" ]; then
    case ",$state_binds," in
      *",$CONTAINER_GATEWAY_IP,"*)
        echo "  gateway: match (container dials a bound address)" ;;
      *)
        DIAG_PROXY_MISMATCH=1
        echo "  gateway: MISMATCH — container dials" \
          "$CONTAINER_GATEWAY_IP, proxy binds $state_binds;" \
          "container traffic is refused there. A refresh" \
          "rebinds the proxy to every bridge gateway" \
          "including $CONTAINER_GATEWAY_IP." ;;
    esac
  fi
}

write_host_network_override() {
  # --ollama-host-network fallback: generated compose override
  # (in $ALEDGER_DATA, never committed) + COMPOSE_FILE so every
  # existing `docker compose ...` call picks it up. Host network
  # means no port mapping, so the web MUST bind host loopback.
  local override="${ALEDGER_DATA:-$HOME/.aledger}/docker-compose.host-network.yml"
  mkdir -p "$(dirname "$override")"
  cat > "$override" <<EOF
# Generated by bin/refresh.sh --ollama-host-network. Do not edit;
# regenerated each run. Container shares the host network so it
# can reach loopback Ollama at 127.0.0.1:$OLLAMA_PORT directly.
# No ports mapping exists in host mode, so ALEDGER_WEB_HOST is
# pinned to 127.0.0.1: the web UI stays loopback-only.
services:
  aledger:
    network_mode: host
    ports: !override []
    extra_hosts: !override []
    environment:
      ALEDGER_OLLAMA_HOST: http://127.0.0.1:$OLLAMA_PORT
      ALEDGER_WEB_HOST: 127.0.0.1
EOF
  if [ -n "${COMPOSE_FILE:-}" ]; then
    case ":$COMPOSE_FILE:" in
      *":$override:"*) ;;
      *) export COMPOSE_FILE="$COMPOSE_FILE:$override" ;;
    esac
  else
    export COMPOSE_FILE="docker-compose.yml:$override"
  fi
  echo "refresh.sh: ollama: host-network override $override" \
    "(COMPOSE_FILE=$COMPOSE_FILE)"
}

detect_ollama() {
  # Auto-detect host Ollama port + bind so the container can
  # reach it: ALEDGER_OLLAMA_HOST env (explicit, respected),
  # OLLAMA_HOST env, config endpoint, ss listening socket, else
  # 11434. Loopback-only bind -> bridge proxy on :11435 (see
  # above); 0.0.0.0/bridge bind -> direct :<port>;
  # --ollama-host-network -> 127.0.0.1:<port> + override.
  # $1: manage (default; start/stop proxy) | report (diagnose;
  # never start/stop). Inside the container 127.0.0.1 is the
  # container itself, never the host.
  local manage="${1:-manage}"
  OLLAMA_PORT=""; OLLAMA_BIND=""; OLLAMA_BINDS=""; OLLAMA_SOURCE=""
  OLLAMA_MODE="unknown"; OLLAMA_PROXY_BIND=""; OLLAMA_PROXY_BINDS=""; OLLAMA_PROXY_PID=""
  OLLAMA_PROXY_PORT="${ALEDGER_OLLAMA_PROXY_PORT:-11435}"
  local explicit=0 bind_hint=""
  if [ -n "${ALEDGER_OLLAMA_HOST:-}" ]; then
    explicit=1
    OLLAMA_PORT="$(ollama_port_from "$ALEDGER_OLLAMA_HOST")"
    OLLAMA_SOURCE="ALEDGER_OLLAMA_HOST env (respected as-is)"
  elif [ -n "${OLLAMA_HOST:-}" ]; then
    OLLAMA_PORT="$(ollama_port_from "$OLLAMA_HOST")"
    OLLAMA_SOURCE="OLLAMA_HOST env"
    bind_hint="${OLLAMA_HOST#*://}"; bind_hint="${bind_hint%%/*}"
    bind_hint="${bind_hint%:*}"
  fi
  local cfg="${ALEDGER_DATA:-$HOME/.aledger}/config/aledger.yaml"
  if [ -z "$OLLAMA_PORT" ] && [ -f "$cfg" ]; then
    local ep
    ep="$(grep -E '^[[:space:]]*endpoint:' "$cfg" 2>/dev/null | head -1 | sed 's/.*endpoint:[[:space:]]*//; s/["'\'']//g' || true)"
    case "$ep" in
      *://127.0.0.1*|*://localhost*|*://\[::1\]*|*://host.docker.internal*)
        OLLAMA_PORT="$(ollama_port_from "$ep")"
        [ -n "$OLLAMA_PORT" ] && OLLAMA_SOURCE="config $cfg" ;;
      "") ;;
      *) echo "refresh.sh: ollama: config endpoint $ep is" \
           "non-local; local detection continues, endpoint" \
           "bridge proxy handles it" ;;
    esac
  fi
  local ss_all="" ss_lines=""
  OLLAMA_SS_LINE=""; OLLAMA_DETECT_DETAIL=""
  OLLAMA_TARGET_HOST="127.0.0.1"
  if command -v ss >/dev/null 2>&1; then
    ss_all="$(ss -ltnp 2>/dev/null || true)"
    # Some ss builds/permissions yield nothing for -ltnp; the
    # -tnlp spelling (David's) is the same query, try it too.
    [ -z "$ss_all" ] && ss_all="$(ss -tnlp 2>/dev/null || true)"
  fi
  if [ -n "$ss_all" ]; then
    # Process names: ollama, ollama_llama_server, ... (column may
    # be blank without permission — port match below covers it).
    ss_lines="$(printf '%s\n' "$ss_all" \
      | grep -iE 'ollama|llama_server' || true)"
    if [ -z "$OLLAMA_PORT" ] && [ -n "$ss_lines" ]; then
      local first_addr
      first_addr="$(printf '%s\n' "$ss_lines" | head -1 \
        | awk '{for (i=1;i<=NF;i++) if ($i ~ /:[0-9]+$/) {print $i; exit}}')"
      OLLAMA_PORT="$(ollama_port_from "$first_addr")"
      [ -n "$OLLAMA_PORT" ] && OLLAMA_SOURCE="listening socket (ss)"
    fi
  fi
  [ -z "$OLLAMA_PORT" ] && { OLLAMA_PORT=11434; OLLAMA_SOURCE="default"; }
  if [ -n "$ss_all" ]; then
    # Match by local port regardless of process-name visibility.
    local port_lines
    port_lines="$(ss_lines_for_port "$ss_all" "$OLLAMA_PORT")"
    [ -n "$port_lines" ] && ss_lines="$port_lines"
  fi
  if [ -n "$ss_lines" ]; then
    OLLAMA_SS_LINE="$(printf '%s\n' "$ss_lines" | head -1)"
    local line addr
    OLLAMA_BINDS=""
    while IFS= read -r line; do
      addr="$(ss_local_addr "$line" "$OLLAMA_PORT")"
      [ -n "$addr" ] && OLLAMA_BINDS="$OLLAMA_BINDS$addr "
    done <<EOF_SS
$ss_lines
EOF_SS
    OLLAMA_BINDS="$(printf '%s' "$OLLAMA_BINDS" | tr ' ' '\n' \
      | sort -u | tr '\n' ' ')"
    OLLAMA_BIND="$(printf '%s' "$OLLAMA_BINDS" | awk '{print $1}')"
    OLLAMA_DETECT_DETAIL="ss: $OLLAMA_SS_LINE"
  elif [ -n "$bind_hint" ]; then
    OLLAMA_BINDS="$bind_hint "; OLLAMA_BIND="$bind_hint"
    OLLAMA_DETECT_DETAIL="bind hint from OLLAMA_HOST env"
  fi
  if [ -z "$OLLAMA_BINDS" ]; then
    # Active fallback: Ollama may be running while ss parsing or
    # permissions hide it. Probe loopback /api/tags directly.
    local v4=0 v6=0
    ollama_tags_ok "http://127.0.0.1:$OLLAMA_PORT" && v4=1
    ollama_tags_ok "http://[::1]:$OLLAMA_PORT" && v6=1
    if [ "$v4" = 1 ] || [ "$v6" = 1 ]; then
      OLLAMA_BINDS=""
      [ "$v4" = 1 ] && OLLAMA_BINDS="127.0.0.1 "
      [ "$v6" = 1 ] && OLLAMA_BINDS="${OLLAMA_BINDS}[::1] "
      OLLAMA_BIND="$(printf '%s' "$OLLAMA_BINDS" | awk '{print $1}')"
      [ "$v4" = 0 ] && OLLAMA_TARGET_HOST="::1"
      OLLAMA_DETECT_DETAIL="curl /api/tags OK but ss missed it (loopback bind assumed)"
      echo "refresh.sh: ollama: curl /api/tags OK but ss missed" \
        "it; treating as loopback bind ${OLLAMA_BINDS% }"
    else
      OLLAMA_DETECT_DETAIL="ss: no :$OLLAMA_PORT listener; curl /api/tags on 127.0.0.1 and [::1]: no answer"
    fi
  fi
  case " $OLLAMA_BINDS " in
    *" 127."*) OLLAMA_TARGET_HOST="127.0.0.1" ;;
    *" [::1] "*) [ "$OLLAMA_TARGET_HOST" = "127.0.0.1" ] \
      && OLLAMA_TARGET_HOST="::1" ;;
  esac
  export OLLAMA_TARGET_HOST
  OLLAMA_MODEL="${ALEDGER_OLLAMA_MODEL:-}"
  if [ -z "$OLLAMA_MODEL" ] && [ -f "$cfg" ]; then
    # Local model only: a remote primary (e.g. Steve
    # gpt-oss:20b) must not become the local verdict model.
    OLLAMA_MODEL="$(PYTHONPATH=lib "${PYTHON:-python3}" -c '
import sys
from aledger.core import yamlmini
try:
    cfg = yamlmini.load(open(sys.argv[1]).read()) or {}
except Exception:
    cfg = {}
ollama = cfg.get("ollama") or {}
model = ""
for entry in ollama.get("endpoints") or []:
    if isinstance(entry, dict) and entry.get("id") == "local-default":
        model = entry.get("model") or ""
        break
print(model or ollama.get("model") or "")
' "$cfg" 2>/dev/null || true)"
  fi
  [ -z "$OLLAMA_MODEL" ] && OLLAMA_MODEL="qwen4:latest"
  # Pass the detected model (env > config > default) to compose so
  # the container and the verdict below always name the same model.
  ALEDGER_OLLAMA_MODEL="$OLLAMA_MODEL"
  export OLLAMA_PORT OLLAMA_BIND OLLAMA_BINDS OLLAMA_MODEL \
    ALEDGER_OLLAMA_MODEL
  echo "refresh.sh: ollama: port $OLLAMA_PORT ($OLLAMA_SOURCE), model $OLLAMA_MODEL"
  [ -n "$OLLAMA_BINDS" ] \
    && echo "refresh.sh: ollama: host bind(s) ${OLLAMA_BINDS% }:$OLLAMA_PORT"
  [ -n "$OLLAMA_DETECT_DETAIL" ] \
    && echo "refresh.sh: ollama: detect: $OLLAMA_DETECT_DETAIL"
  if [ "$explicit" = 1 ]; then
    OLLAMA_MODE="explicit"
    echo "refresh.sh: ollama: container endpoint" \
      "$ALEDGER_OLLAMA_HOST (explicit; proxy not managed)"
    export OLLAMA_MODE
    return 0
  fi
  # Classify binds: loopback-only needs the proxy; any wider
  # bind (0.0.0.0, [::], *, bridge/LAN-specific) is direct.
  local loopback_only=0 direct_bind=0 b
  if [ -n "$OLLAMA_BINDS" ]; then
    loopback_only=1
    for b in $OLLAMA_BINDS; do
      case "$b" in
        127.*|"[::1]"|::1|localhost) ;;
        *) loopback_only=0; direct_bind=1 ;;
      esac
    done
  fi
  if [ "$OLLAMA_HOST_NETWORK" = 1 ]; then
    OLLAMA_MODE="host-network"
    export ALEDGER_OLLAMA_HOST="http://127.0.0.1:$OLLAMA_PORT"
    echo "refresh.sh: ollama: --ollama-host-network: container" \
      "shares host network, endpoint $ALEDGER_OLLAMA_HOST"
    if [ "$manage" = manage ]; then
      stop_ollama_proxy "host-network mode needs no proxy"
      write_host_network_override
    fi
  elif [ "$loopback_only" = 1 ]; then
    echo "refresh.sh: ollama: loopback-only host bind;" \
      "container cannot reach it via host-gateway directly"
    if [ "${ALEDGER_OLLAMA_PROXY:-1}" = 0 ]; then
      OLLAMA_MODE="proxy-failed"
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
      echo "refresh.sh: ollama proxy: disabled via" \
        "ALEDGER_OLLAMA_PROXY=0; AI will be unreachable" >&2
      proxy_fallback_guidance
    elif [ "$manage" = report ]; then
      OLLAMA_MODE="proxy"
      OLLAMA_PROXY_BINDS="$(bridge_gateway_ips | tr ' ' ',' | sed 's/,$//')"
      OLLAMA_PROXY_BIND="${OLLAMA_PROXY_BINDS%%,*}"
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PROXY_PORT"
      echo "refresh.sh: ollama proxy: diagnose only, not" \
        "starting; a refresh would bind" \
        "$OLLAMA_PROXY_BINDS:$OLLAMA_PROXY_PORT ->" \
        "127.0.0.1:$OLLAMA_PORT, endpoint $ALEDGER_OLLAMA_HOST"
    elif ensure_ollama_proxy; then
      OLLAMA_MODE="proxy"
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PROXY_PORT"
    else
      OLLAMA_MODE="proxy-failed"
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
      echo "refresh.sh: ollama proxy: could not start; AI" \
        "will be unreachable until a fallback is used" >&2
      proxy_fallback_guidance
    fi
  elif [ "$direct_bind" = 1 ]; then
    OLLAMA_MODE="direct"
    export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
    echo "refresh.sh: ollama: reachable bind, direct endpoint" \
      "$ALEDGER_OLLAMA_HOST (no proxy needed)"
    [ "$manage" = manage ] \
      && stop_ollama_proxy "Ollama now binds wider; direct"
  else
    OLLAMA_MODE="unknown"
    export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
    echo "refresh.sh: ollama: not detected on host (ss and" \
      "curl /api/tags both silent — Ollama is probably stopped;" \
      "start it: ollama serve  # or: systemctl --user start" \
      "ollama; then bin/refresh.sh -d); endpoint" \
      "$ALEDGER_OLLAMA_HOST"
  fi
  export OLLAMA_MODE OLLAMA_PROXY_BIND OLLAMA_PROXY_BINDS OLLAMA_PROXY_PORT
  echo "refresh.sh: ollama: container endpoint $ALEDGER_OLLAMA_HOST (mode: $OLLAMA_MODE)"
}

probe_ollama_container() {
  # After up: probe Ollama FROM INSIDE the container (/api/tags
  # + model) and print a plain verdict. Never fails the refresh
  # (AI is optional).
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
  AI_VERDICT="unreachable at $ALEDGER_OLLAMA_HOST (mode ${OLLAMA_MODE:-unknown})"
  case "$out" in
    MODELS:*"$OLLAMA_MODEL"*)
      AI_VERDICT="reachable from container (mode ${OLLAMA_MODE:-unknown}); model $OLLAMA_MODEL present"
      if [ "${OLLAMA_MODE:-}" = proxy ]; then
        echo "refresh.sh: AI verdict: Ollama reachable from" \
          "container via bridge proxy" \
          ":$OLLAMA_PROXY_PORT -> ${OLLAMA_TARGET_HOST:-127.0.0.1}:$OLLAMA_PORT" \
          "(loopback Ollama, no LAN exposure); model" \
          "$OLLAMA_MODEL present"
      else
        echo "refresh.sh: AI verdict: Ollama reachable from container; model $OLLAMA_MODEL present"
      fi ;;
    MODELS:*)
      AI_VERDICT="reachable from container but model $OLLAMA_MODEL missing (ollama pull $OLLAMA_MODEL)"
      echo "refresh.sh: AI verdict: Ollama reachable from container but model $OLLAMA_MODEL missing" >&2
      echo "  fix: ollama pull $OLLAMA_MODEL  (fallback: ollama pull qwen2.5:3b)" >&2 ;;
    *)
      echo "refresh.sh: AI verdict: Ollama UNREACHABLE from container at $ALEDGER_OLLAMA_HOST" >&2
      case "${OLLAMA_MODE:-}" in
        proxy)
          echo "  next: bin/refresh.sh -d  # rebinds proxy" \
            "to the container gateway (host.docker.internal)" \
            "plus every bridge gateway, then re-probes;" \
            "detail: bin/refresh.sh --diagnose" >&2 ;;
        proxy-failed)
          echo "  next: bin/refresh.sh -d --ollama-host-network" >&2 ;;
        host-network)
          echo "  next: start Ollama (ollama serve); check" \
            "curl http://127.0.0.1:$OLLAMA_PORT/api/tags" >&2 ;;
        *)
          echo "  next: start Ollama (ollama serve), then" \
            "bin/refresh.sh -d; detail:" \
            "bin/refresh.sh --diagnose" >&2 ;;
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
    have_container=1
    local cstate
    cstate="$(docker container inspect aledger \
      --format '{{.State.Status}}' 2>/dev/null || echo unknown)"
    echo "container aledger: present (state: $cstate)"
    DIAG_CONTAINER="$cstate"
  else
    echo "container aledger: MISSING (never started)"
    DIAG_CONTAINER="missing (never started)"
  fi
  [ "$have_image" = 0 ] && DIAG_CONTAINER="never built (no image, no container)"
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
  echo "--- curl http://127.0.0.1:8080/api/health (default organization) ---"
  # No ?organization= on purpose: the server resolves the
  # configured default. (Dec 24 bug: diagnose hard-coded
  # ?household=household-1, probing a nonexistent org and
  # reporting degraded for a healthy install.)
  local health_body="" health_rc=0
  health_body="$(curl -sS --max-time 5 \
    "http://127.0.0.1:8080/api/health" 2>&1)" || health_rc=$?
  if [ "$health_rc" = 0 ] && [ -n "$health_body" ]; then
    printf '%s\n' "$health_body"
    local parsed
    parsed="$(printf '%s' "$health_body" | "${PYTHON:-python3}" -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("unparseable health body"); raise SystemExit
err = d.get("journal_error") or {}
print("{}|{}|{}|{}|{}".format(
    d.get("status", "?"), d.get("organization", "?"),
    err.get("error", ""), err.get("message", ""),
    d.get("next_command") or ""))
' 2>/dev/null || true)"
    local h_status h_org h_err h_msg h_next
    IFS='|' read -r h_status h_org h_err h_msg h_next <<EOF_H
$parsed
EOF_H
    if [ "$h_status" = ok ]; then
      DIAG_JOURNAL="ok (organization $h_org)"
    elif [ -n "$h_err" ]; then
      DIAG_JOURNAL="degraded [$h_err] $h_msg (organization $h_org)"
      [ -n "$h_next" ] && DIAG_NEXT="$h_next"
    else
      DIAG_JOURNAL="degraded, no journal_error detail (organization $h_org)"
    fi
    echo "journal verdict: $DIAG_JOURNAL"
    [ -n "${h_next:-}" ] && echo "journal next: $h_next"
  else
    printf '%s\n' "$health_body"
    echo "refresh.sh: health curl failed (see above)"
    DIAG_JOURNAL="unknown (health endpoint unreachable)"
  fi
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
  step "diagnose: ollama detect + proxy status + container probe"
  detect_ollama report
  proxy_status
  local ep_diag=""
  ep_diag="$(PYTHONPATH=lib "${PYTHON:-python3}" \
    -m aledger.services.ai_proxy_manager diagnose 2>&1 || true)"
  printf '%s\n' "$ep_diag"
  case "$ep_diag" in
    *"next: bin/refresh.sh -d"*)
      [ -z "$DIAG_NEXT" ] && DIAG_NEXT="bin/refresh.sh -d  # starts/rebinds AI endpoint bridge proxies" ;;
  esac
  [ "$have_container" = 1 ] && proxy_gateway_status
  if [ "$have_container" = 1 ]; then
    probe_ollama_container
  else
    echo "refresh.sh: ollama: no container to probe from yet"
  fi
  probe_build_network
  # --- overall verdict: one screen, one next command ---
  step "diagnose: overall verdict"
  echo "container:     $DIAG_CONTAINER"
  echo "journal:       $DIAG_JOURNAL"
  if [ -n "$AI_VERDICT" ]; then DIAG_AI="$AI_VERDICT"
  elif [ "${OLLAMA_MODE:-}" = unknown ]; then
    DIAG_AI="unreachable: Ollama not detected on host (probably stopped)"
  else
    DIAG_AI="mode ${OLLAMA_MODE:-unknown}, endpoint ${ALEDGER_OLLAMA_HOST:-?} (no container probe)"
  fi
  echo "AI (Ollama):   $DIAG_AI"
  echo "build network: $DIAG_BUILD"
  local next_cmd="$DIAG_NEXT"
  if [ "$have_image" = 0 ] && [ "$have_container" = 0 ]; then
    next_cmd="bin/refresh.sh -d"
  elif [ "$DIAG_CONTAINER" != running ]; then
    next_cmd="bin/refresh.sh -d"
  elif [ "$DIAG_PROXY_MISMATCH" = 1 ]; then
    next_cmd="bin/refresh.sh -d  # rebinds the Ollama proxy to the container gateway $CONTAINER_GATEWAY_IP (already engaged on the wrong bridge)"
  elif [ -z "$next_cmd" ]; then
    case "$DIAG_AI" in
      reachable*) next_cmd="none — container, journal, and AI are healthy" ;;
      *"not detected"*)
        next_cmd="ollama serve  # or: systemctl --user start ollama; then bin/refresh.sh -d" ;;
      *"mode proxy"*) next_cmd="bin/refresh.sh -d  # proxy engaged but container refused; rebinds to container gateway + re-probes" ;;
      *) next_cmd="bin/refresh.sh -d  # engages the Ollama bridge proxy if Ollama is running" ;;
    esac
  else
    case "$next_cmd" in
      "aledger "*) next_cmd="bin/$next_cmd" ;;
    esac
  fi
  echo "next command:  $next_cmd"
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
  ai_endpoint_proxy ensure
  # --down stopped the proxy above; this refresh brings the
  # container back up, so re-ensure it (fresh pid) before build.
  if [ "$DOWN" = 1 ] && [ "${OLLAMA_MODE:-}" = proxy ]; then
    if ensure_ollama_proxy; then
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PROXY_PORT"
    else
      OLLAMA_MODE="proxy-failed"
      export ALEDGER_OLLAMA_HOST="http://host.docker.internal:$OLLAMA_PORT"
      echo "refresh.sh: ollama proxy: restart after --down" \
        "failed; AI will be unreachable" >&2
      proxy_fallback_guidance
    fi
  fi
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
          "http://127.0.0.1:8080/api/health" >/dev/null 2>&1; then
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
    reconcile_ollama_proxy_gateway
    ai_endpoint_proxy after-up
    probe_ollama_container
    [ "$LOGS" = 1 ] && docker compose logs -f
  else
    step "4/4 up: docker compose up (foreground, Ctrl-C to stop; image built above)"
    docker compose up
  fi
fi
echo; echo "refresh.sh: done."
