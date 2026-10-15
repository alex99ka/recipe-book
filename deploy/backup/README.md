# Daily backup to Google Drive

`backup.py` runs on the Pi every night at 03:30 and puts two encrypted files in
the Drive folder **ספר מתכונים גיבוי**, keeping 30 days:

- `recipes-db-<date>.dump.enc`: the recipe server's Postgres (books, cookbooks,
  friends, comments, prices, ratings, Hebrew).
- `mealie-<date>.zip.enc`: Mealie's own backup (recipes and photos).

The Pi runs from an SD card, and on 2026-10-15 a power cut corrupted Mealie's
image, so this is the copy that survives the card.

## Set up (once)

1. Google Cloud console, project `alex-todo-shopping`:
   enable the **Google Drive API**; create an OAuth client of type **Desktop app**;
   on the OAuth consent screen set publishing status to **In production**
   (the `drive.file` scope needs no review; in "Testing" the token dies after 7 days).
2. On the PC: `python drive_token.py <client_id> <client_secret>`, sign in, copy the 3 lines.
3. On the Pi: create `~/docker/recipe-backup/.env` from `.env.example` (mode 600) with
   those lines and a `BACKUP_PASSPHRASE` you also keep in your password manager.
4. Cron: `30 3 * * * /usr/bin/python3 /home/alex99ka/docker/recipe-backup/backup.py >> /home/alex99ka/docker/recipe-backup/backup.log 2>&1`

## Restore

- Check a backup restores: `python3 backup.py --verify` (newest pair from Drive →
  decrypt → restored into a throwaway Postgres; reads Mealie's zip).
- Decrypt by hand: `openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in X.enc -out X`
- Postgres: `docker exec -i recipe-db pg_restore -U recipes -d recipes --clean --no-owner < recipes-db-<date>.dump`
- Mealie: Admin → Backups → upload the zip → Restore.
