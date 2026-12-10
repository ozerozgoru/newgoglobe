"""Ücretsiz LLM (Gemini, yedek Groq) ile günün gönderi planlarını üretir (konu, başlık, kareler, açıklama, hikaye anketi)."""
from __future__ import annotations

import json
import time
import random
import re

import requests

from common import CFG, DATA, env, log, read_json, write_json

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

SYSTEM = """Sen "NewGo Globe" adlı Türkçe Instagram/TikTok keşif hesabının baş editörüsün.
Kitle: 18-40 yaş, Türkiye. Ton: merak uyandıran, samimi, "siz" hitabı, abartısız, doğru.

Kurallar:
- RAKAM KURALI (en önemli kural): Bir sayı, tarih, yüzde, ölçü ya da görev adını YALNIZCA
  ansiklopedide herkesçe bilinen ve kesin olarak doğru olduğundan eminsen yaz. Emin değilsen
  rakamı hiç yazma, niteliksel anlat ("çok ince", "Dünya'dan kat kat soğuk"). Gönderi başına en fazla
  4 rakam. Tahmin, yuvarlama veya "yaklaşık" ile uydurma YASAK. Az bilinen ülke istatistikleri,
  maliyetler, istihdam ve gelecek hedefleri gibi kolay yanlış yazılan rakamları hiç kullanma.
- Konu seçerken iyi belgelenmiş, Wikipedia'da ayrıntılı maddesi olan konuları seç.
- Her iddia gerçek ve doğrulanabilir olmalı. Her kare için güvenilir bir kaynak URL'si ver
  (ansiklopedi, büyük haber ajansı, bilimsel kurum). Emin olmadığın bilgiyi YAZMA.
- KAPAK BAŞLIĞI FORMÜLÜ (en önemli büyüme kuralı): Başlık cevabı vermez, kaydırmaya zorlar.
  En fazla 65 karakter, sade günlük Türkçe. Sütuna göre şu kalıplardan birini kullan (kelimeleri kendin seç):
    * comparison  -> "[A] ve [B] arasındaki fark şaşırtıyor" / "[A]'da normal, [B]'de yasak: …"
    * extreme_places -> "Dünyanın en [sıfat] [yer]inde insanlar nasıl yaşıyor?" / "[Yer]: [şaşırtıcı özellik] olan yer"
    * listicle    -> "Para verseniz bile [eylem] istemeyeceğiniz [N] yer" / "Bakış açınızı değiştirecek [N] [şey]"
    * science_space -> "Bilim insanları [şey]i açıklayamıyor" / "[Gökcismi]nde [şaşırtıcı olgu] var"
    * good_news   -> "Bu hafta dünyada yaşanan [N] güzel gelişme" / "Gözünüzden kaçmış olabilecek güzel bir haber"
  Sahte aciliyet ("Az önce", "Son dakika") ve yanıltıcı abartı YASAK; başlıkta söz verilen şey karelerde gerçekten olmalı.
  Başka hesapların başlıklarını kelimesi kelimesine kullanma.
- Sayılı listede kare sayısı başlıktaki sayıya eşit olsun.
  Vurgulanacak 1-3 kelimeyi *yıldız* içine al (ör: "Dünyanın *en soğuk* köyünde hayat").
- Başka hesapların başlıklarını kopyalama; özgün yaz.
- Kare metinleri kısa: başlık en fazla 45 karakter, açıklama en fazla 160 karakter.
- image_query: Pixabay'de aranacak 1-3 İngilizce kelime. Önce yerin/nesnenin ADI, sonra tür
  (ör: "Dallol Ethiopia", "Svalbard mountains", "seed vault", "Tokyo skyline"). Soyut kavram,
  duygu, insan portresi veya "woman/man/people" YAZMA; görsel o karede anlatılan şeyi göstermeli.
  Kapak için en çarpıcı, konuyu tek bakışta anlatan sahneyi seç. Gerçek kişi adı kullanma.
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
    """Model çıktısından JSON'u toleranslı biçimde çıkarır (kod bloğu, sondaki virgül vb.)."""
    text = re.sub(r"```(?:json)?", "", text or "")
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("Model yanıtında JSON bulunamadı")
    raw = match.group(0)
    for candidate in (raw, re.sub(r",\s*([}\]])", r"\1", raw)):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return json.loads(raw)  # asıl hatayı göster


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
    return review_post(post)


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
        for attempt in range(2):
            try:
                r = requests.post(GEMINI_URL.format(model=model), headers=headers, json=body, timeout=75)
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
    """Ücretsiz Groq. JSON modu açık; hız sınırında (429) bekleyip tekrar dener."""
    import time

    body = {"model": CFG["llm"]["groq_model"], "temperature": 0.8,
            "max_completion_tokens": 6000,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user + "\nYalnızca JSON döndür."}]}
    for attempt in range(3):
        r = requests.post(GROQ_URL, headers={"Authorization": f"Bearer {env('GROQ_API_KEY')}"},
                          json=body, timeout=120)
        if r.status_code == 429:
            wait = min(int(float(r.headers.get("retry-after", 30))) + 2, 90)
            log.warning("Groq hız sınırı, %ds bekleniyor", wait)
            time.sleep(wait)
            continue
        if r.status_code == 400 and "response_format" in r.text:
            body.pop("response_format")  # model JSON modunu desteklemiyorsa
            continue
        r.raise_for_status()
        return r.json()["choices"][0]["message"].get("content") or ""
    raise RuntimeError("Groq hız sınırı aşılamadı")


def ask_llm_with(system: str, user: str) -> str:
    global SYSTEM
    saved, SYSTEM = SYSTEM, system
    try:
        return ask_llm(user)
    finally:
        SYSTEM = saved


def ask_llm(user: str) -> str:
    """Sıra config.yaml > llm.order: varsayılan önce Groq (hızlı, ücretsiz), sonra Gemini (ücretsiz)."""
    funcs = {"groq": (ask_groq, "GROQ_API_KEY"), "gemini": (ask_gemini, "GEMINI_API_KEY")}
    last = None
    for name in CFG["llm"].get("order", ["groq", "gemini"]):
        fn, key = funcs[name]
        if not env(key, required=False):
            continue
        try:
            return fn(user)
        except Exception as e:  # noqa: BLE001
            last = e
            log.warning("%s başarısız (%s), sıradakine geçiliyor", name, e)
    raise RuntimeError(f"Hiçbir dil modeli yanıt vermedi: {last}")


REVIEW = """Sen titiz bir bilgi doğrulama editörüsün. Sana Türkçe bir Instagram carousel'inin JSON'u verilecek.
Her karedeki her iddiayı kontrol et:
- Kesin doğru olduğundan emin olmadığın HER rakamı, tarihi, yüzdeyi, görev/kurum adını metinden çıkar
  ve cümleyi rakamsız, doğru biçimde yeniden yaz.
- Yanlış olduğunu bildiğin bir bilgi varsa düzelt ya da o kareyi tamamen çıkar.
- Başlık ve kapak abartılı ama yanıltıcı olmamalı.
- En az 5 kare kalmalı; kalmıyorsa "reject": true yaz.
Aynı şemada düzeltilmiş JSON döndür ve ekle: "review_notes": ["yaptığın her değişiklik, kısa"], "reject": false.
YALNIZCA JSON döndür."""


def review_post(post: dict) -> dict:
    """İkinci geçiş: modelin kendi çıktısını doğruluk açısından denetlemesi."""
    if not CFG["llm"].get("fact_check", True):
        return post
    text = ask_llm_with(REVIEW, json.dumps(post, ensure_ascii=False))
    checked = _extract_json(text)
    if checked.get("reject"):
        raise ValueError("Doğrulama editörü gönderiyi reddetti: " + "; ".join(checked.get("review_notes", [])))
    validate(checked)
    for note in checked.get("review_notes", []):
        log.info("Düzeltme: %s", note)
    return checked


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
                time.sleep(15)  # ücretsiz kotaları zorlamamak için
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
