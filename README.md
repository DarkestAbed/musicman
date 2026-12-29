# musicman

Self-hosted music manager: review new files in `incoming/`, fix and enrich their tags (MusicBrainz,
AcoustID, Cover Art Archive), resolve duplicates, and move them into a Jellyfin-ready `Music/` library
(`Album Artist/Album/NN - Title.ext`). Nothing is ever deleted: removed files go to `removed/` and can be restored.

Three services in one Compose file:

- **presentation**: FastHTML + HTMX web page (the only published port)
- **business**: FastAPI; the only service that touches music files and external APIs
- **data**: FastAPI + SQLite; the only service that touches the database

## Run

```bash
cp .env.example .env              # fill in paths, LAN/Tailscale IPs, PUID/PGID, MB_CONTACT
docker network create monitoring  # once; shared with a future Prometheus/Loki stack
# create every host folder yourself: ones Docker creates are owned by root (a subshell, so nothing stays exported)
( set -a; . ./.env; mkdir -p "$INCOMING_DIR" "$MUSIC_DIR" "$REMOVED_DIR" "$DATA_DIR" "$TARGETS_DIR" )
docker compose up -d --build
scripts/smoke.sh                  # optional: checks health, ports and a scan end to end
```

Before the first real tag edits, back up a sample of the library and everything in incoming:
`scripts/backup-sample.sh /path/outside/the/music/folders` (20 random albums; pass a number to change it).

Behind a reverse proxy that rewrites the Host header, set `ALLOWED_ORIGINS` in `.env` to the address you browse
to, or the GUI refuses changes as cross-site.

Open `http://<LAN_IP>:<PORT>`. Binding to the Tailscale IP needs `tailscaled` running before Docker starts.

On a host where Docker enforces SELinux labels (`docker info` lists `name=selinux`), add `:z` to the
business and data volume lines in `compose.yaml`, or the containers can't read the folders.

Backups, upgrades, recovering files and troubleshooting: see the [runbook](RUNBOOK.md).

## Copy music to a drive

Plug the drive (a USB stick, an MP3/MP4 player) into the server. On the Library page tick album artists,
albums or tracks (or "Select all N matches" on a search), click **Copy selected to a drive…**, open the
drive's music folder (each device has its own convention, e.g. `MUSIC/`; you can create one with New folder)
and click **Copy here**. Files land there in the library layout (`Album Artist/Album/NN - Title.ext`), as
they are (no conversion). musicman never deletes or overwrites anything on the drive: files already there
are skipped, older copies of retagged tracks are reported for you to delete on the device, and a copy that
won't fit is refused before it starts. Folders under Removable media must be on a plugged-in drive.

## Observability

- Logs: one JSON object per line on stdout (`docker compose logs`), each with `request_id`; one ID follows a
  click through all three services. Rotation: 10 MB × 5 per service.
- Metrics: `/metrics` (Prometheus) on every service, reachable from the `monitoring` network at
  `data:8000`, `business:8000`, `presentation:8000`.
- Health: `/health` (up) and `/ready` (dependencies OK) on every service; used by Compose healthchecks.
- Activity page: every file action musicman took, with outcome and request ID.

## Develop

Needs Python 3.12, the version the images use:

```bash
uv sync --all-packages --python 3.12
uv run pytest -q
scripts/local-smoke.sh   # runs all three services locally against temp folders (needs ffmpeg)
```
