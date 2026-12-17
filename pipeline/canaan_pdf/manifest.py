"""Stage 1: pick articles from the 靈友 catalog and record where each should start and end.

The catalog gives each article's issue, date, title, start page and PDF link. The end page is not
listed, so it is estimated as the page before the next article in the same issue. That estimate is
only a hint for the boundary checks in `segment`; it is never trusted on its own.
"""

from __future__ import annotations

import re
from pathlib import Path

from pipeline.importers import canaan_magazine as catalog
from pipeline.importers.common import classify

_PAGE_RANGE = re.compile(r"(\d+)\s*(?:[-~～－—至]\s*(\d+))?")


def parse_pages(page: str) -> tuple[int | None, int | None]:
    """'19' -> (19, None); '19-20' -> (19, 20). Anything without a number -> (None, None)."""
    m = _PAGE_RANGE.search(page or "")
    if not m:
        return None, None
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else None
    return start, (end if end is not None and end >= start else None)


def dropbox_direct(url: str | None) -> str | None:
    """A Dropbox share link serves an HTML viewer; dl=1 asks for the file itself."""
    if not url:
        return None
    if "dropbox.com" not in url:
        return url
    url = re.sub(r"([?&])dl=0\b", r"\1dl=1", url)
    if "dl=1" not in url:
        url += ("&" if "?" in url else "?") + "dl=1"
    return url


def load_entries(range_dir: Path | None, ranges: list[int]) -> tuple[list[catalog.CatalogEntry], list[dict]]:
    """Catalog entries from saved range pages (offline) or from the site (one request a second)."""
    if range_dir is not None:
        pages, failures = {}, []
        for n in ranges:
            p = Path(range_dir) / f"range{n}.html"
            if p.exists():
                pages[n] = p.read_text(encoding="utf-8")
            else:
                failures.append({"range": n, "reason": f"range {n}: {p.name} not found"})
    else:
        pages, failures = catalog.fetch_pages(ranges)
    entries: list[catalog.CatalogEntry] = []
    for n in sorted(pages):
        try:
            entries.extend(catalog.parse_range(n, pages[n]))
        except catalog.CatalogError as exc:
            failures.append({"range": n, "reason": str(exc)})
    return entries, failures


def range_for_issue(issue: int) -> int:
    """Ranges hold 50 issues each: 1-50 -> 1, ..., 301-350 -> 7."""
    return min(7, max(1, (issue - 1) // 50 + 1))


def build_manifest(
    entries: list[catalog.CatalogEntry],
    issues: list[int] | None = None,
    limit: int | None = None,
    include_all: bool = False,
) -> dict:
    """Select articles and estimate each one's page span from its neighbours in the same issue.

    Titles the shared classifier rejects (sermons, announcements, excluded sources) are skipped and
    crisis-adjacent titles are held (listed by id only) unless include_all is set; held articles
    are never downloaded by default. All articles of a selected issue are kept together so overlap
    checks can see each article's neighbours; `limit` caps the number of issues' articles taken in
    catalog order.
    """
    wanted = set(issues or [])
    chosen = [e for e in entries if not wanted or e.issue in wanted]
    seen: set[str] = set()
    unique: list[catalog.CatalogEntry] = []
    for e in chosen:
        key = catalog.external_id(e)
        if key not in seen:
            seen.add(key)
            unique.append(e)

    by_issue: dict[int, list[tuple[int | None, catalog.CatalogEntry]]] = {}
    for e in unique:
        by_issue.setdefault(e.issue, []).append((parse_pages(e.page)[0], e))

    articles: list[dict] = []
    skipped: dict[str, int] = {}
    held: list[str] = []
    for issue in sorted(by_issue):
        rows = sorted(by_issue[issue], key=lambda t: (t[0] is None, t[0] or 0))
        starts = sorted({s for s, _ in rows if s is not None})
        for order, (start, e) in enumerate(rows):
            aid = catalog.external_id(e)
            verdict = classify(e.title)
            if not include_all and verdict.decision == "reject":
                skipped[verdict.reason] = skipped.get(verdict.reason, 0) + 1
                continue
            if not include_all and verdict.decision == "hold":
                held.append(aid)
                continue
            _, listed_end = parse_pages(e.page)
            later = [s for s in starts if start is not None and s > start]
            est_end = listed_end or ((later[0] - 1) if later else None)
            articles.append({
                "article_id": aid,
                "issue": e.issue,
                "date": e.date,
                "page": e.page,
                "start_page": start,
                "expected_end_page": est_end,
                "title": e.title,
                "source_url": e.pdf_url,
                "download_url": dropbox_direct(e.pdf_url),
                "order_in_issue": order,
                "import_hint": catalog.import_hint(e),
            })
        if limit is not None and len(articles) >= limit:
            break
    if limit is not None:
        articles = articles[:limit]
    return {
        "articles": articles,
        "stats": {"articles": len(articles), "skipped_by_title": skipped, "held_for_review": held},
    }


def neighbours(manifest: dict) -> dict[str, dict[str, str | None]]:
    """Previous and next article ids within the same issue, in page order."""
    out: dict[str, dict[str, str | None]] = {}
    by_issue: dict[int, list[dict]] = {}
    for a in manifest["articles"]:
        by_issue.setdefault(a["issue"], []).append(a)
    for rows in by_issue.values():
        rows.sort(key=lambda a: a["order_in_issue"])
        for i, a in enumerate(rows):
            out[a["article_id"]] = {
                "prev": rows[i - 1]["article_id"] if i else None,
                "next": rows[i + 1]["article_id"] if i + 1 < len(rows) else None,
            }
    return out
