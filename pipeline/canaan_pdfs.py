"""Download 靈友 article PDFs listed in a catalog batch, for OCR (MUY-49).

Discovery already exists: `python -m pipeline.importers.canaan_magazine --out ...` reads the seven
catalog pages (issues 1-350) and writes one draft row per article with its Dropbox PDF link. This
module is the second step. It downloads a bounded, chosen set of those PDFs into a private working
folder, so `pipeline.scanned_text` can read them.

    python -m pipeline.importers.canaan_magazine --out pipeline/work/canaan.json
    python -m pipeline.canaan_pdfs pipeline/work/canaan.json --out-dir pipeline/work/canaan-pdfs \\
        --issues 300-305 --limit 20
    python -m pipeline.scanned_text pipeline/work/canaan-pdfs/*.pdf \\
        --sources pipeline/work/canaan-pdfs/sources.json --out pipeline/work/canaan-ocr.json

Rules
- Bounded: at most --limit PDFs per run (default 20, never more than 200), one request per --delay
  seconds, bounded retries. Reruns skip files already downloaded and verified, so a run can resume.
- robots.txt is checked for every host, including a redirect's destination, for our agent and the
  AI crawlers (importers.common.RobotsGuard). A blocked URL is reported, never fetched.
- Only https, only real PDFs (%PDF- header), at most 60 MB each. Written with mode 0600.
- The original catalog URL is kept unchanged in the manifest and sources.json. The only change for
  downloading is Dropbox's ?dl=0 -> ?dl=1, which asks Dropbox for the file instead of its viewer.
- Several catalog rows can point at the same PDF (a whole issue, or neighbouring articles). Each
  URL is downloaded once; the manifest lists every article that shares it (`shared_with`), so the
  OCR boundary step knows to split it.
- Logs and the manifest hold ids, counts, hashes and reasons. No titles or page text.
- Rights stay pending. Downloading for review is not permission to publish.

Known limit (checked 2026-12-14): every catalog link is a whole-issue PDF on a Dropbox share link
(www.dropbox.com/s/...), and Dropbox's robots.txt disallows /s/ for all agents. This tool therefore
refuses them, as it should. Until the publisher offers another route, PDFs for review are saved by
a person; put them in the --out-dir folder named <external id>.pdf, or pass them straight to
pipeline.scanned_text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from pipeline.importers import common

_ROOT = Path(__file__).resolve().parents[1]
_EXTERNAL_ID = re.compile(r"ly(\d{1,4})-p[0-9A-Za-z\-]{1,12}-[0-9a-f]{10}")
MAX_BYTES = 60_000_000
MAX_LIMIT = 200
MAX_REDIRECTS = 3
USER_AGENT = "ChristianContentFeedImporter/0.1 (article PDFs for private review)"


class Refused(ValueError):
    """Safe to print. Never includes titles or page text."""


class Redirect(Exception):
    def __init__(self, location: str) -> None:
        super().__init__("redirect")
        self.location = location


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_get_bytes(url: str, timeout: float = 60.0) -> bytes:
    """One GET without following redirects (a redirect target must pass robots.txt first)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            data = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        location = exc.headers.get("Location") if exc.code in {301, 302, 303, 307, 308} else None
        exc.close()
        if location:
            raise Redirect(urljoin(url, location)) from None
        raise common.FetchError(f"HTTP {exc.code}", exc.code) from None
    except OSError as exc:
        raise common.FetchError(type(exc).__name__) from None
    return data


def download_url(source_url: str) -> str:
    """The URL to request. Dropbox share links ask for the file itself (dl=1); others are unchanged."""
    parts = urlsplit(source_url)
    if parts.scheme != "https":
        raise Refused("not_https")
    if parts.hostname and (parts.hostname == "dropbox.com" or parts.hostname.endswith(".dropbox.com")):
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in {"dl", "raw"}]
        query.append(("dl", "1"))
        return urlunsplit(parts._replace(query=urlencode(query)))
    return source_url


class Downloader:
    def __init__(self, get: Callable[[str], bytes] = http_get_bytes, delay: float = 1.0, retries: int = 2,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._get, self.delay, self.retries, self._sleep = get, delay, retries, sleep
        self._guards: dict[str, common.RobotsGuard] = {}
        self._first = True

    def _request(self, url: str) -> bytes:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            if not self._first:
                self._sleep(self.delay * (attempt or 1))
            self._first = False
            try:
                return self._get(url)
            except common.FetchError as exc:
                last = exc
                if exc.status is not None and exc.status < 500 and exc.status != 429:
                    break
        assert last is not None
        raise last

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._guards:
            try:
                text = self._request(host + "/robots.txt").decode("utf-8", errors="replace")
            except common.FetchError as exc:
                if exc.status != 404:  # 404 means no rules; anything else, do not guess
                    raise
                text = ""
            except Redirect:
                text = ""  # robots.txt that redirects: treated like no file, as urllib.robotparser does
            self._guards[host] = common.RobotsGuard(text)
        return self._guards[host].allowed(url)

    def fetch(self, url: str) -> bytes:
        for _ in range(MAX_REDIRECTS + 1):
            if urlsplit(url).scheme != "https":
                raise Refused("not_https")
            if not self._allowed(url):
                raise common.RobotsDisallowed("blocked by robots.txt")
            try:
                return self._request(url)
            except Redirect as hop:
                url = hop.location
        raise Refused("too_many_redirects")


def _issue_range(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,4})(?:-(\d{1,4}))?", text)
    if not match:
        raise Refused("--issues must look like 301 or 300-305")
    low = int(match.group(1))
    high = int(match.group(2) or low)
    if high < low:
        raise Refused("--issues range is reversed")
    return low, high


def select(batch: dict, issues: tuple[int, int] | None, ids: set[str], include_unlikely: bool,
           limit: int) -> list[dict]:
    """Rows to download, newest issue first. Only rows with a PDF link; by default only titles the
    importer marked maybe_testimony (a person still reads every article)."""
    if not isinstance(batch, dict) or not isinstance(batch.get("testimonies"), list):
        raise Refused("not a catalog batch")
    if batch.get("stats", {}).get("complete") is not True and not ids:
        raise Refused("catalog batch is incomplete; rerun the importer or pass --ids")
    chosen = []
    for row in batch["testimonies"]:
        external_id = row.get("external_id") or ""
        match = _EXTERNAL_ID.fullmatch(external_id)
        if not match or not row.get("source_url"):
            continue
        if ids and external_id not in ids:
            continue
        issue = int(match.group(1))
        if issues and not issues[0] <= issue <= issues[1]:
            continue
        if not ids and not include_unlikely and row.get("import_hint") != "maybe_testimony":
            continue
        chosen.append({"external_id": external_id, "issue": issue, "source_url": row["source_url"]})
    chosen.sort(key=lambda r: (-r["issue"], r["external_id"]))
    return chosen[:limit]


def _work_dir(path: Path) -> Path:
    path = path.resolve()
    if path.is_relative_to(_ROOT) and not path.is_relative_to(_ROOT / "pipeline" / "work"):
        raise Refused("use pipeline/work or a private location outside the checkout")
    return path


def _write_private(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(data)
    os.replace(tmp, path)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(rows: list[dict], out_dir: Path, downloader: Downloader) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {"files": {}}
    by_url: dict[str, list[str]] = {}
    for row in rows:
        by_url.setdefault(row["source_url"], []).append(row["external_id"])
    results = []
    for url, members in by_url.items():
        name = f"{members[0]}.pdf"
        path = out_dir / name
        known = manifest["files"].get(name)
        if known and path.exists() and _sha256_file(path) == known["sha256"]:
            known["articles"] = sorted(set(known["articles"]) | set(members))
            results.append({"file": name, "state": "already_downloaded", "articles": members})
            continue
        state, reason = "failed", None
        try:
            data = downloader.fetch(download_url(url))
            if len(data) > MAX_BYTES:
                raise Refused("too_large")
            if not data.startswith(b"%PDF-"):
                raise Refused("not_a_pdf")
            _write_private(path, data)
            manifest["files"][name] = {
                "source_url": url, "articles": members, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            state = "downloaded"
        except common.RobotsDisallowed:
            reason = "robots_disallowed"
        except common.FetchError as exc:
            reason = f"http_{exc.status}" if exc.status else "network_failure"
        except Refused as exc:
            reason = str(exc)
        results.append({"file": name, "state": state, "reason": reason, "articles": members})
    for entry in manifest["files"].values():
        entry["shared_with"] = len(entry["articles"]) > 1
    _write_private(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    sources = {name: entry["source_url"] for name, entry in manifest["files"].items()}
    _write_private(out_dir / "sources.json", (json.dumps(sources, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"stage": "download", "items": results}


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("batch", type=Path, help="catalog batch from pipeline.importers.canaan_magazine --out")
    cli.add_argument("--out-dir", required=True, type=Path)
    cli.add_argument("--issues", help="one issue (301) or a range (300-305)")
    cli.add_argument("--ids", nargs="*", default=[], help="exact external ids (ly301-p19-...)")
    cli.add_argument("--include-unlikely", action="store_true", help="also titles not marked maybe_testimony")
    cli.add_argument("--limit", type=int, default=20)
    cli.add_argument("--delay", type=float, default=1.0)
    args = cli.parse_args(argv)
    try:
        if not 1 <= args.limit <= MAX_LIMIT:
            raise Refused(f"--limit must be 1 to {MAX_LIMIT}")
        if args.delay < 1.0:
            raise Refused("--delay must be at least 1 second")
        out_dir = _work_dir(args.out_dir)
        batch = json.loads(args.batch.read_text("utf-8"))
        rows = select(batch, _issue_range(args.issues), set(args.ids), args.include_unlikely, args.limit)
        if not rows:
            raise Refused("no catalog rows match")
        report = run(rows, out_dir, Downloader(delay=args.delay))
        print(json.dumps(report, ensure_ascii=True))
        return int(any(item["state"] == "failed" for item in report["items"]))
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
    except (OSError, ValueError):
        print("REFUSED: cannot read the batch or write the output folder", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
