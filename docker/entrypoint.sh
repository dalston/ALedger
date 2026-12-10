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
# Env: ALEDGER_DATA (default /data), ALEDGER_UID / ALEDGER_GID
# (default 1000; docker-compose.yml sets them from $UID/$GID).
set -eu
DATA="${ALEDGER_DATA:-/data}"
UID_WANT="${ALEDGER_UID:-1000}"
GID_WANT="${ALEDGER_GID:-1000}"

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
  # chown only if needed — cheap check, avoids touching every file
  # on every restart when ownership is already right.
  OWNER="$(stat -c '%u:%g' "$DATA" 2>/dev/null || echo "?")"
  if [ "$OWNER" != "$UID_WANT:$GID_WANT" ]; then
    chown -R "$UID_WANT:$GID_WANT" "$DATA"
  fi
  chmod 755 "$DATA" 2>/dev/null || true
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
