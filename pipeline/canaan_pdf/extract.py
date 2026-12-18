"""Stage 3: text per PDF page, from the embedded text layer or from OCR.

A page uses its embedded text when that text has enough readable Chinese or alphanumeric
characters. Otherwise it is sent to the OCR backend, if one is configured, and flagged if not.
Embedded text that looks garbled (private-use or replacement characters, common when a PDF has no
Unicode map for its fonts) is also sent to OCR.

OCR workers return text in reading order (see layout.py) and say when a page looks like vertical
text, which is recorded so the segmenter can flag it.

OCR confidence is recorded per page as reported by the engine. It describes the engine's own
certainty, not accuracy, and is used only to flag pages for a closer look.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Protocol

from . import EXTRACTOR_VERSION
from .checkpoint import Store

MIN_READABLE_CHARS = 20
_READABLE = re.compile(r"[\u3400-\u9fff\uf900-\ufaffA-Za-z0-9]")
_GARBLED = re.compile(r"[\ue000-\uf8ff\ufffd]")


class OcrBackend(Protocol):
    name: str

    def ocr_pdf(self, pdf_path: Path, pages: list[int]) -> dict[int, dict]:
        """Return {page_number: {"text": str, "confidence": float | None}} for the 1-based pages."""


def readable_chars(text: str) -> int:
    return len(_READABLE.findall(text or ""))


def looks_garbled(text: str) -> bool:
    bad = len(_GARBLED.findall(text or ""))
    return bad >= 5 and bad > 0.1 * max(1, readable_chars(text))


def embedded_text(pdf_path: Path) -> list[str]:
    """Embedded text of each page, in order. Needs pypdf (see pipeline/requirements.txt)."""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    return [(page.extract_text() or "") for page in reader.pages]


class OcrSubprocess:
    """An OCR worker module in a separate process per PDF, so the model's memory is released after
    each file. See docs/canaan-pdf-extraction.md for setup."""

    name = "ocr-subprocess"
    module = ""

    def __init__(self, python: str = sys.executable, dpi: int = 200, timeout: float = 900.0,
                 extra_args: list[str] | None = None) -> None:
        self.python, self.dpi, self.timeout = python, dpi, timeout
        self.extra_args = list(extra_args or [])
        self.engine_version: str | None = None

    def ocr_pdf(self, pdf_path: Path, pages: list[int]) -> dict[int, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ocr.json"
            cmd = [self.python, "-m", self.module, str(pdf_path), str(out),
                   "--dpi", str(self.dpi), "--pages", ",".join(map(str, pages)), *self.extra_args]
            proc = subprocess.run(cmd, capture_output=True, timeout=self.timeout, check=False)  # noqa: S603
            if proc.returncode != 0 or not out.exists():
                raise RuntimeError(f"ocr process exited {proc.returncode}")
            data = json.loads(out.read_text(encoding="utf-8"))
        self.engine_version = data.get("engine")
        return {int(k): v for k, v in data["pages"].items()}


class PaddleOcrSubprocess(OcrSubprocess):
    """PaddleOCR PP-OCRv5 mobile (`python -m pipeline.canaan_pdf.ocr_paddle`)."""

    name = "paddleocr-subprocess"
    module = "pipeline.canaan_pdf.ocr_paddle"


class RapidOcrSubprocess(OcrSubprocess):
    """RapidOCR on ONNX Runtime (`python -m pipeline.canaan_pdf.ocr_rapid`). Pass PP-OCRv5 ONNX
    models with extra_args ["--det-model", ..., "--rec-model", ...]."""

    name = "rapidocr-subprocess"
    module = "pipeline.canaan_pdf.ocr_rapid"


def extract_pdf(pdf_path: Path, ocr: OcrBackend | None, reader: Callable[[Path], list[str]] = embedded_text) -> dict:
    """Per-page text and method for one PDF. Errors are recorded, never raised."""
    errors: list[str] = []
    try:
        texts = reader(pdf_path)
    except Exception as exc:  # noqa: BLE001 (any parser failure is a recorded error)
        return {"pages": [], "errors": [f"pdf_unreadable: {type(exc).__name__}"]}
    pages = []
    need_ocr: list[int] = []
    for i, text in enumerate(texts, start=1):
        usable = readable_chars(text) >= MIN_READABLE_CHARS and not looks_garbled(text)
        pages.append({"pdf_page": i, "method": "embedded" if usable else "none",
                      "text": text if usable else "", "ocr_confidence": None,
                      "embedded_garbled": bool(text) and looks_garbled(text)})
        if not usable:
            need_ocr.append(i)
    if need_ocr and ocr is not None:
        try:
            results = ocr.ocr_pdf(pdf_path, need_ocr)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"ocr_failed: {type(exc).__name__}")
            results = {}
        for p in pages:
            r = results.get(p["pdf_page"])
            if p["pdf_page"] in need_ocr and r is not None:
                p.update(method="ocr", text=r.get("text") or "", ocr_confidence=r.get("confidence"),
                         ocr_columns=r.get("columns"), vertical_text=bool(r.get("vertical_text")))
                if readable_chars(p["text"]) < MIN_READABLE_CHARS:
                    errors.append(f"page_{p['pdf_page']}_ocr_little_text")
            elif p["pdf_page"] in need_ocr:
                errors.append(f"page_{p['pdf_page']}_ocr_missing")
    elif need_ocr:
        errors.append("pages_need_ocr_but_no_backend:" + ",".join(map(str, need_ocr)))
    return {"pages": pages, "errors": errors}


def run(manifest: dict, work_dir: Path, ocr: OcrBackend | None = None, force: bool = False,
        reader: Callable[[Path], list[str]] = embedded_text) -> dict:
    downloads = Store(work_dir, "download")
    store = Store(work_dir, "extract")
    stats = {"extracted": 0, "reused": 0, "skipped_no_pdf": 0, "with_errors": [], "ocr_pages": 0}
    for a in manifest["articles"]:
        aid = a["article_id"]
        dl = downloads.load(aid)
        if not dl or not dl.get("ok"):
            stats["skipped_no_pdf"] += 1
            continue
        input_sha = f"{dl['sha256']}|{EXTRACTOR_VERSION}|{getattr(ocr, 'name', 'none')}"
        if not force and store.fresh(aid, input_sha):
            stats["reused"] += 1
            continue
        result = extract_pdf(Path(work_dir) / "pdfs" / dl["file"], ocr, reader)
        record = {"article_id": aid, "input_sha": input_sha, "extractor_version": EXTRACTOR_VERSION,
                  "ocr_engine": getattr(ocr, "engine_version", None) or getattr(ocr, "name", None),
                  **result}
        store.save(aid, record)
        stats["extracted"] += 1
        stats["ocr_pages"] += sum(1 for p in result["pages"] if p["method"] == "ocr")
        if result["errors"]:
            stats["with_errors"].append(aid)
    return stats
