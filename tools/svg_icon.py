"""A game's own icon for its release: a drawing of ours, never the title's picture.

    python svg_icon.py <icon.svg> <icon.ico>

release.py gives config/icon.ico to "<title>.exe", in place of setup.ico. Run this
after changing the drawing, and commit both. Needs: pip install pillow resvg-py
"""

import io
import sys

import resvg_py
from PIL import Image

SIZES = (256, 128, 96, 64, 48, 40, 32, 24, 20, 16)


def draw(text, width, height):
    return Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_string=text, width=width, height=height))))


def bitmap(text, width, height):
    """config/banner.svg as release.py compiles it in: a .bmp's bytes."""
    out = io.BytesIO()
    draw(text, width, height).convert("RGB").save(out, "BMP")
    return out.getvalue()


def main():
    svg, ico = sys.argv[1:]
    with open(svg, encoding="utf-8") as f:
        text = f.read()
    drawn = [draw(text, n, n).convert("RGBA") for n in SIZES]
    drawn[0].save(ico, sizes=[(n, n) for n in SIZES], append_images=drawn[1:])


if __name__ == "__main__":
    main()
