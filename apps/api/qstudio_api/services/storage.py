"""Object storage abstraction (local filesystem for development, Amazon S3 in AWS).

Keys are tenant-scoped: ``ws/<workspace_id>/<kind>/<id>``.  Authorisation is
always checked in the database before an object is read — object keys are not
access tokens.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from ..config import Settings


class ObjectStore:
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalObjectStore(ObjectStore):
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root) + os.sep):
            raise ValueError("invalid object key")
        return p

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass


class S3ObjectStore(ObjectStore):
    """Amazon S3 store (SSE-KMS/SSE-S3 is enforced by the bucket policy in Terraform)."""

    def __init__(self, bucket: str, region: str):
        import boto3  # type: ignore  # installed in production images (requirements-aws.txt)
        self.bucket = bucket
        self.s3 = boto3.client("s3", region_name=region)

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
                           ServerSideEncryption="aws:kms")

    def get(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)


def make_store(settings: Settings) -> ObjectStore:
    if settings.storage_backend == "s3":
        if not settings.s3_bucket:
            raise RuntimeError("QSTUDIO_S3_BUCKET is required when QSTUDIO_STORAGE_BACKEND=s3")
        return S3ObjectStore(settings.s3_bucket, settings.aws_region)
    return LocalObjectStore(settings.storage_dir)


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()
