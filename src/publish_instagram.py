"""Instagram API (Instagram Login) ile carousel, Reels, hikaye (foto/video) yayınlama, token yenileme ve istatistik."""
from __future__ import annotations

import time

import requests

from common import CFG, env, log

IG = CFG["instagram"]


def _host() -> str:
    """IGAA… = Instagram girişi (graph.instagram.com), EAA… = Facebook girişi (graph.facebook.com)."""
    return "https://graph.facebook.com" if _token().startswith("EAA") else IG["api_host"]


def _base() -> str:
    return f"{_host()}/{IG['api_version']}"


def _token() -> str:
    return env("IG_ACCESS_TOKEN")


def _user() -> str:
    return env("IG_USER_ID")


def _post(path: str, **params) -> dict:
    params["access_token"] = _token()
    r = requests.post(f"{_base()}/{path}", data=params, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Instagram hata {r.status_code}: {r.text}")
    return r.json()


def _get(path: str, **params) -> dict:
    params["access_token"] = _token()
    r = requests.get(f"{_base()}/{path}", params=params, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Instagram hata {r.status_code}: {r.text}")
    return r.json()


def _wait(container_id: str, timeout: int = 300) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = _get(container_id, fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container {container_id} durumu: {status}")
        time.sleep(5)
    raise TimeoutError(f"Container {container_id} zamanında hazır olmadı")


def publish_carousel(image_urls: list[str], caption: str, ai_generated: bool = False) -> str:
    children = []
    for url in image_urls[:20]:
        params = {"image_url": url, "is_carousel_item": "true"}
        if ai_generated:
            params["is_ai_generated"] = "true"
        children.append(_post(f"{_user()}/media", **params)["id"])
    for c in children:
        _wait(c)
    parent = _post(f"{_user()}/media", media_type="CAROUSEL",
                   children=",".join(children), caption=caption)["id"]
    _wait(parent)
    media_id = _post(f"{_user()}/media_publish", creation_id=parent)["id"]
    log.info("Instagram carousel yayınlandı: %s", media_id)
    return media_id


def publish_image(image_url: str, caption: str, ai_generated: bool = False) -> str:
    params = {"image_url": image_url, "caption": caption}
    if ai_generated:
        params["is_ai_generated"] = "true"
    cid = _post(f"{_user()}/media", **params)["id"]
    _wait(cid)
    media_id = _post(f"{_user()}/media_publish", creation_id=cid)["id"]
    log.info("Instagram tek görsel yayınlandı: %s", media_id)
    return media_id


def publish_story(image_url: str) -> str:
    cid = _post(f"{_user()}/media", media_type="STORIES", image_url=image_url)["id"]
    _wait(cid)
    media_id = _post(f"{_user()}/media_publish", creation_id=cid)["id"]
    log.info("Instagram hikaye yayınlandı: %s", media_id)
    return media_id


def publish_reel(video_url: str, caption: str, cover_url: str | None = None) -> str:
    params = {"media_type": "REELS", "video_url": video_url, "caption": caption, "share_to_feed": "true"}
    if cover_url:
        params["cover_url"] = cover_url
    cid = _post(f"{_user()}/media", **params)["id"]
    _wait(cid, timeout=900)  # video işlenmesi birkaç dakika sürebilir
    media_id = _post(f"{_user()}/media_publish", creation_id=cid)["id"]
    log.info("Instagram Reels yayınlandı: %s", media_id)
    return media_id


def publish_story_video(video_url: str) -> str:
    cid = _post(f"{_user()}/media", media_type="STORIES", video_url=video_url)["id"]
    _wait(cid, timeout=900)
    media_id = _post(f"{_user()}/media_publish", creation_id=cid)["id"]
    log.info("Instagram video hikaye yayınlandı: %s", media_id)
    return media_id


def find_published(caption: str, limit: int = 10) -> str | None:
    """Son paylaşımlarda aynı açıklamaya sahip gönderi varsa id'sini döner (tekrar paylaşımı önler).
    Instagram bazen media_publish'te hata döndürüp gönderiyi yine de yayınlıyor."""
    key = " ".join(caption.split())[:120]
    items = _get(f"{_user()}/media", fields="id,caption,timestamp", limit=limit).get("data", [])
    for m in items:
        if " ".join((m.get("caption") or "").split())[:120] == key:
            return m["id"]
    return None


def permalink(media_id: str) -> str:
    return _get(media_id, fields="permalink").get("permalink", "")


def insights(media_id: str) -> dict:
    try:
        data = _get(f"{media_id}/insights", metric="reach,saved,shares,likes,comments,views")
    except RuntimeError:
        data = _get(f"{media_id}/insights", metric="reach,saved,shares,likes,comments")
    return {m["name"]: m["values"][0]["value"] for m in data.get("data", [])}


def refresh_token() -> str:
    """Uzun ömürlü token'ı 60 gün daha uzatır. Yeni token'ı döner (Facebook token'ında aynısını döner)."""
    if _token().startswith("EAA"):
        return _token()
    r = requests.get(f"{IG['api_host']}/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": _token()},
                     timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]
