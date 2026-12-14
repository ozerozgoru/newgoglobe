"""Fotoğraflardan Reels videosu: 1080x1920, 30 fps, H.264 + AAC.

Her sahne: arka plan fotoğrafında yavaş yakınlaşma (Ken Burns) + üstte yazı katmanı.
Sahneler yumuşak geçişle (xfade) birleşir; music/ klasöründe mp3 varsa o, yoksa sakin bir
sentez fon sesi eklenir."""
from __future__ import annotations

import random
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

import render
from common import CFG, ROOT, log

RW, RH, FPS = 1080, 1920, 30
PAD = 80
R = CFG["reel"]
B = CFG["brand"]


def _bottom_gradient(start: float = 0.38, strength: int = 235) -> Image.Image:
    col = Image.new("L", (1, RH))
    for y in range(RH):
        t = max(0.0, (y / RH - start) / (1 - start))
        col.putpixel((0, y), int(strength * (t ** 1.3)))
    alpha = col.resize((RW, RH))
    top = Image.new("L", (1, RH))
    for y in range(RH):
        top.putpixel((0, y), int(150 * max(0.0, 1 - y / 260)))  # üstte logo için hafif koyuluk
    alpha = ImageChops.lighter(alpha, top.resize((RW, RH)))
    layer = Image.new("RGBA", (RW, RH), render.BG + (0,))
    layer.putalpha(alpha)
    return layer


def _brand(d: ImageDraw.ImageDraw) -> None:
    r = 40
    cx, cy = PAD + r, 120
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=render.BEIGE)
    d.text((cx, cy), B["logo_text"], font=render.font("ExtraBold", 34), fill=render.BG, anchor="mm")
    d.text((cx + r + 18, cy), B["name"], font=render.font("Bold", 30), fill=render.TEXT, anchor="lm",
           stroke_width=2, stroke_fill=render.BG)


# Instagram arayüzü altta ~300 px ve sağda ~140 px yer kaplar; yazı bu alanın dışında kalır.
SAFE_BOTTOM = RH - 380
TEXT_W = RW - PAD - 170


def overlay_cover(headline: str, out: Path, subtitle: str = "") -> Path:
    layer = _bottom_gradient(0.30)
    d = ImageDraw.Draw(layer)
    bottom = SAFE_BOTTOM
    if subtitle:
        sf, sl = render.fit_text(subtitle, "Medium", 42, 34, TEXT_W, 2)
        bottom = render.draw_lines(d, sl, sf, PAD, bottom, leading=1.28) - 24
    f, lines = render.fit_text(headline, "ExtraBold", 104, 64, TEXT_W, 4)
    top = render.draw_lines(d, lines, f, PAD, bottom)
    d.rectangle([PAD, top - 40, PAD + 130, top - 28], fill=render.ACCENT)
    _brand(d)
    layer.save(out)
    return out


def overlay_scene(idx: int, title: str, text: str, out: Path) -> Path:
    layer = _bottom_gradient(0.36)
    d = ImageDraw.Draw(layer)
    bf, blines = render.fit_text(text, "Medium", 48, 38, TEXT_W, 4)
    body_top = render.draw_lines(d, blines, bf, PAD, SAFE_BOTTOM, leading=1.28)
    title = re.sub(r"^\s*\d+\s*[.)-]\s*", "", title)
    tf, tlines = render.fit_text(f"*{idx}.* {title}", "ExtraBold", 80, 54, TEXT_W, 3)
    render.draw_lines(d, tlines, tf, PAD, body_top - 28)
    _brand(d)
    layer.save(out)
    return out


def overlay_cta(out: Path, cta: str = "") -> Path:
    layer = Image.new("RGBA", (RW, RH), render.BG + (215,))
    d = ImageDraw.Draw(layer)
    if cta:
        cf, cl = render.fit_text(cta, "ExtraBold", 72, 50, RW - 2 * PAD, 4)
        render.draw_lines(d, cl, cf, PAD, RH // 2 - 60, leading=1.15)
        d.line([PAD, RH // 2 + 10, PAD + 110, RH // 2 + 10], fill=render.ACCENT, width=4)
        d.text((PAD, RH // 2 + 90), B.get("slogan", ""), font=render.font("Serif", 42), fill=render.BEIGE, anchor="ls")
        contact = B.get("cta_pill") or (f"DM: {B['handle']}" + (f"   ·   {B['phone']}" if B.get("phone") else ""))
        bf = render.font("Bold", 40)
        tw = bf.getlength(contact) + 80
        y = RH // 2 + 200
        d.rounded_rectangle([PAD, y - 44, PAD + tw, y + 44], radius=44, fill=render.BEIGE)
        d.text((PAD + tw / 2, y), contact, font=bf, fill=render.BG, anchor="mm")
    else:
        render.draw_contact(d, RW, RH, cy=RH // 2 - 120)
    _brand(d)
    layer.save(out)
    return out


def background(img: Image.Image, out: Path) -> Path:
    """Yakınlaşma sırasında titreme olmasın diye 2 kat çözünürlükte kaydedilir."""
    ImageOps.fit(img, (RW * 2, RH * 2), method=Image.LANCZOS, centering=(0.5, 0.45)).save(out, "JPEG", quality=90)
    return out


def _music(duration: float, out: Path) -> Path:
    tracks = sorted((ROOT / "music").glob("*.mp3")) + sorted((ROOT / "music").glob("*.m4a"))
    if tracks:
        src = random.choice(tracks)
        log.info("Müzik: %s", src.name)
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(src), "-t", f"{duration:.2f}",
               "-af", f"volume={R['music_volume']},afade=t=in:d=1,afade=t=out:st={duration - 1.5:.2f}:d=1.5",
               "-c:a", "aac", "-b:a", "160k", str(out)]
    else:
        # Sakin bir akor (Cmaj9 benzeri), yavaş nefes alan ses seviyesi + yankı
        notes = [130.81, 196.00, 246.94, 293.66, 329.63]
        expr = "+".join(f"0.05*sin(2*PI*{f}*t)*(0.6+0.4*sin(2*PI*{0.05 + i * 0.03:.2f}*t))"
                        for i, f in enumerate(notes))
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
               "-i", f"aevalsrc={expr}:s=44100:d={duration:.2f}",
               "-af", f"lowpass=f=1800,aecho=0.8:0.7:400:0.35,volume={R['music_volume'] * 2.2:.2f},"
                      f"afade=t=in:d=1.5,afade=t=out:st={duration - 2:.2f}:d=2",
               "-ac", "2", "-c:a", "aac", "-b:a", "128k", str(out)]
    subprocess.run(cmd, check=True)
    return out


def build(scenes: list[tuple[Path, Path, float]], out: Path, work: Path) -> Path:
    """scenes: [(arka_plan.jpg, yazı_katmanı.png, saniye), ...] -> out.mp4"""
    fade = R["fade_seconds"]
    inputs, filters = [], []
    for i, (bg, ov, dur) in enumerate(scenes):
        frames = int(round(dur * FPS))
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(bg),
                   "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(ov)]
        # yakınlaşma yönünü sahneden sahneye değiştir (içeri / dışarı)
        z = f"1+0.10*on/{frames}" if i % 2 == 0 else f"1.10-0.10*on/{frames}"
        filters.append(
            f"[{2 * i}:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={RW}x{RH}:fps={FPS},"
            f"setsar=1,format=yuv420p[b{i}];"
            f"[b{i}][{2 * i + 1}:v]overlay=0:0:shortest=1,format=yuv420p,trim=duration={dur:.3f},"
            f"setpts=PTS-STARTPTS[s{i}]")
    # xfade zinciri
    last, offset = "s0", scenes[0][2]
    for i in range(1, len(scenes)):
        offset -= fade
        filters.append(f"[{last}][s{i}]xfade=transition=fade:duration={fade}:offset={offset:.3f}[x{i}]")
        last = f"x{i}"
        offset += scenes[i][2]
    total = offset
    audio = _music(total, work / "audio.m4a")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-i", str(audio),
           "-filter_complex", ";".join(filters), "-map", f"[{last}]", "-map", f"{2 * len(scenes)}:a",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    log.info("Reels videosu: %s (%.1f sn)", out.name, total)
    return out


def render_reel(post: dict, folder: Path, image_source) -> Path:
    """post.json'daki sahnelerden reel.mp4 + cover.jpg üretir."""
    work = folder / "_work"
    work.mkdir(parents=True, exist_ok=True)
    sec = R["seconds_per_scene"]
    credits, scenes = [], []
    cover_img, credit = image_source({"image_query": post.get("cover_image_query") or post["slides"][0].get("image_query"),
                                      "ai_prompt": post.get("cover_ai_prompt") or post["slides"][0].get("ai_prompt")})
    credits.append(credit)
    scenes.append((background(cover_img, work / "bg00.jpg"),
                   overlay_cover(post["cover_headline"], work / "ov00.png", post.get("subtitle", "")), 2.6))
    for i, s in enumerate(post["slides"][:6], start=1):
        try:
            img, credit = image_source(s)
            credits.append(credit)
        except LookupError as e:
            log.warning("%s — kapak görseli tekrar kullanılıyor", e)
            img = cover_img
        scenes.append((background(img, work / f"bg{i:02d}.jpg"),
                       overlay_scene(i, s["title"], s.get("text", ""), work / f"ov{i:02d}.png"), sec))
    scenes.append((background(cover_img, work / "bg99.jpg"), overlay_cta(work / "ov99.png", post.get("cta", "")), 3.4))
    post["credits"] = credits
    out = build(scenes, folder / "reel.mp4", work)
    # Kapak: ilk sahnenin yazılı hali
    cover = Image.open(scenes[0][0]).resize((RW, RH), Image.LANCZOS).convert("RGBA")
    cover.alpha_composite(Image.open(scenes[0][1]).convert("RGBA"))
    cover.convert("RGB").save(folder / "cover.jpg", "JPEG", quality=90)
    for p in work.iterdir():
        p.unlink()
    work.rmdir()
    return out
