"""Görsel bulma. Sıra (config.yaml > images.order):
  nasa      -> NASA Image Library (anahtar gerekmez; NASA görselleri genelde kamu malı)
  wikimedia -> Wikimedia Commons (serbest lisanslı; atıf + lisans adı açıklamaya yazılır)
  pixabay   -> Pixabay (son çare; konuya uymayabilir)
Uzay/bilim konularında NASA önce denenir, diğerlerinde Wikimedia."""
from __future__ import annotations

import io
import re

import requests
from PIL import Image

from common import CFG, env, log

UA = {"User-Agent": "NewGoGlobeBot/1.0 (https://github.com/ozerozgoru/newgoglobe)"}
MIN_W = CFG["images"]["min_width"]
# Harita, şema, logo vb. carousel için uygun olmayan dosyaları ele
BAD_TITLE = re.compile(r"map|diagram|chart|logo|flag|graph|plot|svg|icon|seal|coat of arms|"
                       r"locator|scheme|schematic|table|text|signature|stamp|patch|insignia|emblem|badge|poster|cover|screenshot|infographic", re.I)
OK_LICENSE = re.compile(r"public domain|pd|cc0|cc by|cc-by", re.I)


def _download(url: str) -> Image.Image:
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def nasa(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    r = requests.get("https://images-api.nasa.gov/search",
                     params={"q": query, "media_type": "image"}, headers=UA, timeout=30)
    r.raise_for_status()
    items = r.json().get("collection", {}).get("items", [])[:20]
    for it in items:
        data = (it.get("data") or [{}])[0]
        nid = data.get("nasa_id", "")
        title = data.get("title", "")
        if not nid or nid in used or BAD_TITLE.search(title):
            continue
        # tam boy dosyayı al (…~orig.jpg ya da ~large.jpg)
        assets = requests.get(it["href"], headers=UA, timeout=30).json()
        jpgs = [a for a in assets if a.lower().endswith((".jpg", ".jpeg"))]
        pick = next((a for a in jpgs if "~large" in a), None) or next((a for a in jpgs if "~orig" in a), None)
        if not pick:
            continue
        img = _download(pick.replace("http://", "https://"))
        if img.width < MIN_W * 0.7:
            continue
        used.add(nid)
        return img, {"provider": "NASA", "photographer": data.get("center", "NASA"),
                     "license": "Public domain", "url": f"https://images.nasa.gov/details/{nid}"}
    raise LookupError(f"NASA'da görsel yok: {query}")


def wikimedia(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"filetype:bitmap {query}", "gsrlimit": 15,
        "prop": "imageinfo", "iiprop": "url|size|extmetadata|mime", "iiurlwidth": 1600,
    })
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    for p in pages:
        title = p.get("title", "")
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if title in used or BAD_TITLE.search(title) or not OK_LICENSE.search(lic):
            continue
        if info.get("mime") not in ("image/jpeg", "image/png") or info.get("width", 0) < MIN_W:
            continue
        img = _download(info.get("thumburl") or info["url"])
        used.add(title)
        artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip()[:60] or "Wikimedia"
        return img, {"provider": "Wikimedia Commons", "photographer": artist, "license": lic,
                     "url": info.get("descriptionurl", "")}
    raise LookupError(f"Wikimedia'da görsel yok: {query}")


def pixabay(query: str, used: set[str]) -> tuple[Image.Image, dict]:
    r = requests.get("https://pixabay.com/api/", timeout=30, params={
        "key": env("PIXABAY_API_KEY"), "q": query[:100], "image_type": "photo",
        "orientation": "vertical", "per_page": 20, "safesearch": "true", "min_width": MIN_W})
    r.raise_for_status()
    hits = [h for h in r.json().get("hits", []) if str(h["id"]) not in used]
    if not hits:
        raise LookupError(f"Pixabay'de görsel yok: {query}")
    hit = hits[0]  # en alakalı sonuç; rastgele seçim alakasız görsel getiriyordu
    used.add(str(hit["id"]))
    return _download(hit["largeImageURL"]), {"provider": "Pixabay", "photographer": hit.get("user", ""),
                                             "license": "Pixabay License", "url": hit.get("pageURL", "")}


PROVIDERS = {"nasa": nasa, "wikimedia": wikimedia, "pixabay": pixabay}


def find_image(query: str, used: set[str], pillar: str | None = None) -> tuple[Image.Image, dict]:
    order = list(CFG["images"].get("order", ["wikimedia", "nasa", "pixabay"]))
    if pillar == "science_space" and "nasa" in order:
        order.remove("nasa")
        order.insert(0, "nasa")
    words = query.split()
    queries = [query] + ([" ".join(words[:2])] if len(words) > 2 else [])
    for name in order:
        if name == "pixabay" and not env("PIXABAY_API_KEY", required=False):
            continue
        for q in queries:
            try:
                img, credit = PROVIDERS[name](q, used)
                log.info("Görsel: %s ← %s (%s)", q, name, credit.get("license"))
                return img, credit
            except LookupError:
                continue
            except Exception as e:  # noqa: BLE001
                log.warning("%s hatası (%s): %s", name, q, e)
                break
    raise LookupError(f"Hiçbir kaynakta görsel yok: {query}")
