"""Görselleri herkese açık bir kovaya yükler (Cloudflare R2 / S3 uyumlu)."""
from __future__ import annotations

from pathlib import Path

import boto3

from common import CFG, env

_client = None


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            endpoint_url=env("S3_ENDPOINT"),  # R2: https://<account_id>.r2.cloudflarestorage.com
            aws_access_key_id=env("S3_ACCESS_KEY"),
            aws_secret_access_key=env("S3_SECRET_KEY"),
            region_name="auto",
        )
    return _client


def upload(path: Path, key: str) -> str:
    client().upload_file(str(path), CFG["storage"]["bucket"], key,
                         ExtraArgs={"ContentType": "image/jpeg"})
    return f"{CFG['storage']['public_base_url'].rstrip('/')}/{key}"
