"""Ücretsiz LLM (Groq, yedek Gemini) ile içerik takvimine göre günün gönderi ve Reels içeriklerini üretir."""
from __future__ import annotations

import json
import time
import random
import re

import requests

from common import CFG, DATA, env, log, read_json, write_json

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

SYSTEM = """"""  # content_plan.yaml > prompts.system ile verilir

FORMAT_HINT = {"carousel": "Biçim: kaydırmalı gönderi.", "reel": "Biçim: Reels videosu.", "image": "Biçim: tek görsel gönderi."}




def _apply_prompt_overrides() -> None:
    """content_plan.yaml > prompts ile hesaba özel sistem/denetim/planlama talimatları."""
    global SYSTEM, REVIEW_OVERRIDE, PLANNER_OVERRIDE
    from common import PLAN

    pr = PLAN.get("prompts") or {}
    if pr.get("system"):
        SYSTEM = pr["system"]
    for k, v in (pr.get("format_hint") or {}).items():
        FORMAT_HINT[k] = v
    REVIEW_OVERRIDE = pr.get("review")
    PLANNER_OVERRIDE = pr.get("planner")


REVIEW_OVERRIDE = PLANNER_OVERRIDE = None
_apply_prompt_overrides()

def learned_weights() -> dict[str, float]:
    """Performans döngüsü: data/metrics.json'daki (erişim + 5×kaydetme + 5×paylaşım) skoruna göre
    kategori ağırlıklarını hafifçe büyütür/küçültür. Yeterli veri yoksa planın ağırlıkları kullanılır."""
    import statistics

    from common import PLAN

    cats = PLAN["categories"]
    base = {k: float(v["weight"]) for k, v in cats.items()}
    lc = CFG.get("learning", {})
    rows = list(read_json(DATA / "metrics.json", default={}).values())
    if not lc.get("enabled") or len(rows) < 10:
        return base
    score = lambda r: r.get("reach", 0) + 5 * r.get("saved", 0) + 5 * r.get("shares", 0)  # noqa: E731
    overall = statistics.mean(score(r) for r in rows) or 1
    out = {}
    for k, w in base.items():
        mine = [score(r) for r in rows if (r.get("category") or r.get("pillar")) == k]
        if len(mine) < lc.get("min_posts_per_category", 3):
            out[k] = w
            continue
        f = statistics.mean(mine) / overall
        out[k] = w * min(max(f, lc.get("min_factor", 0.6)), lc.get("max_boost", 1.6))
    log.info("Öğrenilmiş kategori ağırlıkları: %s", {k: round(v, 1) for k, v in out.items()})
    return out


def pick_category() -> str:
    w = learned_weights()
    return random.choices(list(w), weights=list(w.values()))[0]


def pool_topic(category: str, avoid: list[str]) -> str:
    """Havuzdan konu başlığı; model bu başlık altında özgün bir konu seçer."""
    from common import PLAN

    topics = PLAN["pool"].get(category) or ["Peyzaj"]
    fresh = [t for t in topics if t not in avoid[-40:]] or topics
    return random.choice(fresh)


# ---------- takvim ----------

def calendar_items() -> list[dict]:
    """content_plan.yaml takvimi + sistemin sonradan yazdığı aylık takvimler (data/calendar_auto.json)."""
    from common import PLAN

    items = list(PLAN.get("calendar", []))
    items += read_json(DATA / "calendar_auto.json", default=[])
    return items


def calendar_item_for(day) -> dict | None:
    from datetime import date

    start = date.fromisoformat(PLAN_START())
    idx = (day.date() - start).days
    items = calendar_items()
    if idx < 0:
        return None
    if idx >= len(items):
        extend_calendar(items)
        items = calendar_items()
    return items[idx] if idx < len(items) else None


def PLAN_START() -> str:  # noqa: N802
    from common import PLAN

    return str(PLAN.get("start_date"))


PLANNER = """"""  # NewGo takvim kullanmaz


def extend_calendar(existing: list[dict]) -> None:
    from common import PLAN

    import calendar as _cal
    from datetime import date, timedelta

    first = date.fromisoformat(PLAN_START()) + timedelta(days=len(existing))
    n_days = _cal.monthrange(first.year, first.month)[1] - first.day + 1
    if n_days < 7:  # ay sonuna az kaldıysa bir sonraki ayı da kapsa
        nxt = first + timedelta(days=n_days)
        n_days += _cal.monthrange(nxt.year, nxt.month)[1]
    season = PLAN.get("seasons", {}).get(first.month, "")
    pool = "\n".join(f"- {k}: {', '.join(v)}" for k, v in PLAN["pool"].items())
    done = [i["topic"] for i in existing][-120:] + recent_topics(120)
    top = _top_topics()
    try:
        text = ask_llm_with(PLANNER_OVERRIDE or PLANNER, f"Gün sayısı: {n_days} (başlangıç {first:%d.%m.%Y}). Mevsim teması: {season}.\n"
                                     f"Konu havuzu:\n{pool}\n\nEn başarılı konular (devamını düşünebilirsin): "
                                     f"{'; '.join(top) or 'henüz yok'}\n\nİşlenenler (TEKRARLAMA): {'; '.join(done)}")
        cal = _extract_json(text).get("calendar", [])
        cal = [c for c in cal if c.get("topic") and c.get("format") in ("reel", "carousel", "image")
               and c.get("category") in PLAN["categories"]][:n_days]
        if len(cal) >= 10:
            auto = read_json(DATA / "calendar_auto.json", default=[])
            write_json(DATA / "calendar_auto.json", auto + cal)
            log.info("Yeni %d günlük takvim yazıldı (data/calendar_auto.json)", len(cal))
    except Exception as e:  # noqa: BLE001
        log.warning("Yeni takvim yazılamadı, havuzdan devam: %s", e)


def _top_topics(n: int = 5) -> list[str]:
    rows = list(read_json(DATA / "metrics.json", default={}).values())
    score = lambda r: r.get("reach", 0) + 5 * r.get("saved", 0) + 5 * r.get("shares", 0)  # noqa: E731
    return [r["topic"] for r in sorted(rows, key=score, reverse=True)[:n] if r.get("topic")]


def plan_days(day) -> list[dict]:
    """config.yaml > daily_formats varsa (ör. ["carousel", "reel"]) her biçim için havuzdan bir plan;
    yoksa takvimdeki tek ana paylaşım."""
    fmts = CFG.get("daily_formats")
    if not fmts:
        return [plan_day(day)]
    avoid = recent_topics()
    out, used_cats = [], set()
    for fmt in fmts:
        for _ in range(5):
            cat = pick_category()
            if cat not in used_cats:
                break
        used_cats.add(cat)
        out.append({"format": fmt, "category": cat, "topic": pool_topic(cat, avoid), "source": "havuz"})
    return out


def plan_day(day) -> dict:
    """Günün ana paylaşımı: takvimden; takvim yoksa havuzdan (kategori dağılımına göre)."""
    item = calendar_item_for(day)
    if item:
        return {"format": item["format"], "category": item["category"], "topic": item["topic"], "source": "takvim"}
    cat = pick_category()
    fmt = random.choices(["reel", "carousel", "image"], weights=[45, 40, 15])[0]
    if cat == "bitki":
        fmt = random.choice(["image", "carousel"])
    return {"format": fmt, "category": cat, "topic": pool_topic(cat, recent_topics()), "source": "havuz"}


def recent_openings(limit: int = 12) -> list[str]:
    hist = read_json(DATA / "history.json", default=[])
    return [h["opening"] for h in hist[-limit:] if h.get("opening")]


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


def generate_post(plan: dict, avoid: list[str]) -> dict:
    from common import PLAN, now

    fmt = plan["format"]
    if fmt == "reel":
        n = random.randint(CFG["reel"]["scenes_min"], CFG["reel"]["scenes_max"])
    elif fmt == "image":
        n = 3
    else:
        n = random.randint(CFG["render"]["slides_min"], CFG["render"]["slides_max"])
    months = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
              "Eylül", "Ekim", "Kasım", "Aralık"]
    cat = PLAN["categories"][plan["category"]]["name"]
    if plan["source"] == "takvim":
        konu = f"Konu (takvimden, aynen bu konuyu işle): {plan['topic']}"
    else:
        konu = (f"Konu başlığı (havuzdan): {plan['topic']}. Bu başlık altında somut, özgün bir konu seç; "
                f"daha önce işlenenleri TEKRARLAMA: {', '.join(avoid[-60:]) or 'yok'}.")
    season = PLAN.get("seasons", {}).get(now().month, "")
    pool_tags = " ".join(PLAN.get("hashtag_pool", []))
    openings = "; ".join(recent_openings()) or "yok"
    user = (
        f"Bugün: {now():%d.%m.%Y} ({months[now().month - 1]}). Bu ayın mevsim teması: {season}.\n"
        f"Hashtag havuzu: {pool_tags}\n"
        f"Son açıklamaların ilk cümleleri (bunlara BENZEMESİN): {openings}\n"
        f"Kategori: {cat} (id: {plan['category']}).\n{konu}\n"
        f"{FORMAT_HINT[fmt]}\n"
        f"Kare/sahne sayısı (kapak hariç): {n}.\n"
        "Gönderiyi üret."
    )
    text = ask_llm(user)
    post = _extract_json(text)
    post["format"] = fmt
    validate(post)
    post = review_post(post)
    post.update({"format": fmt, "category": plan["category"], "pillar": plan["category"],
                 "plan_source": plan["source"], "plan_topic": plan["topic"]})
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


REVIEW = """"""  # content_plan.yaml > prompts.review ile verilir


def review_post(post: dict) -> dict:
    """İkinci geçiş: modelin kendi çıktısını doğruluk açısından denetlemesi."""
    if not CFG["llm"].get("fact_check", True):
        return post
    text = ask_llm_with(REVIEW_OVERRIDE or REVIEW, json.dumps(post, ensure_ascii=False))
    checked = _extract_json(text)
    checked["format"] = post.get("format")
    for key in ("stories", "summary", "cta", "subtitle", "cover_ai_prompt"):
        checked.setdefault(key, post.get(key))
    checked = scrub(checked)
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
        if not s.get("title") or not (s.get("image_query") or s.get("ai_prompt")):
            raise ValueError(f"Kare {i + 1} eksik")
    need = 1 if post.get("format") == "image" else 4
    if len(post["slides"]) < need:
        raise ValueError(f"En az {need} kare gerekli")


def _banned():
    from common import PLAN

    return re.compile(PLAN.get("banned_regex") or
                      r"ücretsiz|bedava|indirim|kampanya|fırsat|hediye|garanti|%\s*\d|\d+\s*%", re.I)


BANNED = _banned()


def PLAN_FALLBACK_CTA() -> str:  # noqa: N802
    from common import PLAN

    return PLAN.get("cta_fallback") or "Bahçeniz için bize DM'den ulaşabilirsiniz."


def scrub(post: dict) -> dict:
    """Kod düzeyinde son kontrol: uydurma teklif/ifade içeren cümleleri açıklama, çağrı ve hikâyelerden siler;
    başlık ya da sayfa metninde varsa gönderiyi reddeder (yeniden üretilir)."""
    def clean(text: str) -> str:
        parts = re.split(r"(?<=[.!?])\s+", text or "")
        return " ".join(p for p in parts if not BANNED.search(p)).strip()

    for key in ("cover_headline", "subtitle", "summary"):
        if BANNED.search(post.get(key) or ""):
            raise ValueError(f"Yasaklı ifade ({key}): {post[key]}")
    for s in post.get("slides", []):
        if BANNED.search(f"{s.get('title', '')} {s.get('text', '')}"):
            raise ValueError(f"Yasaklı ifade (sayfa): {s.get('title')}")
    lines = [clean(line) if BANNED.search(line) else line for line in (post.get("caption") or "").split("\n")]
    post["caption"] = "\n".join(lines)
    if BANNED.search(post.get("cta") or ""):
        post["cta"] = PLAN_FALLBACK_CTA()
    for st in post.get("stories") or []:
        for k in ("title", "text"):
            if BANNED.search(st.get(k) or ""):
                st[k] = clean(st[k]) or (PLAN_FALLBACK_CTA() if k == "text" else "")
        st["options"] = [o for o in (st.get("options") or []) if not BANNED.search(o)]
    return post


def generate_day(plans: list[dict]) -> list[dict | None]:
    """Her saat için bir gönderi; üretilemeyen saat None döner (diğerleri yine paylaşılır)."""
    avoid = recent_topics()
    posts: list[dict | None] = []
    for plan in plans:
        for attempt in range(2):
            try:
                post = generate_post(plan, avoid)
                avoid.append(post["topic"])
                posts.append(post)
                time.sleep(15)  # ücretsiz kotaları zorlamamak için
                log.info("Üretildi (%s/%s): %s", plan["format"], plan["category"], post["topic"])
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Üretim denemesi %d başarısız (%s): %s", attempt + 1, plan["topic"], e)
        else:
            log.error("%s için gönderi üretilemedi, atlanıyor", plan["topic"])
            posts.append(None)
    if not any(posts):
        raise RuntimeError("Hiç gönderi üretilemedi")
    return posts


def remember(post: dict, date: str) -> None:
    hist = read_json(DATA / "history.json", default=[])
    opening = re.split(r"(?<=[.!?])\s", post.get("caption", "").strip(), maxsplit=1)[0][:120]
    hist.append({"date": date, "topic": post["topic"], "category": post.get("category"),
                 "format": post.get("format"), "opening": opening})
    write_json(DATA / "history.json", hist)
