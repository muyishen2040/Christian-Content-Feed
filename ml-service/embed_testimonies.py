"""Generate versioned testimony embeddings locally using the online service's encoder."""

import argparse
import hashlib
import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import NAMESPACE_URL, UUID, uuid5

from app import BGEEncoder, DIMENSION, EXPORT_REVISION, MODEL_NAME, MODEL_REVISION
from prepare_model import ASSETS, FILES, digest

ROOT = Path(__file__).resolve().parent
MODEL_VERSION = f"{MODEL_REVISION}:{EXPORT_REVISION}"
FIELDS = {"body", "processed_body", "excerpt"}
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_BATCH = 500


class BatchError(ValueError):
    """Fixed errors safe for the console."""


@dataclass(frozen=True)
class Selection:
    id: str
    field: str
    approved_sha256: str | None = None


@dataclass(frozen=True)
class Input:
    sha256: str
    passage: str | None
    already_current: bool


class Store(Protocol):
    def read(self, selection: Selection, *, include_text: bool) -> Input | None: ...
    def write(self, selection: Selection, vector: list[float]) -> str: ...


class PassageEncoder(Protocol):
    def encode(self, text: str, kind: str) -> list[float]: ...


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalStore:
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.headers = {"apikey": key, "Content-Type": "application/json"}
        if not key.startswith("sb_secret_"):
            self.headers["Authorization"] = f"Bearer {key}"
        self.opener = build_opener(NoRedirect())

    def rpc(self, name: str, payload: dict):
        request = Request(
            f"{self.url}/rest/v1/rpc/{name}",
            headers=self.headers,
            data=json.dumps(payload, allow_nan=False).encode("utf-8"),
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as error:
            error.close()
            raise BatchError("local Supabase request failed") from None
        except (OSError, ValueError):
            raise BatchError("local Supabase request failed") from None

    def read(self, selection: Selection, *, include_text: bool) -> Input | None:
        rows = self.rpc("read_testimony_embedding_input", {
            "p_id": selection.id, "p_input_field": selection.field,
            "p_model_name": MODEL_NAME, "p_model_version": MODEL_VERSION,
            "p_approved_sha256": selection.approved_sha256 if include_text else None,
        })
        if not isinstance(rows, list) or len(rows) > 1:
            raise BatchError("invalid input lookup")
        if not rows:
            return None
        row = rows[0]
        return Input(row["input_sha256"], row["passage"], row["already_current"])

    def write(self, selection: Selection, vector: list[float]) -> str:
        status = self.rpc("write_testimony_embedding", {
            "p_id": selection.id, "p_input_field": selection.field,
            "p_approved_sha256": selection.approved_sha256, "p_model_name": MODEL_NAME,
            "p_model_revision": MODEL_REVISION, "p_export_revision": EXPORT_REVISION,
            "p_embedding": json.dumps(vector, allow_nan=False, separators=(",", ":")),
        })
        if status not in ("written", "unchanged", "changed_or_ineligible"):
            raise BatchError("invalid write result")
        return status


def passage_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_selection(path: Path) -> list[Selection]:
    rows = json.loads(path.read_bytes())
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH:
        raise BatchError(f"selection must list 1 to {MAX_BATCH} testimony IDs")
    selections: list[Selection] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"id", "field", "approved_sha256"}:
            raise BatchError("invalid selection entry")
        raw_id, field, approved = row.get("id"), row.get("field"), row.get("approved_sha256")
        if not isinstance(raw_id, str) or not isinstance(field, str) or field not in FIELDS:
            raise BatchError("invalid testimony ID or input field")
        try:
            testimony_id = str(UUID(raw_id))
        except ValueError:
            raise BatchError("invalid testimony ID") from None
        if testimony_id in seen:
            raise BatchError("duplicate testimony ID")
        if approved is not None and (not isinstance(approved, str) or not SHA256.fullmatch(approved)):
            raise BatchError("invalid approved SHA-256")
        seen.add(testimony_id)
        selections.append(Selection(testimony_id, field, approved))
    return selections


def checked_vector(encoder: PassageEncoder, text: str) -> list[float]:
    # BGEEncoder tokenizes the title and article opening together, caps the input
    # at the model's 512 tokens, and uses the same CLS pooling as the online API.
    vector = encoder.encode(text, "passage")
    if len(vector) != DIMENSION or not all(math.isfinite(value) for value in vector):
        raise BatchError("invalid embedding vector")
    if not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-5):
        raise BatchError("invalid embedding norm")
    return vector


def run_batch(
    selections: list[Selection], store: Store, *, encoder: PassageEncoder | None = None
) -> list[dict]:
    applying = encoder is not None
    if applying and any(selection.approved_sha256 is None for selection in selections):
        raise BatchError("apply requires an approved SHA-256 for every selected row")
    results = []
    for selection in selections:
        result = {"id": selection.id, "field": selection.field}
        try:
            snapshot = store.read(selection, include_text=applying)
            if snapshot is None:
                status = "ineligible_or_missing_text"
            else:
                result["input_sha256"] = snapshot.sha256
                if selection.approved_sha256 is None:
                    status = "needs_approval"
                elif snapshot.sha256 != selection.approved_sha256:
                    status = "changed_since_approval"
                elif snapshot.already_current:
                    status = "unchanged"
                elif encoder is None:
                    status = "would_embed"
                elif snapshot.passage is None or passage_hash(snapshot.passage) != snapshot.sha256:
                    status = "input_integrity_failed"
                else:
                    status = store.write(selection, checked_vector(encoder, snapshot.passage))
        except Exception:
            # Tokenizer and HTTP errors can carry text or request data.
            status = "failed"
        results.append({**result, "status": status})
    return results


def load_encoder(assets: Path) -> BGEEncoder:
    try:
        for name, (_, expected) in FILES.items():
            if digest(assets / name) != expected:
                raise BatchError("embedding assets do not match the pinned model")
        return BGEEncoder(assets)
    except BatchError:
        raise
    except Exception:
        raise BatchError("could not load the pinned local model assets") from None


def synthetic_records() -> dict[str, str]:
    """Reuse the evaluation passages and supplement them to reach 30 fictional records."""
    topics = json.loads((ROOT / "evaluation/fixtures/synthetic-zh.json").read_bytes())["topics"]
    extra = json.loads((ROOT / "tests/fixtures/embedding_passages.json").read_bytes())
    records = {}
    for entry in topics + extra:
        topic = entry["id"]
        for index, passage in enumerate(entry["documents"], start=1):
            key = str(uuid5(NAMESPACE_URL, f"fictional-embedding-fixture/{topic}/{index}"))
            records[key] = "虛構見證\n\n" + passage
    return records


def fixture_report(assets: Path) -> dict:
    encoder = load_encoder(assets)
    records = synthetic_records()
    for passage in records.values():
        checked_vector(encoder, passage)
    return {"synthetic_vectors_verified": len(records), "dimension": DIMENSION}


def local_store(confirm_host: str | None, *, apply: bool) -> LocalStore:
    url = os.environ.get("SUPABASE_URL", "")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.username or parsed.password
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment
    ):
        raise BatchError("SUPABASE_URL must identify local Supabase on loopback")
    if apply and confirm_host != parsed.hostname:
        raise BatchError("apply requires the exact local host")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not key or key.startswith("sb_publishable_"):
        raise BatchError("a local Supabase server key is required")
    return LocalStore(url, key)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixtures", action="store_true", help="validate fictional vectors locally")
    mode.add_argument("--manifest", type=Path, help="JSON selection, read-only by default")
    parser.add_argument("--model-assets", type=Path, default=ASSETS)
    parser.add_argument("--apply", action="store_true", help="write the individually approved vectors to the local database")
    parser.add_argument("--confirm-host", help="exact local hostname when applying")
    args = parser.parse_args(argv)

    try:
        if args.fixtures:
            if args.apply or args.confirm_host:
                raise BatchError("fixture verification does not write to Supabase")
            print(json.dumps({"model": MODEL_NAME, "model_version": MODEL_VERSION, **fixture_report(args.model_assets)}))
            return 0

        selections = read_selection(args.manifest)
        if args.apply and any(item.approved_sha256 is None for item in selections):
            raise BatchError("apply requires an approved SHA-256 for every selected row")
        store = local_store(args.confirm_host, apply=args.apply)
        encoder = load_encoder(args.model_assets) if args.apply else None
        results = run_batch(selections, store, encoder=encoder)
        counts = Counter(row["status"] for row in results)
        print(json.dumps({"model": MODEL_NAME, "model_version": MODEL_VERSION,
                          "dry_run": not args.apply, "counts": counts, "items": results}))
        return int(any(row["status"] == "failed" or
                       (args.apply and row["status"] not in {"written", "unchanged"}) for row in results))
    except BatchError as error:
        print(f"REFUSED: {error}")
    except (OSError, ValueError):
        print("REFUSED: could not read the manifest or verify model output")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
