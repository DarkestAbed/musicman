# musicman runbook

Day-2 operations: backups, upgrades, recovering files, troubleshooting. Setup is in the [README](README.md).
Commands run from the repository folder on the server, next to `compose.yaml` and `.env`.

## Where things live

| What | Host folder (`.env`) | In the containers |
|---|---|---|
| New files to review | `INCOMING_DIR` | business: `/srv/incoming` |
| The library | `MUSIC_DIR` | business: `/srv/music` |
| Removed files (restorable) | `REMOVED_DIR` | business: `/srv/removed` |
| Copy targets (folders on the server) | `TARGETS_DIR` | business: `/srv/targets` |
| USB drives | `MEDIA_DIR` (default `/media`) | business: `/srv/media` |
| Database (SQLite, WAL) | `DATA_DIR` | data: `/data/musicman.db` |

The music files are the source of truth for tags; the database holds statuses, suggestions, duplicate groups,
where removed files came from, and the Activity history. A lost database can be rebuilt by rescanning, but
statuses, suggestions and the removed-files history would be gone.

## Starting and stopping

| To | Run |
|---|---|
| Start, or apply `.env` / `compose.yaml` changes | `docker compose up -d --no-build` (from GHCR) or `docker compose up -d --build` (from source) |
| See state | `docker compose ps` (all three `healthy`) |
| Restart everything / one service | `docker compose restart` / `docker compose restart business` |
| Stop, keeping the containers | `docker compose stop` (then `docker compose start`) |
| Stop and remove the containers | `docker compose down` |
| Follow the logs | `docker compose logs -f --tail 50 [service]` |

All data lives in the host folders, so `down` loses nothing: the next `up` picks up where it left off.
Containers restart on their own after a crash or a reboot (`restart: unless-stopped`), as long as Docker
itself starts at boot (`sudo systemctl enable --now docker`). A container you stopped yourself stays stopped
until you start it. Stop the stack before moving or restoring host folders.

## Backups

**Database.** It runs in WAL mode, so don't copy the file while it's in use; take a consistent copy:

```bash
docker compose exec -T data python -c "import sqlite3; sqlite3.connect('/data/musicman.db').backup(sqlite3.connect('/data/musicman-backup.db'))"
mv "$(. ./.env; echo "$DATA_DIR")/musicman-backup.db" /path/to/backups/musicman-$(date +%F).db
```

**Music.** Back up `MUSIC_DIR` and `REMOVED_DIR` with your usual tool (rsync, restic, …). Before the first
real tag edits, or before trying something risky, take a quick sample:
`scripts/backup-sample.sh /path/outside/the/music/folders [ALBUMS]` (random albums plus all of incoming).

**Restoring the database:**

```bash
docker compose stop data business presentation
cp /path/to/backups/musicman-YYYY-MM-DD.db "$(. ./.env; echo "$DATA_DIR")/musicman.db"
rm -f "$(. ./.env; echo "$DATA_DIR")"/musicman.db-wal "$(. ./.env; echo "$DATA_DIR")"/musicman.db-shm
docker compose up -d
```

Then rescan Incoming and the Library so the records match what's on disk now.

## Upgrading

From GHCR (the image version comes from `MUSICMAN_TAG` in `.env`: `latest`, or a pinned tag):

```bash
# 1. back up the database (above)
# 2. if you pin a version, set MUSICMAN_TAG in .env to the new tag
docker compose pull
docker compose up -d --no-build
scripts/smoke.sh --no-build
```

From source:

```bash
# 1. back up the database (above)
git pull
docker compose up -d --build
scripts/smoke.sh
```

When `compose.yaml`, `.env.example` or `scripts/` change in a release, copy them to the server too (or
`git pull` there), and add any new `.env.example` settings to `.env`.

Migrations run when the data service starts. Each applies completely or not at all; a failed one leaves the
database as it was and the data service unhealthy (see its logs). Migrations can't be undone, so rolling back
means going back to the database from before the upgrade:

```bash
docker compose stop
# restore the database backup taken before the upgrade (Backups, above), then:
# from GHCR: set MUSICMAN_TAG in .env to the previous tag
docker compose up -d --no-build
# from source: git checkout <previous commit>; docker compose up -d --build
```

Published tags are listed on each package's page on GitHub (your profile → Packages). `latest` moves with
every publish, so pin a tag on servers where you want to choose when to upgrade.

## Recovering files

- **A file was removed by mistake.** Removed page → Restore. If something now sits at its old path, choose
  Rename (keep both), Replace (the file in the way goes to removed) or Cancel. Removed files are only ever
  moved, never deleted: anything in `REMOVED_DIR` can also be moved back by hand, then rescanned.
- **Files named `… (moving).ext` in the library.** A reorganise was interrupted while swapping files. Run
  Reorganise again (Library → Reorganise…): it moves them to where their tags say.
- **Files listed as missing.** Something changed the folders outside musicman, or a drive wasn't mounted.
  Put the files back (or remount), then rescan; a file that's really gone stays missing until you remove it.
- **A row says "Another task moved this file to …".** Two batches touched the same file; nothing was lost.
  Run the action again on the file at its new place if you still need it.
- **A copy left older versions on a drive.** The copy summary lists them. Delete them on the device, then copy
  again; musicman never deletes or overwrites anything on a drive.

## Troubleshooting

Start with `docker compose ps` (all three should be `healthy`) and `docker compose logs --tail 100 <service>`.

| Symptom | Likely cause and fix |
|---|---|
| A service stays `unhealthy` or `starting` | `/ready` checks dependencies: data needs its database, business needs data, presentation needs business. Read the first failing service's logs. |
| Errors about permissions on the music folders | The containers run as `PUID:PGID` from `.env`. Folders created by Docker itself are owned by root: create them yourself (README) and `chown` them to that user. |
| Containers can't read the folders at all, on an SELinux host | Add `:z` to the business and data volume lines in `compose.yaml` (README). |
| `docker compose build` fails with `denied` pulling `ghcr.io/astral-sh/uv` | A saved, expired ghcr.io login. `docker logout ghcr.io` (the image is public). |
| `docker compose pull` says `denied` or `unauthorized` | GHCR says this for a package that is still private (make it public: README, Publish), one that was never pushed, and a saved, expired ghcr.io login (`docker logout ghcr.io`). |
| `docker compose pull` says `manifest unknown` / `not found` | That `MUSICMAN_TAG` was never published. Check the tags on the package's page, or use `latest`. |
| `no matching manifest for linux/arm64` (or `exec format error`) | The images are amd64 only; a Raspberry Pi or other ARM host can't run them. Build from source there after removing `--platform=linux/amd64` from the three Dockerfiles. |
| `up -d` fails with `lstat …/services: no such file or directory`, or `up -d --no-build` with `No such image` | The images for that `MUSICMAN_TAG` aren't on this machine and there's no source to build from. `docker compose pull` first, then `up -d --no-build`. |
| The CI *publish* job fails with `denied` on one image | That package was first created by a manual push, so it isn't linked to the repository. Give the repository *Write* access in the package's *Manage Actions access* and make it public (README, Publish), then re-run the job. |
| `scripts/publish.sh` push fails with `denied: permission_denied` | Not logged in to ghcr.io, or the token lacks `write:packages`. Log in again (README, Publish). |
| `scripts/smoke.sh` says `install these first` | It needs `docker`, `curl` and `jq` on the server: `sudo dnf install jq` / `sudo apt install jq curl`. |
| `docker compose up` says `network monitoring declared as external, but could not be found` | `docker network create monitoring` (once). |
| The GUI isn't reachable on the Tailscale address | `tailscaled` must be up before Docker starts; restart the stack after it is. |
| Every change is refused as "came from another site" | You browse through a reverse proxy that rewrites Host. Set `ALLOWED_ORIGINS` in `.env` to the address you type, then `docker compose up -d`. |
| "That folder isn't on a plugged-in drive" | The folder under Removable media is on the server's own disk (an empty mount point, or the drive isn't mounted). Plug or mount the drive, then open its folder. |
| A USB drive doesn't show up under Removable media | It must be mounted on the host below `MEDIA_DIR`. Drives mounted after startup appear on their own (rslave bind); a drive mounted somewhere else won't. |
| "musicman can't write to that folder" on a drive | The drive is mounted read-only or for another user. Remount it writable for `PUID` (e.g. `uid=`/`gid=` mount options for FAT/exFAT). |
| "This batch link has expired; start it again." | The presentation service restarted between starting a batch and its progress view. Start the action again. |
| Lookups find nothing / MusicBrainz errors | `MB_CONTACT` must be set; AcoustID fingerprint lookups need `ACOUSTID_KEY`. Lookups are one per second by design. |

**Following one problem through the logs.** Error banners and failed rows show `(request <id>)`. The same ID
is on every log line of that click, in all three services:

```bash
docker compose logs --no-log-prefix | grep '<id>'
```

## Copying to real drives: known limits

- FAT/exFAT store times to 2 s, which the skip rule allows for. Some FAT mounts store local time: if a drive's
  timestamps shift by an hour (daylight saving), tracks show as older or blocked. Nothing is deleted; copy to
  a fresh folder or delete and recopy on the device.
- A drive mounted for another user can let musicman write files but not set their times; every track then
  fails with "Operation not permitted". Mount it for `PUID` instead.
- Names with `: ? " * < > |` are cleaned when copying to Removable media or a copy target.
