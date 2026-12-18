# Scanned PDF and JPG text extraction (靈友, MUY-49)

Findings and runbook for extracting testimony text verbatim from scanned magazine pages. Measured on 2026-12-12 with synthetic pages, and on 2026-12-16 with five real 靈友 articles from issues 110 (1976), 307 and 311 (see [Real 靈友 articles](#real-靈友-articles)).

## Recommendation

1. **Use the PDF text layer when a page has one.** It is exact. `scanned_text.text_layer_usable` rejects empty or garbage layers.
2. **For scanned pages, read with two local engines and merge them automatically** (`--engines ppocr6,tesseract`, the default).
   - **PP-OCRv6** reads the characters. It ships inside the official `rapidocr` 3.10 wheel, so it runs locally with no model download and no paid API.
   - **Tesseract** (`chi_tra` / `chi_tra_vert`, `tessdata_best`) is the second reader. It is worse on characters but sees the punctuation PP-OCRv6 drops.
   - `merge_text` pairs the two readings line by line (column by column on vertical pages) and settles differences with fixed rules, listed in [Merging two readers](#merging-two-readers).
3. **What stays with a person** is publishing, not transcription: rights stay `pending`, crisis-adjacent or excluded-source text is `held`, and the uncertain spans (where the two readers still differ) are listed in the packet.

## Merging two readers

Measured on 2026-12-16 on the same five real 靈友 articles as below, against reference transcriptions. Bylines (‧name‧) are set aside, and are scored apart.

| Article | Characters | Tesseract alone | PP-OCRv6 alone | Merged | Differences left |
|---|---|---|---|---|---|
| 311 p25 | 394 | 26% | 28% (photo text) | 0.5% | 2: the printed typo 末來 read as 未來 |
| 311 p26 | 515 | 6.1% | 2.3% | **0%, exact** | 0 |
| 307 p4–6 | 1,989 | 4.4% | 1.5% | **0%, exact** | 0 |
| 110 p18 (1976, vertical) | 809 | 10% | 8.5% | 2.0% | 16: 8 are 敎 against my 教, the rest vertical punctuation and one dropped character |
| 110 p24 (1976, vertical) | 680 | 16% | 8.3% | 2.7% | 8: vertical ；：, an ellipsis, a dash, one dropped character |

Rules, each found on these pages:

- PP-OCRv6 reads this type's comma as `·`. A `·` that Tesseract does not also read as `·` becomes `，` (a real middle dot, as in 馬丁·路德, is read by both and stays).
- Punctuation only Tesseract saw is added. On vertical pages this restores most of the marks PP-OCRv6 drops.
- Dots where vertical text has `；` or `：` take Tesseract's mark; six or more dots are an ellipsis `……`.
- A Simplified-only character (随) can't be in a Taiwan print. When Tesseract has its Traditional form (隨), that is used. Old printed forms such as 却 and 册, which conversion tables list as Simplified, are never changed (OpenCC character tables, `opencc-python-reimplemented`).
- A lone `o` among Chinese characters is a `。`.
- Layout: a tier crossed by ruled lines (the 1976 music strip) is decoration; small text on grey or coloured ground is text inside a picture; ‧name‧ is a byline. All three are set aside, not dropped.

What the readers taught about the reference text: PP-OCRv6 was right where my transcription was wrong (却, 册, and a comma at the top of a column). It reads the 1976 type's old forms (敎, 値, 尙), which 120 dpi scans cannot settle by eye, so the 1976 scores are shown both strict and with old and new forms counted as the same.

Still open:

- **末 vs 未** on 311 p25. PP-OCRv6 reads 未 even on a crop of the single character, Tesseract reads 末. Neither re-reading a crop nor drawing both candidates in Noto fonts and matching them (tried, wrong on 大/太) settled it. It is left as an uncertain span.
- **Vertical punctuation both readers miss** (about 1% of the 1976 text). The fixed character grid of 1976 type can find these: every column has a known number of cells, so a column whose text is shorter than its cells is missing marks. A prototype raised one page from 8.5% to 6.1% before the merge, and is not in the pipeline yet.
- PP-OCRv6 is worse than Tesseract on the synthetic salt-and-pepper page (17% against 1.9%). Real 靈友 scans are clean, but a noisy source should be checked before trusting the default.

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

### Real 靈友 articles

Five articles, 4,391 characters in all, scored against reference transcriptions made by reading 2–4× enlarged crops of each page (Claude, in-session). The references still need a person's spot-check before they count as ground truth. Full text stays in `pipeline/work/ly/` (gitignored). The scans embedded in these PDFs are only about 120 dpi (roughly 700×1000 px a page).

| Article | Layout | Characters | Tesseract CER | Exact match | Differences | Covered by a flag | Text flagged |
|---|---|---|---|---|---|---|---|
| 311 p25 | horizontal, stylized title, 2 photos | 394 | 26.4% | no | 15 | 15 | 50% |
| 311 p26 | horizontal | 515 | 6.1% | no | 16 | 16 | 45% |
| 307 p4–6 | horizontal, 3 pages | 1,989 | 4.4% | no | 71 | 71 | 46% |
| 110 p18 | vertical, 2 tiers, photo, music strip | 810 | 10.0% | no | 53 | 52 | 58% |
| 110 p24 | vertical, 2 tiers, photo, music strip | 683 | 16.1% | no | 56 | 56 | 62% |

What this means:

- **OCR alone reaches 100% on none of the five.** Even the best page has about one wrong character in 20.
- **The flags catch almost every error** (210 of 211), but they cover about half of all text, so "check only the flagged spans" saves little. A person or a second reader has to read the whole article against the image.
- **The 311 p25 score is mostly layout:** the stylized bubble title is missed and the photo of a chat screenshot is read as body text. The body text itself is about 3% CER, and most of that is `，` read as `.`.
- **Typical misreads** are look-alike characters (毒→壽, 輔→韓, 婿→嫣, 禱→稿/薦, 眞→真) and old variant forms (眞, 卽, 偸, 却, 着, 爲). The 1976 issue prints these old forms, and verbatim text must keep them.
- **Source typos stay.** 311 p25 prints 末來 where 未來 is meant; the reference keeps 末來.
- **Article boundaries were simpler than the catalog suggested:** both 1976 articles fit on one page, and the facing pages hold other writers' pieces.
- **One article needs a person's review for content:** 110 p24 describes a family member's long-term illness. It is not crisis text, but it is a third party's health detail.
- **Before the fixes below,** the two vertical 1976 pages scored 92–94% CER: the music strip made them look horizontal, and Tesseract joined each top-tier column to the column under it.

### Error types that matter for verbatim text

- PP-OCRv4 `ch` changes Traditional characters to Simplified (特別→特别, 沒→没) and changes **祂→他**. It drops characters missing from its dictionary (詞, 禱, 麼) and reads ，as ’. **Its mean confidence was 0.93 to 0.95 on pages with 13 to 18% CER**, so its confidence cannot gate review. Do not use the bundled v4 `ch` model for this source.
- Tesseract misreads close look-alikes: 祢→祁/祈, 雨→兩, 撇→撒, 契→熹, 菜→萊. Its line confidence roughly tracks quality (0.90 at 1.4% CER, 0.82 at 14%), but no page was error-free.
- EasyOCR drops most CJK punctuation and fails on vertical text.
- Every reader handled headers, footers and page numbers once the layout step set them aside. The caption was set aside on every page that had one.

### Layout handling (`scanned_text.assemble`)

- **Orientation** comes from the page image. Horizontal text leaves blank rows between lines and vertical text leaves blank columns. The page votes band by band, so a strip of music or a photo in one band cannot outvote the text. It was correct on all 10 synthetic pages and all 9 real pages. Choosing by OCR confidence was wrong on two of them.
- **Vertical tiers:** a vertical page is cut into tiers at blank rows that run across the page, and each tier is read on its own, top tier first. Tesseract otherwise reads a column of the top tier and the column beneath it as one line.
- **Columns** are split at the widest vertical gap. Horizontal columns are read left to right, vertical columns right to left. Pieces of one printed line or column are joined back together.
- **Paragraphs** start at an indent or after a short line. Line breaks inside a paragraph are joined without spaces.
- **Set aside, never lost:** running headers and footers (short lines in the top and bottom 8% of the page; a full body line or a large title there stays in the body), page numbers (Arabic or Chinese numerals) and short, small-type lines that look like captions (圖, 照片, 攝). They are listed in the packet and the preview, outside `body`.
- **Low-resolution scans** under about 250 dpi are upscaled to 2000 px wide (at least 3×) with Lanczos. A 3×3 median filter runs only on speckled pages (more than 5% of dark pixels with no dark neighbour): it took the synthetic noisy page from 26% to 1.9% CER, but on the clean 120 dpi 靈友 scans it erased thin strokes. Paper is whitened with autocontrast, and ink is never clipped, because clipping made strokes bold and broke Tesseract.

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
python -m pipeline.scanned_eval pipeline/work/scanned-fixtures --engines ppocr6,tesseract

# Real files, saved locally and kept out of Git
python -m pipeline.scanned_text pipeline/work/pdfs/*.pdf --engines ppocr6,tesseract \
  --sources pipeline/work/sources.json --out pipeline/work/scanned.json --preview pipeline/work/scanned.html
```

`sources.json` maps each file name to its original Dropbox URL from the catalog importer, so the URL travels with the text. Logs print counts and flags only, never page text. Packets and previews must stay under `pipeline/work/` or outside the checkout, and the command refuses anything else.

## Getting the PDFs

`pipeline/canaan_pdfs.py` downloads a bounded set of PDFs from the catalog batch that `importers/canaan_magazine.py` writes. It checks robots.txt (redirects included), rate-limits, resumes, verifies each file is a PDF and records hashes and the original URL. Two facts were found on 2026-12-14 through a browser:

- Every catalog link points at a **whole-issue PDF** (for example 靈友311.pdf), not one article. An article is a page range inside the issue. It starts at the catalog's page number and ends before the next article's page. Printed page numbers can differ from PDF page numbers, so the page-number lines the extractor sets aside are what map one to the other.
- The links are Dropbox share links (`/s/...`), and **Dropbox's robots.txt disallows `/s/` for every agent**. The downloader refuses them, so for now PDFs for review must be saved by a person.

## Not done yet

- **Reaching 100% on real pages.** OCR gets none of the five articles exact. The path that does is a full read against enlarged crops (a person, or Claude as second reader), with every OCR disagreement checked on the image and a person's spot-check at the end. A few characters still need that check: 卽 or 即 in 110 p18, and the old variant forms in general.
- **Photos and decorative titles.** Text found inside photos (311 p25) lands in the body, and bubble-lettered titles are missed. Detecting picture regions and setting their text aside is the next layout fix.
- **`，` read as `.`** on the 311 pages. Fixing it in post-processing would change characters, so it stays a review item.
- **PP-OCRv5** on Colab or a Mac, where its model hosts are reachable. Add it as an engine and compare it with Tesseract on the same pages.
- **Claude reader in code.** It needs a decision on paying for it and on key handling. It would send crops, ask for an exact transcription with uncertain characters marked, and feed `uncertain_spans`, never `body`.
- **Article boundaries.** The packet works per page. Joining pages into an article, and catching the overlapping PDFs Samuel found in issue 301 (pages 19 and 20), still belongs to MUY-49's boundary step.
- **Writing to the database.** `testimony_text apply` accepts only luke54 and donghu drafts. Canaan drafts (`ly…` external IDs) need their own reviewed apply step.

## Source of truth and held-out test (2026-12-17)

Five reference articles were locked with the task owner's rulings. The references use standard
Taiwan forms (敎偸値尙爲却册卽眞着衆羣 become 教偷值尚為卻冊即真著眾群) and fix printed typos
(末來 to 未來, 的的 to 的, 坦城 to 坦誠). The pipeline's `body` keeps the text as read; the
standard forms belong in `processed_body`. The reference texts stay out of Git.

| Set | Articles | Exact |
|---|---|---|
| Tuning set (311 p25, p26; 307 p4–6; 110 p18, p24) | 5 | 5 |
| Held-out, first run before any change | 5 | 0 (CER 1.2% to 8.4%) |
| Held-out after the fixes below | 5 | 1 (311 p29); the rest 0.2% to 2.8% |

The held-out articles are now tuned on too, so the next honest score needs a fresh set.

Run with `TESSDATA_PREFIX_BEST` pointing at the tessdata_best models. With the default fast
models the vertical punctuation recovery loses a few marks on the 1976 pages.

What is still wrong: big decorative titles (one character dropped or misread), 器皿 read as 器目
by both readers, a printed doubled 的, and on the 1976 vertical page dashes, 「」 and a few
characters (祂 read as 神, 餵 as 饌, 敞 as 微).

## Claude tiebreaker on disputed lines (2026-12-18)

Decided with the task owner: Claude reads only the lines where PP-OCRv6 and Tesseract read a
Chinese character differently, never whole pages (`--tiebreak`, `pipeline/tiebreak.py`).

- Each disputed line goes as a small crop with both readings. Claude writes what is printed,
  keeping old forms and printed typos, and says whether it is sure.
- Its line is accepted only when it is sure and stays close to the local reading. Otherwise
  the local reading stays and the page is flagged `tiebreak_unsure` for a person.
- On the 22 benchmark pages it would send about 16 lines a page (344 in all; 30 to 40 on the
  dense 1976 vertical pages). The estimate is roughly $0.05 a page with claude-opus-5-5.
- It can't fix a misreading both programs agree on (迫 read as 追 on 103 p14).
- It needs an Anthropic API credential (`ANTHROPIC_API_KEY` or `ant auth login`) where it runs.

A benchmark rule from the fresh batch: a line with a same-size neighbour that shares most of
its width is paragraph text, even on a tinted background (靈友 319 p8's watercolor wash).

## Handoff (2026-12-18)

Status of MUY-49 (Samuel's ticket, worked on by Mu An's Claude on branch
`claude/project-thread-u69j43`). The branch is pushed. There is no PR yet and nothing is
posted to Linear.

**Done**
- `pipeline/scanned_text.py`: PP-OCRv6 (bundled in `rapidocr`) plus Tesseract
  (`chi_tra`/`chi_tra_vert`, tessdata_best), merged line by line. It handles vertical tiers and
  orientation, recovers dropped vertical cells (`pipeline/vertical_cells.py`), sets aside photo
  text and captions, reads old right-to-left titles, and flags pages for review.
- `pipeline/tiebreak.py` (`--tiebreak`): Claude reads only the lines the two readers dispute.
  The task owner approved it as an optional paid step. It's tested offline and **not yet run on
  real pages**.
- `pipeline/scanned_benchmark.py`: 13 articles, 11,449 characters. Last local score with no
  tiebreaker: **6/13 exact, CER 1.00%**. Tuning set 5/5 exact. Held 311 p27 0.58%, 311 p29
  exact, 307 p10 0.19%, 307 p18–19 0.32%, 110 p25 2.77%. Fresh (untuned) 103 1.00%,
  150 2.01%, 319 3.06%.

**Conventions (decided; don't ask the task owner again, he doesn't want per-article rulings)**
- References use standard Taiwan forms and fix obvious printed typos (末來 to 未來, 的的 to 的,
  坦城 to 坦誠). The pipeline's `body` keeps the text as read; standard forms go to `processed_body`.
- Headings and editor's notes count as text. Photo captions, page numbers and 1976 bylines don't.
- Variant forms (够/夠, 裏/裡, 啓/啟, 朶/朵) count as equal when scoring.

**Setting up the private benchmark data (not in Git)**
- PDFs: `pipeline/work/ly/pdf/靈友{103-14,110,150-10,307,311,319-8}.pdf`. The task owner
  saved them by hand in ~/Downloads on his Mac. Dropbox `/s/` links disallow automated download.
- References: unpack `lingyou-benchmark-refs.tar.gz` (the project's shared files, `ocr/benchmark/`)
  into `pipeline/work/ly/`. That gives `truth/standard/*.txt`.
- Then run `python -m pipeline.scanned_benchmark` (add `--diffs` for snippets).

**Next**
1. Run the benchmark with `--tiebreak` on the task owner's Mac. Clone this branch, install
   `pipeline/requirements-ocr.txt` and Tesseract with `chi_tra` (Homebrew), copy in the
   private data, and run `ant auth login`. This has not been done yet.
2. Catalog title hint: the canaan.org.tw catalog matches the printed title on 8 of 10 articles.
   Use it only when the OCR title is a close but shorter match (fixes 103, 150, 307 p10 and
   307 p18 titles).
3. Errors both readers make, which the tiebreaker can't see: 迫 read as 追 on 103. 1976
   vertical dashes and 「」 are still missed on 110 p25.
4. After any tuning on the fresh set, get a new untuned batch for an honest score.
5. Then a trial on one whole issue. Then the PR for MUY-49 (needs the task owner's say;
   reviewer `muyishen2040` unless told otherwise) and a Linear handoff comment.

**Pitfalls**
- Run with `TESSDATA_PREFIX_BEST` pointing at tessdata_best. The default fast models lose
  vertical punctuation.
- Don't install the unofficial `onnxocr-ppocrv5` package (blocked). Use `rapidocr==3.10.1`.
- In ~/Downloads on the task owner's Mac, touch only the 靈友 PDFs.
