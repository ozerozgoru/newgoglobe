"""Instagram otomasyonu — komut satırı (NewGo Globe).

  python src/main.py auto                # yarım saatlik: bugünün içeriği yoksa üret, saati gelenleri yayınla
  python src/main.py generate [--force]  # bugünün ana paylaşımı + 3 hikâyesini üret
  python src/main.py plan                # 30 günlük takvimi tarih/saatleriyle data/plan.md'ye yaz
  python src/main.py publish-instagram --folder queue/<tarih>/<saat>
  python src/main.py test-instagram      # yayınlanmamış en son ana paylaşımı hemen yayınla
  python src/main.py report              # istatistik raporu (data/report.md)
  python src/main.py refresh-ig-token
  python src/main.py preview post.json img_klasoru [--format reel|carousel|image]   # API'siz önizleme
"""
from __future__ import annotations

import argparse
import os
import random
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from common import CFG, DATA, PLAN, QUEUE, log, now, read_json, write_json


def day_dir(d: datetime) -> Path:
    return QUEUE / d.strftime("%Y-%m-%d")


def item_time(meta: dict) -> str:
    return meta.get("time") or meta.get("slot") or "00:00"


# ---------- üretim ----------

def _src(item: dict, fallback: dict | None = None) -> dict:
    fallback = fallback or {}
    return {"image_query": item.get("image_query") or fallback.get("image_query"),
            "ai_prompt": item.get("ai_prompt") or fallback.get("ai_prompt"),
            "title": item.get("title")}


def render_post(post: dict, folder: Path, image_source) -> Path:
    """Kaydırmalı ya da tek görsel; kapak dosyasının yolunu döner."""
    import render

    folder.mkdir(parents=True, exist_ok=True)
    credits = []
    first = post["slides"][0]
    img, credit = image_source({"image_query": post.get("cover_image_query") or first.get("image_query"),
                                "ai_prompt": post.get("cover_ai_prompt") or first.get("ai_prompt")})
    credits.append(credit)
    if post["format"] == "image":
        cover = render.render_single(img, post["cover_headline"], post.get("subtitle", ""), post["slides"],
                                     folder / "00_cover.jpg")
        post["credits"] = credits
        return cover
    cover = render.render_cover(img, post["cover_headline"], folder / "00_cover.jpg", post.get("subtitle", ""))
    slides = post["slides"][:CFG["render"]["slides_max"]]
    total = len(slides)
    for i, s in enumerate(slides, start=1):
        try:
            simg, credit = image_source(_src(s))
            credits.append(credit)
        except LookupError as e:
            log.warning("%s — kapak görseli tekrar kullanılıyor", e)
            simg = img
        render.render_slide(simg, s["title"], s.get("text", ""), i, total, folder / f"{i:02d}.jpg")
    render.render_summary(img, post.get("summary", ""), post.get("cta", ""), folder / "99_cta.jpg")
    post["credits"] = credits
    return cover


def build_caption(post: dict) -> str:
    B = CFG["brand"]
    credits = [c for c in post.get("credits", []) if c]
    parts = [post["caption"].strip(), ""]
    if B.get("caption_footer"):
        contact = B["caption_footer"]
    else:
        contact = f"{B['name']} | {B.get('slogan', '')}\n{B.get('services', '')}\n{B.get('area', '')} · Projeleriniz için DM"
        if B.get("phone"):
            contact += f" · {B['phone']}"
    parts += [contact, ""]
    notes = []
    if any(c.get("ai") for c in credits):
        notes.append("Görseller yapay zekâ ile hazırlanmış konsept tasarımlardır, gerçek bir uygulama değildir.")
    stock = [c for c in credits if not c.get("ai") and not c.get("project")]
    if stock:
        wiki = sorted({c["photographer"] for c in stock if c.get("provider") == "Wikimedia Commons" and c.get("photographer")})
        provs = sorted({c["provider"] for c in stock if c.get("provider") and c.get("provider") != "Wikimedia Commons"})
        src = ", ".join(provs + ([f"{', '.join(wiki)} (Wikimedia Commons)"] if wiki else []))
        label = B.get("photo_label", "Görseller temsilidir. Fotoğraf:")
        notes.append(f"{label} {src}." if src else label.rstrip(":") + ".")
    sources = sorted({s["source_url"] for s in post.get("slides", []) if str(s.get("source_url", "")).startswith("http")})
    if sources:
        post["sources"] = sources
        notes.append("Kaynak: " + ", ".join(sorted({u.split("/")[2].removeprefix("www.") for u in sources})))
    if notes:
        parts += notes + [""]
    parts.append(" ".join(hashtags_for(post)))
    return "\n".join(parts)[:2200]


def hashtags_for(post: dict) -> list[str]:
    """Marka etiketi + konuya özel etiketler; Instagram sınırı (5) aşılmaz."""
    limit = CFG.get("hashtags_max", 5)
    brand = CFG.get("brand_hashtag", "#GazipaşaPeyzaj")
    out, seen = [brand], {brand.lower()}
    for h in post.get("hashtags", []):
        h = "#" + h.strip().lstrip("#").replace(" ", "")
        if len(h) > 1 and h.lower() not in seen:
            out.append(h)
            seen.add(h.lower())
        if len(out) >= limit:
            break
    return out


def default_stories(post: dict) -> list[dict]:
    s0 = post["slides"][0]
    return [
        {"type": "bilgi", "title": s0.get("title", ""), "text": s0.get("text", ""),
         "image_query": s0.get("image_query"), "ai_prompt": s0.get("ai_prompt")},
        {"type": "etkilesim", "title": "Siz ne düşünüyorsunuz?", "text": post.get("cta", ""),
         "image_query": post.get("cover_image_query"), "ai_prompt": post.get("cover_ai_prompt")},
        {"type": "tanitim", "title": post["cover_headline"].replace("*", ""), "text": "Tamamı profilde."},
    ]


def render_stories(post: dict, d: Path, cover: Path, image_source, approved: bool) -> list[Path]:
    import render

    specs = post.get("stories") or default_stories(post)
    by_type = {s.get("type"): s for s in specs}
    made = []
    for i, st in enumerate(CFG["story_times"]):
        spec = dict(by_type.get(st["type"]) or (specs[i] if i < len(specs) else {}))
        if not spec:
            continue
        spec["type"] = st["type"]
        folder = d / st["time"].replace(":", "")
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if st["type"] == "tanitim":
                render.render_story_promo(cover, spec, folder / "story.jpg")
                credit = None
            else:
                img, credit = image_source({**_src(spec, post["slides"][0]), "w": 1080, "h": 1920})
                render.render_story_card(img, spec, folder / "story.jpg")
        except Exception as e:  # noqa: BLE001
            log.warning("%s hikâyesi çizilemedi: %s", st["time"], e)
            continue
        write_json(folder / "post.json", {"kind": "story", "time": st["time"], "story_type": st["type"],
                                          "story": spec, "credit": credit, "approved": approved,
                                          "instagram": None, "topic": post["topic"]})
        made.append(folder)
    return made


def cmd_generate(args) -> None:
    from generate import generate_day, plan_days, remember
    from images import find_visual

    today = now()
    d = day_dir(today)
    if d.exists() and any(d.glob("*/post.json")) and not args.force:
        log.info("Bugünün içeriği zaten var: %s", d)
        return
    plans = plan_days(today)
    log.info("Günün planı: %s", plans)
    posts = generate_day(plans)
    used: set[str] = set()
    approved = not CFG["require_approval"]
    made = []
    for post in posts:
        if not post:
            continue
        cat, fmt = post.get("category"), post["format"]

        def source(item: dict, cat=cat, fmt=fmt):
            w, h = item.pop("w", 1080), item.pop("h", 1920 if fmt == "reel" else 1350)
            return find_visual(item, cat, used, w, h)

        t = CFG["post_times"][fmt]
        folder = d / t.replace(":", "")
        try:
            if fmt == "reel":
                import reel

                reel.render_reel(post, folder, source)
                cover = folder / "cover.jpg"
            else:
                cover = render_post(post, folder, source)
        except Exception as e:  # noqa: BLE001
            log.error("%s çizilemedi: %s", fmt, e)
            continue
        post["final_caption"] = build_caption(post)
        post.update({"kind": "post", "time": t, "slot": t, "approved": approved, "instagram": None,
                     "ai_generated": any((c or {}).get("ai") for c in post.get("credits", []))})
        write_json(folder / "post.json", post)
        if CFG["require_approval"]:
            import approval

            post["issue"] = approval.open_issue(folder, post)
            write_json(folder / "post.json", post)
        remember(post, today.strftime("%Y-%m-%d"))
        made.append((post, cover, source))
        log.info("%s %s hazır: %s", t, fmt, post["cover_headline"])
    if not made:
        raise RuntimeError("Hiçbir paylaşım çizilemedi")
    # Hikâyeler: config > stories_from biçimindeki paylaşımdan (yoksa ilkinden)
    pick = next((m for m in made if m[0]["format"] == CFG.get("stories_from")), made[0])
    render_stories(pick[0], d, pick[1], pick[2], approved)


def cmd_plan(args) -> None:
    """Takvimi tarih ve saatleriyle okunabilir biçimde data/plan.md'ye yazar."""
    from datetime import date

    from generate import calendar_items

    start = date.fromisoformat(str(PLAN["start_date"]))
    names = {k: v["name"] for k, v in PLAN["categories"].items()}
    fmt_tr = {"reel": "Reels", "carousel": "Kaydırmalı", "image": "Tek görsel"}
    lines = ["# GAZİPAŞA PEYZAJ — İçerik takvimi", "",
             "Hikâyeler her gün 09:00 (bilgi), 13:00 (tasarım/etkileşim), 21:00 (günün paylaşımı).", "",
             "| Tarih | Saat | Biçim | Kategori | Konu |", "|---|---|---|---|---|"]
    for i, it in enumerate(calendar_items()):
        dt = start + timedelta(days=i)
        lines.append(f"| {dt:%d.%m.%Y} | {CFG['post_times'][it['format']]} | {fmt_tr[it['format']]} | "
                     f"{names.get(it['category'], it['category'])} | {it['topic']} |")
    (DATA / "plan.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info("Takvim yazıldı: data/plan.md")


# ---------- yayın ----------

def upload_all(folder: Path) -> list[str]:
    from storage import upload

    key_prefix = f"{folder.parent.name}/{folder.name}"
    urls = []
    for p in sorted(folder.glob("*.jpg")):
        if p.name in ("story.jpg", "cover.jpg"):
            continue
        urls.append(upload(p, f"{key_prefix}/{p.name}"))
    return urls


def cmd_publish_instagram(args) -> None:
    import publish_instagram as ig
    from storage import upload

    if not CFG["instagram"]["enabled"]:
        return
    folder = Path(args.folder)
    meta = read_json(folder / "post.json")
    if not meta or not meta.get("approved") or meta.get("rejected") or meta.get("instagram"):
        log.info("%s yayınlanmayacak (onaysız, reddedilmiş ya da zaten yayınlanmış).", folder)
        return
    meta["attempts"] = meta.get("attempts", 0) + 1
    write_json(folder / "post.json", meta)
    if meta["attempts"] > (1 if meta.get("kind") == "story" else 3):
        log.warning("%s daha önce denendi; tekrar paylaşım riskine karşı atlanıyor.", folder)
        meta["rejected"] = True
        write_json(folder / "post.json", meta)
        return
    if meta.get("kind") != "story" and meta.get("final_caption"):
        found = ig.find_published(meta["final_caption"])
        if found:
            log.warning("%s zaten yayınlanmış (%s); tekrar paylaşılmıyor.", folder, found)
            meta["instagram"] = {"media_id": found, "published_at": now().isoformat(), "note": "önceki denemede yayınlanmış"}
            write_json(folder / "post.json", meta)
            return
    prefix = f"{folder.parent.name}/{folder.name}"
    if meta.get("kind") == "story":
        url = upload(folder / "story.jpg", f"{prefix}/story.jpg")
        meta["instagram"] = {"media_id": ig.publish_story(url), "published_at": now().isoformat()}
        write_json(folder / "post.json", meta)
        return
    fmt = meta.get("format", "carousel")
    ai = meta.get("ai_generated", False)
    if fmt == "reel":
        video_url = upload(folder / "reel.mp4", f"{prefix}/reel.mp4")
        cover_url = upload(folder / "cover.jpg", f"{prefix}/cover.jpg")
        media_id = ig.publish_reel(video_url, meta["final_caption"], cover_url)
        extra = {"video_url": video_url}
    elif fmt == "image":
        url = upload(folder / "00_cover.jpg", f"{prefix}/00_cover.jpg")
        media_id = ig.publish_image(url, meta["final_caption"], ai)
        extra = {"image_urls": [url]}
    else:
        urls = upload_all(folder)
        media_id = ig.publish_carousel(urls, meta["final_caption"], ai)
        extra = {"image_urls": urls}
    meta["instagram"] = {"media_id": media_id, "published_at": now().isoformat(),
                         "permalink": ig.permalink(media_id), **extra}
    write_json(folder / "post.json", meta)
    if meta.get("issue"):
        import approval

        approval.close_issue(meta["issue"], f"Paylaşıldı: {meta['instagram'].get('permalink', '')}", "paylasildi")


def due_items(now_dt=None) -> list[Path]:
    """Saati gelmiş (ya da geçmiş), onaylı ve henüz yayınlanmamış içerikler, saat sırasıyla."""
    t = now_dt or now()
    out = []
    for meta_path in sorted(day_dir(t).glob("*/post.json")):
        meta = read_json(meta_path)
        h, m = map(int, item_time(meta).split(":"))
        if t < t.replace(hour=h, minute=m, second=0, microsecond=0):
            continue
        if meta.get("instagram") or not meta.get("approved") or meta.get("rejected"):
            continue
        out.append(meta_path.parent)
    return sorted(out, key=lambda f: item_time(read_json(f / "post.json")))


def cmd_auto(args) -> None:
    """Yarım saatlik tetikleyici: bugünün içeriği yoksa üret, saati gelen her şeyi sırayla yayınla."""
    import types

    d = day_dir(now())
    if not (d.exists() and any(d.glob("*/post.json"))):
        log.info("Bugünün içeriği yok, üretiliyor")
        cmd_generate(types.SimpleNamespace(force=False))
    import approval

    approval.sync(day_dir(now()))
    approval.expire_old(day_dir(now()), QUEUE)
    if not CFG["instagram"]["enabled"] or not os.environ.get("IG_ACCESS_TOKEN"):
        log.info("Instagram bağlı değil, yayın atlandı")
        return
    items = due_items()
    if not items:
        log.info("Saati gelmiş içerik yok")
        return
    if not args.no_jitter:
        delay = random.randint(0, CFG["jitter_minutes"])
        log.info("%d dk bekleniyor (doğal görünüm)", delay)
        time.sleep(delay * 60)
    for folder in items:
        try:
            cmd_publish_instagram(types.SimpleNamespace(folder=str(folder)))
        except Exception as e:  # noqa: BLE001
            log.error("%s yayınlanamadı: %s", folder, e)
            if "limit" in str(e).lower():
                break


def cmd_test_instagram(args) -> None:
    """Bağlantı testi: yayınlanmamış en son ana paylaşımı hemen yayınla."""
    import types

    for meta_path in sorted(QUEUE.glob("*/*/post.json"), reverse=True):
        meta = read_json(meta_path)
        if meta.get("kind", "post") == "post" and not meta.get("instagram") and not meta.get("rejected"):
            cmd_publish_instagram(types.SimpleNamespace(folder=str(meta_path.parent)))
            return
    log.info("Yayınlanmamış gönderi yok")


# ---------- ölçüm ----------

def cmd_report(args) -> None:
    import publish_instagram as ig

    rows = read_json(DATA / "metrics.json", default={})
    for meta_path in QUEUE.glob("*/*/post.json"):
        meta = read_json(meta_path)
        info = meta.get("instagram") or {}
        mid = info.get("media_id")
        if not mid or meta.get("kind") == "story":
            continue
        age = now() - datetime.fromisoformat(info["published_at"])
        if age < timedelta(hours=24) or (mid in rows and age > timedelta(days=8)):
            continue
        try:
            stats = ig.insights(mid)
        except Exception as e:  # noqa: BLE001
            log.warning("İstatistik alınamadı %s: %s", mid, e)
            continue
        weekday = datetime.fromisoformat(info["published_at"]).weekday()
        rows[mid] = {"format": meta.get("format", "carousel"), "slot": item_time(meta), "weekend": weekday >= 5,
                     "category": meta.get("category") or meta.get("pillar"), "pillar": meta.get("category") or meta.get("pillar"),
                     "topic": meta["topic"], "date": meta_path.parent.parent.name, **stats}
    write_json(DATA / "metrics.json", rows)

    lines = ["# Haftalık performans raporu", "", f"Güncelleme: {now():%Y-%m-%d %H:%M}", "",
             "| Slot | Gönderi | Ort. erişim | Ort. kaydetme | Kaydetme/erişim |", "|---|---|---|---|---|"]
    by_slot: dict[str, list[dict]] = {}
    for r in rows.values():
        by_slot.setdefault(("HS " if r["weekend"] else "Hİ ") + r["slot"], []).append(r)
    scores = {}
    for slot, items in sorted(by_slot.items()):
        reach = statistics.mean(i.get("reach", 0) for i in items)
        saved = statistics.mean(i.get("saved", 0) for i in items)
        rate = saved / reach if reach else 0
        scores[slot] = reach
        lines.append(f"| {slot} | {len(items)} | {reach:,.0f} | {saved:,.0f} | %{rate * 100:.1f} |")
    by_fmt: dict[str, list[int]] = {}
    for r in rows.values():
        by_fmt.setdefault(r.get("format", "carousel"), []).append(r.get("reach", 0))
    lines += ["", "| Biçim | Gönderi | Ort. erişim |", "|---|---|---|"]
    lines += [f"| {f} | {len(v)} | {statistics.mean(v):,.0f} |" for f, v in sorted(by_fmt.items())]
    by_pillar: dict[str, list[int]] = {}
    for r in rows.values():
        by_pillar.setdefault(r.get("category") or r.get("pillar") or "?", []).append(r.get("reach", 0))
    lines += ["", "| Kategori | Ort. erişim |", "|---|---|"]
    lines += [f"| {p} | {statistics.mean(v):,.0f} |" for p, v in sorted(by_pillar.items(), key=lambda x: -statistics.mean(x[1]))]
    if len(scores) >= 2 and sum(len(v) for v in by_slot.values()) >= 20:
        worst = min(scores, key=scores.get)
        best = max(scores, key=scores.get)
        if scores[worst] < 0.6 * scores[best]:
            lines += ["", f"**Öneri:** {worst} slotu en iyi slotun %60'ının altında. "
                          "config.yaml > post_times içinde bu saati 1 saat kaydırmayı dene."]
    # Sabitleme önerisi: kaydetme oranı en yüksek 3 gönderi (Instagram API sabitlemeye izin vermez)
    perms = {}
    for meta_path in QUEUE.glob("*/*/post.json"):
        m = read_json(meta_path)
        if m.get("instagram"):
            perms[m["instagram"]["media_id"]] = m["instagram"].get("permalink", "")
    ranked = sorted(rows.items(), key=lambda kv: (kv[1].get("saved", 0) + kv[1].get("shares", 0)) /
                    max(kv[1].get("reach", 1), 1), reverse=True)[:3]
    if ranked:
        lines += ["", "## Profilde sabitlenecek 3 gönderi", "Kaydetme + paylaşım oranı en yüksek olanlar. "
                  "Instagram'da gönderiyi aç → ⋯ → Profilinde sabitle.", ""]
        lines += [f"{i}. {r['topic']} — {perms.get(mid, '')}" for i, (mid, r) in enumerate(ranked, 1)]
    (DATA / "report.md").write_text("\n".join(lines), encoding="utf-8")
    log.info("Rapor yazıldı: data/report.md")


def cmd_refresh_ig_token(args) -> None:
    import publish_instagram as ig

    print(ig.refresh_token())


def cmd_preview(args) -> None:
    """API olmadan önizleme: post.json + yerel görsel klasörü (jpg/png sırayla kullanılır)."""
    import render

    post = read_json(Path(args.post))
    post["format"] = args.format or post.get("format", "carousel")
    images = sorted(p for p in Path(args.images).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    it = iter(images * 20)

    def local(_item):
        p = next(it)
        return Image.open(p).convert("RGB"), {"provider": "Pixabay", "photographer": p.stem, "url": ""}

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if post["format"] == "reel":
        import reel

        reel.render_reel(post, out, local)
        cover = out / "cover.jpg"
    else:
        cover = render_post(post, out, local)
    for st in (post.get("stories") or default_stories(post)):
        if st.get("type") == "tanitim":
            render.render_story_promo(cover, st, out / f"story_{st['type']}.jpg")
        else:
            render.render_story_card(local(st)[0], st, out / f"story_{st.get('type')}.jpg")
    post["final_caption"] = build_caption(post)
    (out / "caption.txt").write_text(post["final_caption"], encoding="utf-8")
    log.info("Önizleme hazır: %s", out)


def cmd_test_ai(args) -> None:
    """Yapay zekâ görsel bağlantı testi: tek bir konsept görsel üretip data/test_ai.jpg'ye kaydeder (paylaşmaz)."""
    from images import ai_image

    img, _ = ai_image("Modern Mediterranean villa garden in Gazipasa, Antalya: Olea europaea trees, Lavandula "
                      "angustifolia borders, Rosmarinus officinalis, natural limestone stepping-stone path, corten "
                      "steel planters, low-water gravel beds, soft golden-hour light, eye-level wide angle", 1080, 1350)
    img.save(DATA / "test_ai.jpg", "JPEG", quality=90)
    log.info("AI test görseli: data/test_ai.jpg (%dx%d)", img.width, img.height)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate"); g.add_argument("--force", action="store_true"); g.set_defaults(fn=cmd_generate)
    sub.add_parser("plan").set_defaults(fn=cmd_plan)
    p = sub.add_parser("publish-instagram"); p.add_argument("--folder", required=True)
    p.set_defaults(fn=cmd_publish_instagram)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    a = sub.add_parser("auto"); a.add_argument("--no-jitter", action="store_true"); a.set_defaults(fn=cmd_auto)
    sub.add_parser("test-instagram").set_defaults(fn=cmd_test_instagram)
    sub.add_parser("test-ai").set_defaults(fn=cmd_test_ai)
    sub.add_parser("refresh-ig-token").set_defaults(fn=cmd_refresh_ig_token)
    v = sub.add_parser("preview"); v.add_argument("post"); v.add_argument("images"); v.add_argument("--out", default="preview")
    v.add_argument("--format", choices=["reel", "carousel", "image"])
    v.set_defaults(fn=cmd_preview)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
