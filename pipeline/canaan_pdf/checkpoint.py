"""Per-article checkpoints: one JSON file per article per stage, written atomically.

A stage skips an article whose checkpoint exists and was built from the same input (`input_sha`),
so a rerun resumes where it stopped and never redoes finished work. Delete a stage directory (or
pass --force) to rebuild it.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(value: object) -> str:
    return sha256_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8"))


class Store:
    def __init__(self, work_dir: Path, stage: str) -> None:
        self.dir = Path(work_dir) / stage
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, article_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in article_id)
        return self.dir / f"{safe}.json"

    def load(self, article_id: str) -> dict | None:
        p = self.path(article_id)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return None  # a torn or hand-edited file is treated as missing and rebuilt

    def fresh(self, article_id: str, input_sha: str) -> dict | None:
        rec = self.load(article_id)
        return rec if rec and rec.get("input_sha") == input_sha else None

    def save(self, article_id: str, record: dict) -> None:
        p = self.path(article_id)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
