"""Lisanslı görsel bulma. Varsayılan: Pexels (ticari kullanım serbest, atıf önerilir)."""
from __future__ import annotations

import io
import random

import requests
from PIL import Image

from common import CFG, env, log

PEXELS_URL = "https://api.pexels.com/v1/search"


def pexels(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    r = requests.get(
        PEXELS_URL,
        headers={"Authorization": env("PEXELS_API_KEY")},
        params={"query": query, "orientation": "portrait", "per_page": 15, "size": "large"},
        timeout=30,
    )
    r.raise_for_status()
    photos = [p for p in r.json().get("photos", []) if str(p["id"]) not in used
              and p["width"] >= CFG["images"]["min_width"]]
    if not photos:
        raise LookupError(f"Pexels'te görsel yok: {query}")
    photo = random.choice(photos[:5])
    used.add(str(photo["id"]))
    img_bytes = requests.get(photo["src"]["large2x"], timeout=60).content
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    credit = {"provider": "Pexels", "photographer": photo["photographer"], "url": photo["url"]}
    return img, credit


def ai_image(query: str) -> tuple[Image.Image, dict]:
    """AI görsel üretimi için yer tutucu. Kullandığın servisin API'sini buraya bağla.
    AI görsel kullanılan gönderilerde Instagram'da is_ai_generated=true otomatik açılır."""
    raise NotImplementedError("AI görsel sağlayıcısı henüz bağlanmadı")


def find_image(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    provider = CFG["images"]["provider"]
    if provider == "ai":
        return ai_image(query)
    try:
        return pexels(query, used)
    except LookupError:
        # sorguyu sadeleştirip tekrar dene: ilk iki kelime
        short = " ".join(query.split()[:2])
        log.info("Görsel bulunamadı, sade sorgu: %s", short)
        return pexels(short, used)
