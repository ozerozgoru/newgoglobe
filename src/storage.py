"""Görsellerin herkese açık URL'si.

Ücretsiz yol (varsayılan): depo herkese açık olur, görseller zaten depoya kaydedildiği için
jsDelivr CDN üzerinden https://cdn.jsdelivr.net/gh/<kullanıcı>/<depo>@main/<yol> adresiyle sunulur.
İstersen config.yaml'da storage.provider: s3 yapıp Cloudflare R2 kullanabilirsin."""
from __future__ import annotations

from pathlib import Path

from common import CFG, ROOT, env

S = CFG["storage"]
_client = None


def client():
    global _client
    if _client is None:
        import boto3

        _client = boto3.client(
            "s3",
            endpoint_url=env("S3_ENDPOINT"),
            aws_access_key_id=env("S3_ACCESS_KEY"),
            aws_secret_access_key=env("S3_SECRET_KEY"),
            region_name="auto",
        )
    return _client


def upload(path: Path, key: str) -> str:
    if S.get("provider", "jsdelivr") == "jsdelivr":
        rel = Path(path).resolve().relative_to(ROOT).as_posix()
        return f"https://cdn.jsdelivr.net/gh/{S['github_repo']}@main/{rel}"
    client().upload_file(str(path), S["bucket"], key, ExtraArgs={"ContentType": "image/jpeg"})
    return f"{S['public_base_url'].rstrip('/')}/{key}"
