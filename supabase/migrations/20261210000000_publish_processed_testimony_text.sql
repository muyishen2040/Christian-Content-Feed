-- Approval follows the exact processed version. Raw source text remains private.
ALTER TABLE public.testimonies ADD COLUMN display_body_sha256 text
  CHECK (display_body_sha256 ~ '^[0-9a-f]{64}$');

CREATE FUNCTION public.read_published_story(p_id uuid)
RETURNS TABLE (
  id uuid, content_type text, title text, excerpt text, source_name text,
  source_url text, topics text[], published_at timestamptz, article_text text
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = ''
AS $$
  SELECT p.id, p.content_type, p.title, p.excerpt, p.source_name,
    p.source_url, p.topics, p.published_at,
    CASE
      WHEN t.processed_body ~ '[^[:space:]]'
        AND t.display_body_sha256 = encode(sha256(convert_to(t.processed_body, 'UTF8')), 'hex')
      THEN t.processed_body
    END
  FROM public.feed_testimony_ids f
  JOIN public.published_testimonies p ON p.id = f.id
  JOIN public.testimonies t ON t.id = f.id
  WHERE f.id = p_id AND p.source_url ~ '^https?://';
$$;

REVOKE ALL ON FUNCTION public.read_published_story(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_published_story(uuid) TO service_role;
