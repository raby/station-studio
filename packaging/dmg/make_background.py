"""Draw the disk image's background (background.png and background@2x.png
beside this file): an arrow from the app onto the Applications folder, and
what to do, for all three apps' disk images (settings.py places the icons
to match). Run by hand when it changes, and commit the pictures:

    python3 packaging/dmg/make_background.py   # needs Pillow and the Inter font
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 600, 400  # the Finder window's content, in points (settings.py)
APP_X, FOLDER_X, ICON_Y, ICON = 150, 450, 180, 128  # icon centres and size, as settings.py has them
PAPER = (250, 247, 242)
INK = (184, 96, 10)  # the apps' accent, as on a light page
WORDS = (90, 86, 80)
FONTS = ["/usr/share/fonts/opentype/inter/Inter-Medium.otf", "/Library/Fonts/Inter-Medium.otf",
         "/System/Library/Fonts/SFNS.ttf"]


def font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    sys.exit("No font found: install Inter (https://rsms.me/inter/)")


def draw(scale: int) -> Image.Image:
    s = scale
    img = Image.new("RGB", (WIDTH * s, HEIGHT * s), PAPER)
    d = ImageDraw.Draw(img)
    # The arrow, between the two icons.
    left, right = APP_X + ICON // 2 + 22, FOLDER_X - ICON // 2 - 22
    y = ICON_Y
    head = 20
    d.line([(left * s, y * s), ((right - head + 2) * s, y * s)], fill=INK, width=8 * s)
    d.ellipse([(left - 4) * s, (y - 4) * s, (left + 4) * s, (y + 4) * s], fill=INK)  # a rounded tail
    d.polygon([((right - head) * s, (y - 14) * s), (right * s, y * s), ((right - head) * s, (y + 14) * s)], fill=INK)
    # What to do.
    big, small = font(17 * s), font(13 * s)
    lines = [("Drag the app onto Applications,", big, WORDS, 300),
             ("then open it from your Applications folder.", small, WORDS, 326)]
    for text, face, colour, top in lines:
        w = d.textlength(text, font=face)
        d.text(((WIDTH * s - w) / 2, top * s), text, font=face, fill=colour)
    return img


def main() -> None:
    draw(1).save(HERE / "background.png", optimize=True)
    big = draw(2)
    big.info["dpi"] = (144, 144)
    big.save(HERE / "background@2x.png", optimize=True, dpi=(144, 144))
    print("wrote", HERE / "background.png", "and", HERE / "background@2x.png")


if __name__ == "__main__":
    main()
