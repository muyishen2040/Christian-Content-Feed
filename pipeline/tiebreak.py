"""Settle the spots where the two OCR readers disagree, with Claude reading the image (MUY-49).

PP-OCRv6 and Tesseract read every page locally. Where they read a character differently, the
merge rules cannot tell which is right (迫 or 追 differ by one stroke on a 120 dpi scan). Only
those lines go to Claude: a crop of the printed line, both readings, and the request to write
exactly what is printed. Claude can use the sentence to choose between shapes that look alike.

Rules that keep this a tiebreaker and not a rewrite:
- Only lines with a disagreement are sent, never whole pages.
- Claude's line is accepted only when it stays close to the local reading (most characters the
  same). Otherwise the local reading is kept and the page is flagged.
- When Claude says it is not sure, or refuses, or the call fails, the local reading is kept and
  the page is flagged `tiebreak_unsure`, so a person looks at it. Nothing is guessed silently.
- Text is sent to the Anthropic API, which is a paid call. It runs only with --tiebreak and an
  API credential set in the environment (ANTHROPIC_API_KEY, or a profile from `ant auth login`).
  Nothing is logged except counts.
"""

from __future__ import annotations

import base64
import io
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

MODEL = "claude-opus-5-5"
ACCEPT_SIMILARITY = 0.8   # Claude's line must keep at least this share of the local reading
MAX_LINES_PER_CALL = 20   # one request per batch of disputed lines on a page

PROMPT = """You are checking OCR of a scanned Traditional Chinese Christian magazine (Taiwan, 1970s to 2020s).
Each numbered image is one printed line or vertical column. Two OCR programs read it, and they disagree somewhere.

Write exactly what is printed in each image:
- Keep the characters as printed, including old forms such as 爲 眞 裏 着 敎. Do not modernize or convert to Simplified.
- Keep printed typos as printed. Do not correct the author.
- Use full-width Chinese punctuation as printed (，。、；：？！「」……——).
- Where the readings disagree, choose the character that matches the printed shape and makes sense in the sentence.
- Vertical columns read top to bottom.
- If you cannot tell what a character is, set "sure" to false for that line. Do not guess.

Reply with JSON only: a list of objects {"i": <number>, "text": "<the line>", "sure": true or false}."""


def _crop_png(image_path: Path, box, vertical: bool) -> str:
    from PIL import Image

    with Image.open(image_path) as img:
        x0, y0, x1, y1 = box
        size = (x1 - x0) if vertical else (y1 - y0)
        pad = 0.35 * size
        crop = img.convert("L").crop((max(0, int(x0 - pad)), max(0, int(y0 - pad)),
                                      min(img.width, int(x1 + pad)), min(img.height, int(y1 + pad))))
        buf = io.BytesIO()
        crop.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _parse(text: str) -> list[dict]:
    match = re.search(r"\[.*\]", text, re.S)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [it for it in items if isinstance(it, dict) and isinstance(it.get("i"), int)
            and isinstance(it.get("text"), str)]


class ClaudeTiebreaker:
    """Callable used by scanned_text.extract_page. Returns True if the page needs a person."""

    def __init__(self, client=None, model: str = MODEL):
        if client is None:
            import anthropic  # optional dependency, see requirements-ocr.txt

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.stats = {"lines_sent": 0, "accepted": 0, "unsure": 0, "calls": 0}

    def _ask(self, image_path: Path, lines, vertical: bool) -> list[dict] | None:
        content = []
        for n, ln in enumerate(lines, 1):
            content.append({"type": "text", "text": f"Line {n}. Reader A: {ln.text}\nReader B: {ln.alt}"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": _crop_png(image_path, ln.box, vertical)}})
        content.append({"type": "text", "text": PROMPT})
        self.stats["calls"] += 1
        try:
            response = self.client.messages.create(
                model=self.model, max_tokens=4096,
                messages=[{"role": "user", "content": content}],
            )
        except Exception:  # network, credential or API error: keep the local reading, flag the page
            return None
        if getattr(response, "stop_reason", None) == "refusal":
            return None
        text = "".join(getattr(block, "text", "") for block in response.content
                       if getattr(block, "type", "") == "text")
        return _parse(text)

    def __call__(self, image_path: Path, lines, vertical: bool) -> bool:
        needs_person = False
        for start in range(0, len(lines), MAX_LINES_PER_CALL):
            batch = lines[start:start + MAX_LINES_PER_CALL]
            self.stats["lines_sent"] += len(batch)
            answers = self._ask(image_path, batch, vertical)
            if answers is None:
                self.stats["unsure"] += len(batch)
                needs_person = True
                continue
            by_index = {it["i"]: it for it in answers}
            for n, ln in enumerate(batch, 1):
                answer = by_index.get(n)
                text = (answer or {}).get("text", "").strip()
                close = text and SequenceMatcher(None, ln.text, text, autojunk=False).ratio() >= ACCEPT_SIMILARITY
                if answer and answer.get("sure") is True and close:
                    ln.text = text
                    self.stats["accepted"] += 1
                else:
                    self.stats["unsure"] += 1
                    needs_person = True
        return needs_person
