"""Lisanslı görsel bulma. Varsayılan: Pixabay (ücretsiz, ticari kullanım serbest). Alternatif: Pexels."""
from __future__ import annotations

import io
import random

import requests
from PIL import Image

from common import CFG, env, log

PEXELS_URL = "https://api.pexels.com/v1/search"
PIXABAY_URL = "https://pixabay.com/api/"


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


def pixabay(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    r = requests.get(
        PIXABAY_URL,
        params={"key": env("PIXABAY_API_KEY"), "q": query[:100], "image_type": "photo",
                "orientation": "vertical", "per_page": 20, "safesearch": "true",
                "min_width": CFG["images"]["min_width"]},
        timeout=30,
    )
    r.raise_for_status()
    hits = [h for h in r.json().get("hits", []) if str(h["id"]) not in used]
    if not hits:
        raise LookupError(f"Pixabay'de görsel yok: {query}")
    hit = random.choice(hits[:5])
    used.add(str(hit["id"]))
    img_bytes = requests.get(hit["largeImageURL"], timeout=60).content
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    credit = {"provider": "Pixabay", "photographer": hit.get("user", "Pixabay"), "url": hit.get("pageURL", "")}
    return img, credit


def ai_image(query: str) -> tuple[Image.Image, dict]:
    """AI görsel üretimi için yer tutucu. Kullandığın servisin API'sini buraya bağla.
    AI görsel kullanılan gönderilerde Instagram'da is_ai_generated=true otomatik açılır."""
    raise NotImplementedError("AI görsel sağlayıcısı henüz bağlanmadı")


def find_image(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    provider = CFG["images"]["provider"]
    if provider == "ai":
        return ai_image(query)
    search = pexels if provider == "pexels" else pixabay
    try:
        return search(query, used)
    except LookupError:
        # sorguyu sadeleştirip tekrar dene: ilk iki kelime, sonra ilk kelime
        for short in (" ".join(query.split()[:2]), query.split()[0]):
            log.info("Görsel bulunamadı, sade sorgu: %s", short)
            try:
                return search(short, used)
            except LookupError:
                continue
        raise
