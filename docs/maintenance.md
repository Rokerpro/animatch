# Scheduled maintenance

`.github/workflows/maintenance.yml` runs three jobs against the production database:

- **Daily:** an encrypted backup, kept for 14 days, and removal of activity events older than `REC_EVENTS_RETENTION_DAYS`
- **Mondays:** a catalog sync, which refreshes scores, streaming links and trailers and adds newly popular titles

They are off until you set them up.

## Turn it on

1. Make a passphrase and save it in your password manager. Without it the backups cannot be opened.

   ```bash
   openssl rand -base64 32
   ```

2. Add the secrets. Each command asks for the value, so it stays out of your shell history.

   ```bash
   gh secret set DATABASE_URL        # the same value as on Render
   gh secret set BACKUP_PASSPHRASE
   ```

3. Turn it on and run a first backup:

   ```bash
   gh variable set MAINTENANCE_ENABLED --body true
   gh workflow run maintenance.yml -f job=backup
   ```

The activity cleanup uses the default of 365 days. If you changed `REC_EVENTS_RETENTION_DAYS` on Render, set the same value in the workflow first.

To stop everything: `gh variable set MAINTENANCE_ENABLED --body false`.

This repository is public, so anyone signed in to GitHub can download the backup files. They are encrypted with AES-256, and the script refuses a short passphrase. Never reuse a password here.

GitHub pauses scheduled jobs after 60 days without a commit and sends an email when it does.

## Restore a backup

Restore into an **empty** database first, check it, and only then point Render at it.

```bash
gh run list --workflow maintenance.yml --branch main
gh run download RUN_ID --name database-backup
gpg --decrypt --output animatch.dump animatch.dump.gpg
pg_restore --no-owner --no-privileges --dbname "$EMPTY_DATABASE_URL" animatch.dump
rm animatch.dump
```

Always give a run id from that list. Without one, `gh` searches every run, including files uploaded by pull requests from strangers. **If gpg does not ask for the passphrase, stop:** the file is not one of these backups.

You need PostgreSQL client tools 17 or newer.

Use a plain `postgresql://...?sslmode=require` URL here, not the `postgresql+asyncpg://` form the app uses.

An error about `transaction_timeout` means the new database runs PostgreSQL 16 or older. It is harmless: the data is restored.
