"""Regenerate assets/icon.ico (needs Pillow): a red 'no' sign over 'AD'."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((16, 16, S - 16, S - 16), radius=110, fill=(16, 18, 24, 255))
w = 44
d.ellipse((76, 76, S - 76, S - 76), outline=(255, 71, 87, 255), width=w)
for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
    try:
        font = ImageFont.truetype(name, 150)
        break
    except OSError:
        font = ImageFont.load_default()
d.text((S / 2, S / 2), "AD", font=font, fill=(236, 238, 243, 255), anchor="mm")
inset = 76 + w / 2 + 40
d.line((inset, inset, S - inset, S - inset), fill=(255, 71, 87, 255), width=w)
assets = Path(__file__).resolve().parent.parent / "assets"
img.save(assets / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
for size in (48, 72, 96):  # header logo at 100% / 150% / 200% display scaling
    img.resize((size, size), Image.LANCZOS).save(assets / f"logo-{size}.png")
print(f"wrote icon + logos to {assets}")
