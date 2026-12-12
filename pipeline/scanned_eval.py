"""Measure scanned-text extraction against the synthetic pages (character error rate, confidence, time).

    python -m pipeline.scanned_fixtures --out pipeline/work/scanned-fixtures
    python -m pipeline.scanned_eval pipeline/work/scanned-fixtures --engines tesseract,paddle --ext png

Prints one JSON line per page. Only synthetic, fictional text is involved, so printing is safe.
For real pages, hand-check a transcription and use `scanned_text.cer` the same way; never print
or commit real page text.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pipeline import scanned_text as st


def evaluate(directory: Path, engines: list[str], ext: str) -> list[dict]:
    truth = json.loads((directory / "truth.json").read_text("utf-8"))
    rows = []
    for key, expected in truth.items():
        path = directory / ("text-layer.pdf" if key == "text-layer" else f"{key}.{ext}")
        started = time.perf_counter()
        page = st.extract_file(path, engines)[0]
        rows.append({
            "page": key, "layout": expected["layout"], "method": page.method,
            "cer": round(st.cer(expected["text"], page.body), 4),
            "confidence": page.confidence, "agreement": page.agreement,
            "uncertain_spans": len(page.uncertain_spans), "state": page.state, "flags": page.flags,
            "set_aside": [item["role"] for item in page.set_aside],
            "seconds": round(time.perf_counter() - started, 1),
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--engines", default="tesseract,paddle")
    cli.add_argument("--ext", default="png", choices=["png", "jpg", "scan.pdf"])
    args = cli.parse_args(argv)
    for row in evaluate(args.directory, args.engines.split(","), args.ext):
        print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
