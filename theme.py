"""Тема TITANIUM GRAY и генерация брендовых баннеров."""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

GRAPHITE = "#2B2D31"
DARK_TITANIUM = "#4A4E54"
TITANIUM = "#8A8D91"
LIGHT_TITANIUM = "#B8BCC2"
PLATINUM = "#E6E8EB"
EMOJI = ("◾️", "◽️", "▫️", "◼️", "⚪️", "⚫️", "🔘", "⬜️", "⬛️", "⚙️", "🔒", "✦", "◆", "◇", "▸", "─")
SEPARATOR = "━━━━━━━━━━━━"
MINOR_SEPARATOR = "─ ─ ─ ─ ─ ─"
ASSET_DIR = Path("brand_assets")

def _font(size: int):
    for candidate in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()

def ensure_brand_assets() -> None:
    """Создаёт баннеры, только если соответствующего файла ещё нет."""
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    assets = {"welcome": ("welcome.png", "NEVVA AI"), "premium": ("premium.png", "PREMIUM"), "profile": ("profile.png", "PROFILE"), "tools": ("tools.png", "TOOLS")}
    for key, (filename, subtitle) in assets.items():
        path = ASSET_DIR / filename
        if path.exists():
            continue
        width, height = (1280, 640) if key == "welcome" else (1280, 480)
        image = Image.new("RGB", (width, height), GRAPHITE)
        pixels = image.load()
        left = tuple(int(DARK_TITANIUM[i:i+2], 16) for i in (1, 3, 5))
        right = tuple(int(GRAPHITE[i:i+2], 16) for i in (1, 3, 5))
        for x in range(width):
            t = x / max(1, width - 1)
            color = tuple(round(left[c] * (1-t) + right[c] * t) for c in range(3))
            for y in range(height):
                shine = max(0.0, 1.0 - abs(y - height*0.28) / (height*0.11)) * 9
                pixels[x, y] = tuple(min(255, int(v + shine)) for v in color)
        draw = ImageDraw.Draw(image)
        draw.line((90, height-105, width-90, height-105), fill=TITANIUM, width=2)
        title_font, sub_font = _font(88), _font(34)
        draw.text((100, height*0.34), "NEVVA AI", font=title_font, fill=PLATINUM)
        draw.text((105, height*0.34 + 115), subtitle, font=sub_font, fill=LIGHT_TITANIUM)
        image.save(path, "PNG", optimize=True)
