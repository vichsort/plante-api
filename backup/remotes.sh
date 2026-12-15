# shellcheck shell=bash disable=SC2034
# Sourced by the other scripts: where the photos are ($IMAGES) and where the backup goes ($BACKUP).
# The rclone remotes exist only in this process's environment: no key in a file or an argument.

: "${BACKUP_R2_ENDPOINT:?}" "${BACKUP_R2_BUCKET:?}" "${BACKUP_R2_KEY_ID:?}" "${BACKUP_R2_SECRET:?}"

# Lists compared with `comm` need the same order everywhere
export LC_ALL=C

s3_remote() {
  local name="$1" provider="$2" endpoint="$3" region="$4" key_id="$5" secret="$6"
  export "RCLONE_CONFIG_${name}_TYPE=s3"
  export "RCLONE_CONFIG_${name}_PROVIDER=$provider"
  export "RCLONE_CONFIG_${name}_ENDPOINT=$endpoint"
  export "RCLONE_CONFIG_${name}_REGION=$region"
  export "RCLONE_CONFIG_${name}_ACCESS_KEY_ID=$key_id"
  export "RCLONE_CONFIG_${name}_SECRET_ACCESS_KEY=$secret"
  # The keys only read and write objects: they may not look at the bucket itself
  export "RCLONE_CONFIG_${name}_NO_CHECK_BUCKET=true"
}

s3_remote BACKUP Cloudflare "$BACKUP_R2_ENDPOINT" auto "$BACKUP_R2_KEY_ID" "$BACKUP_R2_SECRET"
BACKUP="BACKUP:$BACKUP_R2_BUCKET"

if [[ "${STORAGE_BACKEND:-local}" == s3 ]]; then
  if [[ -n "${S3_ENDPOINT_URL:-}" ]]; then provider=Other; else provider=AWS; fi
  s3_remote IMAGES "$provider" "${S3_ENDPOINT_URL:-}" "${AWS_REGION:?}" "${AWS_ACCESS_KEY_ID:?}" "${AWS_SECRET_ACCESS_KEY:?}"
  IMAGES="IMAGES:${S3_BUCKET:?}"
else
  IMAGES=/images
fi
