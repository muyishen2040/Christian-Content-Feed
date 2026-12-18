"""Extract testimony text from scanned PDFs and page images (JPG/PNG), verbatim, with review flags.

Built for the 靈友雙月刊 PDFs (MUY-49), whose pages are scans with no usable text layer.

How a page is read
1. PDF text layer first. If the page has one and it passes a quality check, use it: it is exact.
2. Otherwise OCR the scan. The default primary engine is Tesseract `chi_tra` (best of the local
   engines measured); PP-OCR via RapidOCR's ONNX build is the default second engine. When two
   engines run, every place where they disagree is listed as an uncertain span for a reviewer.
   PP-OCRv5 and a Claude vision reader are the intended upgrades (docs/scanned-text-extraction.md).
3. Layout: detect vertical text, split columns, put lines in reading order (left-to-right columns
   for horizontal text, right-to-left columns for vertical text), and set aside running headers,
   footers, page numbers and photo captions. Set-aside lines are kept in the packet, never lost.
4. Score: a character-weighted confidence per page, the share of low-confidence lines, and the
   engine agreement. A page below the thresholds is `needs_review`; crisis words hold the article.

What "verbatim" means here
- `body` is exactly the characters the engine read, in reading order. No spelling or OCR
  correction, no Traditional/Simplified conversion. The only change is layout: line breaks
  inside a paragraph are joined, indentation is removed, and vertical punctuation glyphs
  (﹁﹂︐︒) are mapped to their ordinary forms (「」，。), which are the same characters.
- An OCR misread stays in `body` until a person fixes it against the page image. Corrections
  belong in `processed_body` (a later step), never in `body`.

Output is a JSON packet under pipeline/work/ (never committed). Logs carry counts and flags only.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

VERSION = "scanned-extraction-v1"
_ROOT = Path(__file__).resolve().parents[1]

# Review thresholds. Tuned on the synthetic pages; recheck them on real 靈友 pages.
PAGE_CONFIDENCE_MIN = 0.90      # character-weighted mean recognizer confidence
LINE_CONFIDENCE_MIN = 0.80      # a line below this is listed for review
LOW_LINE_SHARE_MAX = 0.10       # more than this share of low-confidence lines -> review
AGREEMENT_MIN = 0.97            # 1 - CER between the two engines on the body text
MARGIN_BAND = 0.08              # top/bottom share of the page treated as header/footer band
TEXT_LAYER_MIN_CJK = 20

_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0002ffff]")
_PAGE_NO = re.compile(r"^[\s\-–—·•]*(?:\d{1,4}|[一二三四五六七八九十百〇零]{1,4})[\s\-–—·•]*$")
# ‧劉琴‧ : author name set between dots; an engine may split it into ‧劉 and 琴‧
_BYLINE = re.compile(r"^(?:[·‧•．]\s*\S{2,4}\s*[·‧•．]|[·‧•．]\s*\S{1,3}|\S{1,3}\s*[·‧•．])$")
_CAPTION = re.compile(r"^[\s(（【]*(?:圖|照片|相片|攝|插圖|圖片|Photo)")
_VERTICAL_FORMS = {
    "﹁": "「", "﹂": "」", "﹃": "『", "﹄": "』", "︐": "，", "︒": "。", "︑": "、", "︰": "：",
    "︔": "；", "︕": "！", "︖": "？", "︵": "（", "︶": "）", "︙": "…", "︱": "—",
}


class Refused(ValueError):
    """Safe to print. Never includes page text."""


@dataclass
class Line:
    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in page pixels
    conf: float                             # 0..1; 1.0 for a text layer
    role: str = "body"                      # body | title | header | footer | page_number | caption
    tier: int = -1                          # band of a vertical page the line was read in, if known
    alt: str = ""                           # the other reader's text, when it reads a character differently

    @property
    def w(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def h(self) -> float:
        return self.box[3] - self.box[1]


@dataclass
class PageResult:
    file: str
    page: int
    method: str
    vertical: bool
    columns: int
    body: str
    confidence: float
    low_confidence_lines: list[dict]
    set_aside: list[dict]
    agreement: float | None = None
    uncertain_spans: list[dict] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    state: str = "needs_review"


# ---------------------------------------------------------------------------- text helpers

def cjk_count(text: str) -> int:
    return len(_CJK.findall(text))


def normalize_glyphs(text: str) -> str:
    """Map vertical presentation forms to ordinary punctuation. Nothing else changes."""
    return "".join(_VERTICAL_FORMS.get(ch, ch) for ch in text)


def comparable(text: str) -> str:
    """Form used only for scoring: no whitespace, NFKC width folding."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", normalize_glyphs(text)))


def edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate on the comparable form (whitespace ignored)."""
    ref, hyp = comparable(reference), comparable(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / len(ref)


def disagreements(primary: str, secondary: str, context: int = 6) -> list[dict]:
    """Spans where two engines read the page differently, with a little primary-side context."""
    a, b = comparable(primary), comparable(secondary)
    spans = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        spans.append({
            "at": i1,
            "primary": a[i1:i2],
            "secondary": b[j1:j2],
            "context": a[max(0, i1 - context):i2 + context],
        })
    return spans


def text_layer_usable(text: str) -> bool:
    """A text layer is trusted only if it is clearly real Chinese text, not an empty or bad OCR layer."""
    if cjk_count(text) < TEXT_LAYER_MIN_CJK:
        return False
    visible = [ch for ch in text if not ch.isspace()]
    bad = sum(1 for ch in visible if ch == "�" or unicodedata.category(ch) in {"Co", "Cn", "Cc"})
    return bad / max(1, len(visible)) < 0.01


# ---------------------------------------------------------------------------- layout

def is_vertical(lines: list[Line]) -> bool:
    multi = [ln for ln in lines if len(ln.text.strip()) >= 3]
    if not multi:
        return False
    tall = sum(len(ln.text) for ln in multi if ln.h > 1.5 * ln.w)
    return tall > 0.5 * sum(len(ln.text) for ln in multi)


def _continues_text(line: Line, lines: list[Line], char_size: float) -> bool:
    """A body-sized line right under a body line and starting at the same left edge is the last
    line of the text, not a footer (the last line of 靈友 307 p10 fell in the bottom band)."""
    if not 0.85 * char_size <= line.h <= 1.25 * char_size:
        return False
    return any(other is not line and abs(other.box[0] - line.box[0]) < char_size
               and 0 <= line.box[1] - other.box[3] < 1.5 * char_size
               and 0.85 * char_size <= other.h <= 1.25 * char_size for other in lines)


def classify_margins(lines: list[Line], width: float, height: float, vertical: bool) -> None:
    """Mark running headers, footers, page numbers and captions. Body lines are left alone."""
    if not lines:
        return
    char_size = sorted((ln.w if vertical else ln.h) for ln in lines)[len(lines) // 2]
    top, bottom = height * MARGIN_BAND, height * (1 - MARGIN_BAND)
    for ln in lines:
        text = ln.text.strip()
        cy = (ln.box[1] + ln.box[3]) / 2
        size = ln.w if vertical else ln.h
        if _BYLINE.match(text):
            ln.role = "byline"
        elif _PAGE_NO.match(text) and (cy < top or cy > bottom or len(text) <= 3 and size < char_size * 0.95):
            ln.role = "page_number"
        # A running header or footer is short: a full body line in the margin band stays in the
        # body, and so does a large title at the top (both happened on 靈友 307). Large marks at
        # the bottom stay footers: the 1976 pages print a strip of music there.
        elif (cy < top or cy > bottom) and len(text) > 24 or cy < top and size >= char_size * 1.3:
            continue
        elif cy < top and not vertical:
            ln.role = "header"
        elif cy > bottom and not (not vertical and _continues_text(ln, lines, char_size)):
            ln.role = "footer"
        elif size < char_size * 0.85 and len(text) <= 40 and (_CAPTION.match(text) or "攝" in text):
            ln.role = "caption"


def _columns(lines: list[Line], vertical: bool) -> list[list[Line]]:
    """Group body lines into columns (horizontal text) or keep one block (vertical text)."""
    if vertical:
        return _tiers(lines)
    if len(lines) < 4:
        return [lines]
    width = max(ln.box[2] for ln in lines) - min(ln.box[0] for ln in lines)
    narrow = [ln for ln in lines if ln.w < width * 0.6]
    if len(narrow) < 0.6 * len(lines):
        return [lines]
    # Split at the widest horizontal gap that no narrow line crosses.
    spans = sorted((ln.box[0], ln.box[2]) for ln in narrow)
    best, reach = None, spans[0][1]
    for x0, x1 in spans[1:]:
        if x0 > reach and (best is None or x0 - reach > best[1] - best[0]):
            best = (reach, x0)
        reach = max(reach, x1)
    if best is None:
        return [lines]
    cut = (best[0] + best[1]) / 2
    left = [ln for ln in lines if ln.box[2] <= cut or ln.w >= width * 0.6]
    right = [ln for ln in lines if ln not in left]
    return [left, right] if right else [left]


def _tiers(lines: list[Line]) -> list[list[Line]]:
    """Split vertical text into tiers (bands read top to bottom) at horizontal gaps that no
    column crosses. Old magazines set vertical text in two or three tiers per page."""
    if lines and all(ln.tier >= 0 for ln in lines):
        return [[ln for ln in lines if ln.tier == t] for t in sorted({ln.tier for ln in lines})]
    if len(lines) < 4:
        return [lines]
    size = sorted(ln.w for ln in lines)[len(lines) // 2]
    spans = sorted((ln.box[1], ln.box[3]) for ln in lines)
    reach = spans[0][1]
    cuts = []
    for y0, y1 in spans[1:]:
        if y0 - reach > size * 0.8:
            cuts.append((reach + y0) / 2)
        reach = max(reach, y1)
    bands: list[list[Line]] = [[] for _ in range(len(cuts) + 1)]
    for ln in lines:
        middle = (ln.box[1] + ln.box[3]) / 2
        bands[sum(middle > c for c in cuts)].append(ln)
    return [band for band in bands if band]


def merge_fragments(lines: list[Line], vertical: bool) -> list[Line]:
    """Join pieces of one printed line (or one vertical column) that an engine split apart."""
    if not lines:
        return []
    across = (lambda ln: (ln.box[0] + ln.box[2]) / 2) if vertical else (lambda ln: (ln.box[1] + ln.box[3]) / 2)
    size = sorted((ln.w if vertical else ln.h) for ln in lines)[len(lines) // 2]
    groups: list[list[Line]] = []
    for ln in sorted(lines, key=across, reverse=vertical):
        if groups and abs(across(ln) - across(groups[-1][-1])) < size * 0.5:
            groups[-1].append(ln)
        else:
            groups.append([ln])
    merged = []
    for group in groups:
        group.sort(key=lambda ln: ln.box[1] if vertical else ln.box[0])
        chars = sum(len(ln.text) for ln in group) or 1
        merged.append(Line(
            "".join(ln.text for ln in group),
            (min(ln.box[0] for ln in group), min(ln.box[1] for ln in group),
             max(ln.box[2] for ln in group), max(ln.box[3] for ln in group)),
            sum(ln.conf * len(ln.text) for ln in group) / chars,
            group[0].role,
            group[0].tier,
        ))
    return merged


def _paragraphs(column: list[Line], vertical: bool) -> list[str]:
    column = merge_fragments(column, vertical)
    if not column:
        return []
    if vertical:
        column = sorted(column, key=lambda ln: (-ln.box[2], ln.box[1]))
        start, end = min(ln.box[1] for ln in column), max(ln.box[3] for ln in column)
        size = sorted(ln.w for ln in column)[len(column) // 2]
        lead = lambda ln: ln.box[1] - start  # noqa: E731
        short = lambda ln: end - ln.box[3]   # noqa: E731
    else:
        column = sorted(column, key=lambda ln: (ln.box[1], ln.box[0]))
        start, end = min(ln.box[0] for ln in column), max(ln.box[2] for ln in column)
        size = sorted(ln.h for ln in column)[len(column) // 2]
        lead = lambda ln: ln.box[0] - start  # noqa: E731
        short = lambda ln: end - ln.box[2]   # noqa: E731
    paragraphs, current, previous = [], "", None
    for ln in column:
        text = ln.text.strip().lstrip("　")
        indented = lead(ln) > size * 0.8
        broke = previous is not None and short(previous) > size * 1.5
        if current and (indented or broke):
            paragraphs.append(current)
            current = ""
        current += text
        previous = ln
    if current:
        paragraphs.append(current)
    return paragraphs


def assemble(lines: list[Line], width: float, height: float,
             vertical: bool | None = None) -> tuple[str, bool, int, list[Line]]:
    """Return body text, vertical flag, column count and the set-aside lines."""
    lines = [ln for ln in lines if ln.text.strip()]
    for ln in lines:
        ln.text = normalize_glyphs(ln.text)
    if vertical is None:
        vertical = is_vertical(lines)
    classify_margins(lines, width, height, vertical)
    body = [ln for ln in lines if ln.role == "body"]
    titles = sorted((ln for ln in lines if ln.role == "title"), key=lambda ln: ln.box[1])
    aside = [ln for ln in lines if ln.role not in ("body", "title")]
    columns = [col for col in _columns(body, vertical) if col]
    if not vertical:
        columns.sort(key=lambda col: min(ln.box[0] for ln in col))
    paragraphs = [p for col in columns for p in _paragraphs(col, vertical)]
    if titles:
        paragraphs.insert(0, "".join(ln.text.strip() for ln in titles))
    return "\n\n".join(paragraphs), vertical, len(columns), aside


# ---------------------------------------------------------------------------- merging two readers

GAP = "\ue000"  # a cell the primary reader dropped (see vertical_cells); the shape guess follows it
_PUNCT = set("，。；：、！？「」『』（）〈〉《》…—,.;:!?()")
_HAN = r"[\u3400-\u9fff\uf900-\ufaff]"


def _is_punct(text: str) -> bool:
    return bool(text) and all(ch in _PUNCT for ch in text)


# Old printed forms that Taiwan type used (seen in 靈友 1976) but that conversion tables list as
# Simplified. They are never "corrected".
_OLD_FORMS = set("却册")
_simplified: dict[str, list[str]] = {}


def _simplified_only(ch: str) -> list[str]:
    """Traditional forms of a character that exists only in Simplified Chinese, else []. Uses the
    OpenCC character tables (opencc-python-reimplemented); without them nothing is replaced."""
    if not _simplified:
        try:
            import opencc  # optional dependency
        except ImportError:
            _simplified["-"] = []
            return []
        folder = Path(opencc.__file__).parent / "dictionary"
        st, ts = {}, set()
        for line in (folder / "STCharacters.txt").read_text("utf-8").splitlines():
            key, values = line.split("\t")
            st[key] = values.split()
        for line in (folder / "TSCharacters.txt").read_text("utf-8").splitlines():
            ts.add(line.split("\t")[0])
        for key, values in st.items():
            if len(key) == 1 and key not in values and key not in ts and key not in _OLD_FORMS:
                _simplified[key] = values
    return _simplified.get(ch, [])


def merge_text(primary: str, secondary: str) -> str:
    """Merge two readings of one line or column. PP-OCRv6 (primary) reads characters best; Tesseract
    (secondary) sees punctuation that PP-OCRv6 drops. Each rule was found on the real 靈友 pages:

    - a middle dot that the secondary reader does not also see as a middle dot is this type's comma
    - punctuation only the secondary reader saw is added
    - dots where vertical text has ； or ： take the secondary reader's mark; six or more are an ellipsis
    - a Simplified-only character can't be in a Taiwan print: when the secondary reader has its
      Traditional form, take that
    Everything else keeps the primary reading."""
    primary = primary.replace("・", "·")  # katakana middle dot: the same comma glyph
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, primary, secondary, autojunk=False).get_opcodes():
        a, b = primary[i1:i2], secondary[j1:j2]
        if op == "equal":
            out.append(a)
        elif a.count("…") >= 2 and _is_punct(a.replace(GAP, "")):
            out.append("……")  # a vertical ellipsis spans two cells; the other reader sees dots as : ;
        elif GAP in a and _is_punct(b):
            out.append(_fullwidth(b))  # a dropped cell: the other reader saw which mark it is
        elif "·" in a and "·" not in b:
            # This type's comma, which PP-OCRv6 reads as ·. A real middle dot (馬丁·路德) is read as
            # · by both readers and stays.
            out.append(a.replace("·", "，"))
        elif op == "insert" and _is_punct(b):
            out.append(_fullwidth(b))
        elif a and a.strip(".…") == "" and (len(a) >= 6 or a.count("…") >= 2):
            out.append("……")
        elif a and a.strip(".…") == "" and _is_punct(b):
            out.append(_fullwidth(b))
        elif op == "replace" and len(a) == len(b) and all(y in _simplified_only(x) for x, y in zip(a, b)):
            out.append(b)
        elif (op == "replace" and len(b) == 1 and re.fullmatch(_HAN, b) and len(a) <= 3
              and re.fullmatch(r"[A-Za-z\u2160-\u217f|]+", a)
              and (i1 == 0 or re.fullmatch(_HAN, primary[i1 - 1]))):
            out.append(b)  # a character read as Latin or Roman-numeral look-alikes (皿 as Ⅲ)
        else:
            out.append(a)
    merged = "".join(out).replace(GAP, "")  # unresolved gaps keep the shape guess after them
    # A middle dot ending a line after a character is this type's comma: a name's middle dot
    # does not end a line.
    merged = re.sub(f"(?<={_HAN})·$", "，", merged)
    # A lone Latin o between Chinese characters (or at the end) is a 。 PP-OCRv6 read as a letter.
    return re.sub(f"(?<={_HAN})[oO](?={_HAN}|$)", "。", merged)


def _fullwidth(text: str) -> str:
    return text.translate(str.maketrans(",.;:!?()", "，。；：！？（）"))


def _disputed(primary: str, secondary: str) -> bool:
    """The readers read a Chinese character differently here (punctuation alone doesn't count)."""
    for op, i1, i2, j1, j2 in SequenceMatcher(None, primary, secondary, autojunk=False).get_opcodes():
        if op == "replace" and re.search(_HAN, primary[i1:i2]) and re.search(_HAN, secondary[j1:j2]):
            return True
    return False


def merge_lines(primary: list[Line], secondary: list[Line], vertical: bool) -> None:
    """Pair each primary line (or vertical column) with the secondary lines lying on it and merge
    the two readings in place. Pairing line by line keeps the alignment short and reliable."""
    dot_commas, unpaired = 0, []
    for ln in primary:
        x0, y0, x1, y1 = ln.box
        if vertical:
            match = [o for o in secondary if (o.tier == ln.tier or o.tier < 0 or ln.tier < 0)
                     and x0 <= (o.box[0] + o.box[2]) / 2 <= x1 and o.box[3] > y0 - ln.w and o.box[1] < y1 + ln.w]
            match.sort(key=lambda o: o.box[1])
        else:
            # Overlap, not centre: Tesseract sometimes boxes a line together with photo text
            # beside it, which moves the box centre off the line (靈友 307 p10).
            match = [o for o in secondary
                     if min(y1, o.box[3]) - max(y0, o.box[1]) > 0.6 * min(y1 - y0, o.box[3] - o.box[1])
                     and o.box[2] > x0 - ln.h and o.box[0] < x1 + ln.h]
            match.sort(key=lambda o: o.box[0])
        if match and not _BYLINE.match(ln.text.strip()):
            before = len(re.findall("[·・]", ln.text))
            other = "".join(o.text for o in match)
            ln.text = merge_text(ln.text, other)
            if _disputed(ln.text, other):
                ln.alt = other
            dot_commas += max(0, before - len(re.findall("[·・]", ln.text)))
        elif not vertical:
            unpaired.append(ln)
        if ln.text.strip() in ("o", "O"):
            ln.text = "。"  # a column holding only the closing 。, read as a letter
    if dot_commas >= 2:
        # The page's type prints its comma as a dot. A line the other reader missed (beside a
        # photo on 靈友 307 p10) gets the same reading.
        for ln in unpaired:
            ln.text = re.sub(f"(?<={_HAN})[·・](?={_HAN}|$)", "，", ln.text)


PHOTO_SPREAD = 25  # grey-level spread of the ground right above or below a line inside a photo


def _ground_spread(gray, box) -> tuple[float, float]:
    """Spread of grey levels in thin strips just above and below a line: plain or lightly
    textured paper stays under about 20, a photo is well over."""
    import numpy as np

    x0, y0, x1, y1 = (int(v) for v in box)
    h = y1 - y0
    spreads = []
    for a, b in ((y0 - int(0.3 * h), y0 - 2), (y1 + 2, y1 + int(0.3 * h))):
        a, b = max(0, a), min(gray.height, b)
        strip = np.asarray(gray.crop((x0, a, x1, b)), float) if b > a and x1 > x0 else np.zeros(0)
        spreads.append(float(strip.std()) if strip.size else 0.0)
    return spreads[0], spreads[1]


def _in_paragraph(line: Line, lines: list[Line], body_h: float) -> bool:
    if len(line.text.strip()) < 4:
        return False  # a word or two on a sign, not a line of the text
    for other in lines:
        # Same type size: a caption set one size smaller right under a paragraph (靈友 307 p10)
        # is not part of it.
        if other is line or abs(other.h - line.h) > 0.1 * max(other.h, line.h):
            continue
        overlap = min(other.box[2], line.box[2]) - max(other.box[0], line.box[0])
        if overlap < 0.6 * min(other.w, line.w) or len(other.text.strip()) < 6:
            continue  # lines of one paragraph share most of their width
        gap = max(other.box[1] - line.box[3], line.box[1] - other.box[3])
        if -0.3 * body_h <= gap < 0.8 * body_h:
            return True
    return False


def mark_pictures(lines: list[Line], image: Path) -> None:
    """Set aside text read inside a photo or screenshot (the chat screenshot on 靈友 311 p25).
    Such text is smaller than the body text and sits on grey or coloured ground. Small lines that
    lie in the same area as those (timestamps in the screenshot) go with them."""
    from PIL import Image

    heights = sorted(ln.h for ln in lines)
    if len(heights) < 4:
        return
    body_h = heights[int(len(heights) * 0.75)]
    small = [ln for ln in lines if ln.h < body_h * 0.8 and ln.role == "body"]
    smaller = [ln for ln in lines if ln.h < body_h * 0.95 and ln.role == "body"]
    if not smaller:
        return
    with Image.open(image) as img:
        gray = img.convert("L")
        seeds, screen = [], []
        for ln in smaller:
            crop = gray.crop(tuple(int(v) for v in ln.box))
            hist = crop.histogram()
            if ln in small and sum(hist[71:190]) / max(1, crop.width * crop.height) > 0.22:
                screen.append(ln)
            else:
                above, below = _ground_spread(gray, ln.box)
                # A sign inside a photo has photo above and below it; a caption is smaller type
                # with a photo on one side (靈友 307 p10, p18, p19 and 311 p29).
                # Lines of a paragraph sit close together, so the strips catch the neighbouring
                # lines and a tinted wash behind the text (靈友 319 p8) also varies: a line with
                # body lines right above or below it at the same left edge is text, not a photo.
                if (min(above, below) > PHOTO_SPREAD or (
                        max(above, below) > 30 and ln.h < body_h * 0.9)) and not _in_paragraph(ln, lines, body_h):
                    seeds.append(ln)
    if screen:
        # Small text on grey ground is one screenshot: everything small in its area goes with it.
        x0 = min(ln.box[0] for ln in screen) - body_h
        y0 = min(ln.box[1] for ln in screen) - body_h
        x1 = max(ln.box[2] for ln in screen) + body_h
        y1 = max(ln.box[3] for ln in screen) + body_h
        seeds += [ln for ln in small if ln in screen or (
            x0 <= ln.box[0] and ln.box[2] <= x1 and y0 <= ln.box[1] and ln.box[3] <= y1)]
    if not seeds:
        return
    for seed in seeds:
        seed.role = "picture"
    # Small lines next to picture text (timestamps in a screenshot, a phone number on a sign) go
    # with it.
    grown = True
    while grown:
        grown = False
        for ln in small:
            if ln.role != "picture" and any(
                    s.box[0] - body_h <= ln.box[0] and ln.box[2] <= s.box[2] + body_h
                    and s.box[1] - body_h <= ln.box[1] and ln.box[3] <= s.box[3] + body_h
                    for s in seeds):
                ln.role = "picture"
                seeds.append(ln)
                grown = True


def mark_vertical_extras(lines: list[Line]) -> None:
    """On a vertical page, a horizontal line is a title printed right to left, the old way of
    writing a horizontal line (靈友 110 p25 prints it inside the photo), and a lone short column
    of two to four characters away from the text is the writer's name."""
    widths = sorted(ln.w for ln in lines if ln.h > ln.w)
    if not widths:
        return
    col_w = widths[len(widths) // 2]
    for ln in lines:
        text = ln.text.strip()
        if ln.role == "body" and ln.w > 2 * ln.h and len(text) >= 4:
            ln.text = text[::-1]
            ln.role = "title"
    for ln in lines:
        name = re.sub(r"[^\u3400-\u9fff]", "", ln.text)
        if ln.role != "body" or not 2 <= len(name) <= 4 or len(ln.text.strip()) > len(name) + 2:
            continue
        near = [o for o in lines if o is not ln and o.role == "body" and o.h > o.w
                and abs((o.box[0] + o.box[2]) / 2 - (ln.box[0] + ln.box[2]) / 2) < 2.5 * col_w
                and o.box[1] < ln.box[3] + col_w and o.box[3] > ln.box[1] - col_w]
        if not near:
            ln.text = name
            ln.role = "byline"


def mark_decoration(lines: list[Line], image: Path) -> None:
    """A tier crossed by several ruled lines (the music staff printed under every 1976 page) is
    decoration, not text."""
    from PIL import Image

    with Image.open(image) as img:
        gray = img.convert("L")
        width = gray.width
        data = gray.tobytes()
    for tier in {ln.tier for ln in lines if ln.tier >= 0}:
        group = [ln for ln in lines if ln.tier == tier]
        y0, y1 = int(min(ln.box[1] for ln in group)), int(max(ln.box[3] for ln in group))
        ruled = sum(1 for y in range(max(0, y0), y1)
                    if sum(1 for v in data[y * width:(y + 1) * width] if v < 128) > width * 0.6)
        if ruled >= 3:
            for ln in group:
                ln.role = "decoration"


# ---------------------------------------------------------------------------- engines

def ocr_rapid(image_path: Path) -> list[Line]:
    """PP-OCR (PaddleOCR models) through RapidOCR's ONNX runtime. No model download needed."""
    from rapidocr_onnxruntime import RapidOCR  # optional dependency

    if "rapid" not in _engine_cache:
        _engine_cache["rapid"] = RapidOCR()
    engine = _engine_cache["rapid"]
    result, _ = engine(str(image_path))
    lines = []
    for box, text, score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        lines.append(Line(text, (min(xs), min(ys), max(xs), max(ys)), float(score)))
    return lines


def ocr_ppocr6(image_path: Path) -> list[Line]:
    """PP-OCRv6 (PaddleOCR's 2026 models) bundled inside the rapidocr 3 wheel: no model download.
    It reads Traditional Chinese and vertical columns, and was the most accurate local engine on
    the real 靈友 pages."""
    from rapidocr import RapidOCR  # optional dependency (rapidocr>=3.10)

    if "ppocr6" not in _engine_cache:
        _engine_cache["ppocr6"] = RapidOCR(params={"Global.log_level": "error"})
    result = _engine_cache["ppocr6"](str(image_path))
    lines = []
    for box, text, score in zip(result.boxes if result.boxes is not None else [],
                                result.txts or (), result.scores or ()):
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        lines.append(Line(text, (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))), float(score)))
    return lines


def ocr_easy(image_path: Path) -> list[Line]:
    """EasyOCR with its Traditional Chinese model (evaluated; drops most CJK punctuation)."""
    import easyocr  # optional dependency

    if "easy" not in _engine_cache:
        _engine_cache["easy"] = easyocr.Reader(["ch_tra", "en"], gpu=False, verbose=False)
    engine = _engine_cache["easy"]
    lines = []
    for box, text, score in engine.readtext(str(image_path), paragraph=False):
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        lines.append(Line(text, (min(xs), min(ys), max(xs), max(ys)), float(score)))
    return lines


def ocr_tesseract(image_path: Path, vertical: bool | None = None) -> list[Line]:
    """Tesseract 5 with chi_tra or chi_tra_vert; orientation from image_is_vertical when not given.
    Vertical pages are cut into tiers first: Tesseract otherwise joins a column of the top tier
    to the column below it and reads the two tiers as one."""
    if vertical is None:
        vertical = image_is_vertical(image_path)
    if not vertical:
        return _tesseract(image_path, False)
    return by_tiers(lambda crop: _tesseract(crop, True), image_path)


def by_tiers(read, image_path: Path) -> list[Line]:
    """Run an engine on each tier of a vertical page and put the lines back in page coordinates."""
    from PIL import Image

    tiers = vertical_tiers(image_path)
    if len(tiers) < 2:
        return read(image_path)
    lines = []
    with Image.open(image_path) as img, tempfile.TemporaryDirectory() as tmp:
        for k, (y0, y1) in enumerate(tiers):
            crop = Path(tmp) / f"tier{k}.png"
            img.crop((0, y0, img.width, y1)).save(crop)
            for ln in read(crop):
                x0, b0, x1, b1 = ln.box
                lines.append(Line(ln.text, (x0, b0 + y0, x1, b1 + y0), ln.conf, tier=k))
    return lines


def vertical_tiers(image_path: Path) -> list[tuple[int, int]]:
    """Top-to-bottom bands of a vertical page, cut at blank rows that run across the page."""
    from PIL import Image

    with Image.open(image_path) as img:
        width, height = img.size
        ink = _ink_rows(img)
    gap = max(4, int(height * 0.012))
    cuts, run = [], 0
    for y, share in enumerate(ink):
        if share <= 0.002:
            run += 1
            continue
        if run >= gap and y - run > 0:
            cuts.append(y - run // 2)
        run = 0
    edges = [0, *cuts, height]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a > gap]


def _ink_rows(img) -> list[float]:
    """Share of inked pixels in each row, with the same page-relative threshold as image_is_vertical."""
    gray = img.convert("L")
    hist, total, seen = gray.histogram(), gray.width * gray.height, 0
    dark = paper = None
    for level, count in enumerate(hist):
        seen += count
        if dark is None and seen >= total * 0.005:
            dark = level
        if paper is None and seen >= total * 0.5:
            paper = level
    cut = paper - 0.4 * (paper - dark)
    data, width = gray.tobytes(), gray.width
    return [sum(1 for v in data[y * width:(y + 1) * width] if v < cut) / width for y in range(gray.height)]


def image_is_vertical(image_path: Path) -> bool:
    """Orientation from the page itself: horizontal text leaves blank rows between lines,
    vertical text leaves blank columns. (Choosing by OCR confidence failed on the test pages.)"""
    from PIL import Image, ImageFilter

    with Image.open(image_path) as img:
        img = img.convert("L").filter(ImageFilter.MedianFilter(3))
        img.thumbnail((1200, 1200))
        width, height = img.size
        px = img.load()
        # Threshold relative to this page: paper colour and stroke darkness vary between scans.
        hist, total, seen = img.histogram(), width * height, 0
        dark = paper = None
        for level, count in enumerate(hist):
            seen += count
            if dark is None and seen >= total * 0.005:
                dark = level
            if paper is None and seen >= total * 0.5:
                paper = level
        cut = paper - 0.4 * (paper - dark)
        ink = [[px[x, y] < cut for x in range(width)] for y in range(height)]
    # Ignore the outer margin band, where running headers and page numbers sit. A row or column
    # counts as inked only above a small ink share, so scanner speckle does not fill the gaps.
    y0, y1 = int(height * MARGIN_BAND), int(height * (1 - MARGIN_BAND))
    row_ink = [sum(ink[y]) / width for y in range(y0, y1)]
    rows = [v > 0.004 for v in row_ink]
    if not any(rows):
        return False
    top = y0 + rows.index(True)
    bottom = y1 - rows[::-1].index(True)
    span = max(1, bottom - top)
    col_ink = [sum(ink[y][x] for y in range(top, bottom)) / span for x in range(width)]
    cols = [v > 0.004 for v in col_ink]
    if not any(cols):
        return False
    left, right = cols.index(True), width - cols[::-1].index(True)
    # Vote band by band: a strip of music, a photo or a caption in one part of the page
    # must not outvote the text everywhere else (the 1976 靈友 pages have a music staff
    # along the bottom of every page).
    votes = 0
    bands = max(1, min(6, span // 40))
    for k in range(bands):
        b0, b1 = top + span * k // bands, top + span * (k + 1) // bands
        inked_cols = [x for x in range(left, right)
                      if sum(ink[y][x] for y in range(b0, b1)) / max(1, b1 - b0) > 0.004]
        if len(inked_cols) < (right - left) * 0.2:
            continue
        l, r = inked_cols[0], inked_cols[-1] + 1
        blank_rows = sum(sum(ink[y][l:r]) / max(1, r - l) <= 0.004 for y in range(b0, b1)) / max(1, b1 - b0)
        blank_cols = 1 - len(inked_cols) / max(1, r - l)
        votes += 1 if blank_cols > blank_rows else -1
    return votes > 0


def _tesseract(image_path: Path, vertical: bool) -> list[Line]:
    if not shutil.which("tesseract"):
        raise Refused("tesseract is not installed")
    lang = "chi_tra_vert" if vertical else "chi_tra"
    cmd = ["tesseract", str(image_path), "-", "-l", lang, "--psm", "5" if vertical else "3",
           "-c", "tessedit_create_tsv=1"]  # the "tsv" config file may be absent from a custom tessdata dir
    tessdata = os.environ.get("TESSDATA_PREFIX_BEST")
    if tessdata:
        cmd[1:1] = ["--tessdata-dir", tessdata]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    groups: dict[tuple, list[list[str]]] = {}
    for row in out.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) == 12 and cols[0] == "5" and cols[11].strip():
            groups.setdefault(tuple(cols[1:5]), []).append(cols)
    lines = []
    for words in groups.values():
        x0 = min(int(w[6]) for w in words)
        y0 = min(int(w[7]) for w in words)
        x1 = max(int(w[6]) + int(w[8]) for w in words)
        y1 = max(int(w[7]) + int(w[9]) for w in words)
        text = "".join(w[11] for w in words)  # chi_tra words are characters; Tesseract's spaces are not text
        confs = [float(w[10]) for w in words if float(w[10]) >= 0]
        weights = [len(w[11]) for w in words if float(w[10]) >= 0]
        conf = sum(c * n for c, n in zip(confs, weights)) / max(1, sum(weights)) / 100
        lines.append(Line(text, (x0, y0, x1, y1), conf))
    return lines


def text_layer_lines(pdf_page) -> list[Line]:
    """Lines from a PDF page's own text layer, scaled to 300 dpi pixels."""
    scale = 300 / 72
    lines = []
    for block in pdf_page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            x0, y0, x1, y1 = (v * scale for v in line["bbox"])
            lines.append(Line(text, (x0, y0, x1, y1), 1.0))
    return lines


_engine_cache: dict[str, object] = {}
ENGINES = {"ppocr6": ocr_ppocr6, "paddle": ocr_rapid, "tesseract": ocr_tesseract, "easyocr": ocr_easy}


# ---------------------------------------------------------------------------- scoring

def score(lines: list[Line]) -> tuple[float, list[Line]]:
    body = [ln for ln in lines if ln.role == "body"]
    chars = sum(len(ln.text) for ln in body)
    if not chars:
        return 0.0, []
    mean = sum(ln.conf * len(ln.text) for ln in body) / chars
    return mean, [ln for ln in body if ln.conf < LINE_CONFIDENCE_MIN]


def review_state(result: PageResult, n_body_lines: int) -> None:
    from pipeline.importers import common

    flags = result.flags
    if result.method != "text_layer":
        flags.append("ocr")
    if result.confidence < PAGE_CONFIDENCE_MIN:
        flags.append("low_page_confidence")
    if n_body_lines and len(result.low_confidence_lines) / n_body_lines > LOW_LINE_SHARE_MAX:
        flags.append("many_low_confidence_lines")
    elif result.low_confidence_lines:
        flags.append("some_low_confidence_lines")
    if result.agreement is not None and result.agreement < AGREEMENT_MIN:
        flags.append("engines_disagree")
    if result.vertical:
        flags.append("vertical_text")
    if result.columns > 1:
        flags.append("multi_column")
    if any(item["role"] == "caption" for item in result.set_aside):
        flags.append("caption_set_aside")
    if cjk_count(result.body) < 50:
        flags.append("little_text")
    verdict = common.classify("", result.body)
    if verdict.decision != "candidate":
        # Crisis-adjacent or excluded-source text: a person decides, nothing proceeds on its own.
        result.state = "held"
        flags.append(verdict.reason)
    elif {"low_page_confidence", "many_low_confidence_lines", "little_text", "tiebreak_unsure"} & set(flags) or (
            "engines_disagree" in flags and "tiebreak_done" not in flags):
        # Once the tiebreaker has settled every disputed line, the raw disagreement between the
        # two readers no longer holds the page back.
        result.state = "needs_review"
    else:
        # Even a clean page is reviewed by a person before use; "ready" means "no OCR warnings".
        result.state = "ready"


# ---------------------------------------------------------------------------- pipeline

def _render_pages(path: Path, work: Path) -> list[tuple[int, Path, object | None]]:
    """Yield (page number, 300 dpi image path, PyMuPDF page or None) for a PDF or an image."""
    if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".tif", ".tiff"}:
        return [(1, _prepare_image(path, work), None)]
    import fitz  # PyMuPDF, optional dependency

    doc = fitz.open(path)
    pages = []
    for number, page in enumerate(doc, 1):
        image = work / f"{path.stem}-p{number}.png"
        images = page.get_images(full=True)
        if len(images) == 1 and not page.get_text().strip():
            # A scanned page: OCR the embedded scan itself rather than a resampled render.
            raw = doc.extract_image(images[0][0])
            source = work / f"{path.stem}-p{number}-scan.{raw['ext']}"
            source.write_bytes(raw["image"])
            image = _prepare_image(source, work)
        else:
            page.get_pixmap(dpi=300).save(image)
        pages.append((number, image, page))
    return pages


MIN_WIDTH = 2000  # about 250 dpi for an A4 page; smaller scans are upscaled before OCR
SPECKLE_MAX = 0.05  # isolated dark pixels per dark pixel before a median filter runs


def _speckle_share(img) -> float:
    """Share of dark pixels with no dark neighbour: scanner salt-and-pepper noise, not strokes.
    Real 靈友 scans measure 0 to 0.6%; the synthetic noisy page measures 23%."""
    from PIL import ImageChops, ImageFilter

    gray = img.convert("L")
    hist, total, seen = gray.histogram(), gray.width * gray.height, 0
    dark = paper = None
    for level, count in enumerate(hist):
        seen += count
        if dark is None and seen >= total * 0.005:
            dark = level
        if paper is None and seen >= total * 0.5:
            paper = level
    cut = paper - 0.4 * (paper - dark)
    ink = gray.point(lambda v: 255 if v < cut else 0)
    neighbours = ink.filter(ImageFilter.Kernel((3, 3), [1, 1, 1, 1, 0, 1, 1, 1, 1], scale=1))
    alone = ImageChops.multiply(ink, ImageChops.invert(neighbours))
    return alone.histogram()[255] / max(1, ink.histogram()[255])


def _prepare_image(path: Path, work: Path) -> Path:
    """Grayscale, and upscale small scans so CJK strokes are large enough for the recognizer."""
    from PIL import Image, ImageFilter, ImageOps

    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("L")
        if _speckle_share(img) > SPECKLE_MAX:  # measured before upscaling, while specks are single pixels
            img = img.filter(ImageFilter.MedianFilter(3))
        if img.width < MIN_WIDTH:
            # Small scans: Lanczos upscale keeps thin CJK strokes. A median filter on every page
            # erased strokes on the real 120 dpi 靈友 scans, so it now runs only on speckled pages.
            factor = max(3.0, MIN_WIDTH / img.width) if img.width < MIN_WIDTH / 2 else MIN_WIDTH / img.width
            img = img.resize((round(img.width * factor), round(img.height * factor)), Image.LANCZOS)
        img = ImageOps.autocontrast(img, cutoff=(0, 2))  # whiten yellowed paper; never clip ink (it thickens strokes)
        out = work / f"{path.stem}-prepared.png"
        img.save(out)
        return out


def _image_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as img:
        return img.size


def _run(engine: str, image: Path, vertical: bool) -> list[Line]:
    if engine == "tesseract":
        return ocr_tesseract(image, vertical=vertical)
    if engine == "ppocr6" and vertical:
        try:
            from pipeline import vertical_cells
        except ImportError:  # run as a script from pipeline/
            import vertical_cells
        return by_tiers(lambda tier: vertical_cells.read_vertical_tier(tier, Line), image)
    return by_tiers(ENGINES[engine], image) if vertical else ENGINES[engine](image)


def extract_page(image: Path, pdf_page, label: str, number: int, engines: list[str],
                 tiebreaker=None) -> PageResult:
    """tiebreaker: optional callable (image, disputed lines, vertical) -> True if a person is
    needed; see pipeline/tiebreak.py. It may rewrite the text of the lines it is given."""
    width, height = _image_size(image)
    if pdf_page is not None:
        layer = text_layer_lines(pdf_page)
        if text_layer_usable("".join(ln.text for ln in layer)):
            body, vertical, columns, aside = assemble(layer, *(v * 300 / 72 for v in pdf_page.rect[2:]))
            result = PageResult(label, number, "text_layer", vertical, columns, body, 1.0, [],
                                [{"role": ln.role, "text": ln.text} for ln in aside])
            review_state(result, len(layer) - len(aside))
            return result
    vertical = image_is_vertical(image)
    primary = _run(engines[0], image, vertical)
    secondary = _run(engines[1], image, vertical) if len(engines) > 1 else None
    if secondary is not None and engines[0] == "ppocr6":
        merge_lines(primary, secondary, vertical)
    if vertical:
        mark_decoration(primary, image)
        mark_vertical_extras(primary)
    else:
        mark_pictures(primary, image)
    tiebreak_unsure = False
    if tiebreaker is not None:
        lines = [ln for ln in primary if ln.alt and ln.role == "body"]
        tiebreak_unsure = bool(lines) and tiebreaker(image, lines, vertical)
    body, vertical, columns, aside = assemble(primary, width, height, vertical)
    confidence, low = score(primary)
    result = PageResult(
        label, number, f"ocr:{engines[0]}", vertical, columns, body, round(confidence, 4),
        [{"text": ln.text, "conf": round(ln.conf, 3)} for ln in low],
        [{"role": ln.role, "text": ln.text} for ln in aside],
    )
    if secondary is not None:
        other, *_ = assemble(secondary, width, height, vertical)
        result.agreement = round(1 - cer(body, other), 4)
        result.uncertain_spans = disagreements(body, other)
    if tiebreaker is not None:
        result.flags.append("tiebreak_unsure" if tiebreak_unsure else "tiebreak_done")
    review_state(result, sum(1 for ln in primary if ln.role == "body"))
    return result


def extract_file(path: Path, engines: list[str], tiebreaker=None) -> list[PageResult]:
    with tempfile.TemporaryDirectory() as tmp:
        return [extract_page(img, pdf_page, path.name, n, engines, tiebreaker)
                for n, img, pdf_page in _render_pages(path, Path(tmp))]


# ---------------------------------------------------------------------------- files and CLI

def _work_file(path: Path) -> Path:
    path = path.resolve()
    if path.is_relative_to(_ROOT) and not path.is_relative_to(_ROOT / "pipeline" / "work"):
        raise Refused("use pipeline/work or a private location outside the checkout")
    return path


def packet(results: list[PageResult], sources: dict[str, str]) -> dict:
    rows = []
    for r in results:
        row = asdict(r)
        row["source_url"] = sources.get(r.file)
        row["body_sha256"] = hashlib.sha256(r.body.encode("utf-8")).hexdigest()
        rows.append(row)
    return {"method": VERSION, "thresholds": {
        "page_confidence_min": PAGE_CONFIDENCE_MIN, "line_confidence_min": LINE_CONFIDENCE_MIN,
        "low_line_share_max": LOW_LINE_SHARE_MAX, "agreement_min": AGREEMENT_MIN}, "rows": rows}


def preview(data: dict, images: dict[str, str]) -> str:
    """Private side-by-side review page: page image, extracted text, flags and uncertain spans."""
    parts = [
        "<!doctype html><html lang='zh-Hant'><meta charset='utf-8'><title>Scanned text review</title>",
        "<style>body{font:16px system-ui;margin:24px}section{border-top:2px solid #ccc;padding:1rem 0}"
        ".pair{display:grid;grid-template-columns:1fr 1fr;gap:1rem}img{width:100%;border:1px solid #ddd}"
        "pre{white-space:pre-wrap;background:#f6f6f6;padding:1rem;font-size:17px;line-height:1.7}"
        "mark{background:#ffd54f}.flag{display:inline-block;background:#eee;border-radius:4px;"
        "padding:0 6px;margin:2px}.needs_review,.held{color:#b00020;font-weight:bold}</style>",
        f"<h1>Scanned text review</h1><p>{html.escape(data['method'])}</p>",
    ]
    for row in data["rows"]:
        key = f"{row['file']}#{row['page']}"
        flags = "".join(f"<span class='flag'>{html.escape(f)}</span>" for f in row["flags"])
        body = html.escape(row["body"])
        spans = "".join(
            f"<li>{html.escape(s['context'])}: <mark>{html.escape(s['primary']) or '∅'}</mark> / "
            f"{html.escape(s['secondary']) or '∅'}</li>" for s in row["uncertain_spans"][:200])
        low = "".join(f"<li>{html.escape(x['text'])} ({x['conf']})</li>" for x in row["low_confidence_lines"])
        aside = "".join(f"<li>{html.escape(x['role'])}: {html.escape(x['text'])}</li>" for x in row["set_aside"])
        img = f"<img src='{html.escape(images[key])}'>" if key in images else "<p>(no image)</p>"
        parts.append(
            f"<section><h2>{html.escape(key)}</h2><p class='{row['state']}'>{row['state']}</p>"
            f"<p>method {html.escape(row['method'])} · confidence {row['confidence']} · "
            f"agreement {row['agreement']}</p><p>{flags}</p><div class='pair'><div>{img}</div>"
            f"<div><h3>Extracted text (verbatim)</h3><pre>{body}</pre>"
            f"<h3>Engines disagree here</h3><ul>{spans}</ul><h3>Low-confidence lines</h3><ul>{low}</ul>"
            f"<h3>Set aside (not in body)</h3><ul>{aside}</ul></div></div></section>")
    return "\n".join(parts) + "</html>\n"


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("files", nargs="+", type=Path, help="PDF, JPG or PNG files saved locally")
    cli.add_argument("--out", required=True, type=Path, help="packet JSON under pipeline/work/")
    cli.add_argument("--preview", type=Path, help="also write a private HTML review page")
    cli.add_argument("--engines", default="ppocr6,tesseract", help="primary[,secondary]; PP-OCRv6 reads characters best, Tesseract adds the punctuation it drops")
    cli.add_argument("--sources", type=Path, help="JSON map of file name to original source URL")
    cli.add_argument("--tiebreak", action="store_true",
                     help="send only the lines where the two readers disagree to Claude (paid API; "
                          "needs ANTHROPIC_API_KEY or `ant auth login`)")
    args = cli.parse_args(argv)
    try:
        engines = [e for e in args.engines.split(",") if e]
        if not engines or any(e not in ENGINES for e in engines):
            raise Refused(f"engines must be from {sorted(ENGINES)}")
        out = _work_file(args.out)
        if out.exists():
            raise Refused("output already exists")
        sources = json.loads(args.sources.read_text("utf-8")) if args.sources else {}
        tiebreaker = None
        if args.tiebreak:
            try:
                from pipeline.tiebreak import ClaudeTiebreaker
            except ImportError:
                from tiebreak import ClaudeTiebreaker
            tiebreaker = ClaudeTiebreaker()
        results = [r for f in args.files for r in extract_file(f, engines, tiebreaker)]
        if tiebreaker is not None:
            print(json.dumps({"tiebreak": tiebreaker.stats}), file=sys.stderr)
        data = packet(results, sources)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        if args.preview:
            images = {f"{f.name}#1": str(f.resolve()) for f in args.files
                      if f.suffix.lower() in {".jpg", ".jpeg", ".png"}}
            _work_file(args.preview).write_text(preview(data, images), "utf-8")
        print(json.dumps({"pages": [{"file": r.file, "page": r.page, "state": r.state,
                                     "confidence": r.confidence, "agreement": r.agreement,
                                     "flags": r.flags} for r in results]}, ensure_ascii=True))
        return int(any(r.state != "ready" for r in results))
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("REFUSED: cannot read a file or run an OCR engine", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
