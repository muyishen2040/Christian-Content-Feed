import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from pipeline import testimony_text as text
from pipeline.article_html import ArticleError, extract
from pipeline.importers import common

LUKE_ID = "luke54-900001"
DONGHU_ID = "donghu-910001"
LUKE = "https://www.luke54.org/articles/900001"
DONGHU = "https://dhchurch.org.tw/2030/01/01/fictional/"
STAGING = "ejvymlkjxcupnkxtzdtv.supabase.co"
DRAFT = {
    "id": "00000000-0000-4000-8000-000000000001",
    "external_id": LUKE_ID,
    "source_url": LUKE,
    "title": "虛構見證",
}
LUKE_HTML = """
<nav>Site menu</nav><main><article><h1>Page title</h1>
<div class="article-content"><div><h2>虛構的小標題</h2>
<p>我看見了<em>南方</em>。<br>我就出發。</p></div>
<aside>Related stories</aside><script>Never show scripts</script>
<p aria-hidden="true">Invisible promo</p></div></article></main>
"""
DONGHU_HTML = """
<article id="post-910001"><header>Page title</header>
<div class="cmsmasters_post_content entry-content">
<p>故事是一個虛構的例子。</p><div class="notice_content">Boilerplate notice</div>
<p>虛構的第二段。</p></div><aside>Related stories</aside></article>
"""


def test_luke54_preserves_body_paragraphs_and_headings():
    result = extract(LUKE_HTML, LUKE_ID)
    assert result.body == "虛構的小標題\n\n我看見了南方。\n我就出發。"
    assert result.processed_body == "## " + result.body
    assert not result.incomplete


def test_donghu_extracts_only_the_matched_article():
    result = extract(DONGHU_HTML, DONGHU_ID)
    assert result.body == "故事是一個虛構的例子。\n\n虛構的第二段。"
    assert result.processed_body == result.body
    with pytest.raises(ArticleError, match="missing_or_incomplete"):
        extract(DONGHU_HTML, "donghu-910002")


@pytest.mark.parametrize("source", ["<article></article>", LUKE_HTML.split("<aside>")[0], LUKE_HTML * 2])
def test_missing_truncated_or_ambiguous_markup_is_refused(source):
    with pytest.raises(ArticleError, match="missing_or_incomplete"):
        extract(source, LUKE_ID)


def test_extract_flags_paginated_text():
    assert extract(LUKE_HTML.replace("<p>我", "<!--nextpage--><p>我"), LUKE_ID).incomplete


class Store:
    def lookup(self, reference):
        if reference == DONGHU_ID:
            return {**DRAFT, "id": "00000000-0000-4000-8000-000000000002", "external_id": DONGHU_ID,
                    "source_url": DONGHU}
        return DRAFT if reference in {LUKE_ID, LUKE, DRAFT["id"]} else None

    def __init__(self):
        self.filled = []

    def fill(self, row):
        if row["id"] in self.filled:
            return False
        self.filled.append(row["id"])
        return True


def fixture_fetcher(luke_html=LUKE_HTML, robots="User-agent: *\nAllow: /"):
    pages = {LUKE: luke_html, DONGHU: DONGHU_HTML}
    return common.Fetcher(get=lambda url: robots if url.endswith("/robots.txt") else pages[url],
                          delay=0, retries=0)


def test_prepare_classifies_by_body_and_deduplicates():
    packet = text.prepare([LUKE_ID, DONGHU_ID, LUKE, "luke54-42"], Store(), fixture_fetcher())
    assert [row["state"] for row in packet["rows"]] == ["ready", "needs_review", "failed", "failed"]
    assert [row["reason"] for row in packet["rows"][-2:]] == ["duplicate_draft", "draft_not_found"]


def test_prepare_holds_body_flags_and_reports_robots_failure():
    packet = text.prepare([LUKE_ID], Store(), fixture_fetcher(LUKE_HTML.replace("我就出發。", "提到家暴。")))
    assert packet["rows"][0]["state"] == "held"
    assert packet["rows"][0]["reason"] == "crisis_adjacent"
    packet = text.prepare([LUKE_ID], Store(), fixture_fetcher(robots="User-agent: ClaudeBot\nDisallow: /"))
    assert packet["rows"][0]["reason"] == "robots_disallowed"
    assert "body" not in packet["rows"][0]


@pytest.mark.parametrize("url", [
    "https://example.com/articles/900001", "https://www.luke54.org/private",
    "https://www.luke54.org/articles/900002", "https://www.luke54.org/articles/900001?x=1",
    "https://www.luke54.org@dhchurch.org.tw/2030/01/01/a/", "https://[bad",
])
def test_url_cannot_be_swapped_or_leave_approved_article_paths(url):
    with pytest.raises(text.Refused):
        text.article_url(url, LUKE_ID)


def test_apply_uses_atomic_filters_and_sends_only_two_text_fields(monkeypatch):
    calls = []
    store = text.DraftStore("https://" + STAGING, "sb_secret_test")

    def request(method, path, body, prefer):
        calls.append((method, parse_qs(urlsplit(path).query), body, prefer))
        return [{"id": DRAFT["id"]}] if len(calls) == 1 else []

    monkeypatch.setattr(store, "_request", request)
    row = {**DRAFT, "body": "原文", "processed_body": "## 原文"}
    assert store.fill(row)
    assert not store.fill(row)
    method, filters, values, preference = calls[0]
    assert method == "PATCH"
    assert filters == {
        "id": ["eq." + DRAFT["id"]], "external_id": ["eq." + LUKE_ID],
        "source_url": ['eq."' + LUKE + '"'], "publication_status": ["eq.draft"],
        "review_status": ["neq.rejected"], "rights_status": ["in.(pending,approved)"],
        "body": ["is.null"], "processed_body": ["is.null"], "select": ["id"],
    }
    assert values == {"body": "原文", "processed_body": "## 原文"}
    assert preference == "return=representation"


def test_stage_guard_rejects_other_projects_and_accepts_secret_key(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://production.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    with pytest.raises(text.Refused):
        text._open_store("production.supabase.co")
    monkeypatch.setenv("SUPABASE_URL", "https://" + STAGING)
    store = text._open_store(STAGING)
    assert "Authorization" not in store._headers
    assert store._headers["apikey"] == "sb_secret_test"


def test_cli_prepares_private_review_and_checks_selection_and_digest(tmp_path, monkeypatch, capsys):
    store = Store()
    monkeypatch.setattr(text, "_open_store", lambda host: store)
    fetcher = fixture_fetcher(LUKE_HTML.replace("南方", "&lt;script&gt;hidden&lt;/script&gt;"))
    monkeypatch.setattr(text.common, "Fetcher", lambda **_: fetcher)
    inputs = tmp_path / "inputs.json"
    inputs.write_text(json.dumps([LUKE_ID, DONGHU_ID]), encoding="utf-8")
    batch = tmp_path / "batch.json"
    review = tmp_path / "review.html"
    guard = ["--confirm-host", STAGING, "--confirm-storage-rights"]
    assert text.main(["prepare", str(inputs), "--out", str(batch), *guard]) == 0
    assert "南方" not in capsys.readouterr().out
    assert text.main(["preview", str(batch), "--out", str(review)]) == 0
    digest = capsys.readouterr().out.strip()
    preview = review.read_text(encoding="utf-8")
    assert "&lt;script&gt;hidden&lt;/script&gt;" in preview
    assert "<script>" not in preview

    apply = ["apply", str(batch), *guard, "--reviewed-sha256", digest]
    assert text.main([*apply, "--select", "luke54-999"]) == 2
    assert store.filled == []
    assert text.main([*apply, "--select", LUKE_ID]) == 0
    assert text.main([*apply, "--select", LUKE_ID]) == 0
    assert store.filled == [DRAFT["id"]]
    assert "skipped_existing_or_ineligible" in capsys.readouterr().out

    original_batch = batch.read_bytes()
    batch.write_bytes(original_batch + b"\n")
    assert text.main([*apply, "--select", DONGHU_ID]) == 2
    assert "batch changed since preview" in capsys.readouterr().err

    packet = json.loads(original_batch)
    row = packet["rows"][0]
    original_body = row["body"]
    row["body"] = "修改過的原文。"
    batch.write_text(json.dumps(packet), encoding="utf-8")
    assert text.main(["preview", str(batch), "--out", str(tmp_path / "changed-original.html")]) == 2
    assert "original text changed after extraction" in capsys.readouterr().err

    row["body"] = original_body
    packet["rows"][0]["processed_body"] = "## 虛構的小標題\n\n新的敘述。"
    batch.write_text(json.dumps(packet), encoding="utf-8")
    assert text.main(["preview", str(batch), "--out", str(tmp_path / "changed.html")]) == 2
    assert "changes the original wording" in capsys.readouterr().err


def test_lookup_uses_original_url_and_refuses_ambiguous_drafts(monkeypatch):
    store = text.DraftStore("https://" + STAGING, "sb_secret_test")
    query = urlencode({"select": "id,external_id,source_url,title", "source_url": 'eq."' + LUKE + '"',
                       "publication_status": "eq.draft", "limit": "2"})

    def request(method, path):
        assert method == "GET"
        assert path == "/testimonies?" + query
        return [DRAFT, DRAFT]

    monkeypatch.setattr(store, "_request", request)
    with pytest.raises(text.Refused, match="ambiguous_draft"):
        store.lookup(LUKE)
