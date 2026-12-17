"""Stage 6: private review CSVs.

- `articles.csv`: one row per article with provenance, raw page text, the candidate text, what was
  set aside and why, model suggestions, processing errors, and rights and review status (always
  `pending`; only a person changes them, elsewhere).
- `sections.csv`: one row per section, keyed by article id and section order, with the PDF pages.

Both are UTF-8 with a byte-order mark so spreadsheet apps open the Chinese text correctly. They
hold full article text: keep them under pipeline/work/ (gitignored) or other private storage.
Articles held for human review (crisis-adjacent or excluded-source terms) get their ids, links and
flags but no text columns.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .checkpoint import Store

ARTICLE_COLUMNS = [
    "article_id", "issue", "date", "catalog_page", "pdf_pages", "title", "source_url",
    "import_hint", "extraction_methods", "ocr_engine", "ocr_confidence_mean",
    "boundary_and_quality_flags", "overlaps", "raw_text", "candidate_text", "leading_text_set_aside",
    "trailing_text_set_aside", "captions_set_aside", "section_count",
    "summary_suggestion", "label_suggestions", "testimony_suggestion", "testimony_reason",
    "ocr_correction_suggestions", "rejected_model_corrections", "model", "model_input_truncated",
    "processing_errors", "held_for_review", "rights_status", "review_status",
]
SECTION_COLUMNS = ["article_id", "section_order", "heading", "text", "pdf_pages"]


def _j(value: object) -> str:
    return json.dumps(value, ensure_ascii=False) if value else ""


def raw_text(extract: dict) -> str:
    return "\n".join(f"[PDF第{p['pdf_page']}頁｜{p['method']}]\n{p.get('text') or ''}" for p in extract.get("pages") or [])


def article_row(a: dict, dl: dict | None, ex: dict | None, seg: dict | None, org: dict | None) -> dict:
    errors: list[str] = []
    if dl and not dl.get("ok"):
        errors.append(f"download: {dl.get('error')}")
    if not dl:
        errors.append("download: not_attempted")
    errors += [f"extract: {e}" for e in (ex or {}).get("errors", [])]
    errors += [f"model: {e}" for e in (org or {}).get("errors", [])]
    pages = (ex or {}).get("pages") or []
    confs = [p["ocr_confidence"] for p in pages if p.get("ocr_confidence") is not None]
    held = (seg or {}).get("held")
    text_ok = not held
    row = {
        "article_id": a["article_id"], "issue": a["issue"], "date": a["date"], "catalog_page": a["page"],
        "pdf_pages": len(pages) or "", "title": a["title"], "source_url": a.get("source_url") or "",
        "import_hint": a.get("import_hint", ""),
        "extraction_methods": ",".join(f"{p['pdf_page']}:{p['method']}" for p in pages),
        "ocr_engine": (ex or {}).get("ocr_engine") or "",
        "ocr_confidence_mean": round(sum(confs) / len(confs), 3) if confs else "",
        "boundary_and_quality_flags": "; ".join((seg or {}).get("flags", [])),
        "overlaps": _j((seg or {}).get("overlaps")),
        "raw_text": raw_text(ex) if ex and text_ok else "",
        "candidate_text": (seg or {}).get("candidate_text", "") if text_ok else "",
        "leading_text_set_aside": (seg or {}).get("leading_text", "") if text_ok else "",
        "trailing_text_set_aside": (seg or {}).get("trailing_text", "") if text_ok else "",
        "captions_set_aside": _j((seg or {}).get("captions")) if text_ok else "",
        "section_count": len((seg or {}).get("sections", [])) if seg else "",
        "summary_suggestion": (org or {}).get("summary", ""),
        "label_suggestions": ",".join((org or {}).get("labels", [])),
        "testimony_suggestion": (org or {}).get("testimony", ""),
        "testimony_reason": (org or {}).get("testimony_reason", ""),
        "ocr_correction_suggestions": _j((org or {}).get("corrections")),
        "rejected_model_corrections": _j((org or {}).get("rejected_corrections")),
        "model": (org or {}).get("model") or ("not_run" if seg and not held else ""),
        "model_input_truncated": (org or {}).get("model_input_truncated", ""),
        "processing_errors": "; ".join(errors),
        "held_for_review": held or "",
        "rights_status": "pending",
        "review_status": "pending",
    }
    return row


def run(manifest: dict, work_dir: Path, out_dir: Path) -> dict:
    stores = {s: Store(work_dir, s) for s in ("download", "extract", "segment", "organize")}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    articles_path, sections_path = out_dir / "articles.csv", out_dir / "sections.csv"
    n_sections = 0
    with articles_path.open("w", encoding="utf-8-sig", newline="") as fa, \
            sections_path.open("w", encoding="utf-8-sig", newline="") as fs:
        wa = csv.DictWriter(fa, fieldnames=ARTICLE_COLUMNS)
        ws = csv.DictWriter(fs, fieldnames=SECTION_COLUMNS)
        wa.writeheader()
        ws.writeheader()
        for a in manifest["articles"]:
            aid = a["article_id"]
            recs = {s: st.load(aid) for s, st in stores.items()}
            wa.writerow(article_row(a, recs["download"], recs["extract"], recs["segment"], recs["organize"]))
            seg = recs["segment"]
            if seg and not seg.get("held"):
                for s in seg.get("sections", []):
                    ws.writerow({"article_id": aid, "section_order": s["order"], "heading": s["heading"],
                                 "text": s["text"], "pdf_pages": ",".join(map(str, s["pdf_pages"]))})
                    n_sections += 1
    return {"articles": len(manifest["articles"]), "sections": n_sections,
            "files": [articles_path.name, sections_path.name]}
