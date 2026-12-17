#!/bin/sh
set -eu

MEDIA_WORKSPACE_DIR="${MEDIA_WORKSPACE_DIR:-/app/workspace}"
MEDIA_DATA_DIR="${MEDIA_DATA_DIR:-/app/data}"
export MEDIA_WORKSPACE_DIR MEDIA_DATA_DIR

# When PaaS platforms (Railway/Render) mount a persistent volume as root,
# ensure writable ownership for appuser (uid 1000) without slow recursive chown on every boot.
ensure_owner() {
  dir="$1"
  [ -z "$dir" ] && return 0
  mkdir -p "$dir"
  owner="$(stat -c '%u' "$dir" 2>/dev/null || echo '')"
  if [ "$owner" != "1000" ]; then
    chown -R 1000:1000 "$dir"
  fi
}

if [ "$(id -u)" = "0" ]; then
  if [ -d /app/storage ]; then
    chown 1000:1000 /app/storage || true
  fi
  ensure_owner "$MEDIA_WORKSPACE_DIR"
  ensure_owner "$MEDIA_DATA_DIR"
  ensure_owner "${FASTER_WHISPER_DOWNLOAD_ROOT:-}"
  ensure_owner "${HF_HOME:-}"
  exec gosu 1000:1000 "$0" "$@"
fi

mkdir -p "$MEDIA_WORKSPACE_DIR" "$MEDIA_DATA_DIR"
if [ -n "${FASTER_WHISPER_DOWNLOAD_ROOT:-}" ]; then
  mkdir -p "$FASTER_WHISPER_DOWNLOAD_ROOT"
fi

# Allow explicit command overrides (e.g. docker-compose media-worker or alembic)
if [ "$#" -gt 0 ]; then
  exec "$@"
fi

if [ "${RUN_MIGRATIONS_ON_START:-false}" = "true" ]; then
  echo "[start] Running Alembic database migrations..."
  alembic -c backend/alembic.ini upgrade head
fi

PORT="${PORT:-8000}"
FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}"

if [ "${RUN_COMBINED_WORKER:-false}" = "true" ]; then
  echo "[start] Starting combined web-api (port ${PORT}) + media-worker..."

  python -m backend.app.worker &
  WORKER_PID=$!

  uvicorn backend.app.main:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips "$FORWARDED_ALLOW_IPS" &
  WEB_PID=$!

  shutdown_all() {
    echo "[start] Received shutdown signal; stopping web-api and media-worker..."
    kill -TERM "$WEB_PID" "$WORKER_PID" 2>/dev/null || true
    wait "$WEB_PID" 2>/dev/null || true
    wait "$WORKER_PID" 2>/dev/null || true
    exit 0
  }

  trap shutdown_all TERM INT

  while kill -0 "$WEB_PID" 2>/dev/null && kill -0 "$WORKER_PID" 2>/dev/null; do
    sleep 2
  done

  echo "[start] A managed process exited unexpectedly; terminating container..."
  kill -TERM "$WEB_PID" "$WORKER_PID" 2>/dev/null || true
  wait "$WEB_PID" 2>/dev/null || true
  wait "$WORKER_PID" 2>/dev/null || true
  exit 1
fi

exec uvicorn backend.app.main:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"
