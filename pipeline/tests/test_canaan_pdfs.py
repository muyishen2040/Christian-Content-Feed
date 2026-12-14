"""Tests for the 靈友 PDF downloader. Network calls are faked; no real URLs are fetched."""

import json

import pytest

from pipeline import canaan_pdfs as cp
from pipeline.importers import common

PDF = b"%PDF-1.4 synthetic"
DROPBOX = "https://www.dropbox.com/s/abc/issue900.pdf?dl=0"
OTHER = "https://files.example.org/900-2.pdf"


def batch(rows, complete=True):
    return {"testimonies": rows, "stats": {"complete": complete}}


def row(issue, page, url, hint="maybe_testimony", digest="0123456789"):
    return {"external_id": f"ly{issue}-p{page}-{digest}", "source_url": url, "import_hint": hint}


class Fake:
    def __init__(self, robots="", files=None, redirects=None):
        self.robots, self.files, self.redirects, self.calls = robots, files or {}, redirects or {}, []

    def __call__(self, url):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            if self.robots is None:
                raise common.FetchError("HTTP 404", 404)
            return self.robots.encode()
        if url in self.redirects:
            raise cp.Redirect(self.redirects[url])
        if url in self.files:
            return self.files[url]
        raise common.FetchError("HTTP 404", 404)


def downloader(fake):
    return cp.Downloader(get=fake, sleep=lambda _: None)


def test_dropbox_links_ask_for_the_file_and_others_are_unchanged():
    assert cp.download_url(DROPBOX) == "https://www.dropbox.com/s/abc/issue900.pdf?dl=1"
    assert cp.download_url(OTHER) == OTHER
    with pytest.raises(cp.Refused):
        cp.download_url("http://www.dropbox.com/s/abc/x.pdf")


def test_selection_is_bounded_newest_first_and_testimony_candidates_only():
    rows = [row(300, 1, OTHER), row(305, 2, OTHER, digest="1111111111"),
            row(305, 9, OTHER, hint="unlikely", digest="2222222222"), {"external_id": "ly1-p1-3333333333"}]
    chosen = cp.select(batch(rows), (300, 305), set(), False, 1)
    assert [r["external_id"] for r in chosen] == ["ly305-p2-1111111111"]
    assert len(cp.select(batch(rows), None, set(), True, 10)) == 3


def test_incomplete_catalog_is_refused_unless_ids_are_given():
    rows = [row(300, 1, OTHER)]
    with pytest.raises(cp.Refused):
        cp.select(batch(rows, complete=False), None, set(), False, 5)
    assert cp.select(batch(rows, complete=False), None, {"ly300-p1-0123456789"}, False, 5)


def test_robots_block_is_respected_and_reported(tmp_path):
    # Dropbox's real robots.txt disallows /s/ for every agent, so shared links are never fetched.
    fake = Fake(robots="User-agent: *\nDisallow: /s/\n", files={cp.download_url(DROPBOX): PDF})
    report = cp.run([row(900, 1, DROPBOX)], tmp_path, downloader(fake))
    assert report["items"][0]["reason"] == "robots_disallowed"
    assert not any("/s/" in url for url in fake.calls)
    assert not (tmp_path / "ly900-p1-0123456789.pdf").exists()


def test_shared_pdf_is_downloaded_once_and_manifest_keeps_original_url(tmp_path):
    fake = Fake(robots=None, files={OTHER: PDF})
    rows = [row(900, 1, OTHER), row(900, 5, OTHER, digest="9999999999")]
    report = cp.run(rows, tmp_path, downloader(fake))
    assert [i["state"] for i in report["items"]] == ["downloaded"]
    assert fake.calls.count(OTHER) == 1
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    entry = manifest["files"]["ly900-p1-0123456789.pdf"]
    assert entry["source_url"] == OTHER and entry["shared_with"] is True and len(entry["articles"]) == 2
    assert json.loads((tmp_path / "sources.json").read_text()) == {"ly900-p1-0123456789.pdf": OTHER}
    assert (tmp_path / "ly900-p1-0123456789.pdf").stat().st_mode & 0o077 == 0


def test_rerun_skips_verified_files(tmp_path):
    fake = Fake(robots=None, files={OTHER: PDF})
    cp.run([row(900, 1, OTHER)], tmp_path, downloader(fake))
    again = cp.run([row(900, 1, OTHER)], tmp_path, downloader(Fake(robots=None)))
    assert again["items"][0]["state"] == "already_downloaded"


def test_redirect_target_must_pass_robots_and_non_pdfs_are_rejected(tmp_path):
    target = "https://blocked.example.org/f.pdf"
    fake = Fake(robots="", files={target: PDF}, redirects={OTHER: target})
    fake_robots = {"https://blocked.example.org/robots.txt": b"User-agent: ClaudeBot\nDisallow: /\n"}
    original = fake.__call__

    def get(url):
        if url in fake_robots:
            fake.calls.append(url)
            return fake_robots[url]
        return original(url)

    report = cp.run([row(900, 1, OTHER)], tmp_path, cp.Downloader(get=get, sleep=lambda _: None))
    assert report["items"][0]["reason"] == "robots_disallowed"
    html = Fake(robots=None, files={OTHER: b"<html>login</html>"})
    report = cp.run([row(901, 1, OTHER)], tmp_path, downloader(html))
    assert report["items"][0]["reason"] == "not_a_pdf"


def test_output_must_stay_out_of_the_repository():
    with pytest.raises(cp.Refused):
        cp._work_dir(cp._ROOT / "pipeline" / "pdfs")
