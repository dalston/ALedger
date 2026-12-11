#!/bin/sh
# ALedger container entrypoint — runs as root, fixes /data ownership,
# then drops to the `aledger` user before starting the app.
#
# Why: the image runs as uid 1000, but a host $ALEDGER_DATA volume is
# owned by the host user, whose uid is not always 1000 (and may be
# root-owned if it was created by an earlier root-run container).
# Without this, the app crashes on first boot with:
#   PermissionError: [Errno 13] Permission denied: '/data/config'
#   (from web_token() creating $ALEDGER_DATA/config/.web-token)
#
# Env: ALEDGER_DATA (default /data), ALEDGER_UID / ALEDGER_GID.
# When ALEDGER_UID/GID are unset, they are inferred from the owner
# of the bind-mounted $DATA — i.e. the host user who owns
# ~/.aledger. That is the whole point: the container must write
# with the permissions of the user running it, never steal the
# directory to a hard-coded 1000:1000 (which then locks the host
# user out: `bin/aledger init --example` -> Permission denied).
# NOTE: compose ${UID}/${GID} do NOT work for this — UID is an
# unexported bash builtin and GID is not a bash variable at all,
# so docker compose always saw them as empty and defaulted to 1000.
set -eu
DATA="${ALEDGER_DATA:-/data}"
UID_WANT="${ALEDGER_UID:-}"
GID_WANT="${ALEDGER_GID:-}"
if [ -z "$UID_WANT" ] && [ -d "$DATA" ]; then
  UID_WANT="$(stat -c '%u' "$DATA" 2>/dev/null || echo 1000)"
  [ "$UID_WANT" = "0" ] && UID_WANT=1000
fi
if [ -z "$GID_WANT" ] && [ -d "$DATA" ]; then
  GID_WANT="$(stat -c '%g' "$DATA" 2>/dev/null || echo 1000)"
  [ "$GID_WANT" = "0" ] && GID_WANT=1000
fi
UID_WANT="${UID_WANT:-1000}"
GID_WANT="${GID_WANT:-1000}"

# Container web bind: listen on all interfaces so Docker port-mapping
# (which forwards to the container eth0, not loopback) can reach the
# server. Host exposure is still limited by the -p mapping
# (127.0.0.1:8080:8080). An explicit ALEDGER_WEB_HOST wins.
export ALEDGER_IN_DOCKER=1
: "${ALEDGER_WEB_HOST:=0.0.0.0}"
export ALEDGER_WEB_HOST

# Only fix ownership when we are root and /data exists and is a directory.
if [ "$(id -u)" = "0" ] && [ -d "$DATA" ]; then
  # Match the container user's uid/gid to the host user's, so volume
  # writes work even when the host uid is not 1000.
  if [ "$UID_WANT" != "1000" ]; then
    usermod -u "$UID_WANT" aledger 2>/dev/null || true
  fi
  if [ "$GID_WANT" != "1000" ]; then
    groupmod -g "$GID_WANT" aledger 2>/dev/null || true
  fi
  mkdir -p "$DATA/config" "$DATA/logs" "$DATA/metrics" "$DATA/cache" \
    "$DATA/organizations"
  # Fix only files/dirs whose ownership is wrong (mixed ownership
  # happens when an earlier root/1000 container wrote into a
  # host-owned tree). Correctly-owned files are not touched.
  find "$DATA" \( ! -uid "$UID_WANT" -o ! -gid "$GID_WANT" \) \
    -exec chown "$UID_WANT:$GID_WANT" {} + 2>/dev/null || true
  chmod 755 "$DATA" 2>/dev/null || true
  echo "aledger entrypoint: /data owned by $UID_WANT:$GID_WANT" \
    "(host bind-mount user)"
fi

# Drop privileges and run the app as `aledger` (never as root).
if [ "$(id -u)" = "0" ]; then
  if command -v runuser >/dev/null 2>&1; then
    exec runuser -u aledger -- "$@"
  else
    exec su aledger -s /bin/sh -c 'exec "$@"' _ "$@"
  fi
fi
exec "$@"
