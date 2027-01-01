#!/usr/bin/env bash
# Dump the database in DATABASE_URL to an encrypted file: backup-db.sh OUT_FILE
#
# Restore (asks for the passphrase):
#   gpg --decrypt OUT_FILE | pg_restore --no-owner --no-privileges --dbname "$EMPTY_DATABASE_URL"
set -euo pipefail

out=${1:?usage: backup-db.sh OUT_FILE}
: "${DATABASE_URL:?}"
# The file ends up where anyone can download it, so only a random passphrase will do.
if [ "${#BACKUP_PASSPHRASE}" -lt 40 ]; then
  echo "BACKUP_PASSPHRASE must be at least 40 characters: openssl rand -base64 32" >&2
  exit 1
fi

# The app's URL names the asyncpg driver; pg_dump wants plain libpq, without Neon's pooler.
url=$(sed -E 's/^postgres(ql)?(\+asyncpg)?:/postgresql:/; s/([?&])ssl=/\1sslmode=/; s/-pooler\././' <<<"$DATABASE_URL")

dump=$(mktemp)
trap 'rm -f "$dump"' EXIT
pg_dump --dbname "$url" --format=custom --no-owner --no-privileges >"$dump"
# Fail here, not on the day it is needed, if the dump is unreadable or has no users table.
grep -q "TABLE DATA public users " <<<"$(pg_restore --list "$dump")"
gpg --batch --yes --pinentry-mode loopback --passphrase-fd 3 --symmetric \
  --cipher-algo AES256 --output "$out" "$dump" 3<<<"$BACKUP_PASSPHRASE"
echo "Encrypted backup written: $(stat -c %s "$out") bytes"
