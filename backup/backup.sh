#!/usr/bin/env bash
# Saves the database and the photos, encrypted, to the backup bucket (docs/deployment.md#backup):
#
#   db/<time>.dump.age             one per run, kept for 30 days
#   photos/<key>.age               every photo the app has; each run only sends the new ones
#   deleted/<day>/photos/<key>.age photos the app removed, kept for 30 days: someone who deletes
#                                  their account leaves the backup too
set -euo pipefail

work="$(mktemp -d)"
finish() {
  local status=$?
  rm -rf "$work"
  if [[ -n "${BACKUP_PING_URL:-}" ]]; then
    local path=""
    ((status == 0)) || path=/fail
    curl -fsS -m 10 --retry 3 -o /dev/null "$BACKUP_PING_URL$path" || echo "backup: the monitor did not answer" >&2
  fi
  ((status == 0)) && echo "backup: done" || echo "backup: FAILED" >&2
}
trap finish EXIT

# shellcheck source=backup/remotes.sh
source "$(dirname "$0")/remotes.sh"
: "${BACKUP_AGE_RECIPIENT:?}"
KEEP_DAYS=30

now="$(date -u +%s)"
today="$(date -u -d "@$now" +%Y-%m-%d)"
# Names start with the day, so comparing text compares dates
oldest="$(date -u -d "@$((now - KEEP_DAYS * 86400))" +%Y-%m-%d)"

# 1. The database, before the photos: every photo it mentions is already there
dump="$(date -u -d "@$now" +%Y-%m-%dT%H%M%SZ).dump.age"
pg_dump --format=custom | age -r "$BACKUP_AGE_RECIPIENT" -o "$work/$dump"
rclone copyto "$work/$dump" "$BACKUP/db/$dump"
echo "database: db/$dump"

# 2. The photos. A photo never changes once written, so comparing names is enough
list() { rclone lsf -R --files-only "$@" | sort; }
list "$IMAGES" >"$work/present"
# The app may still be writing a very recent one; it goes in the next run
if [[ "$IMAGES" == /* ]]; then list "$IMAGES" --min-age 10m >"$work/ready"; else cp "$work/present" "$work/ready"; fi
list "$BACKUP" --include "/photos/**" | sed -e 's|^photos/||' -e 's|\.age$||' | sort >"$work/saved"

if [[ ! -s "$work/present" && -s "$work/saved" ]]; then
  echo "photos: the app has no photos and the backup does; is the volume mounted? Nothing was removed" >&2
  exit 1
fi

comm -23 "$work/ready" "$work/saved" >"$work/new"
comm -13 "$work/present" "$work/saved" >"$work/removed"

# rclone takes an empty list as "everything"
if [[ -s "$work/new" ]]; then
  rclone copy "$IMAGES" "$work/plain" --files-from-raw "$work/new"
  # What was copied, not the list: a photo may have been removed in between
  (cd "$work/plain" && find . -type f -print0) | while IFS= read -r -d '' photo; do
    mkdir -p "$(dirname "$work/encrypted/$photo")"
    age -r "$BACKUP_AGE_RECIPIENT" -o "$work/encrypted/$photo.age" "$work/plain/$photo"
    rm "$work/plain/$photo"
  done
  if [[ -d "$work/encrypted" ]]; then rclone copy "$work/encrypted" "$BACKUP/photos"; fi
fi
if [[ -s "$work/removed" ]]; then
  sed 's|$|.age|' "$work/removed" >"$work/removed.age"
  rclone move "$BACKUP/photos" "$BACKUP/deleted/$today/photos" --files-from-raw "$work/removed.age"
fi
echo "photos: $(wc -l <"$work/new") new, $(wc -l <"$work/removed") removed"

# 3. Last, so that only a run that saved everything deletes: what is over 30 days old
list "$BACKUP" --include "/db/**" --include "/deleted/**" |
  awk -v oldest="$oldest" '{ split($0, part, "/"); if (substr(part[2], 1, 10) < oldest) print }' >"$work/expired"
if [[ -s "$work/expired" ]]; then
  rclone delete "$BACKUP" --files-from-raw "$work/expired"
fi
echo "expired: $(wc -l <"$work/expired")"

echo "bucket: $(rclone size "$BACKUP" | tr '\n' ' ')"
