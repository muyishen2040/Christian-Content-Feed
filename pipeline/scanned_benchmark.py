"""Score the scanned-text pipeline on the 靈友 benchmark articles (MUY-49).

The benchmark is 13 articles from 6 issue PDFs, with reference texts written from the page images.
The PDFs and reference texts are private and stay out of Git: put them under pipeline/work/ly/
as listed in BENCHMARK below (see docs/scanned-text-extraction.md, "Handoff").

    python -m pipeline.scanned_benchmark                  # local OCR only
    python -m pipeline.scanned_benchmark --tiebreak       # plus Claude on disputed lines (paid)
    python -m pipeline.scanned_benchmark --only fresh     # one set

Output: one line per article (characters, CER, exact) and the totals. No article text is printed
unless --diffs is given, and then only short snippets around each difference.

Scoring folds old forms to the standard Taiwan forms the references use (敎 to 教 and so on), and
leaves the 1976 bylines out, as decided with the task owner on 2026-12-17.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from difflib import SequenceMatcher
from pathlib import Path

try:
    from pipeline import scanned_text as st
except ImportError:  # run from inside pipeline/
    import scanned_text as st

WORK = Path(__file__).resolve().parent / "work" / "ly"
STANDARD = str.maketrans("敎偸値尙爲却册卽眞着衆羣", "教偷值尚為卻冊即真著眾群")

# set: tuning (the method was tuned on these), held (tuned on after its first score), fresh (untuned)
# pages: (issue PDF under pdf/, 0-based page index in that PDF)
BENCHMARK = {
    "311-p25": ("tuning", "311-p25.txt", [("靈友311.pdf", 26)]),
    "311-p26": ("tuning", "311-p26.txt", [("靈友311.pdf", 27)]),
    "307-p4to6": ("tuning", "307-p4to6.txt", [("靈友307.pdf", 5), ("靈友307.pdf", 6), ("靈友307.pdf", 7)]),
    "110-p18": ("tuning", "110-p18.txt", [("靈友110.pdf", 19)]),
    "110-p24": ("tuning", "110-p24.txt", [("靈友110.pdf", 27)]),
    "311-p27": ("held", "311-p27.txt", [("靈友311.pdf", 28)]),
    "311-p29": ("held", "311-p29.txt", [("靈友311.pdf", 30)]),
    "307-p10": ("held", "307-p10.txt", [("靈友307.pdf", 11)]),
    "307-p18to19": ("held", "307-p18to19.txt", [("靈友307.pdf", 19), ("靈友307.pdf", 20)]),
    "110-p25": ("held", "110-p25.txt", [("靈友110.pdf", 28)]),
    "103-p14to15": ("fresh", "103-p14to15.txt", [("靈友103-14.pdf", 0), ("靈友103-14.pdf", 1)]),
    "150-p10to11": ("fresh", "150-p10to11.txt", [("靈友150-10.pdf", 0), ("靈友150-10.pdf", 1)]),
    "319-p8to10": ("fresh", "319-p8to10.txt", [("靈友319-8.pdf", 0), ("靈友319-8.pdf", 1), ("靈友319-8.pdf", 2)]),
}


def page_image(pdf: str, index: int, out: Path) -> Path:
    """The scan embedded in one PDF page, as saved by the magazine (no re-rendering)."""
    import pymupdf

    target = out / f"{Path(pdf).stem}-{index}.jpg"
    if not target.exists():
        doc = pymupdf.open(WORK / "pdf" / pdf)
        raw = doc.extract_image(doc[index].get_images(full=True)[0][0])
        target.write_bytes(raw["image"])
    return target


def reference(name: str, truth_file: str) -> str:
    raw = (WORK / "truth" / "standard" / truth_file).read_text("utf-8").split("\n\n")
    if name.startswith("110"):
        raw = raw[:1] + raw[2:]  # 1976 bylines are printed between dots and are left out
    return st.comparable("\n\n".join(raw))


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--only", choices=["tuning", "held", "fresh"])
    cli.add_argument("--tiebreak", action="store_true", help="send disputed lines to Claude (paid API)")
    cli.add_argument("--diffs", action="store_true", help="print short snippets around each difference")
    args = cli.parse_args(argv)
    os.environ.setdefault("TESSDATA_PREFIX_BEST", "/opt/tessbest")
    tiebreaker = None
    if args.tiebreak:
        try:
            from pipeline.tiebreak import ClaudeTiebreaker
        except ImportError:
            from tiebreak import ClaudeTiebreaker
        tiebreaker = ClaudeTiebreaker()
    total_chars = total_errors = exact = count = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, (group, truth_file, pages) in BENCHMARK.items():
            if args.only and group != args.only:
                continue
            truth = reference(name, truth_file)
            bodies = []
            for pdf, index in pages:
                prepared = st._prepare_image(page_image(pdf, index, tmp), tmp)
                bodies.append(st.extract_page(prepared, None, name, index, ["ppocr6", "tesseract"], tiebreaker).body)
            got = st.comparable("".join(bodies)).translate(STANDARD)
            rate = st.cer(truth, got)
            count += 1
            exact += got == truth
            total_chars += len(truth)
            total_errors += round(rate * len(truth))
            print(f"{name:12} {group:6} {len(truth):5} chars  CER {rate:6.2%}  {'exact' if got == truth else ''}")
            if args.diffs:
                for op, i1, i2, j1, j2 in SequenceMatcher(None, truth, got, autojunk=False).get_opcodes():
                    if op != "equal":
                        print(f"    {truth[i1:i2][:12]!r} -> {got[j1:j2][:12]!r}")
    print(f"total: {exact}/{count} exact, CER {total_errors / max(1, total_chars):.2%} over {total_chars} chars")
    if tiebreaker is not None:
        print(json.dumps({"tiebreak": tiebreaker.stats}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
