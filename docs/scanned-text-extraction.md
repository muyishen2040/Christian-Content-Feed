# Scanned PDF and JPG text extraction (靈友, MUY-49)

Findings and runbook for extracting testimony text verbatim from scanned magazine pages. Measured on 2026-12-12 with synthetic pages only: the 靈友 PDFs (canaan.org.tw, Dropbox) were not reachable from the work environment, so **no real page has been measured yet**.

## Recommendation

1. **Use the PDF text layer when a page has one.** It is exact. `scanned_text.text_layer_usable` rejects empty or garbage layers.
2. **For scanned pages, use two independent readers and let a person settle every place where they differ.**
   - Primary, local and free: PaddleOCR **PP-OCRv5** (Samuel's MUY-49 choice; it has Traditional Chinese). Its models could not be downloaded here, so it still needs measuring on a Mac or Colab. Until then, Tesseract `chi_tra` with the `tessdata_best` model is the measured local engine.
   - Second reader: Claude vision on enlarged crops of the text block. It was the most accurate reader on degraded and vertical pages in a blind test (below). It is a second opinion only. Its text never replaces `body` unasked, because a language model can quietly turn a rare character into a common one.
3. **`body` is the primary reader's characters, unchanged.** OCR misreads stay in `body` until a person fixes them against the page image. Corrections go in `processed_body` later, never in `body`.
4. **Every scanned page goes to a person.** `ready` only means "no OCR warnings". Crisis-adjacent or excluded-source text is `held`, and rights stay `pending`.

Whether to pay for the Claude second reader is Daniel's and Samuel's call. MUY-49 asks to avoid a mandatory paid API (see [Cost and speed](#cost-and-speed)).

## Accuracy

Character error rate (CER) is edit distance divided by the reference length. Whitespace is ignored and full and half width are folded together. Punctuation counts. Lower is better.

### Synthetic pages with meaningful text

The pages are fictional testimonies written for this test (`pipeline/fixtures/scanned/pages.json`). Each page has a running header and a page number, rendered at 300 dpi. The degraded page is 150 dpi, blurred, rotated 1.2°, noisy and yellowed.

| Page | Tesseract `chi_tra` (best) | PP-OCRv4 `ch` (RapidOCR) | EasyOCR `ch_tra` |
|---|---|---|---|
| One column, clean | **1.4%** | 13.5% | 12.1% |
| Two columns, header, footer | **1.6%** | 13.2% | 12.9% |
| Vertical, right to left | 14.3% | 18.4% | fails (100%) |
| Degraded scan, PNG / JPEG q35 | **1.9% / 3.8%** | 16.2% | 25.2% |
| Photo caption | 4.0% (title missed) | 15.6% | 11.6% |
| PDF with text layer | 0% (text layer, no OCR) | | |

Claude vision is not in this table: the text was written in the same session, so its reading would not be blind.

### Blind pages of random Traditional characters

Each page holds about 130 random characters from the Big5 common-character range, plus punctuation. Nobody knew the text while reading, and random characters give a reader no help from context. The numbers are pessimistic for every reader, but the comparison is fair.

| Page | Claude vision (Opus 5.5, read in this session) | Tesseract | PP-OCRv4 |
|---|---|---|---|
| Clean, whole page | **1.6%** | 24.8% | 40.0% |
| Degraded, whole page | **9.1%** | 81.1% | 64.4% |
| Degraded, text block cropped and enlarged 2× | **3.8%** | 26.9% | 44.6% |
| Vertical, whole page | **9.2%** | 41.2% | 61.8% |

Claude read the vertical page in the correct order. Its errors were look-alike rare characters (伕→佚, 簣→簀, 擂→播). Cropping and enlarging the text block cut its degraded-page error by more than half, so the pipeline should send crops, not whole pages. These Claude numbers come from this session's model reading the images. The API pipeline is not built yet, so treat them as indicative.

### Error types that matter for verbatim text

- PP-OCRv4 `ch` changes Traditional characters to Simplified (特別→特别, 沒→没) and changes **祂→他**. It drops characters missing from its dictionary (詞, 禱, 麼) and reads ，as ’. **Its mean confidence was 0.93 to 0.95 on pages with 13 to 18% CER**, so its confidence cannot gate review. Do not use the bundled v4 `ch` model for this source.
- Tesseract misreads close look-alikes: 祢→祁/祈, 雨→兩, 撇→撒, 契→熹, 菜→萊. Its line confidence roughly tracks quality (0.90 at 1.4% CER, 0.82 at 14%), but no page was error-free.
- EasyOCR drops most CJK punctuation and fails on vertical text.
- Every reader handled headers, footers and page numbers once the layout step set them aside. The caption was set aside on every page that had one.

### Layout handling (`scanned_text.assemble`)

- **Orientation** comes from the page image. Horizontal text leaves blank rows between lines and vertical text leaves blank columns. It was correct on all 10 test pages. Choosing by OCR confidence was wrong on two of them.
- **Columns** are split at the widest vertical gap. Horizontal columns are read left to right, vertical columns right to left. Pieces of one printed line or column are joined back together.
- **Paragraphs** start at an indent or after a short line. Line breaks inside a paragraph are joined without spaces.
- **Set aside, never lost:** running headers and footers (top and bottom 8% of the page), page numbers (Arabic or Chinese numerals) and short, small-type lines that look like captions (圖, 照片, 攝). They are listed in the packet and the preview, outside `body`.
- **Low-resolution scans** under about 250 dpi get a 3×3 median filter, then an upscale to 2000 px wide. That took the degraded page from 26% to 1.9% CER with Tesseract. Paper is whitened with autocontrast, and ink is never clipped, because clipping made strokes bold and broke Tesseract.

## Confidence and review flags

Each page in the packet has these fields:

| Field | Meaning |
|---|---|
| `confidence` | character-weighted mean recognizer confidence (1.0 for a text layer) |
| `low_confidence_lines` | lines under 0.80, with their text, for the reviewer |
| `agreement` | 1 − CER between the two readers |
| `uncertain_spans` | each place the readers differ, with context; the preview highlights them |
| `flags` | `ocr`, `low_page_confidence` (<0.90), `many_low_confidence_lines` (>10% of lines), `some_low_confidence_lines`, `engines_disagree` (agreement <0.97), `vertical_text`, `multi_column`, `caption_set_aside`, `little_text`, plus `crisis_adjacent` / `excluded_source` from `importers.common.classify` |
| `state` | `held` (crisis or excluded source), `needs_review` (any of the flags above that signal uncertainty), else `ready` |

The thresholds were tuned on synthetic pages, so recheck them on real pages. With PP-OCRv4 as the second reader, almost every page shows `engines_disagree`, because that reader is poor. Agreement only becomes a useful signal with two good readers, such as PP-OCRv5 or Tesseract plus Claude.

## Cost and speed

| Reader | Speed (4-core CPU) | Cost |
|---|---|---|
| Text layer | 0.2 s/page | free |
| Tesseract `chi_tra` best | 3 to 7 s/page | free |
| PP-OCRv4 via RapidOCR | 3 to 6 s/page | free |
| PP-OCRv5 (not measured) | GPU or Colab recommended | free |
| Claude vision, Opus 5.5 | estimated 10 to 30 s/page | about $0.04/page (about 1.6k image tokens in, 1.5k text tokens out, at $4/$20 per million tokens) |
| Claude vision, Sonnet 5.5 | estimated 10 to 30 s/page | about $0.02/page; accuracy not measured |

The Message Batches API halves the Claude price. As a rough scale, 1,000 pages cost about $40 on Opus 5.5, or $20 with batches. Only pages from articles picked as testimonies need reading, not all 350 issues. A Claude reader needs an API key or sign-in in the runner's environment. Setting that up is a secrets decision for a person.

## Runbook

```sh
pip install -r pipeline/requirements-ocr.txt      # plus a system Tesseract with chi_tra / chi_tra_vert
export TESSDATA_PREFIX_BEST=/path/to/tessdata_best  # optional, more accurate models

# Synthetic check (safe to print: fictional text only)
python -m pipeline.scanned_fixtures --out pipeline/work/scanned-fixtures
python -m pipeline.scanned_eval pipeline/work/scanned-fixtures --engines tesseract,paddle

# Real files, saved locally and kept out of Git
python -m pipeline.scanned_text pipeline/work/pdfs/*.pdf --engines tesseract,paddle \
  --sources pipeline/work/sources.json --out pipeline/work/scanned.json --preview pipeline/work/scanned.html
```

`sources.json` maps each file name to its original Dropbox URL from the catalog importer, so the URL travels with the text. Logs print counts and flags only, never page text. Packets and previews must stay under `pipeline/work/` or outside the checkout, and the command refuses anything else.

## Getting the PDFs

`pipeline/canaan_pdfs.py` downloads a bounded set of PDFs from the catalog batch that `importers/canaan_magazine.py` writes. It checks robots.txt (redirects included), rate-limits, resumes, verifies each file is a PDF and records hashes and the original URL. Two facts were found on 2026-12-14 through a browser:

- Every catalog link points at a **whole-issue PDF** (for example 靈友311.pdf), not one article. An article is a page range inside the issue. It starts at the catalog's page number and ends before the next article's page. Printed page numbers can differ from PDF page numbers, so the page-number lines the extractor sets aside are what map one to the other.
- The links are Dropbox share links (`/s/...`), and **Dropbox's robots.txt disallows `/s/` for every agent**. The downloader refuses them, so for now PDFs for review must be saved by a person.

## Not done yet

- **Real 靈友 pages.** Download needs `www.canaan.org.tw`, `www.dropbox.com` and `dl.dropboxusercontent.com` on the environment's allow list, or files saved by a person. After that, hand-check 5 to 10 pages (recent, old scan, vertical, two columns) and rerun the numbers.
- **PP-OCRv5** on Colab or a Mac, where its model hosts are reachable. Add it as an engine and compare it with Tesseract on the same pages.
- **Claude reader in code.** It needs a decision on paying for it and on key handling. It would send crops, ask for an exact transcription with uncertain characters marked, and feed `uncertain_spans`, never `body`.
- **Article boundaries.** The packet works per page. Joining pages into an article, and catching the overlapping PDFs Samuel found in issue 301 (pages 19 and 20), still belongs to MUY-49's boundary step.
- **Writing to the database.** `testimony_text apply` accepts only luke54 and donghu drafts. Canaan drafts (`ly…` external IDs) need their own reviewed apply step.
