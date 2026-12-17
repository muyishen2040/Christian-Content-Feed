"""Stage 5 (optional): language-model suggestions for each segmented article.

The model suggests a short Traditional Chinese summary, labels from the fixed vocabulary in
taxonomy.py, whether the article is a testimony, and cautious corrections of obvious OCR errors.
Everything it returns is a suggestion for a reviewer:

- the response must be one JSON object; anything else is recorded as `invalid_model_output` and
  the article keeps its text with no suggestions (the prototype's page-6 failure);
- labels outside the vocabulary are dropped and flagged;
- a correction is kept only if its `original` appears verbatim in the text; others are listed as
  rejected, so nothing the model invents reaches the reviewer as if it were in the source;
- corrections are never applied to the text (the prototype's model wanted to change the natural
  expression 「來電」);
- input longer than `max_chars` is cut and flagged `model_input_truncated`.

The backend is any OpenAI-compatible chat endpoint (for example vLLM or llama.cpp's server running
the MUY-49 candidate model on Colab, or a local server). No paid API is required. Held articles
(crisis-adjacent or excluded-source terms) are never sent to a model.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

from pipeline.taxonomy import TAXONOMY

from .checkpoint import Store, sha256_json

ORGANIZER_VERSION = "organize/0.1"
TESTIMONY_VALUES = {"testimony", "not_testimony", "unsure"}
SUMMARY_MAX = 150

PROMPT = """你是協助編輯審閱教會刊物文章的助理。以下是一篇《靈友》雙月刊文章經 OCR 擷取的文字，可能有錯字或斷行。
請只根據文章內容回答，不要補充文章沒有的資訊。只輸出一個 JSON 物件，不要其他文字：
{{
  "summary_zh_hant": "60 到 120 字的繁體中文摘要，第三人稱，不寫人名",
  "labels": ["從下列代碼中選 0 到 3 個：{labels}"],
  "testimony": "testimony（作者親身經歷神作為的第一人稱見證）、not_testimony（講道、新聞、公告、詩歌等）或 unsure",
  "testimony_reason": "一句話說明理由",
  "corrections": [{{"original": "文中原樣出現的錯字片段", "suggestion": "建議的寫法", "reason": "為何判斷是 OCR 錯誤"}}]
}}
只有在明顯是 OCR 辨識錯誤時才提出 corrections；自然的用語、方言或作者的寫法不要改。沒有把握就不要提出。

標題：{title}

文章：
{text}"""


class LlmBackend(Protocol):
    def complete(self, prompt: str) -> tuple[str, str | None]:
        """Return (response text, model id reported by the server)."""


class OpenAICompatible:
    """POST {base_url}/chat/completions. The optional key is read from an environment variable
    named by the caller, never from arguments or files."""

    def __init__(self, base_url: str, model: str, api_key_env: str | None = None, timeout: float = 300.0,
                 post: Callable[[str, dict, dict, float], dict] | None = None) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self.timeout = model, timeout
        self._key = os.environ.get(api_key_env) if api_key_env else None
        self._post = post or _post_json

    def complete(self, prompt: str) -> tuple[str, str | None]:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        body = {"model": self.model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]}
        data = self._post(self.url, body, headers, self.timeout)
        return data["choices"][0]["message"]["content"] or "", data.get("model") or self.model


def _post_json(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (operator-supplied endpoint)
        return json.loads(resp.read().decode("utf-8"))


def parse_response(raw: str) -> dict | None:
    """The single JSON object in a response (code fences and <think> blocks tolerated), or None."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def validate(value: dict, source_text: str) -> tuple[dict, list[str]]:
    """Keep only well-formed suggestions. Returns (suggestions, problems)."""
    problems: list[str] = []
    summary = value.get("summary_zh_hant")
    if not isinstance(summary, str) or not summary.strip():
        problems.append("missing_summary")
        summary = ""
    elif len(summary) > SUMMARY_MAX:
        problems.append("summary_too_long")
    labels_in = value.get("labels") if isinstance(value.get("labels"), list) else []
    labels = [x for x in labels_in if isinstance(x, str) and x in TAXONOMY]
    if len(labels) != len(labels_in):
        problems.append("unknown_labels_dropped")
    testimony = value.get("testimony")
    if testimony not in TESTIMONY_VALUES:
        problems.append("invalid_testimony_value")
        testimony = "unsure"
    reason = value.get("testimony_reason") if isinstance(value.get("testimony_reason"), str) else ""
    kept, rejected = [], []
    for c in value.get("corrections") if isinstance(value.get("corrections"), list) else []:
        if not (isinstance(c, dict) and isinstance(c.get("original"), str) and isinstance(c.get("suggestion"), str)):
            rejected.append({"correction": c, "why": "malformed"})
        elif not c["original"] or c["original"] not in source_text:
            rejected.append({"correction": c, "why": "original_not_in_text"})
        elif c["original"] == c["suggestion"]:
            continue
        else:
            kept.append({"original": c["original"], "suggestion": c["suggestion"],
                         "reason": c.get("reason") if isinstance(c.get("reason"), str) else "",
                         "status": "needs_review"})
    if rejected:
        problems.append("corrections_rejected")
    return {"summary": summary, "labels": labels, "testimony": testimony, "testimony_reason": reason,
            "corrections": kept, "rejected_corrections": rejected}, problems


def organize_article(seg: dict, title: str, llm: LlmBackend, max_chars: int = 6000) -> dict:
    text = seg.get("candidate_text") or ""
    truncated = len(text) > max_chars
    prompt = PROMPT.format(labels="、".join(TAXONOMY), title=title, text=text[:max_chars])
    out: dict = {"model_input_truncated": truncated, "model_input_chars": min(len(text), max_chars),
                 "errors": ["model_input_truncated"] if truncated else []}
    try:
        raw, model = llm.complete(prompt)
    except Exception as exc:  # noqa: BLE001 (record and continue with the next article)
        out["errors"].append(f"model_call_failed: {type(exc).__name__}")
        out["model"] = None
        return out
    out["model"] = model
    out["raw_response"] = raw  # private checkpoint only; never logged
    value = parse_response(raw)
    if value is None:
        out["errors"].append("invalid_model_output")
        return out
    suggestions, problems = validate(value, text)
    out.update(suggestions)
    out["errors"] += problems
    return out


def run(manifest: dict, work_dir: Path, llm: LlmBackend, model_label: str, max_chars: int = 6000,
        force: bool = False) -> dict:
    segs = Store(work_dir, "segment")
    store = Store(work_dir, "organize")
    stats = {"organized": 0, "reused": 0, "skipped": 0, "invalid_output": [], "truncated": 0, "failed_calls": []}
    for a in manifest["articles"]:
        aid = a["article_id"]
        seg = segs.load(aid)
        if not seg or seg.get("held") or not seg.get("candidate_text"):
            stats["skipped"] += 1
            continue
        input_sha = sha256_json([ORGANIZER_VERSION, model_label, max_chars, seg.get("input_sha")])
        if not force and store.fresh(aid, input_sha):
            stats["reused"] += 1
            continue
        rec = {"article_id": aid, "input_sha": input_sha, "organizer_version": ORGANIZER_VERSION,
               **organize_article(seg, a["title"], llm, max_chars)}
        if any(e.startswith("model_call_failed") for e in rec["errors"]):
            rec["input_sha"] = None  # a failed call is retried on the next run
        store.save(aid, rec)
        stats["organized"] += 1
        stats["truncated"] += int(rec["model_input_truncated"])
        if "invalid_model_output" in rec["errors"]:
            stats["invalid_output"].append(aid)
        if any(e.startswith("model_call_failed") for e in rec["errors"]):
            stats["failed_calls"].append(aid)
    return stats
