"""Private media storage (Implementation Guide §3.3, §4.2).

Objects are written once to attempt-specific keys and never overwritten:
    {env}/episodes/{episode}/{stage}/r{revision}/a{attempt}/{filename}
Shared references (e.g. Kristen poses) live under {env}/shared/{collection}/.
Previews are shared through short-lived signed links only.
"""
from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator
from pathlib import Path
from typing import Protocol

from app.config import Settings, StorageBackend
from app.contracts.assets import ALLOWED_CONTENT_TYPES

_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ALLOWED = set().union(*ALLOWED_CONTENT_TYPES.values())


class StorageError(RuntimeError):
    pass


class ObjectExists(StorageError):
    pass


@dataclass(frozen=True)
class StoredObject:
    key: str
    sha256: str
    byte_size: int
    content_type: str


def _segment(value: str) -> str:
    if not _SEGMENT.match(value) or ".." in value:
        raise StorageError(f"unsafe key segment: {value!r}")
    return value


def episode_key(env: str, episode_code: str, stage: str, revision: int, attempt: int, filename: str) -> str:
    return "/".join([_segment(env), "episodes", _segment(episode_code), _segment(stage),
                     f"r{int(revision)}", f"a{int(attempt)}", _segment(filename)])


def shared_key(env: str, collection: str, filename: str) -> str:
    return "/".join([_segment(env), "shared", _segment(collection), _segment(filename)])


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ObjectStore(Protocol):
    def ensure_bucket(self, wait_seconds: int = 60) -> str: ...
    def put_immutable(self, key: str, path: Path, content_type: str) -> StoredObject: ...
    def fetch(self, key: str, dest: Path) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def preview_url(self, key: str, ttl_seconds: int) -> str: ...
    def readiness(self) -> None: ...
    def list_keys(self, prefix: str) -> Iterator[tuple[str, datetime]]: ...
    def delete(self, key: str) -> None: ...


def _validate(path: Path, content_type: str, max_bytes: int) -> int:
    if content_type not in _ALLOWED:
        raise StorageError(f"content type {content_type} is not accepted")
    size = path.stat().st_size
    if size > max_bytes:
        raise StorageError(f"{path.name} is {size} bytes, above the {max_bytes} byte limit")
    return size


class LocalStore:
    """Filesystem store for local development and tests. Same immutability rules as S3."""

    def __init__(self, root: Path, max_bytes: int):
        self.root = root
        self.max_bytes = max_bytes
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise StorageError("key escapes the storage root")
        return p

    def ensure_bucket(self, wait_seconds: int = 60) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        return f"local store ready at {self.root}"

    def put_immutable(self, key: str, path: Path, content_type: str) -> StoredObject:
        size = _validate(path, content_type, self.max_bytes)
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        except FileExistsError:
            raise ObjectExists(key) from None
        digest = sha256_file(target)
        if digest != sha256_file(path):
            target.unlink()
            raise StorageError(f"checksum mismatch writing {key}")
        return StoredObject(key, digest, size, content_type)

    def fetch(self, key: str, dest: Path) -> Path:
        shutil.copyfile(self._path(key), dest)
        return dest

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def preview_url(self, key: str, ttl_seconds: int) -> str:
        return self._path(key).as_uri()

    def readiness(self) -> None:
        probe = self.root / ".readiness"
        probe.write_text("ok")
        probe.unlink()


    # used only by `comic-spy storage gc`
    def list_keys(self, prefix: str) -> Iterator[tuple[str, datetime]]:
        base = self._path(prefix.rstrip("/")) if prefix else self.root
        if not base.exists():
            return
        for p in sorted(base.rglob("*")):
            if p.is_file() and not p.name.startswith("."):
                yield (p.relative_to(self.root).as_posix(),
                       datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc))

    def delete(self, key: str) -> None:
        self._path(key).unlink()


class S3Store:
    """Private S3-compatible bucket (AWS S3, MinIO, R2...)."""

    def __init__(self, bucket: str, endpoint_url: str | None, region: str, max_bytes: int,
                 public_endpoint_url: str | None = None):
        import boto3  # lazy: only needed when S3 is configured
        from botocore.config import Config

        self.bucket = bucket
        self.max_bytes = max_bytes
        path_style = Config(s3={"addressing_style": "path"})
        self.client = boto3.client("s3", endpoint_url=endpoint_url, region_name=region, config=path_style)
        # Preview links are signed for an endpoint the person's browser can reach (e.g. localhost).
        self.presigner = (boto3.client("s3", endpoint_url=public_endpoint_url, region_name=region, config=path_style)
                          if public_endpoint_url else self.client)

    def ensure_bucket(self, wait_seconds: int = 60) -> str:
        """Create the private bucket with versioning on (idempotent). Waits for the server to come up."""
        import time

        from botocore.exceptions import ClientError, EndpointConnectionError

        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                self.client.head_bucket(Bucket=self.bucket)
                created = False
                break
            except EndpointConnectionError:
                if time.monotonic() > deadline:
                    raise StorageError("storage server did not become reachable") from None
                time.sleep(2)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
                    raise
                self.client.create_bucket(Bucket=self.bucket)
                created = True
                break
        self.client.put_bucket_versioning(Bucket=self.bucket, VersioningConfiguration={"Status": "Enabled"})
        try:  # no bucket policy means private: no anonymous access
            self.client.delete_bucket_policy(Bucket=self.bucket)
        except ClientError:
            pass
        return f"bucket {self.bucket} {'created' if created else 'exists'}; versioning enabled; no public policy"

    def put_immutable(self, key: str, path: Path, content_type: str) -> StoredObject:
        from botocore.exceptions import ClientError

        size = _validate(path, content_type, self.max_bytes)
        digest = sha256_file(path)
        try:
            with path.open("rb") as body:
                self.client.put_object(
                    Bucket=self.bucket, Key=key, Body=body, ContentType=content_type,
                    IfNoneMatch="*",  # conditional write: never overwrite an existing object
                    ChecksumSHA256=_b64_sha256(path),
                    Metadata={"sha256": digest},
                )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("PreconditionFailed", "ConditionalRequestConflict"):
                raise ObjectExists(key) from None
            raise StorageError(f"upload failed for {key}: {exc.response.get('Error', {}).get('Code')}") from None
        return StoredObject(key, digest, size, content_type)

    def fetch(self, key: str, dest: Path) -> Path:
        self.client.download_file(self.bucket, key, str(dest))
        return dest

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def preview_url(self, key: str, ttl_seconds: int) -> str:
        return self.presigner.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=ttl_seconds
        )

    def list_keys(self, prefix: str) -> Iterator[tuple[str, datetime]]:
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                yield obj["Key"], obj["LastModified"]

    def delete(self, key: str) -> None:
        """Remove every version of the object (the bucket is versioned), so space is actually freed."""
        versions = self.client.list_object_versions(Bucket=self.bucket, Prefix=key)
        targets = [{"Key": v["Key"], "VersionId": v["VersionId"]}
                   for v in versions.get("Versions", []) + versions.get("DeleteMarkers", []) if v["Key"] == key]
        if targets:
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": targets, "Quiet": True})

    def readiness(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)
        status = self.client.get_public_access_block(Bucket=self.bucket) if _is_aws(self.client) else None
        if status:
            cfg = status["PublicAccessBlockConfiguration"]
            if not all(cfg.values()):
                raise StorageError("bucket public access block is not fully enabled")


def _b64_sha256(path: Path) -> str:
    import base64

    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode()


def _is_aws(client) -> bool:
    return "amazonaws.com" in client.meta.endpoint_url


def store_from_settings(settings: Settings) -> ObjectStore:
    if settings.storage_backend is StorageBackend.local:
        return LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    return S3Store(settings.s3_bucket, settings.s3_endpoint_url, settings.s3_region, settings.max_upload_bytes,
                   settings.s3_public_endpoint_url)
