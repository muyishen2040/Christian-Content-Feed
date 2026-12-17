"""OCR worker: render PDF pages and run PaddleOCR (Traditional Chinese), one PDF per process.

    python -m pipeline.canaan_pdf.ocr_paddle article.pdf out.json --pages 1,2 --dpi 200

Needs `pdftoppm` (poppler-utils) and `paddleocr` with its paddle runtime; neither is in
pipeline/requirements.txt because the main pipeline and its tests do not need them. The models are
the PP-OCRv5 mobile detection and recognition models used in the MUY-49 prototype. Writes
{"engine": ..., "pages": {"1": {"text": ..., "confidence": ...}}}. Prints nothing from the text.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def render(pdf: Path, page: int, dpi: int, out_dir: Path) -> Path:
    prefix = out_dir / f"p{page}"
    subprocess.run(["pdftoppm", "-r", str(dpi), "-f", str(page), "-l", str(page), "-png", "-singlefile",  # noqa: S603,S607
                    str(pdf), str(prefix)], check=True, capture_output=True)
    return prefix.with_suffix(".png")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", required=True, help="comma-separated 1-based page numbers")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args(argv)

    import paddleocr  # imported here so the main pipeline never needs it
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        text_detection_model_name="PP-OCRv5_mobile_det",
        text_recognition_model_name="PP-OCRv5_mobile_rec",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    pages: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for n in [int(x) for x in args.pages.split(",") if x.strip()]:
            image = render(args.pdf, n, args.dpi, Path(tmp))
            lines: list[str] = []
            scores: list[float] = []
            for res in ocr.predict(str(image)):
                lines.extend(res["rec_texts"])
                scores.extend(float(s) for s in res["rec_scores"])
            pages[str(n)] = {"text": "\n".join(lines),
                             "confidence": round(sum(scores) / len(scores), 4) if scores else None}
    args.out.write_text(json.dumps({"engine": f"paddleocr {paddleocr.__version__} PP-OCRv5_mobile",
                                    "pages": pages}, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
