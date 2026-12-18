"""OCR worker using RapidOCR (ONNX Runtime), one PDF per process.

    python -m pipeline.canaan_pdf.ocr_rapid article.pdf out.json --pages 1,2 --dpi 200 \\
        [--det-model det.onnx --rec-model rec.onnx]

An alternative to `ocr_paddle` for machines where the Paddle runtime or its model download is not
available. It needs `pdftoppm` and `rapidocr_onnxruntime` (not in pipeline/requirements.txt).
Without --det-model/--rec-model it uses the PP-OCRv3 models bundled with RapidOCR, which are much
weaker on Traditional Chinese; use PP-OCRv5 ONNX models (see docs/canaan-pdf-extraction.md).
The recognition model must carry its character list in its metadata, as the PP-OCRv5 exports do.
Writes the same JSON as `ocr_paddle`. Prints nothing from the text.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from pipeline.canaan_pdf.layout import page_result
from pipeline.canaan_pdf.ocr_paddle import render


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", required=True, help="comma-separated 1-based page numbers")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--det-model", type=Path)
    ap.add_argument("--rec-model", type=Path)
    args = ap.parse_args(argv)

    from rapidocr_onnxruntime import RapidOCR  # imported here so the main pipeline never needs it

    kwargs = {}
    if args.det_model:
        kwargs["det_model_path"] = str(args.det_model)
    if args.rec_model:
        kwargs["rec_model_path"] = str(args.rec_model)
    engine = RapidOCR(**kwargs)
    model = Path(args.rec_model).name if args.rec_model else "bundled PP-OCRv3"
    pages: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for n in [int(x) for x in args.pages.split(",") if x.strip()]:
            result, _ = engine(str(render(args.pdf, n, args.dpi, Path(tmp))))
            items = [([tuple(map(float, pt)) for pt in box], text, float(score))
                     for box, text, score in (result or [])]
            pages[str(n)] = page_result(items)
    args.out.write_text(json.dumps({"engine": f"rapidocr_onnxruntime ({model})", "pages": pages},
                                   ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
