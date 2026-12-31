"""A game's pictures for Steam's library, where one that is not from its shop is a plain
rectangle: made from config/icon.svg and the game's name. release.py puts them into the
release, setup-linux.sh into Steam.

    python steam_art.py <icon.svg> <name> <out folder>       (to look at them)
"""
import io
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from svg_icon import draw

FONT = os.path.join(os.environ.get("SystemRoot", "C:/Windows"), "Fonts", "seguisb.ttf")


def backdrop(icon, width, height):
    """The icon's own colours, far out of focus and dark."""
    side = max(width, height) * 5 // 4
    small = icon.resize((64, 64)).convert("RGBA")
    flat = Image.new("RGB", (64, 64), "#141417")
    flat.paste(small, (0, 0), small)
    flat = flat.filter(ImageFilter.GaussianBlur(9)).resize((side, side), Image.BICUBIC)
    left, top = (side - width) // 2, (side - height) // 2
    return Image.blend(flat.crop((left, top, left + width, top + height)), Image.new("RGB", (width, height), "#101013"), .45)


def fitted(name, size, width, height):
    """The name broken into lines, and the largest font up to size that fits it in."""
    words = name.split()
    while True:
        font = ImageFont.truetype(FONT, size)
        text = [words[0]]
        for word in words[1:]:
            if font.getlength(f"{text[-1]} {word}") <= width:
                text[-1] += f" {word}"
            else:
                text.append(word)
        if size < 20 or len(text) * size * 1.35 <= height and all(font.getlength(line) <= width for line in text):
            return "\n".join(text), font
        size -= 2


def pictures(svg, name):
    """{the end of Steam's file name: PNG bytes}"""
    icon = draw(svg, 512, 512).convert("RGBA")
    out = {}

    def keep(end, picture):
        data = io.BytesIO()
        picture.save(data, "PNG", optimize=True)
        out[end] = data.getvalue()

    def beside(picture, side, left):
        """The icon with the name to its right, in the middle of the height."""
        width, height = picture.size
        small = icon.resize((side, side), Image.LANCZOS)
        picture.paste(small, (left, (height - side) // 2), small)
        x = left + side + side // 6
        text, font = fitted(name, side * 2 // 5, width - x - left, side)
        ImageDraw.Draw(picture).multiline_text((x, height // 2), text, "#fff", font, "lm")
        return picture

    cover = backdrop(icon, 600, 900)
    large = icon.resize((400, 400), Image.LANCZOS)
    cover.paste(large, (100, 170), large)
    text, font = fitted(name, 84, 520, 270)
    ImageDraw.Draw(cover).multiline_text((300, 730), text, "#fff", font, "mm", align="center")
    keep("p", cover)
    keep("", beside(backdrop(icon, 920, 430), 260, 70))
    keep("_hero", backdrop(icon, 1920, 620))
    keep("_logo", beside(Image.new("RGBA", (1100, 340)), 320, 10))
    return out


def main():
    svg, name, folder = sys.argv[1:]
    os.makedirs(folder, exist_ok=True)
    with open(svg, encoding="utf-8") as f:
        made = pictures(f.read(), name)
    for end, data in made.items():
        with open(os.path.join(folder, f"library{end}.png"), "wb") as f:
            f.write(data)


if __name__ == "__main__":
    main()
