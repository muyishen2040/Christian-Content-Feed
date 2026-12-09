# Content pipeline

Source-specific importers for approved sources. They produce JSON batches shaped like the Supabase `sources` and `testimonies` tables (MUY-12). Importers never write to a database and never publish anything: every row is `review_status = pending`, `rights_status = pending`, `publication_status = draft`.

## Testimony text

Keep the original article text for review and downstream processing. Preserve source attribution, the original URL and review status. Keep full text in private working files or a restricted database, and out of Git, public fixtures and logs.

The MUY-51 migration keeps the original extracted text in `testimonies.body` and adds `processed_body` for formatted text. Both columns are private. The public `published_testimonies` view still serves metadata.

### Add article text to staging drafts

This workflow supports the existing 水深之處 and 東湖禮拜堂 HTML drafts. Either teammate can ask Codex or Claude Code to run the same commands. First use the metadata loader if a draft does not exist. Confirm permission for storing the article text before preparing a real batch. Publication and embedding require their own review.

1. Create a private working directory such as `pipeline/work/`. Make `inputs.json` a JSON array of 1–50 staging draft IDs, external IDs, or exact source URLs. For example, `["luke54-900001", "donghu-910001"]` uses fictional IDs.
2. In your local shell, set `SUPABASE_URL` to the staging API URL and load the staging `SUPABASE_SECRET_KEY` from your normal secret store. A legacy `SUPABASE_SERVICE_ROLE_KEY` also works. Keep keys out of command arguments, chat, and working files.
3. Prepare a packet and generate a private HTML review. Open the HTML locally and check the original against the processed text, including paragraph breaks, heading levels, personal details, and completeness. Use the reason labels to identify drafts that need extra review. The command honors robots.txt and refuses redirects, ambiguous pages, or extraction outside the expected article container.

```sh
python -m pipeline.testimony_text prepare pipeline/work/inputs.json --out pipeline/work/articles.json --confirm-host ejvymlkjxcupnkxtzdtv.supabase.co --confirm-storage-rights
python -m pipeline.testimony_text preview pipeline/work/articles.json --out pipeline/work/review.html
```

The JSON includes the extractor version and the source and draft IDs. Preparation can report a failed article while still producing a packet for the rest of the batch. Formatting preserves the original words. If you adjust paragraph breaks or Markdown headings in `processed_body`, generate a fresh preview with a new filename. Keep `body` unchanged. Review each selected row and copy the SHA-256 from the preview. Rows marked `held` or `failed` stay out of the write.

4. After the MUY-51 migration is deployed to staging, apply the selected rows. Pass one `--select` per reviewed external ID. Keep the ID-only results with the batch for a rerun or handoff.

```sh
python -m pipeline.testimony_text apply pipeline/work/articles.json --reviewed-sha256 REVIEWED_SHA256 --select luke54-900001 --confirm-host ejvymlkjxcupnkxtzdtv.supabase.co --confirm-storage-rights
```

The command fills empty text fields on existing drafts only. If either field is already populated, the draft changed, or the record is no longer eligible, it reports a skip. Existing text, review, rights and publication status stay intact. The same workflow applies to each later batch.

## Work boundaries

[MUY-16](https://linear.app/muyishen4020/issue/MUY-16) covers the metadata loader and its staging verification. [MUY-50](https://linear.app/muyishen4020/issue/MUY-50) adds metadata-only discovery for 水深之處 and 東湖禮拜堂. Its title and description filters do not replace full-article or human review; imported candidates remain unpublished drafts.

[MUY-51](https://linear.app/muyishen4020/issue/MUY-51) covers extracting and preserving permitted HTML article text, safe enrichment of existing drafts, and content-based review. [MUY-49](https://linear.app/muyishen4020/issue/MUY-49) covers Canaan PDF/OCR. Coordinate shared normalization and tagging with [MUY-17](https://linear.app/muyishen4020/issue/MUY-17).

## Working files

Batches, enriched batches and sidecars hold real imported titles and links. Keep them under `pipeline/work/` (gitignored; create it with `mkdir -p pipeline/work`) or outside the repo, and never commit them. Every example below uses `pipeline/work/`. A test checks that these paths are ignored and that no batch file is tracked.

## Importers

### `importers/canaan_magazine.py` — 迦南會北部大專團契・靈友雙月刊

Source page: https://www.canaan.org.tw/experimental/drupal/node/157 (a table of contents for the bi-monthly magazine, issues 1-350, served as seven range pages).

```sh
# Dry run: fetch the seven catalog pages (1 request per second), validate, print a summary.
python -m pipeline.importers.canaan_magazine

# Write the batch to a file instead of only validating.
python -m pipeline.importers.canaan_magazine --out pipeline/work/batch.json

# Work offline from saved range pages (range1.html ... range7.html).
python -m pipeline.importers.canaan_magazine --from-dir pipeline/work/saved_pages --out pipeline/work/batch.json
```

Each row maps like this:

| `testimonies` column | Value |
|---|---|
| `external_id` | `ly<issue>-p<page>-<10-character digest of the title>`; stable when rows are reordered or an article is inserted |
| `content_hash` | sha256 of source, issue, page and normalized title (stable between runs) |
| `title` | article title as written in the catalog |
| `excerpt` | bibliographic line only: issue, date and page. A person must replace it with our own summary |
| `body` | always null in this catalog-only importer; it does not extract PDF text |
| `source_name` | 迦南會北部大專團契・靈友雙月刊 |
| `source_url` | the article's own PDF link on Dropbox |
| `topics` | empty |
| statuses | `pending`, `pending`, `draft` |

Limits to know about:

- The importer reads the catalog tables only. It does not download or read the PDFs.
- Author names are discarded and never stored.
- The catalog has no usable category, so it cannot tell testimonies from other articles. `import_hint` (`maybe_testimony` or `unlikely`) is a keyword guess from the title that a person must check by reading the article. `import_hint` is not a table column; a loader drops it.
- Articles are PDFs, not web text pages.
- The source's rights are `pending`: no reuse terms or copyright notice were found and robots.txt returns 404. Approve the source's rights before anything is published.
- Exact duplicate catalog rows (same issue, page and title) collapse to one row and are counted in `stats.exact_duplicates_skipped`.
- A range that cannot be fetched (after 2 retries, one request per second) or that is not a catalog page (for example an HTTP 200 error page) is reported by number in `stats.failed_ranges`, the batch is marked `complete: false`, the other ranges still load, and the exit code is 1. A loader must refuse a batch that is not complete.

### `importers/luke54.py` — 水深之處 (luke54.org)

```sh
# Dry run on the newest 100 articles (1 request per second). A full run is ~14,500 requests: use --limit.
python -m pipeline.importers.luke54 --limit 100 --out pipeline/work/batch.json

# Offline, from saved files (sitemap.xml and article<ID>.html) in a directory.
python -m pipeline.importers.luke54 --from-dir pipeline/work/saved_pages --limit 50
```

- Takes article ids from the sitemap, then reads only each page's `<head>` (`og:title`, `og:description`). It never reads the body or the author tag.
- The description is read transiently to classify and is dropped; it is never in a row, batch, log or error.
- `external_id` is `luke54-<article id>`; `content_hash` depends only on the source and id, so reruns are identical even if a title is edited.
- Any article that fails to load is reported by id and marks the batch incomplete (the loader refuses it). Rerun it; the loader skips rows it already has.

### `importers/donghu.py` — 東湖禮拜堂 (dhchurch.org.tw)

```sh
python -m pipeline.importers.donghu --out pipeline/work/batch.json
```

- Uses the WordPress REST API for the 見證分享 category only (found by exact name; the run refuses if it is not exactly one category). It requests `id,link,title` only, so no post body is ever fetched.
- Removes the generic 《見證分享》 prefix. A title can still contain a person's name: **a person must check each title before approval** (no author names are stored).
- `external_id` is `donghu-<post id>`.

### Shared rules (`importers/common.py`)

- **robots.txt first.** A URL is fetched only if robots.txt allows it for our agent *and* for GPTBot, ClaudeBot, anthropic-ai, CCBot, Google-Extended and PerplexityBot. A missing robots.txt (404) means no rules; any other error refuses.
- **Polite.** https only, one request per `--delay` seconds, bounded retries (5xx, 429 and network errors; a 404 is not retried).
- **First-pass classifier** (`common.classify`), applied to the title and, for luke54, the transient description:
  - excluded-source words (真耶穌教會, 全能神, 東方閃電) → rejected;
  - crisis words (自殺, 輕生, 自殘, 憂鬱症, 家暴, 性侵 and similar) → **held out of the batch**, listed by id only in `stats.held_for_review` for a person to look at, never as a row;
  - sermon, announcement, signup and how-to-testify titles → rejected;
  - everything else is a draft candidate, `import_hint` `likely_testimony` (the title says 見證, or the description is first person) or `needs_review`.
  - This is a keyword filter, not a judgment. A person still reads every candidate.
- **Rows** are drafts with a placeholder excerpt and no topics. Our own summary and tags are a later step (MUY-49); these importers do not write one.
- If Python reports `CERTIFICATE_VERIFY_FAILED` on macOS, the python.org install is missing its CA bundle: run its `Install Certificates.command`, or set `SSL_CERT_FILE=/etc/ssl/cert.pem` for the run. Do not disable verification.

## Normalize, deduplicate and tag: `enrich.py` (MUY-17)

Runs between an importer and the loader. Input and output are the same batch shape, so `loader.py` accepts the output unchanged. Pure and deterministic (no network, database or clock); running it on its own output changes nothing.

```sh
python -m pipeline.importers.luke54 --limit 100 --out pipeline/work/luke54.json
python -m pipeline.enrich pipeline/work/luke54.json --out pipeline/work/luke54.enriched.json --review-out pipeline/work/review_queue.json --sidecar-out pipeline/work/luke54.sidecar.json
# Dry run, as before.
python -m pipeline.loader pipeline/work/luke54.enriched.json --source-key luke54
```

To also match against batches you built from other sources, add `--known` with their paths (each file must exist):

```sh
python -m pipeline.enrich pipeline/work/luke54.json --out pipeline/work/luke54.enriched.json --review-out pipeline/work/review_queue.json --sidecar-out pipeline/work/luke54.sidecar.json --known pipeline/work/donghu.json pipeline/work/canaan.json
```

- **Titles**: fullwidth letters and digits become ASCII, whitespace and zero-width characters are cleaned, spaces between Chinese characters and repeated punctuation are removed. Traditional/Simplified is never converted for display. The importer's title is kept in `raw_title` (a non-column field the loader drops). A person-written `excerpt` is only whitespace-cleaned.
- **Duplicates**: rows with the same normalized URL (https, no `www`, no tracking parameters, sorted query, no fragment or trailing slash) collapse to one record; the first by `external_id` wins and the others are listed in `stats.duplicates_collapsed`. Titles that match after folding script, width and punctuation (or are at least 88% similar, and at least 6 characters) are **not** removed: both rows stay, get the `possible_duplicate` flag, and the pair goes to `stats.review_queue` / `--review-out` (ids only). The Simplified-to-Traditional fold is a small built-in table for matching only; extend `_FOLD_PAIRS` when a miss shows up.
- **Keeping what the loader drops**: `raw_title` and `review_flags` are not table columns. `--sidecar-out` writes them by `external_id` (with the review queue and collapsed/held ids) to a working file; it holds no URLs or text. Write it, and the batch files, outside the repo or under `pipeline/work/` (gitignored), and never commit them (a test checks this). If reviewers need these in the database, that is a schema change for the people to decide; none is made here.
- **Missing URL**: some Canaan catalog entries have no article link. They are kept, flagged `missing_url`, and are not URL-matched (title matching still applies).
- **Tags**: `taxonomy.py` is a fixed vocabulary (slugs stored in `topics`, Traditional and Simplified labels, keywords matched against the title only). No match leaves `topics` empty and sets the `untagged` flag; topics already set on a row are kept. The vocabulary is proposed and not final.
- **Safety**: a title that matches the crisis patterns is held out of the batch (id only in `stats.held_for_review`). `review_flags` (`missing_url`, `possible_duplicate`, `untagged`) are advisory and not table columns. A row with body text, an author field, or a status other than pending/draft makes the run refuse. Statuses, hashes, external ids, URLs and rights are never changed, and the loader still forces drafts and skips existing rows. Logs are counts only.

## Loader: `loader.py`

Loads a batch written by an importer (`--out`) into the `sources` and `testimonies` tables.

```sh
# Dry run (default): validate the batch and report what would load. No database is contacted.
python -m pipeline.loader pipeline/work/batch.json --source-key canaan-lingyou

# Write to STAGING only. Credentials come from the environment, never from arguments.
# Replace YOUR_STAGING_REF with the staging project ref, and set the key in your shell yourself
# (for example `read -rs SUPABASE_SERVICE_ROLE_KEY && export SUPABASE_SERVICE_ROLE_KEY`); never commit or paste it.
export STAGING_HOST=YOUR_STAGING_REF.supabase.co
export SUPABASE_URL="https://$STAGING_HOST"
python -m pipeline.loader pipeline/work/batch.json --source-key canaan-lingyou --apply --confirm-host "$STAGING_HOST"
```

What it guarantees (each has a test in `tests/test_loader.py`):

- **Incomplete or invalid batches are refused** before any write (exit code 2).
- **Always drafts.** Rows are written as review `pending`, rights `pending`, publication `draft`, whatever the batch says. A new source starts with rights `pending`. The loader never publishes or approves.
- **Idempotent.** A row whose `(source, external_id)` or `content_hash` already exists is skipped, so a re-run creates no duplicates. Existing rows and sources are never updated, so a later review decision, rights decision or hand-written summary is never overwritten.
- **One bad row does not stop the batch.** Chunks of 100 are retried row by row; a rejected row is reported as `source_key` plus `external_id` (exit code 1) and the rest still load. A later run picks it up.
- **Logs are non-personal.** One JSON line of counts and failed `external_id`s. No titles, summaries, URLs or keys. HTTP error bodies are never included.
- **Wrong-environment guard.** `--apply` needs `--confirm-host` to equal the host in `SUPABASE_URL`, and the URL must be https (http only for localhost).

To add a source, write an importer that follows `importers/base.py` and register it in `loader.main`'s `adapters` map.

### Hosted staging verification (MUY-16 Definition of Done)

Run against the staging project from MUY-46 after its migrations are applied. Use staging credentials and a **synthetic** batch only (for example `fixtures/canaan_magazine_range_sample.html` via `--from-dir`).

1. Build a synthetic batch. Copy the synthetic fixture to `pipeline/work/saved_pages/range1.html`, then run the importer on that directory:

   ```sh
   mkdir -p pipeline/work/saved_pages
   cp pipeline/fixtures/canaan_magazine_range_sample.html pipeline/work/saved_pages/range1.html
   python -m pipeline.importers.canaan_magazine --range 1 --from-dir pipeline/work/saved_pages --out pipeline/work/batch.json
   ```

2. Dry run, then `--apply`. Expect `inserted` equal to the row count.
3. Run `--apply` again. Expect `inserted: 0` and `skipped_existing` equal to the row count; confirm the table row count did not change.
4. Edit the batch so `stats.complete` is false (or build it with a missing range). Expect `REFUSED` and no new rows.
5. In the staging dashboard, confirm every loaded row is `pending`/`pending`/`draft` and that none is visible to the anon key.
6. Record the date, counts and result in the MUY-16 ticket. Do not record keys.

Not yet written: our own summaries and topic tags, and OCR for the Canaan PDFs (MUY-49).

Use the separate article-text workflow above to fill existing drafts.

## Tests

```sh
python -m pytest pipeline/tests
```

`fixtures/luke54/` and `fixtures/donghu/` are synthetic too (fictional titles; crisis and excluded-source words are placed in article bodies on purpose, to prove bodies are not read). `fixtures/canaan_magazine_range_sample.html` is synthetic and imitates the catalog's malformed markup. `fixtures/approved_sample.json` is the 10-source sample for human review (see `fixtures/REVIEW.md`).
