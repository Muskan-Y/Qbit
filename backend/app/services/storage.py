"""Object storage: local filesystem (dev) or AWS S3 with SSE-AES256 (prod)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.config import get_settings


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name)[:200] or "file"


class Storage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> str: ...
    def get(self, url: str) -> bytes: ...
    def delete(self, url: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, data: bytes, content_type: str) -> str:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("Invalid storage key")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return f"file://{path.as_posix()}"

    def _path(self, url: str) -> Path:
        path = Path(url.removeprefix("file://")).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("Path outside storage root")
        return path

    def get(self, url: str) -> bytes:
        return self._path(url).read_bytes()

    def delete(self, url: str) -> None:
        self._path(url).unlink(missing_ok=True)


class S3Storage:
    def __init__(self, bucket: str, region: str, prefix: str):
        import boto3

        self.bucket, self.prefix = bucket, prefix
        self.client = boto3.client("s3", region_name=region)

    def put(self, key: str, data: bytes, content_type: str) -> str:
        full_key = f"{self.prefix}{key}"
        self.client.put_object(
            Bucket=self.bucket, Key=full_key, Body=data, ContentType=content_type, ServerSideEncryption="AES256"
        )
        return f"s3://{self.bucket}/{full_key}"

    def _key(self, url: str) -> str:
        prefix = f"s3://{self.bucket}/"
        if not url.startswith(prefix):
            raise ValueError("URL does not belong to configured bucket")
        return url[len(prefix):]

    def get(self, url: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(url))["Body"].read()

    def delete(self, url: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(url))


def object_key(user_id: str, document_id: str, file_name: str) -> str:
    return f"{user_id}/{document_id}/{_safe_name(file_name)}"


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    if s.storage_backend == "s3":
        if not s.s3_bucket:
            raise RuntimeError("STORAGE_BACKEND=s3 requires S3_BUCKET")
        return S3Storage(s.s3_bucket, s.s3_region, s.s3_prefix)
    return LocalStorage(s.data_dir / "uploads")
