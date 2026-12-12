"""Render the synthetic pages in fixtures/scanned/pages.json as page images and PDFs.

The pages imitate the magazine layouts the scanned-text extractor has to handle: one column,
two columns, vertical right-to-left text, a degraded scan, and a photo caption. Each page has a
running header and a page number that must not end up in the testimony body.

Outputs (to a work directory, never the repo):
  <id>.png            300 dpi page image
  <id>.jpg            the same page as a JPEG (the degraded page is also low resolution)
  <id>.scan.pdf       the image wrapped in a PDF with no text layer (like a scanned magazine)
  text-layer.pdf      one page with a real text layer, for the text-layer path
  truth.json          the expected body text of each page (title + paragraphs)

Needs Pillow and PyMuPDF (`pip install -r pipeline/requirements-ocr.txt`) and a Noto CJK font.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "scanned" / "pages.json"
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
]
DPI = 300
W, H = 2480, 3508  # A4 at 300 dpi
MARGIN = 220

# Punctuation drawn in vertical text uses its vertical presentation form, as print does.
VERTICAL_FORMS = str.maketrans({"「": "﹁", "」": "﹂", "『": "﹃", "』": "﹄", "，": "︐", "。": "︒",
                                "、": "︑", "：": "︰", "；": "︔", "！": "︕", "？": "︖", "（": "︵", "）": "︶"})


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size, index=3 if path.endswith(".ttc") and "Noto" in path else 0)
    raise SystemExit("No CJK font found; install fonts-noto-cjk")


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for char in text:
        if font.getlength(line + char) > width:
            lines.append(line)
            line = char
        else:
            line += char
    if line:
        lines.append(line)
    return lines


def _horizontal(page: dict, columns: int) -> Image.Image:
    img = Image.new("L", (W, H), 255)
    draw = ImageDraw.Draw(img)
    small, body, title = _font(34), _font(46), _font(72)
    if page.get("header"):
        draw.text((MARGIN, 120), page["header"], font=small, fill=90)
        draw.line((MARGIN, 175, W - MARGIN, 175), fill=150, width=2)
    draw.text((MARGIN, 260), page["title"], font=title, fill=0)
    top = 420
    if page.get("caption"):
        draw.rectangle((MARGIN, top, W - MARGIN, top + 700), fill=200)
        draw.text((MARGIN, top + 720), page["caption"], font=small, fill=60)
        top += 840
    gap = 90
    col_w = (W - 2 * MARGIN - gap * (columns - 1)) // columns
    line_h = int(46 * 1.75)
    # Lay lines out first so columns can be balanced, as a magazine would.
    items: list[str | None] = []
    for para in page["paragraphs"]:
        items.extend(_wrap("　　" + para, body, col_w))
        items.append(None)  # paragraph gap
    per_col = -(-len(items) // columns)
    if top + per_col * line_h > H - 300:
        raise SystemExit(f"{page['id']}: text does not fit")
    for n, line in enumerate(items):
        col, row = divmod(n, per_col)
        if line is not None:
            draw.text((MARGIN + col * (col_w + gap), top + row * line_h), line, font=body, fill=0)
    if page.get("footer"):
        draw.text((MARGIN, H - 200), page["footer"], font=small, fill=90)
    draw.text((W - MARGIN - 60, H - 200), page["page_number"], font=small, fill=60)
    return img


def _vertical(page: dict) -> Image.Image:
    img = Image.new("L", (W, H), 255)
    draw = ImageDraw.Draw(img)
    body, title, small = _font(50), _font(70), _font(40)
    step, col_gap = 58, 96
    x = W - MARGIN - 70

    def column(text: str, font, x: int, y0: int, size: int) -> None:
        y = y0
        for char in text.translate(VERTICAL_FORMS):
            draw.text((x, y), char, font=font, fill=0)
            y += size + 8

    column(page["title"], title, x, 300, 70)
    x -= 150
    per_col = (H - 600) // step
    for para in page["paragraphs"]:
        text = "　" + para
        for start in range(0, len(text), per_col):
            column(text[start:start + per_col], body, x, 300, 50)
            x -= col_gap
            if x < MARGIN:
                raise SystemExit(f"{page['id']}: text does not fit")
    draw.text((W // 2, H - 200), page["page_number"], font=small, fill=60)
    return img


def _degrade(img: Image.Image, seed: int) -> Image.Image:
    rng = random.Random(seed)
    img = img.rotate(1.2, resample=Image.BICUBIC, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(1.6))
    img = img.resize((W * 150 // DPI, H * 150 // DPI), Image.BILINEAR)  # 150 dpi scan
    px = img.load()
    for _ in range(img.width * img.height // 25):
        x, y = rng.randrange(img.width), rng.randrange(img.height)
        px[x, y] = max(0, min(255, px[x, y] + rng.randint(-90, 90)))
    # Yellowed paper: lift the white point.
    return img.point(lambda v: int(70 + v * 0.68))


def truth(page: dict) -> str:
    return "\n\n".join([page["title"], *page["paragraphs"]])


def render(out: Path) -> list[str]:
    import fitz  # PyMuPDF

    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(FIXTURE.read_text("utf-8"))
    truths, written = {}, []
    for n, page in enumerate(data["pages"]):
        if page["layout"] == "vertical":
            img = _vertical(page)
        else:
            img = _horizontal(page, 2 if page["layout"] == "two-column" else 1)
        if page.get("degrade"):
            img = _degrade(img, n)
            img.save(out / f"{page['id']}.png", dpi=(150, 150))
            img.save(out / f"{page['id']}.jpg", quality=35, dpi=(150, 150))
        else:
            img.save(out / f"{page['id']}.png", dpi=(DPI, DPI))
            img.save(out / f"{page['id']}.jpg", quality=80, dpi=(DPI, DPI))
        doc = fitz.open()
        pdf_page = doc.new_page(width=595, height=842)
        pdf_page.insert_image(pdf_page.rect, filename=str(out / f"{page['id']}.png"))
        doc.save(out / f"{page['id']}.scan.pdf")
        truths[page["id"]] = {"layout": page["layout"], "degraded": bool(page.get("degrade")), "text": truth(page)}
        written.append(page["id"])

    # A born-digital page: real text layer, so no OCR is needed.
    first = data["pages"][0]
    doc = fitz.open()
    pdf_page = doc.new_page(width=595, height=842)
    font_path = next(p for p in FONT_CANDIDATES if Path(p).exists())
    pdf_page.insert_font(fontname="cjk", fontfile=font_path)
    box = fitz.Rect(60, 60, 535, 800)
    pdf_page.insert_textbox(box, truth(first), fontname="cjk", fontsize=11, lineheight=1.6)
    doc.save(out / "text-layer.pdf")
    truths["text-layer"] = {"layout": "text-layer", "degraded": False, "text": truth(first)}
    (out / "truth.json").write_text(json.dumps(truths, ensure_ascii=False, indent=2), "utf-8")
    return written


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--out", type=Path, default=Path("pipeline/work/scanned-fixtures"))
    args = cli.parse_args(argv)
    print(json.dumps({"rendered": render(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
