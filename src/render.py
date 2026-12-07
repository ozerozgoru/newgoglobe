"""NewGo Globe carousel şablonu: 1080x1350 JPEG kareler."""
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


FONT_DIRS = [FONTS, Path("/usr/share/fonts/opentype/inter")]


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for d in FONT_DIRS:
        p = d / f"Inter-{weight}.otf"
        if p.exists():
            return ImageFont.truetype(str(p), size)
    raise FileNotFoundError("Inter yazı tipi bulunamadı (sudo apt-get install fonts-inter)")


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
            d.text((cx, y), w, font=f, fill=ACCENT if hl else TEXT)
            cx += f.getlength(w) + space
        y += lh
    return top


def brand_layer(d: ImageDraw.ImageDraw, page: str | None, cover: bool) -> None:
    # üst vurgu bandı
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    # logo
    r = 44
    cx, cy = PAD + r - 16, PAD + r - 16
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ACCENT)
    lf = font("ExtraBold", 34)
    d.text((cx, cy), B["logo_text"], font=lf, fill=BG, anchor="mm")
    d.text((cx + r + 18, cy), B["name"], font=font("Bold", 30), fill=TEXT, anchor="lm",
           stroke_width=2, stroke_fill=(0, 0, 0))
    if page:
        pf = font("Bold", 28)
        tw = pf.getlength(page) + 36
        x1 = W - PAD + 16
        d.rounded_rectangle([x1 - tw, cy - 24, x1, cy + 24], radius=24, fill=(0, 0, 0))
        d.text((x1 - tw / 2, cy), page, font=pf, fill=TEXT, anchor="mm")
    # alt satır
    sf = font("Medium", 26)
    d.text((PAD, H - 56), B["handle"], font=sf, fill=(200, 200, 200), anchor="ls")
    hint = "Kaydır  →" if cover else ""
    if hint:
        d.text((W - PAD, H - 56), hint, font=font("Bold", 28), fill=ACCENT, anchor="rs")


def render_cover(img: Image.Image, headline: str, out: Path) -> Path:
    base = gradient(cover_crop(img), start=0.3)
    d = ImageDraw.Draw(base)
    f, lines = fit_text(headline, "ExtraBold", 92, 60, W - 2 * PAD, 4)
    top = draw_lines(d, lines, f, PAD, H - 120)
    d.rectangle([PAD, top - 34, PAD + 120, top - 24], fill=ACCENT)
    brand_layer(d, None, cover=True)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_slide(img: Image.Image, title: str, text: str, idx: int, total: int, out: Path) -> Path:
    base = gradient(cover_crop(img), start=0.25, strength=250)
    d = ImageDraw.Draw(base)
    bf, blines = fit_text(text, "Medium", 44, 34, W - 2 * PAD, 5)
    body_top = draw_lines(d, blines, bf, PAD, H - 120, leading=1.3)
    tf, tlines = fit_text(f"*{idx}.* {title}", "ExtraBold", 72, 48, W - 2 * PAD, 3)
    draw_lines(d, tlines, tf, PAD, body_top - 24)
    brand_layer(d, f"{idx}/{total}", cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_cta(img: Image.Image, out: Path) -> Path:
    base = cover_crop(img).filter(ImageFilter.GaussianBlur(28))
    base = Image.blend(base, Image.new("RGB", (W, H), BG), 0.72)
    d = ImageDraw.Draw(base)
    f1 = font("ExtraBold", 84)
    d.text((W / 2, H / 2 - 120), "Kaydet,", font=f1, fill=TEXT, anchor="mm")
    d.text((W / 2, H / 2 - 20), "sonra tekrar bak.", font=f1, fill=ACCENT, anchor="mm")
    f2 = font("Medium", 40)
    d.text((W / 2, H / 2 + 110), "Her gün 3 yeni keşif için", font=f2, fill=TEXT, anchor="mm")
    d.text((W / 2, H / 2 + 165), f"takip et: {B['handle']}", font=font("Bold", 40), fill=TEXT, anchor="mm")
    brand_layer(d, None, cover=False)
    base.save(out, "JPEG", quality=92, optimize=True)
    return out


def render_story(cover_path: Path, out: Path) -> Path:
    """1080x1920 hikaye: kapak ortada, üstte 'Yeni gönderi' etiketi."""
    story = Image.new("RGB", (1080, 1920), BG)
    cover = Image.open(cover_path).resize((960, 1200))
    story.paste(cover, (60, 360))
    d = ImageDraw.Draw(story)
    d.rounded_rectangle([60, 220, 520, 310], radius=45, fill=ACCENT)
    d.text((290, 265), "YENİ GÖNDERİ", font=font("ExtraBold", 40), fill=BG, anchor="mm")
    d.text((540, 1680), "Tamamı profilde, kaydırarak oku", font=font("Bold", 44), fill=TEXT, anchor="mm")
    story.save(out, "JPEG", quality=90)
    return out
