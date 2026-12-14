"""Tile images into one small labelled sheet for a quick look. Run with .venv-comfy.

Usage: python scripts/contact_sheet.py <out.jpg> <columns> <thumb width> <image> [<image> ...]
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def main(out, cols, thumb_w, paths):
    thumbs = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        im = im.resize((thumb_w, round(im.height * thumb_w / im.width)), Image.LANCZOS)
        ImageDraw.Draw(im).text((4, 2), Path(p).stem[:18], fill=(255, 255, 0), stroke_width=2, stroke_fill=(0, 0, 0))
        thumbs.append(im)
    rows = (len(thumbs) + cols - 1) // cols
    cell_h = max(t.height for t in thumbs)
    sheet = Image.new("RGB", (cols * thumb_w, rows * cell_h), (20, 20, 20))
    for i, t in enumerate(thumbs):
        sheet.paste(t, ((i % cols) * thumb_w, (i // cols) * cell_h))
    sheet.save(out, quality=82)
    print("%s: %d images, %dx%d" % (out, len(thumbs), sheet.width, sheet.height))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:])
