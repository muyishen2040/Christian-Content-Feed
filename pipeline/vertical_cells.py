"""Vertical text: recover the cells PP-OCRv6 drops.

On the 1976 靈友 pages PP-OCRv6 reads the characters of a vertical column well but drops most
punctuation, and now and then a whole character. Old vertical type sits on a fixed grid, so a
dropped cell shows up as a gap of about one character pitch between two character boxes (or
between the last character and the bottom of the tier). Each gap cell is then:

- a whole character, when it holds enough ink and a recognizer reads it on its own (PP-OCRv6 on
  the glyph cut tight, then Tesseract in single-character mode);
- otherwise a punctuation mark, named by its shape: blobs, holes and strokes.

A gap cell is written as GAP followed by the shape guess. merge_text prefers the other reader's
mark at that place, and drops GAP afterwards, so the shape guess is only the fallback.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

GAP = "\ue000"
_HAN = ("\u4e00", "\u9fff")
_engines: dict = {}


def _engine(kind: str):
    from rapidocr import RapidOCR  # optional dependency (rapidocr>=3.10)

    if kind not in _engines:
        params = {"Global.log_level": "error"}
        if kind == "word":
            params["Global.return_word_box"] = True
        else:  # recognizer only, for one cell
            params.update({"Global.use_det": False, "Global.use_cls": False})
        _engines[kind] = RapidOCR(params=params)
    return _engines[kind]


def _is_han(text: str) -> bool:
    return len(text) == 1 and _HAN[0] <= text <= _HAN[1]


def _ink_share(gray, x0, x1, a, b) -> float:
    import numpy as np
    from PIL import Image

    crop = gray.crop((int(x0), int(a), int(x1), int(b)))
    if crop.width < 1 or crop.height < 1:
        return 0.0
    small = np.asarray(crop.resize((20, 20), Image.BILINEAR), float)
    return float(((255 - small) / 255).mean())


def shape_mark(gray, x0, x1, a, b) -> str:
    """Name a lone vertical punctuation mark by its shape."""
    import numpy as np
    from scipy import ndimage

    cell = np.asarray(gray.crop((int(x0), int(a), int(x1), int(b))), float)
    if cell.size == 0:
        return ""
    ink = ndimage.binary_closing(cell < (cell.max() + cell.min()) / 2, iterations=2)
    labels, count = ndimage.label(ink)
    height, width = ink.shape
    blobs = []
    for i in range(1, count + 1):
        ys, xs = np.nonzero(labels == i)
        if len(ys) < ink.size * 0.004:
            continue
        if ys.max() >= height - 2 and ys.min() > height * 0.6:
            continue  # the next glyph bleeding in at the bottom
        if ys.min() <= 1 and ys.max() < height * 0.4:
            continue  # the previous glyph at the top
        blobs.append((ys.min(), ys.max(), xs.min(), xs.max(), i))
    dots = [bl for bl in blobs if bl[1] - bl[0] < height * 0.2 and bl[3] - bl[2] < width * 0.3]
    if len(dots) >= 3 and len(dots) == len(blobs):
        return "…"
    inner = [bl for bl in blobs if 0.08 * height < (bl[0] + bl[1]) / 2 < 0.8 * height
             and not (bl[1] > 0.85 * height and bl[3] - bl[2] > 0.4 * width)]
    if inner:
        blobs = inner  # what is left near the cell edges belongs to neighbouring glyphs
    if not blobs:
        return ""
    blobs.sort()
    if len(blobs) >= 2:
        low, high = blobs[-1], blobs[0]
        tall = lambda bl: (bl[1] - bl[0]) > (bl[3] - bl[2]) * 1.3
        return "；" if tall(low) and not tall(high) else "："
    y0, y1, x0b, x1b, i = blobs[0]
    h, w = y1 - y0 + 1, x1b - x0b + 1
    if h > 3 * w:
        return "—"  # one stroke of a vertical dash
    if w > width * 0.55:  # a vertical corner bracket
        quarter = max(2, h // 4)
        top = (labels[y0:y0 + quarter] == i).sum()
        bottom = (labels[y1 - quarter + 1:y1 + 1] == i).sum()
        return "「" if top > bottom else "」"
    filled = ndimage.binary_fill_holes(labels == i)
    return "。" if filled.sum() > (labels == i).sum() * 1.25 else "，"


def _snap_glyph(gray, x0, x1, a, b, pitch) -> tuple[float, float]:
    """Rows of the printed glyph nearest rows a..b of a column (character boxes are approximate)."""
    import numpy as np

    lo, hi = int(a - 0.4 * pitch), int(b + 0.4 * pitch)
    rows = (np.asarray(gray.crop((int(x0), lo, int(x1), hi)), float) < 128).mean(1) > 0.01
    runs, start = [], None
    for y, inked in enumerate([*rows, False]):
        if inked and start is None:
            start = y
        elif not inked and start is not None:
            runs.append((start, y))
            start = None
    if not runs:
        return a, b
    middle = (a + b) / 2 - lo
    r0, r1 = min(runs, key=lambda r: abs((r[0] + r[1]) / 2 - middle))
    return lo + r0, lo + r1


def _read_glyph(gray, x0, x1, a, b, pitch) -> str:
    """One dropped character, read on its own: PP-OCRv6 first, Tesseract single-character second."""
    import numpy as np
    from PIL import Image

    y0, y1 = _snap_glyph(gray, x0, x1, a, b, pitch)
    tile = gray.crop((int(x0) - 4, int(y0) - 3, int(x1) + 4, int(y1) + 3))
    padded = Image.new("L", (tile.width + 40, tile.height + 40), 255)
    padded.paste(tile, (20, 20))
    result = _engine("rec")(np.asarray(padded.convert("RGB")))
    text, score = "".join(result.txts or ()), (result.scores or (0,))[0]
    if _is_han(text) and score >= 0.75:
        return text
    if not shutil.which("tesseract"):
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "glyph.png"
        padded.save(path)
        cmd = ["tesseract", str(path), "-", "-l", "chi_tra", "--psm", "10"]
        if os.environ.get("TESSDATA_PREFIX_BEST"):
            cmd[1:1] = ["--tessdata-dir", os.environ["TESSDATA_PREFIX_BEST"]]
        text = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    return text if _is_han(text) else ""


def _fill_span(gray, box, a, b, pitch) -> str:
    """Text for the dropped cells between rows a and b of one column."""
    import numpy as np
    from PIL import Image

    x0, x1 = min(p[0] for p in box), max(p[0] for p in box)
    cells = round((b - a) / pitch)
    out = ""
    for k in range(cells):
        ca, cb = a + (b - a) * k / cells, a + (b - a) * (k + 1) / cells
        ink = _ink_share(gray, x0, x1, ca, cb)
        if ink < 0.01:
            continue  # a blank cell
        char = ""
        if ink > 0.12:
            crop = gray.crop((int(x0) - 3, int(ca), int(x1) + 3, int(cb)))
            padded = Image.new("L", (crop.width + 40, crop.height + 40), 255)
            padded.paste(crop, (20, 20))
            result = _engine("rec")(np.asarray(padded.convert("RGB")))
            text, score = "".join(result.txts or ()), (result.scores or (0,))[0]
            char = text if _is_han(text) and score > 0.95 else _read_glyph(gray, x0, x1, ca, cb, pitch)
        out += char if char else GAP + shape_mark(gray, x0, x1, ca, cb)
    return out


def read_vertical_tier(image_path: Path, line_type):
    """PP-OCRv6 on one tier of a vertical page, with dropped cells filled in. Returns Lines."""
    import numpy as np
    from PIL import Image

    result = _engine("word")(str(image_path))
    columns = list(zip(result.word_results or (), result.boxes if result.boxes is not None else ()))
    if not columns:
        return []
    steps = [wr[i + 1][2][0][1] - wr[i][2][0][1] for wr, _ in columns for i in range(len(wr) - 1)]
    pitch = float(np.percentile(steps, 30)) if steps else 0.0
    bottom = float(np.percentile([max(p[1] for p in box) for _, box in columns], 90))
    dotty = lambda t: bool(t) and set(t) <= set(".…⋯")
    lines = []
    with Image.open(image_path) as img:
        gray = img.convert("L")
        for chars, box in columns:
            text = ""
            for i, (char, _score, quad) in enumerate(chars):
                if dotty(char):
                    neighbours = [chars[j][0] for j in (i - 1, i + 1) if 0 <= j < len(chars)]
                    if any(dotty(n) for n in neighbours):
                        char = "…"  # two or more dot cells in a row: a vertical ellipsis
                    else:  # PP-OCRv6 writes vertical ； and ： as dots: name the mark by its shape
                        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
                        char = GAP + (shape_mark(gray, min(xs), max(xs), min(ys), max(ys)) or char)
                text += char
                if pitch and i + 1 < len(chars):
                    text += _fill_span(gray, quad, quad[2][1], chars[i + 1][2][0][1], pitch)
            if pitch and chars and 0.7 * pitch < bottom - chars[-1][2][2][1] < 2.5 * pitch:
                quad = chars[-1][2]  # one or two cells after the last character of a full column
                text += _fill_span(gray, quad, quad[2][1], bottom, pitch)
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            conf = float(np.mean([c[1] for c in chars])) if chars else 0.0
            lines.append(line_type(text, (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))), conf))
    return lines
