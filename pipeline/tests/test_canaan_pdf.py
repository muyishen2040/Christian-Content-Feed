"""Tests for the 靈友 PDF pipeline (MUY-49). All text here is synthetic and fictional."""

import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))

from pipeline.canaan_pdf import __main__ as cli  # noqa: E402
from pipeline.canaan_pdf import download, export, extract, organize, segment  # noqa: E402
from pipeline.canaan_pdf.checkpoint import Store  # noqa: E402
from pipeline.canaan_pdf.manifest import build_manifest, dropbox_direct, neighbours, parse_pages  # noqa: E402
from pipeline.importers import canaan_magazine as catalog  # noqa: E402

FIXTURE = Path(__file__).parents[1] / "fixtures" / "canaan_magazine_range_sample.html"

# Fictional articles in fictional issue 900. Paragraph text is invented filler.
A_TITLE = "雨後的小路"
B_TITLE = "燈塔下的守望"
A_P1 = "那年春天我搬到山邊的小鎮，每天走同一條路去上班，心裡常常覺得空空的不知道為什麼而忙碌。"
A_P2 = "後來鄰居邀我去參加週間的聚會，大家一起唱詩分享，我第一次感到被人真心接納與關心的溫暖。"
A_END = "如今再走那條小路，我知道自己不是一個人，路旁的每一棵樹都在提醒我那份恩典一直都在身旁。"
B_P1 = "大學畢業後我在海邊的工廠工作，夜班結束時總會經過一座老燈塔，看著光一圈一圈地轉動著。"
B_P2 = "有一晚同事生病住院，我們輪流去照顧他，在醫院走廊上我學會了為別人安靜禱告與等候的功課。"


def tiny_pdf(page_texts: list[str]) -> bytes:
    """A minimal valid PDF with one ASCII line per page (Helvetica), for the pypdf reader test."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in page_texts:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_id = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def art(aid, title, start, end, order, issue=900):
    return {"article_id": aid, "issue": issue, "date": "2030.1", "page": str(start), "start_page": start,
            "expected_end_page": end, "title": title, "source_url": f"https://example.invalid/{aid}.pdf",
            "download_url": f"https://example.invalid/{aid}.pdf?dl=1", "order_in_issue": order,
            "import_hint": "unlikely"}


def pages(*texts, method="embedded", conf=None):
    return {"pages": [{"pdf_page": i, "method": method, "text": t, "ocr_confidence": conf}
                      for i, t in enumerate(texts, start=1)], "errors": []}


# ---------- manifest ----------

def test_parse_pages_and_dropbox_links():
    assert parse_pages("19") == (19, None)
    assert parse_pages("19-20") == (19, 20)
    assert parse_pages("") == (None, None)
    assert dropbox_direct("https://www.dropbox.com/s/abc/x.pdf?dl=0") == "https://www.dropbox.com/s/abc/x.pdf?dl=1"
    assert dropbox_direct("https://www.dropbox.com/s/abc/x.pdf") == "https://www.dropbox.com/s/abc/x.pdf?dl=1"
    assert dropbox_direct(None) is None


def test_manifest_uses_catalog_ids_and_estimates_end_pages():
    entries = catalog.parse_catalog(FIXTURE.read_text(encoding="utf-8"))
    m = build_manifest(entries, include_all=True)
    ids = [a["article_id"] for a in m["articles"]]
    assert ids == list(dict.fromkeys(ids))  # exact duplicates collapse
    first = m["articles"][0]
    assert first["article_id"] == catalog.external_id(entries[0])
    later = [a["start_page"] for a in m["articles"] if a["issue"] == first["issue"] and a["start_page"] > first["start_page"]]
    if later:
        assert first["expected_end_page"] == min(later) - 1


def test_manifest_skips_rejected_titles_by_default():
    entries = catalog.parse_catalog(FIXTURE.read_text(encoding="utf-8"))
    everything = build_manifest(entries, include_all=True)["stats"]["articles"]
    filtered = build_manifest(entries)
    assert filtered["stats"]["articles"] <= everything
    assert all("title" in a and "author" not in a for a in filtered["articles"])


def test_neighbours_follow_page_order_within_an_issue():
    m = {"articles": [art("b", B_TITLE, 3, None, 1), art("a", A_TITLE, 1, 2, 0), art("z", "x", 1, None, 0, issue=901)]}
    near = neighbours(m)
    assert near["a"] == {"prev": None, "next": "b"} and near["b"] == {"prev": "a", "next": None}
    assert near["z"] == {"prev": None, "next": None}


# ---------- download ----------

PDF = tiny_pdf(["hello"])


class FakeWeb:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url):
        self.calls.append(url)
        r = self.routes.get(url, (404, {}, b""))
        if isinstance(r, Exception):
            raise r
        return r


def test_download_follows_redirect_and_checks_robots_on_each_host():
    web = FakeWeb({
        "https://a.example/robots.txt": (404, {}, b""),
        "https://a.example/f.pdf?dl=1": (302, {"location": "https://b.example/raw.pdf"}, b""),
        "https://b.example/robots.txt": (200, {}, b"User-agent: *\nAllow: /\n"),
        "https://b.example/raw.pdf": (200, {}, PDF),
    })
    dl = download.Downloader(fetch=web, sleep=lambda s: None)
    assert dl.download("https://a.example/f.pdf?dl=1") == PDF
    assert "https://b.example/robots.txt" in web.calls


def test_download_refuses_when_an_ai_crawler_is_blocked():
    web = FakeWeb({"https://a.example/robots.txt": (200, {}, b"User-agent: ClaudeBot\nDisallow: /\n")})
    with pytest.raises(download.RobotsDisallowed):
        download.Downloader(fetch=web, sleep=lambda s: None).download("https://a.example/f.pdf")


def test_download_refuses_http_and_redirects_to_http():
    web = FakeWeb({"https://a.example/robots.txt": (404, {}, b""),
                   "https://a.example/f.pdf": (301, {"location": "http://a.example/f.pdf"}, b"")})
    with pytest.raises(download.FetchError):
        download.Downloader(fetch=web, sleep=lambda s: None).download("https://a.example/f.pdf")


def test_check_pdf_rejects_html_and_truncated_files():
    assert download.check_pdf(PDF) is None
    assert download.check_pdf(b"<html>viewer</html>") == "not_a_pdf"
    assert download.check_pdf(PDF[:-30]) == "incomplete_pdf"


def test_download_run_records_failures_and_reuses_finished_files(tmp_path):
    m = {"articles": [art("ok", A_TITLE, 1, 2, 0), art("html", B_TITLE, 3, None, 1), {**art("nourl", "x", 5, None, 2), "download_url": None}]}
    web = FakeWeb({"https://example.invalid/robots.txt": (404, {}, b""),
                   "https://example.invalid/ok.pdf?dl=1": (200, {}, PDF),
                   "https://example.invalid/html.pdf?dl=1": (200, {}, b"<html></html>")})
    d = download.Downloader(fetch=web, sleep=lambda s: None)
    stats = download.run(m, tmp_path, d)
    assert stats["downloaded"] == 1
    assert {f["article_id"]: f["reason"] for f in stats["failed"]} == {"html": "not_a_pdf", "nourl": "missing_url"}
    again = download.run({"articles": m["articles"][:1]}, tmp_path, d)
    assert again == {"downloaded": 0, "reused": 1, "failed": []}


# ---------- extract ----------

class FakeOcr:
    name = "fake-ocr"
    engine_version = "fake 1.0"

    def __init__(self, conf=0.95, fail=False):
        self.conf, self.fail, self.seen = conf, fail, []

    def ocr_pdf(self, pdf_path, wanted):
        if self.fail:
            raise RuntimeError("boom")
        self.seen.extend(wanted)
        return {p: {"text": A_P1, "confidence": self.conf} for p in wanted}


def test_embedded_text_is_used_and_empty_pages_go_to_ocr():
    ocr = FakeOcr()
    r = extract.extract_pdf(Path("x.pdf"), ocr, reader=lambda p: [A_P1, "", "\ue000\ue001\ue002\ue003\ue004\ue005 12"])
    assert [p["method"] for p in r["pages"]] == ["embedded", "ocr", "ocr"]
    assert ocr.seen == [2, 3] and r["errors"] == []
    assert r["pages"][1]["ocr_confidence"] == 0.95


def test_missing_ocr_backend_and_ocr_failure_are_recorded():
    r = extract.extract_pdf(Path("x.pdf"), None, reader=lambda p: [A_P1, ""])
    assert r["pages"][1]["method"] == "none" and r["errors"] == ["pages_need_ocr_but_no_backend:2"]
    r = extract.extract_pdf(Path("x.pdf"), FakeOcr(fail=True), reader=lambda p: [""])
    assert "ocr_failed: RuntimeError" in r["errors"]
    r = extract.extract_pdf(Path("x.pdf"), None, reader=lambda p: (_ for _ in ()).throw(ValueError()))
    assert r == {"pages": [], "errors": ["pdf_unreadable: ValueError"]}


def test_pypdf_reads_embedded_text(tmp_path):
    p = tmp_path / "t.pdf"
    p.write_bytes(tiny_pdf(["Synthetic page one text for extraction", "Second page"]))
    texts = extract.embedded_text(p)
    assert len(texts) == 2 and "Synthetic page one" in texts[0]


# ---------- segment ----------

def test_clean_article_becomes_ordered_sections_with_furniture_and_captions_set_aside():
    ex = pages(f"{A_TITLE}\n{A_P1}\n{A_P2}\n靈友 第900期\n1",
               f"新的開始\n{A_END}\n▲ 小鎮的清晨\n靈友 第900期\n2")
    rec = segment.segment_article(art("a", A_TITLE, 1, 2, 0), ex)
    assert rec["title_found"] and "title_not_found" not in rec["flags"]
    assert "page_numbers_or_headers_set_aside" in rec["flags"] and "captions_set_aside" in rec["flags"]
    assert rec["captions"] == [{"pdf_page": 2, "text": "▲ 小鎮的清晨"}]
    assert [s["heading"] for s in rec["sections"]] == ["", "新的開始"]
    assert rec["sections"][1]["pdf_pages"] == [2]
    assert A_TITLE not in rec["candidate_text"] and "靈友" not in rec["candidate_text"]
    for sentence in (A_P1, A_P2, A_END):  # words are never changed
        assert sentence in rec["candidate_text"]


def test_previous_articles_ending_before_the_title_is_set_aside():
    a, b = art("a", A_TITLE, 19, 19, 0), art("b", B_TITLE, 20, None, 1)
    ex_a = pages(f"{A_TITLE}\n{A_P1}\n{A_P2}")
    ex_b = pages(f"{A_END}\n{B_TITLE}\n{B_P1}\n{B_P2}")
    rec = segment.segment_article(b, ex_b, prev=(a, ex_a))
    assert "text_before_title_set_aside" in rec["flags"]
    assert rec["leading_text"] == A_END and A_END not in rec["candidate_text"]
    assert B_P1 in rec["candidate_text"]


def test_next_articles_start_inside_a_pdf_is_cut_off_and_kept_aside():
    a, b = art("a", A_TITLE, 19, 19, 0), art("b", B_TITLE, 20, None, 1)
    ex_a = pages(f"{A_TITLE}\n{A_P1}\n{A_P2}", f"{A_END}\n{B_TITLE}\n{B_P1}")
    ex_b = pages(f"{B_TITLE}\n{B_P1}\n{B_P2}")
    rec = segment.segment_article(a, ex_a, nxt=(b, ex_b))
    assert "next_article_title_found_text_after_it_set_aside" in rec["flags"]
    assert B_P1 not in rec["candidate_text"] and B_P1 in rec["trailing_text"]
    assert A_END in rec["candidate_text"]
    assert "pdf_page_count_differs_from_catalog" in rec["flags"]


def test_identical_page_in_two_pdfs_is_flagged_on_both_sides():
    shared = f"{A_END}\n{B_TITLE}\n{B_P1}\n{B_P2}"
    a, b = art("a", A_TITLE, 19, 19, 0), art("b", B_TITLE, 20, 20, 1)
    ex_a, ex_b = pages(f"{A_TITLE}\n{A_P1}\n{A_P2}", shared), pages(shared)
    ra = segment.segment_article(a, ex_a, nxt=(b, ex_b))
    rb = segment.segment_article(b, ex_b, prev=(a, ex_a))
    assert "shares_page_with_next_article" in ra["flags"] and "shares_page_with_previous_article" in rb["flags"]
    assert ra["overlaps"][0]["with"] == "b" and ra["overlaps"][0]["page"] == 2


def test_missing_title_low_confidence_and_crisis_terms_are_flagged():
    ex = pages(f"{A_P1}\n{A_P2}", method="ocr", conf=0.6)
    rec = segment.segment_article(art("a", "完全不同的標題", 1, 1, 0), ex)
    assert "title_not_found" in rec["flags"] and "uncertain_start" in rec["flags"]
    assert "low_ocr_confidence_pages:1" in rec["flags"]
    held = segment.segment_article(art("a", A_TITLE, 1, 1, 0), pages(f"{A_TITLE}\n{A_P1}曾經想過自殺{A_P2}"))
    assert held["held"] == "crisis_adjacent"


# ---------- organize ----------

class FakeLlm:
    def __init__(self, reply, fail=False):
        self.reply, self.fail, self.prompts = reply, fail, []

    def complete(self, prompt):
        if self.fail:
            raise TimeoutError()
        self.prompts.append(prompt)
        return self.reply, "fake-model-q4"


GOOD = json.dumps({"summary_zh_hant": "作者搬到小鎮後感到空虛，因鄰居邀請參加聚會而經歷接納。",
                   "labels": ["gratitude_grace", "not_a_label"], "testimony": "testimony",
                   "testimony_reason": "第一人稱經歷",
                   "corrections": [{"original": "上班", "suggestion": "上工", "reason": "x"},
                                   {"original": "不存在的字", "suggestion": "y", "reason": "z"}]}, ensure_ascii=False)


def test_valid_output_is_kept_as_suggestions_and_invented_corrections_are_rejected():
    seg = {"candidate_text": A_P1 + A_P2}
    out = organize.organize_article(seg, A_TITLE, FakeLlm("<think>…</think>```json\n" + GOOD + "\n```"))
    assert out["model"] == "fake-model-q4" and out["testimony"] == "testimony"
    assert out["labels"] == ["gratitude_grace"] and "unknown_labels_dropped" in out["errors"]
    assert [c["original"] for c in out["corrections"]] == ["上班"]
    assert out["corrections"][0]["status"] == "needs_review"
    assert out["rejected_corrections"][0]["why"] == "original_not_in_text"
    assert seg["candidate_text"] == A_P1 + A_P2  # suggestions never touch the text


def test_invalid_output_truncation_and_failed_calls_are_recorded(tmp_path):
    out = organize.organize_article({"candidate_text": A_P1 * 3}, A_TITLE, FakeLlm("not json at all"), max_chars=20)
    assert "invalid_model_output" in out["errors"] and out["model_input_truncated"]
    assert "model_input_truncated" in out["errors"]

    m = {"articles": [art("a", A_TITLE, 1, 1, 0)]}
    Store(tmp_path, "segment").save("a", {"input_sha": "s", "candidate_text": A_P1, "held": None})
    stats = organize.run(m, tmp_path, FakeLlm("", fail=True), "fake")
    assert stats["failed_calls"] == ["a"]
    again = organize.run(m, tmp_path, FakeLlm(GOOD), "fake")
    assert again["organized"] == 1  # the failed call is retried, not reused
    assert organize.run(m, tmp_path, FakeLlm(GOOD), "fake")["reused"] == 1


def test_held_articles_are_never_sent_to_a_model(tmp_path):
    Store(tmp_path, "segment").save("a", {"input_sha": "s", "candidate_text": A_P1, "held": "crisis_adjacent"})
    llm = FakeLlm(GOOD)
    organize.run({"articles": [art("a", A_TITLE, 1, 1, 0)]}, tmp_path, llm, "fake")
    assert llm.prompts == []


# ---------- end to end (offline) ----------

def test_offline_run_exports_reviewable_csvs(tmp_path):
    a, b = art("ly900-p19-aaaa", A_TITLE, 19, 19, 0), art("ly900-p20-bbbb", B_TITLE, 20, None, 1)
    m = {"articles": [a, b]}
    texts = {"a": [f"{A_TITLE}\n{A_P1}\n{A_P2}\n19"], "b": [f"{A_END}\n{B_TITLE}\n{B_P1}\n{B_P2}\n20"]}
    web = FakeWeb({"https://example.invalid/robots.txt": (404, {}, b""),
                   f"https://example.invalid/{a['article_id']}.pdf?dl=1": (200, {}, tiny_pdf(["a"])),
                   f"https://example.invalid/{b['article_id']}.pdf?dl=1": (200, {}, tiny_pdf(["b"]))})
    download.run(m, tmp_path, download.Downloader(fetch=web, sleep=lambda s: None))
    reader = lambda p: texts["a" if "aaaa" in p.name else "b"]  # noqa: E731
    extract.run(m, tmp_path, None, reader=reader)
    segment.run(m, tmp_path)
    organize.run(m, tmp_path, FakeLlm(GOOD), "fake-model-q4")
    stats = export.run(m, tmp_path, tmp_path / "out")
    assert stats["articles"] == 2 and stats["sections"] >= 2

    raw = (tmp_path / "out" / "articles.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 with BOM for spreadsheet apps
    rows = list(csv.DictReader((tmp_path / "out" / "articles.csv").open(encoding="utf-8-sig")))
    assert [r["article_id"] for r in rows] == [a["article_id"], b["article_id"]]
    assert all(r["rights_status"] == "pending" and r["review_status"] == "pending" for r in rows)
    rb = rows[1]
    assert "text_before_title_set_aside" in rb["boundary_and_quality_flags"]
    assert rb["leading_text_set_aside"] == A_END and A_END in rb["raw_text"]  # raw text is kept whole
    assert rb["model"] == "fake-model-q4" and rb["testimony_suggestion"] == "testimony"
    sections = list(csv.DictReader((tmp_path / "out" / "sections.csv").open(encoding="utf-8-sig")))
    assert {s["article_id"] for s in sections} == {a["article_id"], b["article_id"]}
    assert sections[0]["section_order"] == "1"


def test_export_leaves_text_out_for_held_articles(tmp_path):
    m = {"articles": [art("a", A_TITLE, 1, 1, 0)]}
    Store(tmp_path, "download").save("a", {"ok": True, "sha256": "x", "file": "a.pdf"})
    Store(tmp_path, "extract").save("a", {**pages(f"{A_TITLE}\n{A_P1}"), "input_sha": "e"})
    Store(tmp_path, "segment").save("a", {"input_sha": "s", "flags": ["held_for_human_review:crisis_adjacent"],
                                          "held": "crisis_adjacent", "candidate_text": A_P1, "sections": []})
    export.run(m, tmp_path, tmp_path / "out")
    row = next(csv.DictReader((tmp_path / "out" / "articles.csv").open(encoding="utf-8-sig")))
    assert row["held_for_review"] == "crisis_adjacent"
    assert row["raw_text"] == "" and row["candidate_text"] == "" and row["source_url"]


def test_cli_requires_private_review_confirmation(tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli.main(["export", "--work", str(tmp_path)])
    assert "--confirm-private-review" in capsys.readouterr().err


def test_cli_discovers_from_saved_catalog_pages(tmp_path, capsys):
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "range1.html").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    # The fixture's fictional issues fall outside range 1's real span, so select them by range only.
    with pytest.raises(SystemExit) as exc:
        cli.main(["discover", "--work", str(tmp_path / "w"), "--catalog-dir", str(saved), "--include-all",
                  "--confirm-private-review"])
    assert exc.value.code == 1  # ranges 2-7 were not saved, so the catalog is reported incomplete
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["stage"] == "discover" and line["articles"] > 0
    assert len(line["catalog_failures"]) == 6


def test_text_repeated_from_a_neighbour_without_its_title_is_flagged():
    a, b = art("a", A_TITLE, 19, 19, 0), art("b", B_TITLE, 20, 20, 1)
    ex_a = pages(f"{A_TITLE}\n{A_P1}\n{A_P2}\n{A_END}")
    ex_b = pages(f"{A_END}\n{B_P1}\n{B_P2}")  # starts with a's ending; b's own title was not read
    rb = segment.segment_article(b, ex_b, prev=(a, ex_a))
    assert "contains_text_from_previous_article" in rb["flags"] and "title_not_found" in rb["flags"]
    assert rb["overlaps"][0]["with"] == "a" and rb["overlaps"][0]["their_page"] is None
    clean = segment.segment_article(a, pages(f"{A_TITLE}\n{A_P1}"), nxt=(b, pages(f"{B_TITLE}\n{B_P1}")))
    assert clean["overlaps"] == []


# ---------- OCR reading order and misread titles ----------

def _box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_two_column_page_is_read_left_column_first_with_title_on_top():
    from pipeline.canaan_pdf import layout
    items = [(_box(100, 20, 700, 60), "標題橫跨兩欄", 0.9)]
    for row in range(4):  # the engine returns rows across both columns
        y = 100 + row * 40
        items.append((_box(20, y, 380, y + 30), f"左欄第{row}行", 0.9))
        items.append((_box(420, y, 780, y + 30), f"右欄第{row}行", 0.9))
    rec = layout.page_result(items)
    assert rec["columns"] == 2 and not rec["vertical_text"]
    assert rec["text"].split("\n") == ["標題橫跨兩欄"] + [f"左欄第{r}行" for r in range(4)] + [f"右欄第{r}行" for r in range(4)]


def test_single_column_page_keeps_top_to_bottom_order():
    from pipeline.canaan_pdf import layout
    items = [(_box(20, 100 + i * 40, 780, 130 + i * 40), f"第{i}行文字", 0.8) for i in (2, 0, 1)]
    rec = layout.page_result(items)
    assert rec["columns"] == 1 and rec["text"].split("\n") == ["第0行文字", "第1行文字", "第2行文字"]
    assert rec["confidence"] == 0.8


def test_vertical_page_is_flagged_and_marked_uncertain():
    from pipeline.canaan_pdf import layout
    items = [(_box(700 - i * 40, 20, 730 - i * 40, 600), "直排的文字一整行", 0.9) for i in range(5)]
    assert layout.page_result(items)["vertical_text"]

    class VerticalOcr:
        name = "vertical"

        def ocr_pdf(self, pdf, wanted):
            return {n: {"text": f"{A_TITLE}\n{A_P1}", "confidence": 0.9, "columns": 1, "vertical_text": True}
                    for n in wanted}
    ex = extract.extract_pdf(Path("x.pdf"), VerticalOcr(), reader=lambda p: [""])
    assert ex["pages"][0]["vertical_text"]
    rec = segment.segment_article(art("a", A_TITLE, 1, 1, 0), ex)
    assert "vertical_text_pages:1" in rec["flags"] and "uncertain_reading_order" in rec["flags"]


def test_title_misread_by_ocr_is_matched_approximately_and_flagged():
    title = "在曠野中遇見祢"
    ex = pages(f"在曠野中遇見称\n{A_P1}\n{A_P2}", method="ocr", conf=0.9)
    rec = segment.segment_article(art("a", title, 1, 1, 0), ex)
    assert rec["title_found"] and "title_not_found" not in rec["flags"]
    assert "title_matched_approximately" in rec["flags"]
    assert "在曠野中遇見称" not in rec["candidate_text"] and A_P1 in rec["candidate_text"]


def test_unrelated_short_line_is_not_taken_for_the_title():
    ex = pages(f"一通意外的來電\n{A_P1}\n{A_P2}")
    rec = segment.segment_article(art("a", "在曠野中遇見祢", 1, 1, 0), ex)
    assert "title_not_found" in rec["flags"] and "title_matched_approximately" not in rec["flags"]
