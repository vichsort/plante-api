#!/usr/bin/env bash
# The container's process: one backup a day, at BACKUP_AT in the container's time zone (TZ).
set -euo pipefail

# shellcheck source=backup/remotes.sh
source "$(dirname "$0")/remotes.sh"
at="${BACKUP_AT:-03:30}"

# A wrong key or bucket shows now, not in the middle of the night
age -r "${BACKUP_AGE_RECIPIENT:?}" </dev/null >/dev/null
rclone lsf --max-depth 1 "$BACKUP" >/dev/null

while true; do
  now="$(date +%s)"
  next="$(date -d "$(date +%Y-%m-%d) $at" +%s)"
  ((next > now)) || next=$((next + 86400))
  echo "backup: next run at $(date -d "@$next" '+%Y-%m-%d %H:%M %Z')"
  sleep $((next - now))
  backup.sh || true # already logged and sent to the monitor; tomorrow tries again
done
