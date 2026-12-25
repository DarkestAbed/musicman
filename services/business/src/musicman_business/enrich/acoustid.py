"""AcoustID: identify a recording from the audio itself (fpcalc fingerprint)."""
import json
import subprocess
from pathlib import Path

import httpx
from musicman_common.errors import AppError

from .http import call
from .ratelimit import RateLimiter

URL = "https://api.acoustid.org/v2/lookup"


def fingerprint(path: Path) -> tuple[float, str]:
    try:
        out = subprocess.run(["fpcalc", "-json", str(path)], capture_output=True, text=True, timeout=120, check=True)
    except FileNotFoundError as exc:
        raise AppError("acoustid_unavailable", "Audio fingerprinting tool (fpcalc) isn't installed", 500) from exc
    except subprocess.SubprocessError as exc:
        raise AppError("fingerprint_failed", f"Couldn't fingerprint {path.name}", 422, {"path": path.name}) from exc
    j = json.loads(out.stdout)
    return float(j["duration"]), j["fingerprint"]


async def lookup(http: httpx.AsyncClient, limiter: RateLimiter, key: str, duration: float,
                 fp: str) -> list[dict]:
    """Results best first: [{"acoustid_id", "score", "recording_ids"}]."""
    r = await call(http, "acoustid", limiter, "POST", URL,
                   data={"client": key, "duration": str(int(duration)), "fingerprint": fp, "meta": "recordings"})
    j = r.json() if r.status_code == 200 else {}
    if j.get("status") != "ok":
        msg = (j.get("error") or {}).get("message", "lookup failed")
        raise AppError("external_api", f"AcoustID: {msg}", 502, {"provider": "acoustid"})
    out = [{"acoustid_id": x["id"], "score": float(x.get("score", 0)),
            "recording_ids": [rec["id"] for rec in x.get("recordings", []) if rec.get("id")]}
           for x in j.get("results", [])]
    return sorted(out, key=lambda x: x["score"], reverse=True)
