#!/usr/bin/env bash
# Back up a sample of the library, plus everything in incoming, before musicman's first real tag writes.
#
#   scripts/backup-sample.sh DEST [ALBUMS]
#
# Copies ALBUMS random album folders (default 20) from MUSIC_DIR and all of INCOMING_DIR into
# DEST/musicman-backup-<date-time>/, keeping timestamps. Reads MUSIC_DIR and INCOMING_DIR from the
# environment, or from .env next to compose.yaml. Only reads the music folders; never changes them.
set -euo pipefail

dest=${1:?usage: scripts/backup-sample.sh DEST [ALBUMS]}
albums=${2:-20}

if [[ -z "${MUSIC_DIR:-}" || -z "${INCOMING_DIR:-}" ]]; then
    env_file="$(dirname "$0")/../.env"
    [[ -f "$env_file" ]] || { echo "set MUSIC_DIR and INCOMING_DIR, or create .env" >&2; exit 1; }
    eval "$(set -a; . "$env_file"; printf 'MUSIC_DIR=%q\nINCOMING_DIR=%q\n' "$MUSIC_DIR" "$INCOMING_DIR")"
fi

music=$(realpath -m "$MUSIC_DIR")
incoming=$(realpath -m "$INCOMING_DIR")
target=$(realpath -m "$dest")
for src in "$music" "$incoming"; do
    if [[ "$target" == "$src" || "$target" == "$src"/* ]]; then
        echo "DEST must be outside $src (musicman would scan the backup as music)" >&2
        exit 1
    fi
done

run="$target/musicman-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$run/Music" "$run/incoming"

# album folders are <album artist>/<album>; pick a random sample
mapfile -d '' picked < <(cd "$music" && find . -mindepth 2 -maxdepth 2 -type d -print0 | shuf -z -n "$albums")
for album in "${picked[@]}"; do
    (cd "$music" && cp -a --parents "$album" "$run/Music/")
done
cp -a "$incoming/." "$run/incoming/"

echo "Backed up ${#picked[@]} albums and all of incoming to $run"
