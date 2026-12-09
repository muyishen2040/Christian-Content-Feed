"""Prepare, review, and apply article text to existing staging drafts."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pipeline.article_html import ArticleError, extract
from pipeline.importers import common, luke54
from pipeline.loader import RestStore, StoreError

_MAX_ITEMS = 50
_MAX_PAGE_BYTES = 3_000_000
_MAX_TEXT = 100_000
_EXTERNAL_ID = re.compile(r"(luke54|donghu)-[1-9][0-9]{0,17}")
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_VERSION = "html-extraction-v1"
_ROOT = Path(__file__).resolve().parents[1]
_STAGING_HOST = "ejvymlkjxcupnkxtzdtv.supabase.co"
_SOURCES = {"luke54": {"www.luke54.org", "luke54.org"}, "donghu": {"dhchurch.org.tw"}}
_STATES = {"ready", "needs_review", "held", "failed"}


class Refused(ValueError):
    """Safe to print. Never includes article text, links, or credentials."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_page(url: str) -> str:
    # Use the same robots-aware Fetcher as metadata imports. Redirects are refused
    # here because the destination has not passed the robots check.
    parts = urlsplit(url)
    escaped = parts._replace(path=quote(parts.path, safe="/%")).geturl()
    request = Request(escaped, headers={"User-Agent": "ChristianContentFeedImporter/0.1 (article text)"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            data = response.read(_MAX_PAGE_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        raise common.FetchError("http_failure", exc.code) from None
    except (OSError, ValueError) as exc:
        raise common.FetchError("network_failure") from exc
    if len(data) > _MAX_PAGE_BYTES:
        raise ArticleError("page_too_large")
    return data.decode("utf-8-sig", errors="replace")


def article_url(url: str, external_id: str | None = None) -> str:
    if not isinstance(url, str) or len(url) > 1500 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise Refused("invalid_source_url")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise Refused("invalid_source_url") from None
    source = next((name for name, hosts in _SOURCES.items() if parts.netloc in hosts), None)
    if parts.scheme != "https" or not source or parts.query or parts.fragment:
        raise Refused("unsupported_source_url")
    if source == "luke54":
        match = re.fullmatch(r"/articles/([1-9][0-9]{0,17})/?", parts.path)
        if not match or external_id not in {None, f"luke54-{match[1]}"}:
            raise Refused("source_id_mismatch")
        return luke54.ARTICLE_URL.format(id=match[1])
    if not re.fullmatch(r"/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/]+/?", unquote(parts.path)):
        raise Refused("unsupported_donghu_post_url")
    if external_id is not None and not external_id.startswith("donghu-"):
        raise Refused("source_id_mismatch")
    return url


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class DraftStore(RestStore):
    def lookup(self, reference: str) -> dict | None:
        if _EXTERNAL_ID.fullmatch(reference):
            field = "external_id"
        elif _UUID.fullmatch(reference):
            field = "id"
        else:
            article_url(reference)
            field = "source_url"
        query = urlencode({
            "select": "id,external_id,source_url,title",
            field: f"eq.{_quoted(reference)}",
            "publication_status": "eq.draft",
            "limit": "2",
        })
        rows = self._request("GET", f"/testimonies?{query}")
        if len(rows) > 1:
            raise Refused("ambiguous_draft")
        return rows[0] if rows else None

    def fill(self, row: dict) -> bool:
        # One conditional UPDATE prevents races with the editors or other imports.
        # Populated fields (including originals from earlier imports) remain intact.
        query = urlencode({
            "id": f"eq.{row['id']}",
            "external_id": f"eq.{row['external_id']}",
            "source_url": f"eq.{_quoted(row['source_url'])}",
            "publication_status": "eq.draft",
            "review_status": "neq.rejected",
            "rights_status": "in.(pending,approved)",
            "body": "is.null",
            "processed_body": "is.null",
            "select": "id",
        })
        values = {name: row[name] for name in ("body", "processed_body")}
        rows = self._request("PATCH", f"/testimonies?{query}", values, prefer="return=representation")
        return bool(rows)


def prepare(references: list[str], store: DraftStore, fetcher: common.Fetcher) -> dict:
    results = []
    seen = set()
    for position, reference in enumerate(references, start=1):
        row = {"input": position, "state": "failed"}
        try:
            draft = store.lookup(reference)
            if draft is None:
                raise Refused("draft_not_found")
            external_id = draft["external_id"]
            if not _EXTERNAL_ID.fullmatch(external_id or "") or not _UUID.fullmatch(draft["id"]):
                raise Refused("unsupported_draft")
            if external_id in seen:
                raise Refused("duplicate_draft")
            seen.add(external_id)
            url = article_url(draft["source_url"], external_id)
            row.update(draft)
            article = extract(fetcher.get(url), external_id)
            if len(article.body) > _MAX_TEXT or len(article.processed_body) > _MAX_TEXT or "\0" in article.body:
                raise Refused("article_text_invalid_size_or_encoding")
            state, reason = _screen(draft["title"], article.body, article.incomplete)
            row.update(body=article.body, processed_body=article.processed_body,
                       body_sha256=_digest(article.body.encode("utf-8")), incomplete=article.incomplete,
                       state=state, reason=reason)
        except common.RobotsDisallowed:
            row["reason"] = "robots_disallowed"
        except common.FetchError:
            row["reason"] = "fetch_failed"
        except StoreError:
            row["reason"] = "database_lookup_failed"
        except (ArticleError, Refused) as exc:
            row["reason"] = str(exc)
        results.append(row)
    return {"method": _VERSION, "rows": results}


def _screen(title: str, body: str, incomplete: bool) -> tuple[str, str]:
    if incomplete:
        return "held", "incomplete_article"
    verdict = common.classify(title, body)
    if verdict.decision != "candidate":
        return "held", verdict.reason
    if common.classify("", body).hint == "needs_review":
        return "needs_review", "testimony_unconfirmed"
    return "ready", "human_review_required"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _work_file(path: Path) -> Path:
    path = path.resolve()
    if path.is_relative_to(_ROOT) and not path.is_relative_to(_ROOT / "pipeline" / "work"):
        raise Refused("use pipeline/work or a private location outside the checkout")
    return path


def _write(path: Path, data: bytes) -> None:
    path = _work_file(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(data)


def _read_batch(path: Path) -> tuple[bytes, list[dict]]:
    data = _work_file(path).read_bytes()
    batch = json.loads(data)
    if not isinstance(batch, dict) or batch.get("method") != _VERSION:
        raise Refused("unsupported batch format")
    rows = batch.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_ITEMS:
        raise Refused("invalid batch size")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("state"), str) or row["state"] not in _STATES:
            raise Refused("invalid batch row")
        if not isinstance(row.get("input"), int) or not isinstance(row.get("reason"), str):
            raise Refused("invalid batch row")
        if row["state"] == "failed":
            continue
        row_id, external_id = row.get("id"), row.get("external_id")
        if not isinstance(row_id, str) or not _UUID.fullmatch(row_id):
            raise Refused("invalid draft ID")
        if not isinstance(external_id, str) or not _EXTERNAL_ID.fullmatch(external_id) or external_id in seen:
            raise Refused("invalid or duplicate source ID")
        seen.add(external_id)
        article_url(row.get("source_url"), external_id)
        for field in ("body", "processed_body"):
            text = row.get(field)
            if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT or "\0" in text:
                raise Refused("invalid article text")
        if not isinstance(row.get("title"), str) or not isinstance(row.get("incomplete"), bool):
            raise Refused("invalid extraction metadata")
        if row.get("body_sha256") != _digest(row["body"].encode("utf-8")):
            raise Refused("original text changed after extraction")
        if (row["state"], row["reason"]) != _screen(row["title"], row["body"], row["incomplete"]):
            raise Refused("invalid screening verdict")
        # The HTML workflow permits formatting edits while preserving source words.
        if _unformatted(row["body"]) != _unformatted(row["processed_body"]):
            raise Refused("formatted text changes the original wording")
    return data, rows


def _unformatted(text: str) -> list[str]:
    without_headings = re.sub(r"(?m)^#{1,6}[ \t]+", "", text)
    return re.findall(r"[A-Za-z0-9]+|[^\s]", without_headings)


def _preview(rows: list[dict], digest: str) -> bytes:
    parts = [
        "<!doctype html><html lang='zh-Hant'><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        "<title>Testimony text review</title>",
        "<style>body{font:16px system-ui;margin:24px;max-width:78rem}pre{white-space:pre-wrap;"
        "overflow-wrap:anywhere;background:#f3f4f6;padding:1rem}.pair{display:grid;"
        "grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}@media(max-width:700px)"
        "{.pair{grid-template-columns:1fr}}code{overflow-wrap:anywhere}</style>",
        f"<h1>Testimony text review</h1><p>Batch SHA-256 <code>{digest}</code></p>",
    ]
    for row in rows:
        fields = {field: html.escape(str(value)) for field, value in row.items()}
        label = fields.get("title") or fields["input"]
        parts.append(
            f"<section><h2>{label}</h2>"
            f"<p>{fields.get('external_id', '')} · {fields['state']} · {fields['reason']}</p>"
            f"<p>{fields.get('source_url', '')}</p>"
            f"<div class='pair'><div><h3>Original</h3><pre>{fields.get('body', '')}</pre></div>"
            f"<div><h3>Processed</h3><pre>{fields.get('processed_body', '')}</pre></div></div></section>"
        )
    return ("\n".join(parts) + "</html>\n").encode("utf-8")


def _report(stage: str, statuses: list[dict]) -> None:
    print(json.dumps({"stage": stage, "items": statuses}, ensure_ascii=True))


def _open_store(host: str) -> DraftStore:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    if host != _STAGING_HOST or url != f"https://{_STAGING_HOST}":
        raise Refused("confirm the project host and set SUPABASE_URL to the staging project URL")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not key or key.startswith("sb_publishable_"):
        raise Refused("set a staging SUPABASE_SECRET_KEY or legacy SUPABASE_SERVICE_ROLE_KEY")
    return DraftStore(url, key)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("inputs", type=Path, help="JSON list of draft IDs or original source URLs")
    prep.add_argument("--out", required=True, type=Path)
    prep.add_argument("--confirm-host", required=True)
    prep.add_argument("--confirm-storage-rights", required=True, action="store_true")
    preview = sub.add_parser("preview")
    preview.add_argument("batch", type=Path)
    preview.add_argument("--out", required=True, type=Path)
    apply = sub.add_parser("apply")
    apply.add_argument("batch", type=Path)
    apply.add_argument("--select", action="append", required=True, help="reviewed external ID (repeat per draft)")
    apply.add_argument("--reviewed-sha256", required=True)
    apply.add_argument("--confirm-host", required=True)
    apply.add_argument("--confirm-storage-rights", required=True, action="store_true")
    args = cli.parse_args(argv)

    try:
        if args.command == "prepare":
            out = _work_file(args.out)
            if out.exists():
                raise Refused("output already exists")
            refs = json.loads(args.inputs.read_bytes())
            if not isinstance(refs, list) or not 1 <= len(refs) <= _MAX_ITEMS or not all(
                isinstance(ref, str) and ref.strip() for ref in refs
            ):
                raise Refused("expected 1 to 50 draft IDs or source URLs")
            packet = prepare(refs, _open_store(args.confirm_host), common.Fetcher(get=fetch_page))
            _write(out, (json.dumps(packet, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            _report("prepare", [
                {"input": row["input"], "state": row["state"], "reason": row["reason"],
                 "external_id": row.get("external_id")} for row in packet["rows"]
            ])
            return int(any(row["state"] == "failed" for row in packet["rows"]))

        data, rows = _read_batch(args.batch)
        digest = _digest(data)
        if args.command == "preview":
            _write(args.out, _preview(rows, digest))
            print(digest)
            return 0
        if digest != args.reviewed_sha256:
            raise Refused("batch changed since preview")
        selected = set(args.select)
        eligible = {r["external_id"] for r in rows if r["state"] in {"ready", "needs_review"}}
        if not selected <= eligible:
            raise Refused("selection contains unknown, held, or failed drafts")

        store = _open_store(args.confirm_host)
        outcomes = []
        for row in rows:
            external_id = row.get("external_id")
            if external_id not in selected or row["state"] == "failed":
                continue
            try:
                status = "applied" if store.fill(row) else "skipped_existing_or_ineligible"
            except StoreError:
                status = "failed"
            outcomes.append({"external_id": external_id, "state": status})
        _report("apply", outcomes)
        return int(any(item["state"] == "failed" for item in outcomes))
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
    except (OSError, ValueError):
        print("REFUSED: cannot read, validate, or create working file", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
