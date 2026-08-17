"""Upload a single file to PhotoWorld via the presigned-URL flow.

Three steps:
    1. POST /api/uploads/register  → {upload_id, put_url} or {status: "exists"}
    2. PUT bytes to put_url  (direct to OCI in prod; to /fake/... in dev)
    3. POST /api/uploads/{upload_id}/commit  → photo record

Only step 2 touches file bytes; steps 1 and 3 are tiny JSON round-trips.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

CHUNK = 1024 * 1024  # 1 MiB for hashing + upload streaming
HTTP_TIMEOUT = httpx.Timeout(connect=10, read=300, write=300, pool=10)


class UploadError(RuntimeError):
    pass


@dataclass
class UploadResult:
    status: str          # "uploaded" | "exists"
    photo_id: int | None
    sha256: str
    size: int


def sha256_of_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(CHUNK), b""):
            h.update(buf)
    return h.hexdigest()


def _resolve_put_url(server_url: str, put_url: str) -> str:
    """Fake-mode returns a relative URL; OCI returns an absolute one."""
    if put_url.startswith("http://") or put_url.startswith("https://"):
        return put_url
    return urljoin(server_url + "/", put_url.lstrip("/"))


def upload(server_url: str, token: str, path: Path,
           rel_path: str | None = None, sha256: str | None = None) -> UploadResult:
    if not path.is_file():
        raise UploadError(f"not a file: {path}")
    size = path.stat().st_size
    sha = sha256 or sha256_of_file(path)
    rel = rel_path or path.name
    headers = {"Authorization": f"Bearer {token}"}

    with httpx.Client(base_url=server_url, headers=headers, timeout=HTTP_TIMEOUT) as client:
        # 1. register
        r = client.post("/api/uploads/register", json={
            "sha256": sha,
            "size": size,
            "rel_path": rel,
            "content_type": _guess_content_type(path),
        })
        if r.status_code != 200:
            raise UploadError(f"register failed: {r.status_code} {r.text}")
        reg = r.json()
        if reg.get("status") == "exists":
            return UploadResult(status="exists", photo_id=reg.get("photo_id"), sha256=sha, size=size)
        if reg.get("status") != "go":
            raise UploadError(f"unexpected register response: {reg}")

        upload_id = reg["upload_id"]
        put_url = _resolve_put_url(server_url, reg["put_url"])

        # 2. PUT bytes — stream from disk so we don't buffer the whole file
        try:
            with path.open("rb") as f:
                put = httpx.put(put_url, content=f, timeout=HTTP_TIMEOUT)
        except httpx.HTTPError as e:
            # abandon the upload_id so a retry gets a fresh PAR
            client.delete(f"/api/uploads/{upload_id}")
            raise UploadError(f"PUT failed: {e}") from e
        if put.status_code >= 300:
            client.delete(f"/api/uploads/{upload_id}")
            raise UploadError(f"PUT rejected: {put.status_code} {put.text[:200]}")

        # 3. commit
        c = client.post(f"/api/uploads/{upload_id}/commit")
        if c.status_code != 200:
            raise UploadError(f"commit failed: {c.status_code} {c.text}")
        photo = c.json()
        return UploadResult(status="uploaded", photo_id=photo["id"], sha256=sha, size=size)


def _guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".gif": "image/gif", ".webp": "image/webp", ".heic": "image/heic",
        ".heif": "image/heif", ".mov": "video/quicktime", ".mp4": "video/mp4",
    }.get(ext, "application/octet-stream")


# --- CLI runner ---

def _cli() -> int:
    import argparse
    p = argparse.ArgumentParser(description="Upload a single file via the presigned flow")
    p.add_argument("file", type=Path)
    p.add_argument("--rel-path", default=None)
    p.add_argument("--server", default=os.environ.get("PHOTOWORLD_SERVER_URL"))
    p.add_argument("--token", default=os.environ.get("PHOTOWORLD_TOKEN"))
    args = p.parse_args()
    if not args.server or not args.token:
        p.error("--server and --token (or env vars) are required")
    try:
        res = upload(args.server, args.token, args.file, rel_path=args.rel_path)
    except UploadError as e:
        print(f"error: {e}")
        return 1
    print(f"{res.status}: photo_id={res.photo_id} sha={res.sha256[:12]}… size={res.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
