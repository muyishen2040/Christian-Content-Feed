import json
from dataclasses import replace

import pytest

from embed_testimonies import (
    DIMENSION,
    MODEL_VERSION,
    STAGING_HOST,
    BatchError,
    Input,
    Selection,
    StagingStore,
    passage_hash,
    read_selection,
    run_batch,
    staging_store,
    synthetic_records,
)

ID = "00000000-0000-4000-8000-000000000001"
PASSAGE = "Fictional title\n\nFictional opening."
SELECTED = Selection(ID, "body", passage_hash(PASSAGE))


class Encoder:
    def __init__(self):
        self.calls = []

    def encode(self, text, kind):
        self.calls.append((text, kind))
        return [1.0] + [0.0] * (DIMENSION - 1)


class MemoryStore:
    def __init__(self, passage=PASSAGE):
        self.passage = passage
        self.stored = None
        self.eligible = True
        self.read_text = []
        self.writes = 0

    def read(self, selection, *, include_text):
        self.read_text.append(include_text)
        if not self.eligible:
            return None
        content_hash = passage_hash(self.passage)
        approved_passage = self.passage if include_text and content_hash == selection.approved_sha256 else None
        return Input(content_hash, approved_passage, self.stored == content_hash)

    def write(self, selection, vector):
        assert len(vector) == DIMENSION
        self.writes += 1
        self.stored = selection.approved_sha256
        return "written"


def test_dry_run_reports_hash_and_never_reads_text_or_writes():
    store = MemoryStore()
    report = run_batch([replace(SELECTED, approved_sha256=None)], store)
    assert report == [{"id": ID, "field": "body", "input_sha256": SELECTED.approved_sha256, "status": "needs_approval"}]
    assert run_batch([SELECTED], store)[0]["status"] == "would_embed"
    assert store.read_text == [False, False]
    assert store.writes == 0


def test_apply_uses_passage_mode_skips_duplicates_and_requires_new_approval_after_edits():
    store = MemoryStore()
    model = Encoder()
    assert run_batch([SELECTED], store, encoder=model)[0]["status"] == "written"
    assert run_batch([SELECTED], store, encoder=model)[0]["status"] == "unchanged"
    store.passage += " Newly approved revision."
    assert run_batch([SELECTED], store, encoder=model)[0]["status"] == "changed_since_approval"
    revised = replace(SELECTED, approved_sha256=passage_hash(store.passage))
    assert run_batch([revised], store, encoder=model)[0]["status"] == "written"
    assert store.writes == 2
    assert model.calls == [(PASSAGE, "passage"), (store.passage, "passage")]


def test_apply_refuses_missing_approval_and_skips_ineligible_records():
    store = MemoryStore()
    model = Encoder()
    with pytest.raises(BatchError, match="approved SHA-256"):
        run_batch([replace(SELECTED, approved_sha256=None)], store, encoder=model)
    assert store.read_text == []
    store.eligible = False
    assert run_batch([SELECTED], store, encoder=model)[0]["status"] == "ineligible_or_missing_text"
    assert model.calls == []
    assert store.writes == 0


def test_model_errors_show_only_fixed_status(monkeypatch):
    store = MemoryStore()
    model = Encoder()

    def fail(text, kind):
        raise ValueError(text)

    monkeypatch.setattr(model, "encode", fail)
    result = run_batch([SELECTED], store, encoder=model)
    assert result[0]["status"] == "failed"
    assert PASSAGE not in str(result)
    assert store.writes == 0


def test_manifest_rejects_duplicates_and_invalid_fields(tmp_path):
    file = tmp_path / "selection.json"
    selection = {"id": ID, "field": "body", "approved_sha256": SELECTED.approved_sha256}
    file.write_text(json.dumps([selection]), encoding="utf-8")
    assert read_selection(file) == [SELECTED]
    file.write_text(json.dumps([selection, selection]), encoding="utf-8")
    with pytest.raises(BatchError, match="duplicate"):
        read_selection(file)
    file.write_text(json.dumps([{**selection, "field": "title"}]), encoding="utf-8")
    with pytest.raises(BatchError, match="input field"):
        read_selection(file)


def test_database_rpcs_send_the_approved_hash_and_vector_without_raw_text(monkeypatch):
    store = StagingStore("sb_secret_synthetic")
    requests = []

    def rpc(name, data):
        requests.append((name, data))
        if name == "read_testimony_embedding_input":
            return [{"input_sha256": SELECTED.approved_sha256, "passage": None, "already_current": False}]
        return "written"

    monkeypatch.setattr(store, "rpc", rpc)
    store.read(SELECTED, include_text=False)
    store.read(SELECTED, include_text=True)
    store.write(SELECTED, [1.0] + [0.0] * (DIMENSION - 1))
    assert requests[0][1]["p_approved_sha256"] is None
    assert requests[1][1]["p_approved_sha256"] == SELECTED.approved_sha256
    assert requests[1][1]["p_model_version"] == MODEL_VERSION
    assert len(json.loads(requests[2][1]["p_embedding"])) == DIMENSION
    assert PASSAGE not in str(requests)


def test_write_guard_uses_exact_staging_host(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://production.example")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    with pytest.raises(BatchError, match="staging project"):
        staging_store(STAGING_HOST, apply=True)
    monkeypatch.setenv("SUPABASE_URL", "https://" + STAGING_HOST)
    with pytest.raises(BatchError, match="exact staging host"):
        staging_store(None, apply=True)
    assert isinstance(staging_store(STAGING_HOST, apply=True), StagingStore)


def test_fixture_selection_contains_30_distinct_fictional_passages():
    records = synthetic_records()
    assert len(records) == len(set(records.values())) == 30
