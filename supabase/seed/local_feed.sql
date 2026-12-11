-- Disposable local feed sample. Use with psql connected to loopback only.
BEGIN;

INSERT INTO public.sources (id, name, homepage_url, rights_status)
VALUES ('00000000-0000-4000-8000-000000009001', '虛構測試來源', 'https://example.invalid', 'approved')
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.testimonies (
  id, source_id, external_id, content_hash, title, excerpt, processed_body,
  source_name, source_url, topics, review_status, rights_status, publication_status,
  published_at, display_body_sha256
)
SELECT
  ('00000000-0000-4000-8000-' || lpad((9100 + n)::text, 12, '0'))::uuid,
  '00000000-0000-4000-8000-000000009001',
  'local-feed-' || n, 'local-feed-' || n, '虛構測試見證 ' || n,
  '這是一篇用於本機測試卡片、摘要與文章閱讀的虛構故事。',
  article, '虛構測試來源', 'https://example.invalid/local-feed/' || n,
  ARRAY['peace_anxiety'], 'approved', 'approved', 'published',
  '2026-01-01T00:00:00Z'::timestamptz + n * interval '1 minute',
  encode(sha256(convert_to(article, 'UTF8')), 'hex')
FROM generate_series(1, 5) n
CROSS JOIN (VALUES (E'[H1] 一個新的開始\n\n這是本機測試使用的第一段。\n\n這是第二段，供閱讀頁和長按預覽驗證。')) AS content(article)
ON CONFLICT (id) DO NOTHING;

COMMIT;
