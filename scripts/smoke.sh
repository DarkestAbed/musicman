#!/usr/bin/env bash
# Smoke test for the Docker deployment. Run on the server after filling in .env.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a
fail() { echo "FAIL: $*" >&2; exit 1; }

docker compose config -q || fail "compose file invalid"
docker compose up -d --build
for i in $(seq 1 60); do
  healthy=$(docker compose ps --format '{{.Health}}' | grep -cx healthy || true)
  [ "$healthy" -ge 3 ] && break
  sleep 1
  [ "$i" -eq 60 ] && fail "services not healthy after 60 s: $(docker compose ps)"
done
curl -fsS "http://${LAN_IP}:${PORT}/ready" >/dev/null || fail "presentation /ready"
curl -fsS "http://${LAN_IP}:${PORT}/incoming" | grep -q "Incoming" || fail "incoming page"
# business and data must not be reachable from the host
! curl -fsS --max-time 2 "http://${LAN_IP}:8000/health" >/dev/null 2>&1 || fail "port 8000 exposed on LAN"
# a file dropped into incoming shows up after a rescan
sample="${INCOMING_DIR}/smoke-test-$$.wav"
docker compose exec -T business python -c "
import wave,struct; w=wave.open('/srv/incoming/$(basename "$sample")','wb'); w.setnchannels(1); w.setsampwidth(2)
w.setframerate(8000); w.writeframes(struct.pack('<h',0)*8000); w.close()"
docker compose exec -T presentation python -c "
import urllib.request; urllib.request.urlopen(urllib.request.Request('http://business:8000/scan/incoming', method='POST')).read()"
curl -fsS "http://${LAN_IP}:${PORT}/incoming" | grep -q "smoke-test-$$" || fail "scanned file not listed"
rm -f "$sample"
docker compose logs business --no-log-prefix | grep '^{' | tail -1 | jq -e '.request_id != null' >/dev/null \
  || fail "business logs are not JSON with request_id"
echo "smoke test passed"
