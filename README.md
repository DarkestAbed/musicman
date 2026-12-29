# musicman

Self-hosted music manager: review new files in `incoming/`, fix and enrich their tags (MusicBrainz,
AcoustID, Cover Art Archive), resolve duplicates, and move them into a Jellyfin-ready `Music/` library
(`Album Artist/Album/NN - Title.ext`). Nothing is ever deleted: removed files go to `removed/` and can be restored.

Three services in one Compose file:

- **presentation**: FastHTML + HTMX web page (the only published port)
- **business**: FastAPI; the only service that touches music files and external APIs
- **data**: FastAPI + SQLite; the only service that touches the database

## Run

Needs a 64-bit x86 (amd64) Linux host with Docker Engine and Compose v2 (`docker compose version`), plus
`curl` and `jq` for the smoke test. The server needs only `compose.yaml`, `.env.example` and `scripts/`:
clone the repository, or copy those three onto it.

```bash
git clone https://github.com/DarkestAbed/musicman.git && cd musicman   # or copy the three files
cp .env.example .env              # fill in paths, LAN/Tailscale IPs, PUID/PGID, MB_CONTACT
docker network create monitoring  # once; shared with a future Prometheus/Loki stack
# create every host folder yourself: ones Docker creates are owned by root (a subshell, so nothing stays exported)
( set -a; . ./.env; mkdir -p "$INCOMING_DIR" "$MUSIC_DIR" "$REMOVED_DIR" "$DATA_DIR" "$TARGETS_DIR" )
```

Then start it from the published images (public on GHCR, no login needed):

```bash
docker compose pull
docker compose up -d --no-build
scripts/smoke.sh --no-build       # checks health, ports and a scan end to end, without rebuilding
```

or build the images on the server from a full checkout instead:

```bash
docker compose up -d --build
scripts/smoke.sh                  # builds, starts, then runs the same checks
```

`MUSICMAN_TAG` in `.env` picks the image version (`latest`, or a tag from `scripts/publish.sh` to pin one).
The smoke test leaves one row, `musicman-smoke-test.wav`, listed as missing in Incoming; every run reuses it.

Before the first real tag edits, back up a sample of the library and everything in incoming:
`scripts/backup-sample.sh /path/outside/the/music/folders` (20 random albums; pass a number to change it).

Behind a reverse proxy that rewrites the Host header, set `ALLOWED_ORIGINS` in `.env` to the address you browse
to, or the GUI refuses changes as cross-site.

Open `http://<LAN_IP>:<PORT>`. Binding to the Tailscale IP needs `tailscaled` running before Docker starts.

On a host where Docker enforces SELinux labels (`docker info` lists `name=selinux`), add `:z` to the
business and data volume lines in `compose.yaml`, or the containers can't read the folders.

Starting and stopping, backups, upgrades, recovering files and troubleshooting: see the [runbook](RUNBOOK.md).

## Use

The usual path for new music is Incoming → (Duplicates) → Library. Every action shows a progress list, one
row per file, and ends up on the Activity page.

1. **Incoming.** Drop files into `INCOMING_DIR` (or use *Upload to incoming* at the bottom of the page). The
   page scans when you open it; *Rescan* scans again. Each file is *Ready* (it has title, album artist or
   artist, album and track number, everything the library path needs) or *Needs review*. Filter by status at
   the top. Tick files, then:
   - *Look up tags online*: suggestions from MusicBrainz, AcoustID and the Cover Art Archive. Nothing is
     written until you accept them.
   - *Edit*: change tags by hand, accept suggestions, set one value on many files at once, or apply a whole
     release to an album.
   - *Move to library*: files them as `Album Artist/Album/NN - Title.ext`. A file whose track is already in
     the library is not moved; it's flagged on Duplicates instead.
   - *Remove*: moves them to `REMOVED_DIR`.

   *Find duplicates* (no ticks needed) checks all of incoming against itself and the library.
2. **Duplicates.** For each group, pick the file to keep and click *Resolve*: the others go to removed, tags
   and cover the kept file lacks can be copied over from them, and a kept incoming file takes the library
   copy's place.
3. **Library.** Browse by album artist and album, or search. Tick tracks to *Edit*, *Remove* or copy them to a
   drive (below). *Reorganise…* previews the moves that put every file where its tags say, then asks before
   doing them. *Rescan library* after changing the folder outside musicman.
4. **Files.** A file manager over the music folders, the copy targets (`TARGETS_DIR`) and Removable media:
   copy or move files and folders between them.
5. **Removed.** Everything removed, with where it came from; *Restore* puts a file back.
6. **Activity.** Every file action musicman took, with outcome and request ID; filter by action or outcome.

### Copy music to a drive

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

## Publish the images to GHCR

The images are `ghcr.io/darkestabed/musicman-{data,business,presentation}`, amd64 only.

**Automatically:** every push to `main` runs the tests (`.github/workflows/ci.yml`); when they pass, CI
publishes the images as `:<short commit>` and `:latest`. Pull requests run the tests only.

**By hand**, e.g. to publish a named version, from a clean checkout of the commit to release (no `.env`
needed):

```bash
# once per machine: a GitHub token (classic) with the write:packages scope
echo "$GHCR_TOKEN" | docker login ghcr.io -u DarkestAbed --password-stdin
scripts/publish.sh v1.0           # builds, tags :v1.0 and :latest, pushes; the tag defaults to the short commit
scripts/publish.sh --dry-run      # builds and tags only, to check first
```

It refuses to publish uncommitted changes, so every tag names a commit. Each image is labelled with that
commit and links to the `DarkestAbed/musicman` repository on GitHub.

**Visibility.** Packages that CI creates are linked to this public repository and are public too. A package
first created by a manual push is private and not linked, and CI's pushes to it fail with `denied`. Fix it
once on GitHub: your profile → *Packages* → the package → *Package settings* → *Manage Actions access* → add
`DarkestAbed/musicman` with the *Write* role, then *Change visibility* → *Public*. Check from a machine that
isn't logged in: `docker logout ghcr.io; docker pull ghcr.io/darkestabed/musicman-data:latest`.
