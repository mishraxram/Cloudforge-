#!/usr/bin/env python3
"""Generate CloudForge brand images (social preview + wizard demo).

Reproducible artwork: run `python3 scripts/brand_images.py` to regenerate
assets/social-preview.png (1280x640, GitHub social preview spec) and
assets/wizard-demo.png (README terminal screenshot) from code. Palette
matches the wizard theme (cyan/indigo/fuchsia gradient, amber spark).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
FB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
MB = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
MR = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

SLATE = (30, 41, 59)
CYAN = (34, 211, 238)
AMBER = (251, 191, 36)
WHITE = (248, 250, 252)
GREY = (148, 163, 184)
GREEN = (74, 222, 128)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def lerp(a, b, t: float):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def gradient(w: int, h: int, c1, c2, c3) -> Image.Image:
    """Diagonal three-stop gradient."""
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(0, w, 4):
            t = (x + y) / (w + h)
            col = lerp(c1, c2, t * 2) if t < 0.5 else lerp(c2, c3, (t - 0.5) * 2)
            for dx in range(4):
                if x + dx < w:
                    px[x + dx, y] = col
    return img


def glow(img: Image.Image, cx: int, cy: int, r: int, color) -> None:
    """Soft additive radial glow (PIL only)."""
    overlay = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    overlay = overlay.filter(ImageFilter.GaussianBlur(r // 2))
    img.paste(ImageChops.add(img, overlay), (0, 0))


def progress_bar(d: ImageDraw.ImageDraw, x: int, y: int, width: int,
                 step: int, total: int, label: str, fnt) -> None:
    """Drawn (not glyph) progress bar: track + filled portion + label."""
    d.rounded_rectangle([x, y, x + width, y + 12], radius=6, fill=(51, 65, 85))
    filled = int(width * step / total)
    if filled:
        d.rounded_rectangle([x, y, x + filled, y + 12], radius=6, fill=CYAN)
    d.text((x + width + 14, y + 6), label, font=fnt, fill=GREY, anchor="lm")


def cloud_mark(size_w: int) -> Image.Image:
    """Cloud + >_ + spark on transparent bg, scaled to size_w px wide."""
    scale = size_w / 240.0
    h = int(190 * scale)
    mask = Image.new("L", (240, 190), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([44, 96, 196, 158], radius=31, fill=255)
    md.ellipse([88 - 35, 100 - 35, 88 + 35, 100 + 35], fill=255)
    md.ellipse([133 - 45, 81 - 45, 133 + 45, 81 + 45], fill=255)
    md.ellipse([177 - 31, 100 - 31, 177 + 31, 100 + 31], fill=255)
    grad = gradient(240, 190, (34, 211, 238), (129, 140, 248), (232, 121, 249)).convert("RGBA")
    grad.putalpha(mask)
    d = ImageDraw.Draw(grad)
    d.text((120, 122), ">_", font=font(MB, 50), fill=(255, 255, 255, 255), anchor="mm")
    spark = [(204, 14), (209.5, 30.5), (226, 36), (209.5, 41.5), (204, 58), (198.5, 41.5), (182, 36), (198.5, 30.5)]
    d.polygon(spark, fill=AMBER + (255,))
    d.ellipse([164, 14, 172, 22], fill=AMBER + (255,))
    return grad.resize((size_w, h), Image.LANCZOS)


def chip(d: ImageDraw.ImageDraw, x: int, y: int, text: str, fnt, dot=None) -> int:
    tw = d.textlength(text, font=fnt)
    w = int(tw) + 36 + (18 if dot else 0)
    d.rounded_rectangle([x, y, x + w, y + 38], radius=19, outline=(71, 85, 105), width=2)
    tx = x + 18
    if dot:
        d.ellipse([tx, y + 14, tx + 10, y + 24], fill=dot)
        tx += 18
    d.text((tx, y + 19), text, font=fnt, fill=WHITE, anchor="lm")
    return x + w + 14


def make_social_preview() -> Path:
    W, H = 1280, 640
    img = gradient(W, H, (10, 18, 38), (13, 22, 44), (24, 16, 48))
    glow(img, 1150, 60, 300, (14, 90, 110))
    glow(img, 60, 620, 300, (70, 60, 140))
    d = ImageDraw.Draw(img)

    # left: logo + wordmark + tagline + chips (wordmark sized to clear the card)
    mark = cloud_mark(200)
    img.paste(mark, (100, 84), mark)
    d = ImageDraw.Draw(img)
    d.text((100, 300), "CLOUDFORGE", font=font(FB, 64), fill=WHITE)
    d.rounded_rectangle([104, 392, 364, 401], radius=4, fill=CYAN)
    d.text((100, 418), "Open-weight AI on cloud GPUs.", font=font(FR, 31), fill=(203, 213, 225))
    d.text((100, 458), "Coding agents on your laptop.", font=font(FR, 31), fill=(203, 213, 225))
    fnt = font(FB, 20)
    x = 100
    x = chip(d, x, 524, "CI passing", fnt, dot=GREEN)
    x = chip(d, x, 524, "MIT", fnt)
    x = chip(d, x, 524, "Python 3.10+", fnt)
    d.text((100, 586), "github.com/mishraxram/Cloudforge-", font=font(MR, 19), fill=GREY)

    # right: terminal card
    tx0, ty0, tx1, ty1 = 720, 96, 1180, 544
    d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=18, fill=(10, 17, 32), outline=SLATE, width=2)
    for i, c in enumerate([(248, 113, 113), (251, 191, 36), (74, 222, 128)]):
        cx = tx0 + 34 + i * 30
        d.ellipse([cx - 8, ty0 + 22, cx + 8, ty0 + 38], fill=c)
    d.text(((tx0 + tx1) // 2, ty0 + 30), "cloudai wizard", font=font(MB, 20), fill=GREY, anchor="mm")
    d.line([tx0 + 20, ty0 + 56, tx1 - 20, ty0 + 56], fill=SLATE, width=2)
    mono = font(MR, 22)
    y = ty0 + 82
    d.text((tx0 + 32, y), "$ cloudai wizard", font=font(MB, 22), fill=WHITE)
    y += 44
    d.text((tx0 + 32, y), "STEP 2/9  Choose a provider", font=font(MB, 22), fill=CYAN)
    y += 36
    progress_bar(d, tx0 + 32, y + 4, 250, 2, 9, "2/9", mono)
    y += 46
    for text, color in [
        ("1  Mock (local simulation)", GREY),
        ("2  RunPod (GPU pods)  $0.89/hr", WHITE),
        ("3  Vast.ai (marketplace)", GREY),
        ("4  Google Cloud (guided)", GREY),
    ]:
        d.text((tx0 + 32, y), text, font=mono, fill=color)
        y += 36
    y += 8
    d.text((tx0 + 32, y), "❯ Provider number [2]: 2", font=font(MB, 22), fill=CYAN)
    y += 38
    d.text((tx0 + 32, y), "✓ authenticated — welcome aboard", font=mono, fill=GREEN)

    out = ASSETS / "social-preview.png"
    img.save(out, optimize=True)
    return out


def make_wizard_demo() -> Path:
    W, H = 1200, 760
    img = gradient(W, H, (10, 18, 38), (13, 22, 44), (24, 16, 48))
    glow(img, 1100, 40, 320, (14, 90, 110))
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = 60, 46, 1140, 714
    d.rounded_rectangle([x0, y0, x1, y1], radius=20, fill=(9, 15, 29), outline=SLATE, width=2)
    for i, c in enumerate([(248, 113, 113), (251, 191, 36), (74, 222, 128)]):
        cx = x0 + 38 + i * 32
        d.ellipse([cx - 9, y0 + 26, cx + 9, y0 + 44], fill=c)
    d.text(((x0 + x1) // 2, y0 + 35), "cloudai wizard — CloudForge 0.3.0", font=font(MB, 22), fill=GREY, anchor="mm")
    d.line([x0 + 24, y0 + 66, x1 - 24, y0 + 66], fill=SLATE, width=2)

    mono = font(MR, 22)
    monob = font(MB, 22)
    X = x0 + 36
    y = y0 + 88

    def line(text, color=WHITE, fnt=None, dy=30):
        nonlocal y
        d.text((X, y), text, font=fnt or mono, fill=color)
        y += dy

    line(">_ CLOUDFORGE  ·  CloudAI Launcher", CYAN, monob)
    line("Models run remotely. Nothing multi-GB downloads here.", GREY)
    y += 6
    line("STEP 1/9  Welcome + compatibility check", CYAN, monob)
    line("  python  ✓ ok       ssh  ✓ ok       git  ✓ ok", GREY)
    line("STEP 2/9  Choose a cloud provider", CYAN, monob)
    progress_bar(d, X, y + 6, 300, 2, 9, "2/9", mono)
    y += 34
    line(" 2 │ RunPod (GPU pods, pay-per-second) │ full (API v2)", WHITE)
    line(" 3 │ Vast.ai (GPU marketplace)         │ full (REST)", GREY)
    line("❯ Provider number [2]: 2", CYAN, monob)
    y += 6
    line("STEP 4/9  Cloud machine + cost", CYAN, monob)
    line("    machine      NVIDIA GeForce RTX 4090", GREY)
    line("    per 30 days  $105.60    (8 h/day)", GREY)
    line("warning: estimate exceeds your $50 cap", AMBER, monob)
    line("❯ Monthly budget cap USD [50]: 500", CYAN, monob)
    y += 6
    line("STEP 6/9  Model (cloud storage only)", CYAN, monob)
    line("✓ fits: Qwen3-Coder 30B-A3B at 16K context", GREEN)
    line("STEP 9/9  Review + run", CYAN, monob)
    line("✓ Setup complete — endpoint http://127.0.0.1:11434/v1", GREEN, monob)
    line("✓ OpenCode configured (backup saved, key via env)", GREEN)

    out = ASSETS / "wizard-demo.png"
    img.save(out, optimize=True)
    return out


if __name__ == "__main__":
    ASSETS.mkdir(parents=True, exist_ok=True)
    for p in (make_social_preview(), make_wizard_demo()):
        print(p, p.stat().st_size, "bytes")
