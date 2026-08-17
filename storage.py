import os
import shutil
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

FAKE = os.environ.get("PHOTOWORLD_FAKE_STORAGE") == "1"


def object_key(sha256: str) -> str:
    return f"photos/{sha256[:2]}/{sha256}"


# -------------------- fake local-disk backend --------------------

FAKE_DIR = Path(os.environ.get("PHOTOWORLD_FAKE_DIR", "./_fake_bucket")).resolve()
# Relative URL — browser resolves against page origin, so any host/port works.
FAKE_BASE_URL = os.environ.get("PHOTOWORLD_FAKE_BASE_URL", "/fake")


def _fake_path(name: str) -> Path:
    # Prevent path traversal — object keys are content-addressed, but be strict anyway.
    resolved = (FAKE_DIR / name).resolve()
    if FAKE_DIR not in resolved.parents and resolved != FAKE_DIR:
        raise ValueError("bad object name")
    return resolved


def _fake_health() -> dict:
    FAKE_DIR.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "bucket": "_fake_bucket", "region": "local", "namespace": "fake", "fake": True}


def _fake_upload_stream(name: str, stream, content_type: str) -> None:
    path = _fake_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        shutil.copyfileobj(stream, f, length=1 << 20)


def _fake_delete_object(name: str) -> None:
    try:
        _fake_path(name).unlink()
    except FileNotFoundError:
        pass


def _fake_object_exists(name: str) -> bool:
    return _fake_path(name).is_file()


def _fake_head_object_size(name: str) -> int | None:
    p = _fake_path(name)
    return p.stat().st_size if p.is_file() else None


def _fake_create_par(name: str, ttl_hours: int = 1, access_type: str = "ObjectRead") -> tuple[str, str]:
    _ = access_type  # fake backend doesn't differentiate — /fake/{name} accepts GET; PUT is handled by FastAPI route
    expires = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
    return f"{FAKE_BASE_URL}/{name}", expires.isoformat(timespec="seconds")


def fake_write_object(name: str, body: bytes) -> None:
    """Test/dev helper — used by the FastAPI /fake PUT route so the agent can PUT to a presigned URL."""
    path = _fake_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(body)


# -------------------- real OCI backend --------------------

if not FAKE:
    import oci
    from oci.object_storage import ObjectStorageClient
    from oci.object_storage.models import CreatePreauthenticatedRequestDetails

    def _build_client() -> tuple["ObjectStorageClient", str]:
        try:
            signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
            region = signer.region
            return ObjectStorageClient(config={"region": region}, signer=signer), region
        except Exception:
            pass
        config_file = os.path.expanduser(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"))
        profile = os.environ.get("OCI_CONFIG_PROFILE", "DEFAULT")
        config = oci.config.from_file(config_file, profile)
        if "OCI_REGION" in os.environ:
            config["region"] = os.environ["OCI_REGION"]
        return ObjectStorageClient(config), config["region"]

    @lru_cache(maxsize=1)
    def _client_and_meta() -> tuple["ObjectStorageClient", str, str, str]:
        client, region = _build_client()
        bucket = os.environ["OCI_BUCKET"]
        namespace = os.environ.get("OCI_NAMESPACE") or client.get_namespace().data
        return client, region, namespace, bucket

    def health() -> dict:
        client, region, namespace, bucket = _client_and_meta()
        client.head_bucket(namespace, bucket)
        return {"ok": True, "bucket": bucket, "region": region, "namespace": namespace}

    def upload_stream(name: str, stream, content_type: str) -> None:
        client, _, namespace, bucket = _client_and_meta()
        client.put_object(namespace, bucket, name, stream, content_type=content_type)

    def delete_object(name: str) -> None:
        client, _, namespace, bucket = _client_and_meta()
        try:
            client.delete_object(namespace, bucket, name)
        except oci.exceptions.ServiceError as e:
            if e.status != 404:
                raise

    def object_exists(name: str) -> bool:
        client, _, namespace, bucket = _client_and_meta()
        try:
            client.head_object(namespace, bucket, name)
            return True
        except oci.exceptions.ServiceError as e:
            if e.status == 404:
                return False
            raise

    def head_object_size(name: str) -> int | None:
        client, _, namespace, bucket = _client_and_meta()
        try:
            resp = client.head_object(namespace, bucket, name)
            length = resp.headers.get("Content-Length") or resp.headers.get("content-length")
            return int(length) if length is not None else None
        except oci.exceptions.ServiceError as e:
            if e.status == 404:
                return None
            raise

    def create_par(name: str, ttl_hours: int = 1, access_type: str = "ObjectRead") -> tuple[str, str]:
        client, region, namespace, bucket = _client_and_meta()
        expires = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
        details = CreatePreauthenticatedRequestDetails(
            name=f"pw-{name.rsplit('/', 1)[-1][:32]}",
            object_name=name,
            access_type=access_type,
            time_expires=expires,
        )
        par = client.create_preauthenticated_request(namespace, bucket, details).data
        url = f"https://objectstorage.{region}.oraclecloud.com{par.access_uri}"
        return url, expires.isoformat(timespec="seconds")

else:
    health = _fake_health
    upload_stream = _fake_upload_stream
    delete_object = _fake_delete_object
    object_exists = _fake_object_exists
    head_object_size = _fake_head_object_size
    create_par = _fake_create_par
