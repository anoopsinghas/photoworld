import asyncio
import hmac
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import db
import dedup
import storage

PAR_TTL_HOURS = 1
PAR_REGEN_MARGIN = timedelta(minutes=5)
TOKEN = os.environ.get("PHOTOWORLD_TOKEN")
COOKIE_NAME = "pw_token"
COOKIE_MAX_AGE = 30 * 24 * 3600  # 30 days
COOKIE_SECURE = os.environ.get("PHOTOWORLD_COOKIE_SECURE") == "1"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    if not TOKEN:
        print("WARNING: PHOTOWORLD_TOKEN is not set — all authed routes will reject.")
    yield


app = FastAPI(title="PhotoWorld", lifespan=lifespan)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# -------------------- auth --------------------

def _check_token(candidate: str | None) -> bool:
    if not TOKEN or not candidate:
        return False
    return hmac.compare_digest(TOKEN, candidate)


def require_auth(
    authorization: str | None = Header(default=None),
    pw_token: str | None = Cookie(default=None),
) -> None:
    if authorization and authorization.lower().startswith("bearer "):
        if _check_token(authorization.split(" ", 1)[1].strip()):
            return
    if _check_token(pw_token):
        return
    raise HTTPException(status_code=401, detail="unauthorized")


class LoginReq(BaseModel):
    token: str


@app.post("/login")
def login(req: LoginReq, response: Response):
    if not _check_token(req.token):
        raise HTTPException(status_code=401, detail="bad token")
    response.set_cookie(
        key=COOKIE_NAME, value=req.token, max_age=COOKIE_MAX_AGE,
        httponly=True, samesite="lax", secure=COOKIE_SECURE,
    )
    return {"ok": True}


@app.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


# -------------------- public routes --------------------

@app.get("/", include_in_schema=False)
def root(pw_token: str | None = Cookie(default=None)):
    target = "index.html" if _check_token(pw_token) else "login.html"
    return FileResponse(
        STATIC_DIR / target,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/healthz")
def healthz():
    try:
        return storage.health()
    except Exception as e:
        return JSONResponse(status_code=503, content={"ok": False, "error": str(e)})


# -------------------- fake-mode: accept PUTs to /fake so the agent can hit a presigned URL --------------------

if storage.FAKE:
    storage.FAKE_DIR.mkdir(parents=True, exist_ok=True)
    # GETs go through StaticFiles for existing objects; PUTs are handled here.

    @app.put("/fake/{path:path}", include_in_schema=False)
    async def fake_put(path: str, request: Request):
        body = await request.body()
        storage.fake_write_object(path, body)
        return Response(status_code=200)

    app.mount("/fake", StaticFiles(directory=storage.FAKE_DIR), name="fake")


# -------------------- PAR-cache helper for viewing --------------------

def _fresh_par_for(photo: dict) -> dict:
    now = datetime.now(timezone.utc)
    expires_at = photo.get("par_expires_at")
    if photo.get("par_url") and expires_at:
        try:
            exp = datetime.fromisoformat(expires_at)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp - now > PAR_REGEN_MARGIN:
                return photo
        except ValueError:
            pass
    url, exp_iso = storage.create_par(photo["object_name"], PAR_TTL_HOURS, access_type="ObjectRead")
    db.update_par(photo["id"], url, exp_iso)
    photo["par_url"] = url
    photo["par_expires_at"] = exp_iso
    return photo


# -------------------- API --------------------

class CheckReq(BaseModel):
    hashes: list[str]


@app.post("/api/check", dependencies=[Depends(require_auth)])
def api_check(req: CheckReq):
    existing = db.exists_shas(req.hashes)
    return {"existing": existing}


class RegisterReq(BaseModel):
    sha256: str
    size: int
    rel_path: str
    content_type: str = "application/octet-stream"


def _validate_sha(sha: str) -> str:
    sha = sha.lower()
    if len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
        raise HTTPException(400, "bad sha256")
    return sha


@app.post("/api/uploads/register", dependencies=[Depends(require_auth)])
def api_register(req: RegisterReq):
    sha256 = _validate_sha(req.sha256)
    if req.size < 0 or req.size > 50 * 1024 * 1024 * 1024:  # 50 GiB PAR ceiling
        raise HTTPException(400, "bad size")

    existing = db.find_by_sha(sha256)
    if existing:
        return {"status": "exists", "photo_id": existing["id"]}

    pending = db.find_pending_by_sha(sha256)
    if pending:
        # Reuse an in-flight registration — mint a fresh PAR each time so retries work
        # even if the previous PAR expired.
        url, exp_iso = storage.create_par(
            pending["object_name"], PAR_TTL_HOURS, access_type="ObjectWrite"
        )
        return {
            "status": "go",
            "upload_id": pending["upload_id"],
            "put_url": url,
            "expires_at": exp_iso,
        }

    upload_id = uuid.uuid4().hex
    object_name = storage.object_key(sha256)
    url, exp_iso = storage.create_par(object_name, PAR_TTL_HOURS, access_type="ObjectWrite")
    db.register_pending(
        upload_id=upload_id, sha256=sha256, size_bytes=req.size,
        original_filename=os.path.basename(req.rel_path) or sha256,
        rel_path=req.rel_path, content_type=req.content_type,
        object_name=object_name, par_expires_at=exp_iso,
    )
    return {"status": "go", "upload_id": upload_id, "put_url": url, "expires_at": exp_iso}


@app.post("/api/uploads/{upload_id}/commit", dependencies=[Depends(require_auth)])
async def api_commit(upload_id: str):
    pending = db.find_pending(upload_id)
    if not pending:
        raise HTTPException(404, "unknown upload_id")

    size = await asyncio.to_thread(storage.head_object_size, pending["object_name"])
    if size is None:
        raise HTTPException(400, "object not found in bucket")
    if size != pending["size_bytes"]:
        # Client claims to be done but the bucket copy has a different size — refuse.
        raise HTTPException(400, f"size mismatch: expected {pending['size_bytes']} got {size}")

    photo = db.commit_pending(upload_id)
    if not photo:
        raise HTTPException(500, "commit race")
    return _fresh_par_for(photo)


@app.delete("/api/uploads/{upload_id}", dependencies=[Depends(require_auth)])
async def api_cancel(upload_id: str):
    pending = db.delete_pending(upload_id)
    if not pending:
        raise HTTPException(404, "unknown upload_id")
    # Best-effort delete of the object, in case bytes were written before abort.
    try:
        await asyncio.to_thread(storage.delete_object, pending["object_name"])
    except Exception:
        pass
    return {"cancelled": upload_id}


@app.get("/api/uploads/pending", dependencies=[Depends(require_auth)])
def api_pending():
    return {"count": db.count_pending()}


@app.get("/api/photos", dependencies=[Depends(require_auth)])
def api_photos(cursor: str | None = None, limit: int = 60):
    photos, next_cursor = db.list_photos(cursor, limit)
    photos = [_fresh_par_for(p) for p in photos]
    return {"photos": photos, "next_cursor": next_cursor}


@app.get("/api/photos/{photo_id}/url", dependencies=[Depends(require_auth)])
def api_photo_url(photo_id: int):
    photo = db.find_by_id(photo_id)
    if not photo:
        raise HTTPException(404, "not found")
    photo = _fresh_par_for(photo)
    return {"url": photo["par_url"], "expires_at": photo["par_expires_at"]}


@app.get("/api/duplicates", dependencies=[Depends(require_auth)])
def api_duplicates():
    photos = db.all_photos_for_dedup()
    groups = dedup.group_duplicates(photos)
    for group_list in (groups["exact"], groups["suspected"]):
        for g in group_list:
            g["photos"] = [_fresh_par_for(p) for p in g["photos"]]
    return groups


@app.delete("/api/photos/{photo_id}", dependencies=[Depends(require_auth)])
async def api_delete_photo(photo_id: int):
    photo = db.find_by_id(photo_id)
    if not photo:
        raise HTTPException(404, "not found")
    await asyncio.to_thread(storage.delete_object, photo["object_name"])
    db.delete_photo(photo_id)
    return {"deleted": photo_id}
