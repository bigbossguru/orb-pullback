#!/bin/sh
set -e
# Ensure volume mounts are writable by appuser, then drop privileges.
for d in /app/data /app/state /app/reports; do
  mkdir -p "$d"
  chown -R appuser:appuser "$d" 2>/dev/null || true
done
exec gosu appuser "$@"
