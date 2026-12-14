"""Gönderi şablonu: 1080x1350 JPEG kareler + hikâye kartları."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from common import CFG, FONTS

B = CFG["brand"]
W, H = CFG["render"]["width"], CFG["render"]["height"]
PAD = 72


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


ACCENT, BG, TEXT = _hex(B["accent"]), _hex(B["background"]), _hex(B["text"])
BEIGE, DARK = _hex(B.get("beige", "#E5DDCA")), _hex(B.get("dark", "#282828"))

# Kurumsal yazı tipleri: başlık Playfair Display, gövde Montserrat, yedek Inter.
FONT_MAP = {
    "ExtraBold": ["PlayfairDisplay-Bold.ttf", "Inter-ExtraBold.otf"],
    "Serif": ["PlayfairDisplay-SemiBold.ttf", "Inter-Bold.otf"],
    "Bold": ["Montserrat-Bold.ttf", "Inter-Bold.otf"],
    "SemiBold": ["Montserrat-SemiBold.ttf", "Inter-SemiBold.otf"],
    "Medium": ["Montserrat-Medium.ttf", "Inter-Medium.otf"],
}
FONT_DIRS = [FONTS, Path("/usr/share/fonts/opentype/inter")]


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for name in FONT_MAP.get(weight, [f"Inter-{weight}.otf"]):
        for d in FONT_DIRS:
            if (d / name).exists():
                return ImageFont.truetype(str(d / name), size)
    raise FileNotFoundError("Yazı tipi bulunamadı (assets/fonts ya da fonts-inter)")


def cover_crop(img: Image.Image) -> Image.Image:
    return ImageOps.fit(img, (W, H), method=Image.LANCZOS, centering=(0.5, 0.4))


def gradient(img: Image.Image, start: float = 0.35, strength: int = 245) -> Image.Image:
    """Alttan yukarı koyulaşan degrade; yazının her fotoğrafta okunmasını sağlar."""
    overlay = Image.new("L", (1, H))
    for y in range(H):
        t = max(0.0, (y / H - start) / (1 - start))
        overlay.putpixel((0, y), int(strength * (t ** 1.4)))
    mask = overlay.resize((W, H))
    dark = Image.new("RGB", (W, H), BG)
    return Image.composite(dark, img, mask)


def tokens(text: str) -> list[tuple[str, bool]]:
    """'Dünyanın *en soğuk* köyü' -> [(Dünyanın,False),(en,True),(soğuk,True),(köyü,False)]"""
    out = []
    for part in re.split(r"(\*[^*]+\*)", text):
        if not part:
            continue
        hl = part.startswith("*") and part.endswith("*")
        words = part.strip("*").split()
        if words and out and not hl and not part[0].isspace():
            # "*iki model*:" -> ":" bir önceki kelimeye yapışık kalsın
            prev, prev_hl = out.pop()
            out.append((prev + words.pop(0), prev_hl))
        for w in words:
            out.append((w, hl))
    return out


def wrap(words: list[tuple[str, bool]], f: ImageFont.FreeTypeFont, max_w: int):
    lines, line = [], []
    space = f.getlength(" ")
    for w in words:
        trial = sum(f.getlength(x[0]) for x in line) + space * len(line) + f.getlength(w[0])
        if line and trial > max_w:
            lines.append(line)
            line = []
        line.append(w)
    if line:
        lines.append(line)
    return lines


def fit_text(text: str, weight: str, max_size: int, min_size: int, max_w: int, max_lines: int):
    words = tokens(text)
    for size in range(max_size, min_size - 1, -4):
        f = font(weight, size)
        lines = wrap(words, f, max_w)
        if len(lines) <= max_lines:
            return f, lines
    f = font(weight, min_size)
    return f, wrap(words, f, max_w)


def draw_lines(d: ImageDraw.ImageDraw, lines, f, x: int, y_bottom: int, leading: float = 1.12) -> int:
    """Satırları alttan hizalı çizer, ilk satırın y'sini döner."""
    lh = int(f.size * leading)
    y = y_bottom - lh * len(lines)
    top = y
    space = f.getlength(" ")
    for line in lines:
        cx = x
        for w, hl in line:
            d.text((cx, y), w, font=f, fill=BEIGE if hl else TEXT)
            cx += f.getlength(w) + space
        y += lh
    return top


def brand_layer(d: ImageDraw.ImageDraw, page: str | None, cover: bool) -> None:
    # üst vurgu bandı
    d.rectangle([0, 0, W, 8], fill=ACCENT)
    # logo
    r = 44
    cx, cy = PAD + r - 16, PAD + r - 16
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BEIGE)
    lf = font("ExtraBold", 36)
    d.text((cx, cy), B["logo_text"], font=lf, fill=BG, anchor="mm")
    d.text((cx + r + 18, cy), B["name"], font=font("Bold", 26), fill=TEXT, anchor="lm",
           stroke_width=2, stroke_fill=BG)
    if page:
        pf = font("Bold", 28)
        tw = pf.getlength(page) + 36
        x1 = W - PAD + 16
        d.rounded_rectangle([x1 - tw, cy - 24, x1, cy + 24], radius=24, fill=BG)
        d.text((x1 - tw / 2, cy), page, font=pf, fill=TEXT, anchor="mm")
    # alt satır
    sf = font("Medium", 26)
    d.text((PAD, H - 56), B["handle"], font=sf, fill=(200, 200, 200), anchor="ls")
    hint = "Kaydır  →" if cover else ""
    if hint:
        d.text((W - PAD, H - 56), hint, font=font("Bold", 28), fill=BEIGE, anchor="rs")


def render_cover(img: Image.Image, headline: str, out: Path, subtitle: str = "") -> Path:
    base = gradient(cover_crop(img), start=0.3)
    d = ImageDraw.Draw(base)
    bottom = H - 120
    if subtitle:
        sf, slines = fit_text(subtitle, "Medium", 38, 30, W - 2 * PAD, 2)
        bottom = draw_lines(d, slines, sf, PAD, bottom, leading=1.3) - 22
    f, lines = fit_text(headline, "ExtraBold", 92, 60, W - 2 * PAD, 4)
    top = draw_lines(d, lines, f, PAD, bottom)
    d.rectangle([PAD, top - 34, PAD + 120, top - 24], fill=ACCENT)
    brand_layer(d, None, cover=True)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_slide(img: Image.Image, title: str, text: str, idx: int, total: int, out: Path) -> Path:
    base = gradient(cover_crop(img), start=0.25, strength=250)
    d = ImageDraw.Draw(base)
    bf, blines = fit_text(text, "Medium", 40, 32, W - 2 * PAD, 5)
    body_top = draw_lines(d, blines, bf, PAD, H - 120, leading=1.3)
    title = re.sub(r"^\s*\d+\s*[.)-]\s*", "", title)
    tf, tlines = fit_text(f"*{idx}.* {title}", "ExtraBold", 72, 48, W - 2 * PAD, 3)
    draw_lines(d, tlines, tf, PAD, body_top - 24)
    brand_layer(d, f"{idx}/{total}", cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_cta(img: Image.Image, out: Path) -> Path:
    base = cover_crop(img).filter(ImageFilter.GaussianBlur(28))
    base = Image.blend(base, Image.new("RGB", (W, H), BG), 0.72)
    d = ImageDraw.Draw(base)
    draw_contact(d, W, H)
    brand_layer(d, None, cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def draw_contact(d: ImageDraw.ImageDraw, w: int, h: int, cy: int | None = None) -> None:
    """İletişim bloğu: slogan + 'Projeniz için bize yazın' + hizmetler + DM/telefon."""
    cy = cy if cy is not None else h // 2
    d.text((w / 2, cy - 250), B.get("slogan", ""), font=font("Serif", 40), fill=BEIGE, anchor="mm")
    d.line([w / 2 - 60, cy - 200, w / 2 + 60, cy - 200], fill=ACCENT, width=3)
    f1 = font("ExtraBold", 84)
    d.text((w / 2, cy - 120), "Projeniz için", font=f1, fill=TEXT, anchor="mm")
    d.text((w / 2, cy - 20), "bize yazın.", font=f1, fill=BEIGE, anchor="mm")
    f2 = font("Medium", 34)
    y = cy + 80
    for line in [B.get("services", ""), B.get("area", "")]:
        if line:
            d.text((w / 2, y), line, font=f2, fill=(222, 226, 216), anchor="mm")
            y += 54
    y += 40
    contact = f"DM: {B['handle']}" + (f"   ·   {B['phone']}" if B.get("phone") else "")
    bf = font("Bold", 38)
    tw = bf.getlength(contact) + 80
    d.rounded_rectangle([w / 2 - tw / 2, y - 42, w / 2 + tw / 2, y + 42], radius=42, fill=BEIGE)
    d.text((w / 2, y), contact, font=bf, fill=BG, anchor="mm")


def render_story(cover_path: Path, out: Path) -> Path:
    """1080x1920 hikaye: kapak ortada, üstte 'Yeni gönderi' etiketi."""
    story = Image.new("RGB", (1080, 1920), BG)
    cover = Image.open(cover_path).resize((960, 1200))
    story.paste(cover, (60, 360))
    d = ImageDraw.Draw(story)
    d.rounded_rectangle([60, 220, 520, 310], radius=45, fill=BEIGE)
    d.text((290, 265), "YENİ GÖNDERİ", font=font("Bold", 36), fill=BG, anchor="mm")
    d.text((540, 1660), "Tamamı profilde, kaydırarak okuyun", font=font("Bold", 40), fill=TEXT, anchor="mm")
    d.text((540, 1740), B.get("slogan", ""), font=font("Serif", 36), fill=BEIGE, anchor="mm")
    story.save(out, "JPEG", quality=90)
    return out


def render_summary(img: Image.Image, summary: str, cta: str, out: Path) -> Path:
    """Kaydırmalı gönderinin son sayfası: özet + etkileşim çağrısı + iletişim."""
    base = cover_crop(img).filter(ImageFilter.GaussianBlur(26))
    base = Image.blend(base, Image.new("RGB", (W, H), BG), 0.78)
    d = ImageDraw.Draw(base)
    d.text((PAD, 250), "Özetle", font=font("Serif", 44), fill=BEIGE, anchor="ls")
    d.line([PAD, 280, PAD + 90, 280], fill=ACCENT, width=3)
    # (özet bloğu dikeyde ortalanır)
    sf, slines = fit_text(summary or "", "ExtraBold", 64, 44, W - 2 * PAD, 5)
    cf, clines = fit_text(cta or "", "Medium", 40, 32, W - 2 * PAD, 3)
    block = int(sf.size * 1.15) * len(slines) + 60 + int(cf.size * 1.3) * len(clines)
    start = max(330, (H - block) // 2 - 40)
    top_y = start + int(sf.size * 1.15) * len(slines)
    draw_lines(d, slines, sf, PAD, top_y, leading=1.15)
    draw_lines(d, clines, cf, PAD, top_y + 60 + int(cf.size * 1.3) * len(clines), leading=1.3)
    contact = B.get("cta_pill") or (f"DM: {B['handle']}" + (f"   ·   {B['phone']}" if B.get("phone") else ""))
    bf = font("Bold", 34)
    tw = bf.getlength(contact) + 70
    y = H - 190
    d.rounded_rectangle([PAD, y - 38, PAD + tw, y + 38], radius=38, fill=BEIGE)
    d.text((PAD + tw / 2, y), contact, font=bf, fill=BG, anchor="mm")
    brand_layer(d, None, cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_single(img: Image.Image, headline: str, subtitle: str, facts: list[dict], out: Path) -> Path:
    """Tek görsel gönderi (ör. bitki tanıtımı): başlık, alt başlık ve 2-3 kısa bilgi satırı."""
    base = gradient(cover_crop(img), start=0.42, strength=248)
    d = ImageDraw.Draw(base)
    y = H - 120
    rows = [f for f in facts[:3] if f.get("title")]
    if rows:
        lf = font("Bold", 26)
        col_w = (W - 2 * PAD) / len(rows)
        for i, r in enumerate(rows):
            x = PAD + i * col_w
            d.text((x, H - 205), r["title"].upper()[:16], font=lf, fill=BEIGE, anchor="ls")
            vfont, vl = fit_text(r.get("text", ""), "Medium", 30, 24, int(col_w - 24), 2)
            lh = int(vfont.size * 1.2)
            draw_lines(d, vl, vfont, int(x), H - 190 + lh * len(vl), leading=1.2)
        d.line([PAD, H - 250, W - PAD, H - 250], fill=ACCENT, width=2)
        y = H - 278
    if subtitle:
        sf, sl = fit_text(subtitle, "Serif", 40, 30, W - 2 * PAD, 2)
        y = draw_lines(d, sl, sf, PAD, y, leading=1.2) - 18
    f, lines = fit_text(headline, "ExtraBold", 88, 58, W - 2 * PAD, 3)
    draw_lines(d, lines, f, PAD, y)
    brand_layer(d, None, cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


STORY_LABEL = {"bilgi": "GÜNÜN BİLGİSİ", "etkilesim": "SİZ HANGİSİ?", "tanitim": "BUGÜN PROFİLDE"}


def render_story_card(img: Image.Image, story: dict, out: Path) -> Path:
    """1080x1920 hikâye kartı. Instagram API anket/etiket eklemeye izin vermediği için seçenekler
    görselde yazılır ve yanıt DM'e/yoruma davet edilir."""
    SW, SH = 1080, 1920
    bg = ImageOps.fit(img, (SW, SH), method=Image.LANCZOS, centering=(0.5, 0.45))
    col = Image.new("L", (1, SH))
    for yy in range(SH):
        t = max(0.0, (yy / SH - 0.35) / 0.65)
        col.putpixel((0, yy), int(235 * (t ** 1.2)) if yy > 300 else int(120 * (1 - yy / 300)))
    bg = Image.composite(Image.new("RGB", (SW, SH), BG), bg, col.resize((SW, SH)))
    d = ImageDraw.Draw(bg)
    r = 40
    d.ellipse([80, 120 - r, 80 + 2 * r, 120 + r], fill=BEIGE)
    d.text((80 + r, 120), B["logo_text"], font=font("ExtraBold", 34), fill=BG, anchor="mm")
    d.text((80 + 2 * r + 18, 120), B["name"], font=font("Bold", 30), fill=TEXT, anchor="lm", stroke_width=2, stroke_fill=BG)
    label = STORY_LABEL.get(story.get("type", ""), "")
    y = SH - 420
    opts = [o for o in (story.get("options") or []) if o][:2]
    if opts:
        of = font("Bold", 38)
        for i, o in enumerate(reversed(opts)):
            yy = y - i * 110
            txt = f"{'AB'[len(opts) - 1 - i]}  ·  {o}"[:40]
            d.rounded_rectangle([80, yy - 44, SW - 80, yy + 44], radius=44, outline=BEIGE, width=3)
            d.text((SW / 2, yy), txt, font=of, fill=TEXT, anchor="mm")
        y -= 110 * len(opts) + 40
        d.text((SW / 2, SH - 300), "Yanıtınızı yorumlarda ya da DM'den yazın", font=font("Medium", 32),
               fill=BEIGE, anchor="mm")
    tf, tl = fit_text(story.get("text", ""), "Medium", 46, 36, SW - 160, 5)
    y = draw_lines(d, tl, tf, 80, y, leading=1.3) - 26
    hf, hl = fit_text(story.get("title", ""), "ExtraBold", 84, 58, SW - 160, 3)
    y = draw_lines(d, hl, hf, 80, y) - 30
    if label:
        lf = font("Bold", 30)
        lw = lf.getlength(label) + 56
        d.rounded_rectangle([80, y - 64, 80 + lw, y - 4], radius=30, fill=BEIGE)
        d.text((80 + lw / 2, y - 34), label, font=lf, fill=BG, anchor="mm")
    bg.save(out, "JPEG", quality=90)
    return out


def render_story_promo(cover_path: Path, story: dict, out: Path) -> Path:
    """21:00 hikâyesi: günün paylaşımının kapağı + kısa davet metni."""
    st = Image.new("RGB", (1080, 1920), BG)
    cover = Image.open(cover_path).convert("RGB")
    cover = ImageOps.fit(cover, (880, 1100), method=Image.LANCZOS)
    st.paste(cover, (100, 330))
    d = ImageDraw.Draw(st)
    lf = font("Bold", 32)
    label = "BUGÜN PROFİLDE"
    lw = lf.getlength(label) + 56
    d.rounded_rectangle([100, 220, 100 + lw, 284], radius=32, fill=BEIGE)
    d.text((100 + lw / 2, 252), label, font=lf, fill=BG, anchor="mm")
    tf, tl = fit_text(story.get("title") or story.get("text", ""), "ExtraBold", 64, 44, 880, 2)
    draw_lines(d, tl, tf, 100, 1600, leading=1.12)
    sf, sl = fit_text(story.get("text", "") if story.get("title") else "", "Medium", 38, 30, 880, 2)
    if sl:
        draw_lines(d, sl, sf, 100, 1720, leading=1.25)
    d.text((540, 1820), B.get("slogan", ""), font=font("Serif", 32), fill=BEIGE, anchor="mm")
    st.save(out, "JPEG", quality=90)
    return out
