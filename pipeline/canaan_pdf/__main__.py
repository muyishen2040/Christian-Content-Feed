"""Command line for the 靈友 PDF pipeline. See docs/canaan-pdf-extraction.md.

    python -m pipeline.canaan_pdf run --issue 301 --work pipeline/work/canaan_pdf --confirm-private-review
    python -m pipeline.canaan_pdf discover --issue 301 --work ...   # then download, extract, segment,
                                                                    # organize, export one at a time

Every stage reads the work directory's manifest and checkpoints and skips finished articles, so a
stopped run continues where it left off. Output is one JSON line of counts and ids per stage.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import download, export, extract, organize, segment
from .manifest import build_manifest, load_entries, range_for_issue

STAGES = ("discover", "download", "extract", "segment", "organize", "export")


def _manifest(work: Path) -> dict:
    p = work / "manifest.json"
    if not p.exists():
        raise SystemExit(f"no manifest in {work}; run the discover stage first")
    return json.loads(p.read_text(encoding="utf-8"))


def _emit(stage: str, stats: dict) -> None:
    print(json.dumps({"stage": stage, **stats}, ensure_ascii=False), flush=True)


def stage_discover(args: argparse.Namespace) -> None:
    ranges = sorted({range_for_issue(i) for i in args.issue}) if args.issue else list(range(1, 8))
    entries, failures = load_entries(args.catalog_dir, ranges)
    manifest = build_manifest(entries, args.issue, args.limit, args.include_all)
    manifest["stats"]["catalog_failures"] = failures
    args.work.mkdir(parents=True, exist_ok=True)
    (args.work / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    _emit("discover", manifest["stats"])
    if failures:
        raise SystemExit(1)


def build_ocr(args: argparse.Namespace) -> extract.OcrBackend | None:
    if args.ocr == "paddle":
        return extract.PaddleOcrSubprocess(dpi=args.ocr_dpi)
    if args.ocr == "rapid":
        extra: list[str] = []
        if args.ocr_det_model:
            extra += ["--det-model", str(args.ocr_det_model)]
        if args.ocr_rec_model:
            extra += ["--rec-model", str(args.ocr_rec_model)]
        return extract.RapidOcrSubprocess(dpi=args.ocr_dpi, extra_args=extra)
    return None


def run_stage(stage: str, args: argparse.Namespace) -> None:
    if stage == "discover":
        stage_discover(args)
        return
    m = _manifest(args.work)
    if stage == "download":
        _emit(stage, download.run(m, args.work, download.Downloader(delay=args.delay), args.force))
    elif stage == "extract":
        _emit(stage, extract.run(m, args.work, build_ocr(args), args.force))
    elif stage == "segment":
        _emit(stage, segment.run(m, args.work, args.force))
    elif stage == "organize":
        if not args.llm_url:
            _emit(stage, {"skipped": "no --llm-url; model suggestions not run"})
            return
        llm = organize.OpenAICompatible(args.llm_url, args.llm_model, args.llm_key_env)
        _emit(stage, organize.run(m, args.work, llm, args.llm_model, args.max_chars, args.force))
    elif stage == "export":
        _emit(stage, export.run(m, args.work, args.out or args.work / "export"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.canaan_pdf", description=__doc__.splitlines()[0])
    ap.add_argument("stage", choices=(*STAGES, "run"))
    ap.add_argument("--work", type=Path, required=True, help="private work directory (e.g. under pipeline/work/)")
    ap.add_argument("--confirm-private-review", action="store_true",
                    help="required: confirms the output stays private and every row stays pending review")
    ap.add_argument("--issue", type=int, action="append", help="issue number (repeatable)")
    ap.add_argument("--limit", type=int, help="at most this many articles")
    ap.add_argument("--include-all", action="store_true", help="keep titles the first-pass filter rejects or holds")
    ap.add_argument("--catalog-dir", type=Path, help="saved range<N>.html pages instead of fetching the catalog")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    ap.add_argument("--ocr", choices=("none", "paddle", "rapid"), default="none")
    ap.add_argument("--ocr-det-model", type=Path, help="ONNX detection model for --ocr rapid")
    ap.add_argument("--ocr-rec-model", type=Path, help="ONNX recognition model for --ocr rapid")
    ap.add_argument("--ocr-dpi", type=int, default=200)
    ap.add_argument("--llm-url", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8000/v1")
    ap.add_argument("--llm-model", default="local-model", help="model id the server expects; recorded per row")
    ap.add_argument("--llm-key-env", help="name of an environment variable holding the server's key, if any")
    ap.add_argument("--max-chars", type=int, default=6000, help="model input limit; longer text is cut and flagged")
    ap.add_argument("--out", type=Path, help="export directory (default: <work>/export)")
    ap.add_argument("--force", action="store_true", help="rebuild this stage's checkpoints")
    args = ap.parse_args(argv)
    if not args.confirm_private_review:
        ap.error("--confirm-private-review is required: output holds full article text for private review only")
    for stage in (STAGES if args.stage == "run" else (args.stage,)):
        run_stage(stage, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
