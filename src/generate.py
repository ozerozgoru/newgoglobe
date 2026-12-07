"""Ücretsiz LLM (Gemini, yedek Groq) ile günün gönderi planlarını üretir (konu, başlık, kareler, açıklama, hikaye anketi)."""
from __future__ import annotations

import json
import random
import re

import requests

from common import CFG, DATA, env, log, read_json, write_json

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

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
    n_slides = random.randint(CFG["render"]["slides_min"], CFG["render"]["slides_max"])
    user = (
        f"Sütun: {pillar['name']} (id: {pillar['id']}).\n"
        f"İçerik karesi sayısı (kapak hariç): {n_slides}.\n"
        f"Daha önce işlenen konular, TEKRARLAMA: {', '.join(avoid[-60:]) or 'yok'}.\n"
        "Bu hafta ilgi çekecek, az bilinen ama doğrulanabilir bir konu seç ve gönderiyi üret."
    )
    text = ask_llm(user)
    post = _extract_json(text)
    validate(post)
    return post


def ask_gemini(user: str) -> str:
    """Ücretsiz Gemini. Yoğunluk (429/503) ve zaman aşımında bekleyip tekrar dener, sonra yedek modele geçer."""
    import time

    c = CFG["llm"]
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.9, "maxOutputTokens": 8192,
                             "responseMimeType": "application/json"},
    }
    if c.get("use_web_search"):
        body["tools"] = [{"google_search": {}}]
        body["generationConfig"].pop("responseMimeType")
    headers = {"x-goog-api-key": env("GEMINI_API_KEY"), "Content-Type": "application/json"}
    last = None
    for model in c["gemini_models"]:
        for attempt in range(3):
            try:
                r = requests.post(GEMINI_URL.format(model=model), headers=headers, json=body, timeout=120)
                if r.status_code in (429, 500, 503):
                    raise RuntimeError(f"{model} meşgul ({r.status_code})")
                r.raise_for_status()
                return _gemini_text(r.json())
            except Exception as e:  # noqa: BLE001
                last = e
                wait = 15 * (attempt + 1)
                log.warning("Gemini %s denemesi %d başarısız: %s — %ds bekleniyor", model, attempt + 1, e, wait)
                time.sleep(wait)
    raise RuntimeError(f"Gemini yanıt vermedi: {last}")


def _gemini_text(data: dict) -> str:
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


def ask_groq(user: str) -> str:
    r = requests.post(
        GROQ_URL,
        headers={"Authorization": f"Bearer {env('GROQ_API_KEY')}"},
        json={"model": CFG["llm"]["groq_model"], "temperature": 0.9,
              "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]},
        timeout=180,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def ask_llm(user: str) -> str:
    """Önce Gemini (ücretsiz), olmazsa GROQ_API_KEY varsa Groq (ücretsiz)."""
    try:
        return ask_gemini(user)
    except Exception as e:  # noqa: BLE001
        if not env("GROQ_API_KEY", required=False):
            raise
        log.warning("Gemini başarısız (%s), Groq'a geçiliyor", e)
        return ask_groq(user)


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
        for attempt in range(2):
            try:
                post = generate_post(pillar, avoid)
                avoid.append(post["topic"])
                posts.append(post)
                log.info("Üretildi: %s", post["topic"])
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Üretim denemesi %d başarısız (%s): %s", attempt + 1, pillar["id"], e)
        else:
            log.error("%s için gönderi üretilemedi, atlanıyor", pillar["id"])
    if not posts:
        raise RuntimeError("Hiç gönderi üretilemedi")
    return posts


def remember(post: dict, date: str) -> None:
    hist = read_json(DATA / "history.json", default=[])
    hist.append({"date": date, "topic": post["topic"], "pillar": post.get("pillar")})
    write_json(DATA / "history.json", hist)
