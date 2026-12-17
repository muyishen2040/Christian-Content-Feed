"""Stage 2: download each article PDF into the private work directory.

- https only; robots.txt is checked on every host, including the host a redirect leads to, for our
  agent and the AI crawlers (the same rule as the importers).
- One request per `delay` seconds and bounded retries.
- A download is complete only if it starts with %PDF, ends with an %%EOF marker, and is under the
  size cap. Anything else is recorded as a failure for that article and the batch continues.
- Finished files are kept by article id with their sha256, so a rerun skips them.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

from pipeline.importers.common import FetchError, RobotsDisallowed, RobotsGuard

from .checkpoint import Store, sha256_bytes

USER_AGENT = "ChristianContentFeedImporter/0.1 (MUY-49 private review batch)"
MAX_BYTES = 40 * 1024 * 1024
MAX_REDIRECTS = 4


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None  # surface 3xx so each hop can be checked against robots.txt


def http_fetch(url: str, timeout: float = 60.0) -> tuple[int, dict[str, str], bytes]:
    """GET without following redirects. Returns (status, headers, body). Network errors raise."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(req, timeout=timeout) as resp:  # noqa: S310 (https checked by caller)
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, b""
    except OSError as exc:
        raise FetchError(type(exc).__name__) from None


def check_pdf(data: bytes) -> str | None:
    """None if the bytes look like one complete PDF, else a short reason."""
    if len(data) > MAX_BYTES:
        return "too_large"
    if not data.startswith(b"%PDF-"):
        return "not_a_pdf"
    if b"%%EOF" not in data[-2048:]:
        return "incomplete_pdf"
    return None


class Downloader:
    def __init__(
        self,
        fetch: Callable[[str], tuple[int, dict[str, str], bytes]] = http_fetch,
        delay: float = 1.0,
        retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._fetch, self.delay, self.retries, self._sleep = fetch, delay, retries, sleep
        self._guards: dict[str, RobotsGuard] = {}
        self._first = True

    def _get(self, url: str) -> tuple[int, dict[str, str], bytes]:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            if not self._first:
                self._sleep(self.delay * (attempt or 1))
            self._first = False
            try:
                status, headers, body = self._fetch(url)
            except FetchError as exc:
                last = exc
                continue
            if status >= 500 or status == 429:
                last = FetchError(f"HTTP {status}", status)
                continue
            return status, headers, body
        raise last or FetchError("fetch failed")

    def _allowed(self, url: str) -> bool:
        parts = urlparse(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._guards:
            status, _, body = self._get(host + "/robots.txt")
            if status == 404:
                text = ""
            elif status == 200:
                text = body.decode("utf-8", errors="replace")
            else:
                raise FetchError(f"robots.txt HTTP {status}", status)
            self._guards[host] = RobotsGuard(text)
        return self._guards[host].allowed(url)

    def download(self, url: str) -> bytes:
        for _ in range(MAX_REDIRECTS + 1):
            if urlparse(url).scheme != "https":
                raise FetchError("only https URLs are fetched")
            if not self._allowed(url):
                raise RobotsDisallowed("blocked by robots.txt")
            status, headers, body = self._get(url)
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                url = urljoin(url, headers["location"])
                continue
            if status != 200:
                raise FetchError(f"HTTP {status}", status)
            return body
        raise FetchError("too many redirects")


def run(manifest: dict, work_dir: Path, downloader: Downloader | None = None, force: bool = False) -> dict:
    """Download every manifest article. Returns counts and failed ids (no titles or URLs)."""
    dl = downloader or Downloader()
    store = Store(work_dir, "download")
    pdf_dir = Path(work_dir) / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    stats = {"downloaded": 0, "reused": 0, "failed": []}
    for a in manifest["articles"]:
        aid = a["article_id"]
        rec = store.load(aid)
        pdf_path = pdf_dir / f"{store.path(aid).stem}.pdf"
        if not force and rec and rec.get("ok") and pdf_path.exists() and sha256_bytes(pdf_path.read_bytes()) == rec["sha256"]:
            stats["reused"] += 1
            continue
        if not a.get("download_url"):
            store.save(aid, {"article_id": aid, "ok": False, "error": "missing_url"})
            stats["failed"].append({"article_id": aid, "reason": "missing_url"})
            continue
        try:
            data = dl.download(a["download_url"])
            problem = check_pdf(data)
        except RobotsDisallowed:
            problem = "robots_disallowed"
        except FetchError as exc:
            problem = f"fetch_failed: {exc}"
        if problem:
            store.save(aid, {"article_id": aid, "ok": False, "error": problem})
            stats["failed"].append({"article_id": aid, "reason": problem})
            continue
        pdf_path.write_bytes(data)
        store.save(aid, {"article_id": aid, "ok": True, "sha256": sha256_bytes(data), "bytes": len(data),
                         "file": pdf_path.name})
        stats["downloaded"] += 1
    return stats
