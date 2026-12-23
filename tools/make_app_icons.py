"""Render the app logos in assets/brands/*.svg to flat, brand-coloured PNGs for the UI.

Needs PyMuPDF (pip install pymupdf); the app itself only ships the PNGs.
Sources:
  curseforge.svg, modrinth.svg  Simple Icons (https://simpleicons.org), CC0-1.0
  medal.svg                     the mark from Medal's own logo (medallogo.svg in the Medal app)
Logos belong to their owners and are shown only to identify the apps.
"""
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
BRANDS = {
    "curseforge": "#F16436",  # Simple Icons brand colour
    "modrinth": "#00AF5C",    # Simple Icons brand colour
    "medal": "#CFFF53",       # Medal's installer splash colour
}
SIZES = (22, 33, 44)  # glyph size at 100% / 150% / 200% display scaling


def coloured(svg: str, color: str, size: int) -> bytes:
    svg = re.sub(r'\s(fill|style)="[^"]*"', "", svg)
    svg = svg.replace("<path ", f'<path fill="{color}" ')
    svg = re.sub(r"<svg ", f'<svg width="{size}" height="{size}" ', svg, count=1)
    return svg.encode()


def main() -> None:
    out_dir = ROOT / "assets" / "apps"
    out_dir.mkdir(parents=True, exist_ok=True)
    for key, color in BRANDS.items():
        svg = (ROOT / "assets" / "brands" / f"{key}.svg").read_text()
        for size in SIZES:
            doc = pymupdf.open(stream=coloured(svg, color, size), filetype="svg")
            pix = doc[0].get_pixmap(alpha=True)
            assert (pix.width, pix.height) == (size, size), (key, size, pix.width, pix.height)
            pix.save(out_dir / f"{key}-{size}.png")
    print(f"wrote {len(BRANDS) * len(SIZES)} icons to {out_dir}")


if __name__ == "__main__":
    main()
