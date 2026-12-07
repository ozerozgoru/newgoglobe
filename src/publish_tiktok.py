"""TikTok Content Posting API ile fotoğraf kaydırmalı gönderi.

Not: Uygulaman TikTok denetiminden geçmediyse DIRECT_POST gönderileri gizli (yalnızca sen) yayınlanır.
Varsayılan MEDIA_UPLOAD: gönderi TikTok gelen kutuna taslak düşer, uygulamadan tek dokunuşla yayınlarsın.
Fotoğraf URL'lerinin alan adı TikTok geliştirici panelinde doğrulanmış olmalı (PULL_FROM_URL)."""
from __future__ import annotations

import time

import requests

from common import CFG, env, log

TT = CFG["tiktok"]
API = "https://open.tiktokapis.com/v2"


def access_token() -> str:
    """Her çalıştırmada refresh token ile taze access token alır (access token ~24 saat geçerli)."""
    r = requests.post(
        f"{API}/oauth/token/",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": env("TIKTOK_CLIENT_KEY"),
            "client_secret": env("TIKTOK_CLIENT_SECRET"),
            "grant_type": "refresh_token",
            "refresh_token": env("TIKTOK_REFRESH_TOKEN"),
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}


def creator_info(token: str) -> dict:
    r = requests.post(f"{API}/post/publish/creator_info/query/", headers=_headers(token), timeout=30)
    r.raise_for_status()
    return r.json()["data"]


def publish_photos(image_urls: list[str], title: str, description: str) -> str:
    token = access_token()
    mode = TT["post_mode"]
    post_info = {"title": title[:90], "description": description[:4000]}
    if mode == "DIRECT_POST":
        info = creator_info(token)
        privacy = TT["privacy_level"]
        if privacy not in info.get("privacy_level_options", []):
            privacy = info["privacy_level_options"][0]
            log.warning("TikTok gizlilik seviyesi %s kullanılamıyor, %s seçildi", TT["privacy_level"], privacy)
        post_info.update({"privacy_level": privacy, "disable_comment": False,
                          "auto_add_music": TT.get("auto_add_music", True)})
    body = {
        "post_info": post_info,
        "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0,
                        "photo_images": image_urls[:35]},
        "post_mode": mode,
        "media_type": "PHOTO",
    }
    r = requests.post(f"{API}/post/publish/content/init/", headers=_headers(token), json=body, timeout=60)
    if not r.ok or r.json().get("error", {}).get("code") not in (None, "ok"):
        raise RuntimeError(f"TikTok hata {r.status_code}: {r.text}")
    publish_id = r.json()["data"]["publish_id"]
    status = wait_status(token, publish_id)
    log.info("TikTok gönderi durumu: %s (%s)", status, publish_id)
    return publish_id


def wait_status(token: str, publish_id: str, timeout: int = 180) -> str:
    deadline = time.time() + timeout
    status = "UNKNOWN"
    while time.time() < deadline:
        r = requests.post(f"{API}/post/publish/status/fetch/", headers=_headers(token),
                          json={"publish_id": publish_id}, timeout=30)
        status = r.json().get("data", {}).get("status", "UNKNOWN")
        if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return status
        if status == "FAILED":
            raise RuntimeError(f"TikTok yayın başarısız: {r.text}")
        time.sleep(6)
    return status
