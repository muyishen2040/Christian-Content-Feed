"""靈友 PDF extraction (MUY-49): turn catalog article PDFs into reviewable story candidates.

Stages, each restartable from per-article checkpoints under a private work directory:

1. discover  - pick articles from the 靈友 catalog (reuses importers.canaan_magazine)
2. download  - fetch each article PDF (https only, robots.txt checked, size and header validated)
3. extract   - embedded PDF text per page, or OCR through a pluggable backend
4. segment   - find article boundaries, overlaps with neighbouring PDFs, captions, page numbers,
               sections, and quality flags; raw text is kept unchanged next to the candidate text
5. organize  - optional language-model suggestions (summary, labels, testimony call, cautious OCR
               corrections), validated and never applied to the text
6. export    - private UTF-8 CSVs (articles and sections) with rights and review status pending

Nothing here writes to a database, publishes or approves anything. Logs are counts and ids only.
"""

EXTRACTOR_VERSION = "canaan-pdf/0.1"
