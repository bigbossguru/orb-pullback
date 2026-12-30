#!/bin/sh
# Ensure named volumes are writable by appuser, then drop privileges.
set -eu
if [ "$(id -u)" = "0" ]; then
  mkdir -p /app/data/candles /app/data/cache /app/state /app/reports/annotations
  chown -R appuser:appuser /app/data /app/state /app/reports 2>/dev/null || true
  exec gosu appuser "$@"
fi
exec "$@"
