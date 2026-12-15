#!/usr/bin/env bash
# Brings the database and the photos back from the backup bucket (docs/deployment.md#backup).
#
#   restore.sh <file with the age private key> [dump name, e.g. 2026-12-15T063000Z.dump.age]
#
# Without a name, the latest dump. It only writes to an empty database.
set -euo pipefail

if (($# < 1 || $# > 2)); then
  echo "usage: $0 <age private key file> [dump name]" >&2
  exit 2
fi
key="$1" dump="${2:-}"

# shellcheck source=backup/remotes.sh
source "$(dirname "$0")/remotes.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

tables="$(psql -Atc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")"
if ((tables > 0)); then
  echo "restore: the database $PGDATABASE is not empty; nothing was changed" >&2
  exit 1
fi

if [[ -z "$dump" ]]; then
  dump="$(rclone lsf --files-only "$BACKUP/db" | sort | tail -n 1)"
  [[ -n "$dump" ]] || { echo "restore: no dump in the bucket" >&2; exit 1; }
fi
rclone copyto "$BACKUP/db/$dump" "$work/dump.age"
age -d -i "$key" -o "$work/dump" "$work/dump.age"
pg_restore --no-owner --exit-on-error --single-transaction -d "$PGDATABASE" "$work/dump"
echo "database: $dump"

rclone copy "$BACKUP" "$work/encrypted" --include "/photos/**"
count=0
while IFS= read -r -d '' photo; do
  target="$work/plain/${photo#"$work/encrypted/photos/"}"
  target="${target%.age}"
  mkdir -p "$(dirname "$target")"
  age -d -i "$key" -o "$target" "$photo"
  rm "$photo"
  count=$((count + 1))
done < <(find "$work/encrypted" -type f -print0 2>/dev/null)
if ((count > 0)); then
  rclone copy "$work/plain" "$IMAGES"
  # The app's user has to own what came back. A new volume belongs to root, so the folder's owner is
  # only right when nobody says who it is.
  if [[ "$IMAGES" == /* ]]; then chown -R "${IMAGES_OWNER:-$(stat -c %u:%g "$IMAGES")}" "$IMAGES"; fi
fi
echo "photos: $count restored"
