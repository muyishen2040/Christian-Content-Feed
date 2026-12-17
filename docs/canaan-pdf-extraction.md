# 靈友 PDF extraction (MUY-49)

`pipeline/canaan_pdf` turns 靈友雙月刊 article PDFs into reviewable story candidates: two private CSVs with the original page text, a candidate article text split at article boundaries, ordered sections, flags for anything uncertain, and optional language-model suggestions. It does not write to a database, publish, approve, or embed anything. Rights and review status stay `pending` in every row.

## What each stage does

| Stage | What it does | Checkpoint |
|---|---|---|
| `discover` | Reads the catalog (live or from saved `range<N>.html` pages) through `importers/canaan_magazine.py`. Uses the same `external_id` as the catalog drafts. Estimates each article's last page from the next article in the same issue. Skips titles the shared filter rejects and holds crisis-adjacent titles by id, unless `--include-all`. | `manifest.json` |
| `download` | Fetches each PDF over https (Dropbox links get `dl=1`). Checks robots.txt on every host, including redirect targets, for our agent and the AI crawlers. Accepts only a complete PDF under 40 MB. | `download/`, `pdfs/` |
| `extract` | Uses a page's embedded text when it is readable. Sends empty or garbled pages to OCR if a backend is set, and flags them if not. Records the method and OCR confidence per page. | `extract/` |
| `segment` | Finds the catalog title in the text. Sets aside text before it (usually the previous article's ending) and text after the next article's title. Flags pages that are near-identical to a neighbouring PDF's page. Sets aside page numbers, running headers and captions. Groups the rest into ordered sections under the original headings. Flags missing titles, page-count mismatches, low OCR confidence and garbled text. Holds articles with crisis or excluded-source terms. | `segment/` |
| `organize` | Optional. Asks a language model for a summary, labels from `taxonomy.py`, a testimony call and cautious OCR corrections. Validates the JSON, drops unknown labels, rejects corrections whose original text is not in the article, and never applies corrections. | `organize/` |
| `export` | Writes `articles.csv` and `sections.csv` (UTF-8 with BOM). Held articles get ids, links and flags but no text. | `export/` |

Raw page text is never changed. The candidate text only joins wrapped lines and leaves out what was set aside; every set-aside part is kept in its own column, so a reviewer can put anything back.

## Running a batch

Keep the work directory under `pipeline/work/` (gitignored). The output holds full article text, so it stays private and out of Git, chat and logs.

```sh
python -m pip install -r pipeline/requirements.txt

# Issue 301 (Samuel's test issue), embedded text only, no model:
python -m pipeline.canaan_pdf run --issue 301 --work pipeline/work/canaan_pdf --confirm-private-review

# Same, with OCR for scanned pages and model suggestions from a local OpenAI-compatible server:
python -m pipeline.canaan_pdf run --issue 301 --work pipeline/work/canaan_pdf --confirm-private-review \
  --ocr paddle --llm-url http://127.0.0.1:8000/v1 --llm-model MODEL_ID
```

Stages can also run one at a time (`discover`, `download`, `extract`, `segment`, `organize`, `export`). Each prints one JSON line of counts and article ids, never titles or text.

**Resuming.** Rerun the same command. Each stage skips articles whose checkpoint was built from the same input, and a failed download or model call is retried. `--force` rebuilds one stage. Changing the OCR backend, model or `--max-chars` rebuilds only the affected stages.

**Network.** The catalog is on `www.canaan.org.tw` and the PDFs are Dropbox links (`www.dropbox.com`, which redirects file downloads to a `*.dl.dropboxusercontent.com` host). A cloud environment on Limited network needs these hosts allowed, plus the model server if it is remote. robots.txt is still checked on each host; if Dropbox's rules block our agent or an AI crawler, the download stage reports `robots_disallowed` per article and stops there.

## OCR setup (optional)

`--ocr paddle` runs `python -m pipeline.canaan_pdf.ocr_paddle` once per PDF in a separate process, so the model's memory is freed after each file. It needs `pdftoppm` (poppler-utils) and PaddleOCR 3.x with its paddle runtime, which are not in `pipeline/requirements.txt`:

```sh
python -m pip install paddlepaddle paddleocr   # see PaddleOCR's install guide for the GPU build
sudo apt-get install -y poppler-utils          # macOS: brew install poppler
```

It uses the PP-OCRv5 mobile detection and recognition models from the prototype. The confidence it records is the engine's own score, not accuracy; pages below 0.85 are flagged for a closer look. The OCR worker has not yet been run against real 靈友 PDFs in CI or in this branch's tests (tests use a fake backend).

## Model setup (optional)

Any OpenAI-compatible chat endpoint works, with no paid API: for example vLLM or llama.cpp's server on Colab or a local machine, running the ticket's candidate model (Qwen3.5-4B, 4-bit) or another. Pass `--llm-model` as the id the server expects; it is recorded in each row with the id the server reports. If the server needs a key, put it in an environment variable and pass the variable's name with `--llm-key-env`. Input longer than `--max-chars` (default 6000) is cut and flagged `model_input_truncated`.

## Reviewing the CSVs

1. Open `articles.csv` next to the original PDF (`source_url`).
2. Read `boundary_and_quality_flags` first. `text_before_title_set_aside`, `next_article_title_found_text_after_it_set_aside`, `shares_page_with_*`, `title_not_found` and `uncertain_*` mean the article boundary needs checking. Compare `candidate_text` with `raw_text`, `leading_text_set_aside` and `trailing_text_set_aside`.
3. Check each section in `sections.csv` against the pages listed in `pdf_pages`.
4. Treat every model column as a suggestion. `ocr_correction_suggestions` are never applied; `rejected_model_corrections` lists ones whose original text was not found.
5. Rights and review decisions are made by a person in the review process, not in these files.

## Limits

- Boundary detection relies on the catalog title appearing in the text. Titles that OCR misreads badly are flagged `title_not_found` rather than guessed.
- Heading detection is a layout heuristic (short line, no closing punctuation, after a sentence end, followed by a long line). Headings it misses stay inside the section text.
- Author names are not stored, as in the catalog importer.
- `testimonies.body` holds one text value. Storing raw OCR and cleaned text separately in the database is a separate schema change (see MUY-51's raw/processed design).
