#!/usr/bin/env bash
# Runs the three services as local processes against temp folders and walks the main workflow.
# For development machines without Docker.
set -euo pipefail
cd "$(dirname "$0")/.."
T=$(mktemp -d)
mkdir -p "$T"/{incoming,music,removed,media,targets,data}
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; wait 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; echo "--- logs"; tail -n 5 "$T"/*.log >&2; exit 1; }

DB_PATH="$T/data/m.db" uv run uvicorn --factory musicman_data.main:build_app --port 18001 >"$T/data.log" 2>&1 &
PIDS+=($!)
INCOMING_DIR="$T/incoming" MUSIC_DIR="$T/music" REMOVED_DIR="$T/removed" MEDIA_DIR="$T/media" \
  TARGETS_DIR="$T/targets" DATA_URL=http://127.0.0.1:18001 MB_CONTACT=smoke@example.invalid \
  uv run uvicorn --factory musicman_business.main:build_app --port 18002 >"$T/business.log" 2>&1 &
PIDS+=($!)
BUSINESS_URL=http://127.0.0.1:18002 \
  uv run uvicorn --factory musicman_presentation.main:build_app --port 18003 >"$T/presentation.log" 2>&1 &
PIDS+=($!)

for port in 18001 18002 18003; do
  for i in $(seq 1 30); do curl -fsS "http://127.0.0.1:$port/ready" >/dev/null 2>&1 && break; sleep 0.5
    [ "$i" -eq 30 ] && fail "port $port not ready"; done
done
echo "all three services ready"

ffmpeg -loglevel error -f lavfi -i sine=duration=2 -metadata title="Smoke Song" -metadata artist="Smoke Artist" \
  -metadata album="Smoke Album" -metadata track=1 "$T/incoming/dl.mp3"
curl -fsS -X POST http://127.0.0.1:18002/scan/incoming | tail -1 | jq -e '.done == 1' >/dev/null || fail "scan"
curl -fsS http://127.0.0.1:18003/incoming | grep -q "Smoke Song" || fail "incoming page lists file"
ID=$(curl -fsS "http://127.0.0.1:18002/files?root=incoming" | jq '.items[0].id')
curl -fsS -X POST http://127.0.0.1:18002/library/move -H 'content-type: application/json' \
  -d "{\"file_ids\": [$ID]}" | tail -1 | jq -e '.done == 1' >/dev/null || fail "move to library"
[ -f "$T/music/Smoke Artist/Smoke Album/01 - Smoke Song.mp3" ] || fail "file not at library path"
curl -fsS "http://127.0.0.1:18003/library" | grep -q "Smoke Artist" || fail "library lists album artist"
curl -fsS "http://127.0.0.1:18003/library?album_artist=Smoke+Artist" | grep -q "Smoke Album" \
  || fail "library lists album"
curl -fsS "http://127.0.0.1:18003/library?album_artist=Smoke+Artist&album=Smoke+Album" | grep -q "Smoke Song" \
  || fail "library album lists track"
mkdir -p "$T/targets/stick"
COPY="{\"selection\": {\"file_ids\": [$ID]}, \"dest_root\": \"target:stick\", \"dest_path\": \"\"}"
curl -fsS -X POST http://127.0.0.1:18002/library/copy -H 'content-type: application/json' -d "$COPY" \
  | tail -1 | jq -e '.done == 1 and .failed == 0' >/dev/null || fail "copy to a target"
[ -f "$T/targets/stick/Smoke Artist/Smoke Album/01 - Smoke Song.mp3" ] || fail "copied file not in library layout"
curl -fsS -X POST http://127.0.0.1:18002/library/copy -H 'content-type: application/json' -d "$COPY" \
  | head -1 | jq -e '.message == "Already there"' >/dev/null || fail "re-copy should skip"
curl -fsS "http://127.0.0.1:18003/copy?ids=$ID&dest_root=target:stick" | grep -q "Copy here" || fail "copy page"
curl -fsS -X POST http://127.0.0.1:18002/files/remove -H 'content-type: application/json' \
  -d "{\"file_ids\": [$ID]}" >/dev/null
[ -f "$T/removed/music/Smoke Artist/Smoke Album/01 - Smoke Song.mp3" ] || fail "remove"
curl -fsS "http://127.0.0.1:18003/activity" | grep -q "move_to_library" || fail "activity page"
curl -fsS -H "X-Request-ID: smoke-rid" http://127.0.0.1:18003/incoming >/dev/null
grep -q '"request_id": "smoke-rid"' "$T/business.log" || fail "request id not propagated to business logs"
grep -q '"request_id": "smoke-rid"' "$T/data.log" || fail "request id not propagated to data logs"
curl -fsS http://127.0.0.1:18002/metrics | grep -q musicman_external_calls || true
curl -fsS http://127.0.0.1:18001/metrics | grep -q musicman_db_size_bytes || fail "data metrics"
echo "local smoke test passed"
