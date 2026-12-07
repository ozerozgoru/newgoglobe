"""Claude API ile günün gönderi planlarını üretir (konu, başlık, kareler, açıklama, hikaye anketi)."""
from __future__ import annotations

import json
import random
import re

import requests

from common import CFG, DATA, env, log, read_json, write_json

API_URL = "https://api.anthropic.com/v1/messages"

SYSTEM = """Sen "NewGo Globe" adlı Türkçe Instagram/TikTok keşif hesabının baş editörüsün.
Kitle: 18-40 yaş, Türkiye. Ton: merak uyandıran, samimi, "siz" hitabı, abartısız, doğru.

Kurallar:
- Her iddia gerçek ve doğrulanabilir olmalı. Her kare için güvenilir bir kaynak URL'si ver
  (ansiklopedi, büyük haber ajansı, bilimsel kurum). Emin olmadığın bilgiyi YAZMA.
- Kapak başlığı cevabı vermez, kaydırmaya zorlar. En fazla 70 karakter.
  Vurgulanacak 1-3 kelimeyi *yıldız* içine al (ör: "Dünyanın *en soğuk* köyünde hayat").
- Başka hesapların başlıklarını kopyalama; özgün yaz.
- Kare metinleri kısa: başlık en fazla 45 karakter, açıklama en fazla 160 karakter.
- image_query İngilizce olsun ve stok fotoğraf sitesinde bulunabilecek somut bir sahne tarif etsin
  (ör: "yakutsk winter street fog", "japanese school lunch classroom"). Gerçek kişi adı kullanma.
- Siyaset, trajedi istismarı, sağlık tavsiyesi ve komplo teorisi yok.
- Açıklamanın ilk satırı kanca, sonra 2-3 cümle, sonra "Kaydet, sonra tekrar bak." ve soru.
- 8-12 Türkçe+İngilizce karışık hashtag.

YALNIZCA şu şemaya uyan geçerli JSON döndür, başka hiçbir şey yazma:
{
  "topic": "kısa konu adı",
  "pillar": "pillar id",
  "cover_headline": "…",
  "cover_image_query": "…",
  "slides": [
    {"title": "…", "text": "…", "image_query": "…", "source_url": "https://…"}
  ],
  "caption": "…",
  "hashtags": ["#…"],
  "story_poll": {"question": "…", "options": ["…", "…"]},
  "tiktok_title": "en fazla 90 karakter"
}"""


def pick_pillars(n: int) -> list[dict]:
    pillars = CFG["pillars"]
    chosen: list[dict] = []
    while len(chosen) < n:
        p = random.choices(pillars, weights=[x["weight"] for x in pillars])[0]
        if p not in chosen or len(chosen) >= len(pillars):
            chosen.append(p)
    return chosen


def recent_topics(limit: int = 120) -> list[str]:
    hist = read_json(DATA / "history.json", default=[])
    return [h["topic"] for h in hist[-limit:]]


def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("Claude yanıtında JSON bulunamadı")
    return json.loads(match.group(0))


def generate_post(pillar: dict, avoid: list[str]) -> dict:
    c = CFG["claude"]
    n_slides = random.randint(CFG["render"]["slides_min"], CFG["render"]["slides_max"])
    user = (
        f"Sütun: {pillar['name']} (id: {pillar['id']}).\n"
        f"İçerik karesi sayısı (kapak hariç): {n_slides}.\n"
        f"Daha önce işlenen konular, TEKRARLAMA: {', '.join(avoid[-60:]) or 'yok'}.\n"
        "Bu hafta ilgi çekecek, az bilinen ama doğrulanabilir bir konu seç ve gönderiyi üret."
    )
    body = {
        "model": c["model"],
        "max_tokens": c["max_tokens"],
        "system": SYSTEM,
        "messages": [{"role": "user", "content": user}],
    }
    if c.get("use_web_search"):
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]

    r = requests.post(
        API_URL,
        headers={
            "x-api-key": env("ANTHROPIC_API_KEY"),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json=body,
        timeout=300,
    )
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    post = _extract_json(text)
    validate(post)
    return post


def validate(post: dict) -> None:
    for key in ("topic", "cover_headline", "slides", "caption", "hashtags"):
        if not post.get(key):
            raise ValueError(f"Eksik alan: {key}")
    for i, s in enumerate(post["slides"]):
        if not str(s.get("source_url", "")).startswith("http"):
            raise ValueError(f"Kare {i + 1} kaynaksız; yayınlanmaz")


def generate_day(n: int) -> list[dict]:
    avoid = recent_topics()
    posts = []
    for pillar in pick_pillars(n):
        for attempt in range(3):
            try:
                post = generate_post(pillar, avoid)
                avoid.append(post["topic"])
                posts.append(post)
                log.info("Üretildi: %s", post["topic"])
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Üretim denemesi %d başarısız (%s): %s", attempt + 1, pillar["id"], e)
        else:
            raise RuntimeError(f"{pillar['id']} için gönderi üretilemedi")
    return posts


def remember(post: dict, date: str) -> None:
    hist = read_json(DATA / "history.json", default=[])
    hist.append({"date": date, "topic": post["topic"], "pillar": post.get("pillar")})
    write_json(DATA / "history.json", hist)
