"""Görsel bulma.
Yapay zekâ (config.yaml > images.ai_order): cloudflare (Workers AI FLUX) / pollinations — anahtar gerekir.
Stok (config.yaml > images.order):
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
        artist = re.sub(r"<[^>]+>", " ", meta.get("Artist", {}).get("value", ""))
        artist = re.sub(r"\(?https?://\S+\)?", "", artist)
        artist = re.sub(r"\s+", " ", artist.split("\n")[0] if "\n" in artist.strip() else artist).strip(" ,;-")[:40] or "Wikimedia"
        return img, {"provider": "Wikimedia Commons", "photographer": artist, "license": lic,
                     "url": info.get("descriptionurl", "")}
    raise LookupError(f"Wikimedia'da görsel yok: {query}")


def pixabay(query: str, used: set[str], orientation: str = "vertical") -> tuple[Image.Image, dict]:
    r = requests.get("https://pixabay.com/api/", timeout=30, params={
        "key": env("PIXABAY_API_KEY"), "q": query[:100], "image_type": "photo",
        "orientation": orientation, "per_page": 20, "safesearch": "true", "min_width": MIN_W})
    r.raise_for_status()
    hits = [h for h in r.json().get("hits", []) if str(h["id"]) not in used]
    if not hits and orientation == "vertical":
        return pixabay(query, used, "all")
    if not hits:
        raise LookupError(f"Pixabay'de görsel yok: {query}")
    hit = hits[0]  # en alakalı sonuç; rastgele seçim alakasız görsel getiriyordu
    used.add(str(hit["id"]))
    return _download(hit["largeImageURL"]), {"provider": "Pixabay", "photographer": hit.get("user", ""),
                                             "license": "Pixabay License", "url": hit.get("pageURL", "")}


PROVIDERS = {"nasa": nasa, "wikimedia": wikimedia, "pixabay": pixabay}


def find_image(query: str, used: set[str], pillar: str | None = None) -> tuple[Image.Image, dict]:
    order = list(CFG["images"].get("order", ["pixabay", "wikimedia"]))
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


# ---------- yapay zekâ görselleri ----------

def _ai_prompt(prompt: str) -> str:
    return f"{prompt.strip().rstrip('.')}. {CFG['images'].get('ai_style', '')}"[:1800]


def cloudflare_ai(prompt: str, w: int, h: int) -> Image.Image:
    import base64

    acc, tok = env("CF_ACCOUNT_ID", required=False), env("CF_API_TOKEN", required=False)
    if not (acc and tok):
        raise LookupError("Cloudflare anahtarı yok")
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                      headers={"Authorization": f"Bearer {tok}"}, json={"prompt": _ai_prompt(prompt), "steps": 8},
                      timeout=120)
    r.raise_for_status()
    return Image.open(io.BytesIO(base64.b64decode(r.json()["result"]["image"]))).convert("RGB")


def pollinations_ai(prompt: str, w: int, h: int) -> Image.Image:
    from urllib.parse import quote

    key = env("POLLINATIONS_API_KEY", required=False)
    if not key:
        raise LookupError("Pollinations anahtarı yok")
    r = requests.get(f"https://gen.pollinations.ai/image/{quote(_ai_prompt(prompt))}",
                     params={"model": "flux", "width": w, "height": h, "nologo": "true", "enhance": "false"},
                     headers={"Authorization": f"Bearer {key}"}, timeout=180)
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image/"):
        raise RuntimeError(f"Pollinations görsel döndürmedi: {r.text[:200]}")
    return Image.open(io.BytesIO(r.content)).convert("RGB")


AI_PROVIDERS = {"cloudflare": cloudflare_ai, "pollinations": pollinations_ai}


def ai_available() -> bool:
    return bool((env("CF_ACCOUNT_ID", required=False) and env("CF_API_TOKEN", required=False))
                or env("POLLINATIONS_API_KEY", required=False))


def ai_image(prompt: str, w: int = 1080, h: int = 1350) -> tuple[Image.Image, dict]:
    last = None
    for name in CFG["images"].get("ai_order", ["cloudflare", "pollinations"]):
        try:
            img = AI_PROVIDERS[name](prompt, w, h)
            log.info("AI görsel (%s): %s", name, prompt[:70])
            return img, {"provider": "Yapay zekâ", "photographer": "", "license": "AI", "ai": True}
        except LookupError:
            continue
        except Exception as e:  # noqa: BLE001
            last = e
            log.warning("AI görsel hatası (%s): %s", name, e)
    raise LookupError(f"AI görsel üretilemedi: {last}")


def project_photo(used: set[str]):
    """Gerçek proje/uygulama fotoğrafları (projects/ klasörü) hizmet içeriklerinde önceliklidir."""
    from common import ROOT

    files = sorted(p for p in (ROOT / "projects").glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    fresh = [p for p in files if p.name not in used]
    if not fresh:
        return None
    pick = fresh[0]
    used.add(pick.name)
    return Image.open(pick).convert("RGB"), {"provider": "Gazipaşa Peyzaj", "photographer": "", "project": True}


def find_visual(item: dict, category: str | None, used: set[str], w: int = 1080, h: int = 1350):
    """Kategoriye göre kaynak: content_plan.yaml > categories.<id>.images = ai | stock.
    AI istenip üretilemezse stok fotoğrafa, stok bulunamazsa (anahtar varsa) AI'ya döner."""
    from common import PLAN

    mode = PLAN.get("categories", {}).get(category or "", {}).get("images", "stock")
    if category == "hizmet":
        proj = project_photo(used)
        if proj:
            return proj
    query = item.get("image_query") or item.get("title") or "garden"
    prompt = item.get("ai_prompt") or ""
    if mode == "ai" and prompt and ai_available():
        try:
            return ai_image(prompt, w, h)
        except LookupError as e:
            log.warning("%s — stok fotoğrafa dönülüyor", e)
    try:
        return find_image(query, used, category)
    except LookupError:
        if prompt and ai_available():
            return ai_image(prompt, w, h)
        raise
