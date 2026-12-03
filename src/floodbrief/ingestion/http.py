"""HTTP helper that caches raw responses and records provenance."""
from __future__ import annotations

import csv
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

from floodbrief import config

MANIFEST = "manifest.csv"
_FIELDS = ["file", "url", "retrieved_at_utc", "sha256", "bytes"]


def _manifest_append(raw_dir: Path, row: dict) -> None:
    path = raw_dir / MANIFEST
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def fetch(url: str, params: dict | None, dest: Path, *, refresh: bool = False,
          retries: int = 3) -> bytes:
    """Download ``url`` to ``dest`` unless it is cached; return the bytes.

    The cache makes the pipeline reproducible offline once data has been pulled,
    and the manifest records exactly when each file was retrieved.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not refresh:
        return dest.read_bytes()
    full_url = url + ("?" + urlencode(params) if params else "")
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(full_url, timeout=config.HTTP_TIMEOUT_S,
                                headers={"User-Agent": config.USER_AGENT})
            resp.raise_for_status()
            body = resp.content
            dest.write_bytes(body)
            _manifest_append(config.RAW_DIR, {
                "file": str(dest.relative_to(config.RAW_DIR)),
                "url": full_url,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "sha256": hashlib.sha256(body).hexdigest(),
                "bytes": len(body),
            })
            return body
        except requests.RequestException as e:  # network or HTTP error -> retry
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch {full_url}: {last_err}")


def fetch_json(url: str, params: dict | None, dest: Path, **kw) -> dict:
    return json.loads(fetch(url, params, dest, **kw))


def retrieved_at(dest: Path) -> str | None:
    """Look up when a cached raw file was retrieved (from the manifest)."""
    path = config.RAW_DIR / MANIFEST
    if not path.exists():
        return None
    rel = str(dest.relative_to(config.RAW_DIR))
    found = None
    with path.open() as f:
        for row in csv.DictReader(f):
            if row["file"] == rel:
                found = row["retrieved_at_utc"]
    return found
