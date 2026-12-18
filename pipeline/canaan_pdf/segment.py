"""Stage 4: article boundaries, overlaps, captions, page numbers, sections and quality flags.

Neighbouring 靈友 PDFs can contain the same page, or the end of the previous article and the start
of the next one (Samuel's issue 301 test: pages 19-20). This stage never merges or silently drops
text across articles. It:

- finds the article's own catalog title in the text; text before it (when substantial) is set
  aside as `leading_text`, flagged, and noted when it contains the previous article's title;
- cuts at the next article's title if it appears after this one's, setting that part aside as
  `trailing_text`;
- compares every page with the neighbouring articles' pages and flags pages that are near-identical;
- sets aside page numbers, running headers and captions (kept, counted and flagged);
- groups the remaining lines into ordered sections under the original headings it can detect, with
  the PDF pages each section came from.

The words of the text are never changed. Line breaks inside a paragraph are joined (Chinese has no
spaces between words); the raw page text stays in the extract checkpoint and in the export.
"""

from __future__ import annotations

import re
import statistics
from difflib import SequenceMatcher
from pathlib import Path

from pipeline.importers.common import _CRISIS, _EXCLUDED_DOCTRINE  # same patterns as the importers

from .checkpoint import Store, sha256_json
from .extract import readable_chars

SEGMENTER_VERSION = "segment/0.2"
LEADING_TEXT_MIN = 30      # readable chars before the title that count as another article's text
SHARED_PAGE_JACCARD = 0.5  # page similarity at which two PDFs are said to share a page
PARTIAL_OVERLAP = 0.25     # share of a page also found in a neighbouring PDF that is flagged
LOW_OCR_CONFIDENCE = 0.85
APPROX_TITLE_RATIO = 0.8  # similarity at which an OCR-misread line still counts as the title

_PAGE_NUMBER = re.compile(r"^[\s\-—–·•]*\d{1,3}[\s\-—–·•]*$")
_RUNNING_HEAD = re.compile(r"靈友|灵友|第\s*\d{1,3}\s*期|迦南會|迦南会")
_CAPTION = re.compile(r"^\s*(?:[（(]?圖[一二三四五六七八九十\d]*[）)]?|▲|△|▼|▽|※圖|攝影|照片|相片)")
_SENTENCE_END = "。！？!?」』…）)"
_NO_HEADING_END = "。！？!?；;，,、：:」』…"
_KEEP = re.compile(r"[\u3400-\u9fff\uf900-\ufaffA-Za-z0-9]")


def norm(text: str) -> str:
    """Readable characters only, lower-cased. For matching, never for display."""
    return "".join(_KEEP.findall(text or "")).lower()


def shingles(text: str, k: int = 6) -> set[str]:
    t = norm(text)
    return {t[i:i + k] for i in range(max(0, len(t) - k + 1))}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def page_lines(pages: list[dict]) -> list[dict]:
    """Non-empty lines with their PDF page, classified as text, furniture or caption."""
    raw = [(p["pdf_page"], ln.strip()) for p in pages for ln in (p.get("text") or "").splitlines() if ln.strip()]
    short_counts: dict[str, set[int]] = {}
    for page, ln in raw:
        if len(ln) <= 20:
            short_counts.setdefault(norm(ln), set()).add(page)
    out = []
    for page, ln in raw:
        if _PAGE_NUMBER.match(ln) or (len(ln) <= 20 and _RUNNING_HEAD.search(ln)) or \
                (len(ln) <= 20 and norm(ln) and len(short_counts.get(norm(ln), ())) >= 2):
            kind = "furniture"
        elif _CAPTION.match(ln) and len(ln) <= 60:
            kind = "caption"
        else:
            kind = "text"
        out.append({"page": page, "text": ln, "kind": kind})
    return out


def find_title_match(lines: list[dict], title: str, start: int = 0) -> tuple[int | None, str]:
    """(index, kind) of the first text line from `start` where the title begins. kind is "exact",
    "approximate" or "". Exact matching allows the title to wrap over two lines and falls back to
    the longest part of the title of 4+ characters. When that fails, a line (or a line and the next)
    whose whole text is at least APPROX_TITLE_RATIO similar to the title counts, because OCR often
    misreads one or two characters of a title (祢 read as 称)."""
    target = norm(title)
    candidates = [target] if target else []
    parts = sorted((norm(p) for p in re.split(r"[\s\-—–:：、，,／/|｜（）()「」『』]+", title or "")), key=len, reverse=True)
    if parts and len(parts[0]) >= 4 and parts[0] != target:
        candidates.append(parts[0])
    for cand in candidates:
        for i in range(start, len(lines)):
            if lines[i]["kind"] != "text":
                continue
            window = norm(lines[i]["text"]) + (norm(lines[i + 1]["text"]) if i + 1 < len(lines) else "")
            if cand and cand in window and cand[:2] in norm(lines[i]["text"]):
                return i, "exact"
    if len(target) >= 3:
        for i in range(start, len(lines)):
            if lines[i]["kind"] != "text":
                continue
            one = norm(lines[i]["text"])
            two = one + (norm(lines[i + 1]["text"]) if i + 1 < len(lines) and lines[i + 1]["kind"] == "text" else "")
            for window in (one, two):
                if 0.7 * len(target) <= len(window) <= 1.3 * len(target) and \
                        SequenceMatcher(None, target, window).ratio() >= APPROX_TITLE_RATIO:
                    return i, "approximate"
    return None, ""


def find_title(lines: list[dict], title: str, start: int = 0) -> int | None:
    return find_title_match(lines, title, start)[0]


def is_heading(line: str, next_line: str | None) -> bool:
    n = readable_chars(line)
    return (2 <= n <= 16 and line[-1] not in _NO_HEADING_END and next_line is not None
            and readable_chars(next_line) >= 15)


def join_lines(lines: list[str]) -> str:
    """Join wrapped lines into paragraphs without changing any character of the text."""
    if not lines:
        return ""
    typical = statistics.median(len(x) for x in lines)
    out = lines[0]
    for prev, cur in zip(lines, lines[1:]):
        if prev[-1] in _SENTENCE_END and len(prev) < 0.8 * typical:
            out += "\n" + cur
        elif prev[-1].isascii() and prev[-1].isalnum() and cur[0].isascii() and cur[0].isalnum():
            out += " " + cur
        else:
            out += cur
    return out


def sections_from(lines: list[dict]) -> list[dict]:
    """Group lines under detected headings. A heading is short, has no closing punctuation, is
    followed by a long line, and comes after the end of a sentence (or at the start), so a short
    wrapped line in the middle of a paragraph is not mistaken for one."""
    sections: list[dict] = []
    current = {"heading": "", "lines": [], "pages": []}
    typical = statistics.median(len(x["text"]) for x in lines) if lines else 0
    for i, ln in enumerate(lines):
        nxt = lines[i + 1]["text"] if i + 1 < len(lines) else None
        prev_ends = i == 0 or lines[i - 1]["text"][-1] in _SENTENCE_END
        short = len(ln["text"]) <= max(4, 0.7 * typical)
        if is_heading(ln["text"], nxt) and prev_ends and short:
            if current["lines"] or current["heading"]:
                sections.append(current)
            current = {"heading": ln["text"], "lines": [], "pages": [ln["page"]]}
            continue
        current["lines"].append(ln["text"])
        if ln["page"] not in current["pages"]:
            current["pages"].append(ln["page"])
    if current["lines"] or current["heading"]:
        sections.append(current)
    return [{"order": k, "heading": s["heading"], "text": join_lines(s["lines"]), "pdf_pages": s["pages"]}
            for k, s in enumerate(sections, start=1)]


def shared_pages(own: list[dict], other: list[dict], other_id: str) -> list[dict]:
    found = []
    for p in own:
        sp = shingles(p.get("text") or "")
        if readable_chars(p.get("text") or "") < 30:
            continue
        for q in other:
            if readable_chars(q.get("text") or "") < 30:
                continue
            sim = jaccard(sp, shingles(q.get("text") or ""))
            if sim >= SHARED_PAGE_JACCARD:
                found.append({"with": other_id, "page": p["pdf_page"], "their_page": q["pdf_page"],
                              "similarity": round(sim, 2)})
    return found


def segment_article(article: dict, extract: dict, prev: tuple[dict, dict] | None = None,
                    nxt: tuple[dict, dict] | None = None) -> dict:
    """`prev` and `nxt` are (manifest article, extract record) of the neighbours, when known."""
    flags: list[str] = []
    pages = extract.get("pages") or []
    lines = page_lines(pages)
    furniture = [ln for ln in lines if ln["kind"] == "furniture"]
    captions = [{"pdf_page": ln["page"], "text": ln["text"]} for ln in lines if ln["kind"] == "caption"]
    body = [ln for ln in lines if ln["kind"] == "text"]
    if furniture:
        flags.append("page_numbers_or_headers_set_aside")
    if captions:
        flags.append("captions_set_aside")

    overlaps: list[dict] = []
    for side, neighbour in (("previous", prev), ("next", nxt)):
        if neighbour:
            their_pages = neighbour[1].get("pages") or []
            hits = shared_pages(pages, their_pages, neighbour[0]["article_id"])
            if hits:
                overlaps.extend(hits)
                flags.append(f"shares_page_with_{side}_article")
                continue
            # Part of a page repeated in the neighbour's PDF (not a whole shared page).
            theirs = shingles("".join(q.get("text") or "" for q in their_pages))
            for p in pages:
                own = shingles(p.get("text") or "")
                if len(own) >= 25 and len(own & theirs) / len(own) >= PARTIAL_OVERLAP:
                    overlaps.append({"with": neighbour[0]["article_id"], "page": p["pdf_page"], "their_page": None,
                                     "share_of_page": round(len(own & theirs) / len(own), 2)})
                    if f"contains_text_from_{side}_article" not in flags:
                        flags.append(f"contains_text_from_{side}_article")

    leading: list[dict] = []
    trailing: list[dict] = []
    t, title_kind = find_title_match(body, article["title"])
    if title_kind == "approximate":
        flags.append("title_matched_approximately")
    if t is None:
        flags += ["title_not_found", "uncertain_start"]
        t_line = 0
    else:
        before = body[:t]
        if sum(readable_chars(x["text"]) for x in before) >= LEADING_TEXT_MIN:
            leading, body, t = before, body[t:], 0
            flags.append("text_before_title_set_aside")
            if prev and find_title(leading, prev[0]["title"]) is not None:
                flags.append("previous_article_title_in_leading_text")
        t_line = t + 1  # the title line itself is not a section
    if nxt:
        n = find_title(body, nxt[0]["title"], start=t_line)
        if n is not None:
            trailing, body = body[n:], body[:n]
            flags.append("next_article_title_found_text_after_it_set_aside")
        elif any(o["with"] == nxt[0]["article_id"] for o in overlaps):  # shared text but no title to cut at
            flags.append("uncertain_end")
    title_lines: list[dict] = []
    if t is not None and t < len(body) and t_line:
        title_lines.append(body[t])
        target = norm(article["title"])
        wraps = (target not in norm(body[t]["text"]) if title_kind == "exact"
                 else len(norm(body[t]["text"])) < 0.7 * len(target))
        if wraps and t + 1 < len(body) and readable_chars(body[t + 1]["text"]) <= 20:
            title_lines.append(body[t + 1])  # the title wrapped onto a second line
    content = [ln for ln in body if all(ln is not x for x in title_lines)]

    start, end = article.get("start_page"), article.get("expected_end_page")
    if start and end and pages and len(pages) != end - start + 1:
        flags.append("pdf_page_count_differs_from_catalog")
    low = [p["pdf_page"] for p in pages if p.get("method") == "ocr" and p.get("ocr_confidence") is not None
           and p["ocr_confidence"] < LOW_OCR_CONFIDENCE]
    if low:
        flags.append("low_ocr_confidence_pages:" + ",".join(map(str, low)))
    vertical = [p["pdf_page"] for p in pages if p.get("vertical_text")]
    if vertical:
        flags += ["vertical_text_pages:" + ",".join(map(str, vertical)), "uncertain_reading_order"]
    if any(p.get("method") == "none" for p in pages):
        flags.append("pages_without_text")
    text_all = "".join(ln["text"] for ln in content)
    nonspace = len(re.sub(r"\s", "", text_all))
    if nonspace and readable_chars(text_all) / nonspace < 0.6:
        flags.append("possibly_garbled_text")
    if not content:
        flags.append("no_article_text")

    sections = sections_from(content)
    candidate = "\n\n".join((s["heading"] + "\n" if s["heading"] else "") + s["text"] for s in sections)
    held = None
    if _EXCLUDED_DOCTRINE.search(candidate):
        held = "excluded_source_terms"
    elif _CRISIS.search(candidate):
        held = "crisis_adjacent"
    if held:
        flags.append(f"held_for_human_review:{held}")
    return {
        "article_id": article["article_id"],
        "flags": flags,
        "overlaps": overlaps,
        "title_found": t is not None and bool(t_line),
        "leading_text": join_lines([x["text"] for x in leading]),
        "trailing_text": join_lines([x["text"] for x in trailing]),
        "captions": captions,
        "set_aside_furniture_lines": len(furniture),
        "sections": sections,
        "candidate_text": candidate,
        "held": held,
        "segmenter_version": SEGMENTER_VERSION,
    }


def run(manifest: dict, work_dir: Path, force: bool = False) -> dict:
    from .manifest import neighbours

    extracts = Store(work_dir, "extract")
    store = Store(work_dir, "segment")
    by_id = {a["article_id"]: a for a in manifest["articles"]}
    near = neighbours(manifest)
    stats = {"segmented": 0, "reused": 0, "skipped_no_text": 0, "flag_counts": {}, "held_for_review": []}
    for a in manifest["articles"]:
        aid = a["article_id"]
        ex = extracts.load(aid)
        if not ex:
            stats["skipped_no_text"] += 1
            continue
        pair = {}
        for side in ("prev", "next"):
            nid = near.get(aid, {}).get(side)
            nex = extracts.load(nid) if nid else None
            pair[side] = (by_id[nid], nex) if nid and nex else None
        input_sha = sha256_json([SEGMENTER_VERSION, a, ex.get("input_sha"),
                                 [(p[0]["article_id"], p[0]["title"], p[1].get("input_sha")) if p else None
                                  for p in pair.values()]])
        if not force and store.fresh(aid, input_sha):
            stats["reused"] += 1
            rec = store.load(aid)
        else:
            rec = {"input_sha": input_sha, **segment_article(a, ex, pair["prev"], pair["next"])}
            store.save(aid, rec)
            stats["segmented"] += 1
        for f in rec["flags"]:
            key = f.split(":")[0]
            stats["flag_counts"][key] = stats["flag_counts"].get(key, 0) + 1
        if rec.get("held"):
            stats["held_for_review"].append(aid)
    return stats
