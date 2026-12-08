"""Stage 7a: thumbnail = Blender hero still (the episode's own characters) + brand + big title. 1280x720 JPEG < 2 MB."""
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from .common import find_font


def build(cfg, sb, work):
    work = Path(work)
    img = Image.open(work / "thumb_base.png").convert("RGB").resize((1280, 720), Image.LANCZOS)
    img = ImageEnhance.Color(img).enhance(1.25)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    d = ImageDraw.Draw(img, "RGBA")
    fp = find_font()
    title = sb["title"].upper()
    size = 104
    while True:
        font = ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
        lines = textwrap.wrap(title, max(8, int(1160 / (size * 0.66))))
        if len(lines) <= 2 or size <= 60:
            break
        size -= 6
    line_h = int(size * 1.12)
    block_h = len(lines) * line_h + 24
    top = 705 - block_h
    d.rounded_rectangle((28, top, 1252, 705), 34, fill=(30, 20, 90, 175))
    y = top + 10
    for ln in lines:
        w = d.textlength(ln, font=font)
        d.text(((1280 - w) / 2, y), ln, font=font, fill=(255, 226, 60), stroke_width=7, stroke_fill=(40, 20, 80))
        y += line_h
    small = ImageFont.truetype(fp, 40) if fp else ImageFont.load_default()
    tag = cfg["channel"]["name"].upper()
    tw = d.textlength(tag, font=small)
    d.rounded_rectangle((26, 24, 26 + tw + 52, 92), 26, fill=(255, 106, 60, 235))
    d.text((52, 32), tag, font=small, fill=(255, 255, 255), stroke_width=2, stroke_fill=(120, 40, 20))
    out = work / "thumbnail.jpg"
    for q in (92, 85, 78, 70, 60):
        img.save(out, "JPEG", quality=q, optimize=True)
        if out.stat().st_size < 1_900_000:
            break
    return out
