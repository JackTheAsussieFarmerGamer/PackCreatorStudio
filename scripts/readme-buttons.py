#!/usr/bin/env python3
"""Draws the download buttons in the README: python3 scripts/readme-buttons.py (needs Pillow)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = str(ROOT / "app/ui/fonts/jersey-10.woff2")
GRASS = ("#3a7f33", "#7cc96a", "#245520")
STONE = ("#565b4f", "#868d7c", "#363a31")
W, H = 560, 136  # shown at half this size, so it stays sharp

BUTTONS = {
    "windows": ("Windows", "Installer", GRASS),
    "linux": ("Linux", "AppImage, runs on most", GRASS),
    "flatpak": ("Bazzite / Steam Deck", "Flatpak", GRASS),
    "macos": ("macOS", "Apple silicon", GRASS),
    "windows-portable": ("Windows portable", "No install needed", STONE),
    "deb": ("Debian / Ubuntu", ".deb package", STONE),
    "rpm": ("Fedora / openSUSE", ".rpm package", STONE),
    "cli-windows": ("Windows", "Command line", STONE),
    "cli-linux": ("Linux", "Command line", STONE),
    "cli-macos": ("macOS", "Command line", STONE),
}

out = ROOT / "docs/images/buttons"
out.mkdir(parents=True, exist_ok=True)
for name, (title, detail, (face, lit, shade)) in BUTTONS.items():
    image = Image.new("RGB", (W, H), "#0a0b08")
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, W - 5, H - 5), fill=face)
    draw.rectangle((4, H - 15, W - 5, H - 5), fill=shade)
    draw.rectangle((W - 9, 4, W - 5, H - 5), fill=shade)
    draw.rectangle((4, 4, W - 9, 8), fill=lit)
    draw.rectangle((4, 4, 8, H - 15), fill=lit)
    # A download arrow made of 8 pixel blocks.
    for x, y in [(2, 0), (2, 1), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (1, 3), (2, 3), (3, 3), (2, 4), (0, 6), (1, 6), (2, 6), (3, 6), (4, 6)]:
        draw.rectangle((36 + x * 10, 28 + y * 10, 45 + x * 10, 37 + y * 10), fill="white")
    draw.text((112, 58), title, font=ImageFont.truetype(FONT, 56), fill="white", anchor="ls")
    draw.text((112, 102), detail, font=ImageFont.truetype(FONT, 38), fill="white", anchor="ls")
    image.quantize(32).save(out / f"{name}.png", optimize=True)
