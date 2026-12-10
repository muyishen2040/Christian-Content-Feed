-- Versioned offline embeddings for explicitly approved article text.
ALTER TABLE public.testimony_embeddings
  ADD COLUMN input_field text CHECK (input_field IN ('body', 'processed_body', 'excerpt')),
  ADD COLUMN input_sha256 text CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
  ADD COLUMN model_revision text,
  ADD COLUMN export_revision text,
  ADD COLUMN generated_at timestamptz;

CREATE FUNCTION public.testimony_embedding_passage(testimony public.testimonies, input_field text)
RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = ''
AS $$
  SELECT CASE WHEN chosen.body ~ '[^[:space:]]' THEN testimony.title || E'\n\n' || chosen.body END
  FROM (SELECT CASE input_field
    WHEN 'body' THEN testimony.body
    WHEN 'processed_body' THEN testimony.processed_body
    WHEN 'excerpt' THEN testimony.excerpt
  END AS body) chosen;
$$;

CREATE FUNCTION public.read_testimony_embedding_input(
  p_id uuid, p_input_field text, p_model_name text, p_model_version text,
  p_approved_sha256 text DEFAULT NULL
)
RETURNS TABLE (input_sha256 text, passage text, already_current boolean)
LANGUAGE sql STABLE SET search_path = ''
AS $$
  SELECT hashed.value,
         CASE WHEN p_approved_sha256 = hashed.value AND NOT current_vector.matches THEN chosen.passage END,
         current_vector.matches
  FROM public.testimonies t
  CROSS JOIN LATERAL (SELECT public.testimony_embedding_passage(t, p_input_field) AS passage) chosen
  CROSS JOIN LATERAL (SELECT encode(sha256(convert_to(chosen.passage, 'UTF8')), 'hex') AS value) hashed
  LEFT JOIN public.testimony_embeddings e
    ON e.testimony_id = t.id AND e.model_name = p_model_name AND e.model_version = p_model_version
  CROSS JOIN LATERAL (
    SELECT coalesce(e.input_sha256 = hashed.value AND e.input_field = p_input_field, false) AS matches
  ) current_vector
  WHERE t.id = p_id
    AND t.review_status = 'approved' AND t.rights_status = 'approved'
    AND t.publication_status IN ('draft', 'published') AND public.is_source_approved(t.source_id)
    AND chosen.passage IS NOT NULL;
$$;

CREATE FUNCTION public.write_testimony_embedding(
  p_id uuid, p_input_field text, p_approved_sha256 text,
  p_model_name text, p_model_revision text, p_export_revision text, p_embedding extensions.vector
)
RETURNS text
LANGUAGE plpgsql SET search_path = ''
AS $$
DECLARE
  current_sha256 text;
  affected integer;
BEGIN
  -- Hold these rows until the vector commits so publication or text cannot
  -- change between the approval check and the write.
  SELECT encode(sha256(convert_to(public.testimony_embedding_passage(t, p_input_field), 'UTF8')), 'hex')
  INTO current_sha256
  FROM public.testimonies t
  JOIN public.sources s ON s.id = t.source_id
  WHERE t.id = p_id
    AND t.review_status = 'approved' AND t.rights_status = 'approved'
    AND t.publication_status IN ('draft', 'published') AND s.rights_status = 'approved'
  FOR SHARE OF t, s;

  IF current_sha256 IS NULL OR current_sha256 IS DISTINCT FROM p_approved_sha256 THEN
    RETURN 'changed_or_ineligible';
  END IF;

  INSERT INTO public.testimony_embeddings AS e (
    testimony_id, model_name, model_version, embedding_dim, embedding,
    input_field, input_sha256, model_revision, export_revision, generated_at
  )
  VALUES (
    p_id, p_model_name, p_model_revision || ':' || p_export_revision,
    extensions.vector_dims(p_embedding), p_embedding,
    p_input_field, p_approved_sha256, p_model_revision, p_export_revision, now()
  )
  ON CONFLICT (testimony_id, model_name, model_version) DO UPDATE SET
    embedding = EXCLUDED.embedding, embedding_dim = EXCLUDED.embedding_dim,
    input_field = EXCLUDED.input_field, input_sha256 = EXCLUDED.input_sha256,
    model_revision = EXCLUDED.model_revision, export_revision = EXCLUDED.export_revision,
    generated_at = EXCLUDED.generated_at
  WHERE (e.input_field, e.input_sha256, e.embedding_dim) IS DISTINCT FROM
        (EXCLUDED.input_field, EXCLUDED.input_sha256, EXCLUDED.embedding_dim);

  GET DIAGNOSTICS affected = ROW_COUNT;
  RETURN CASE WHEN affected = 1 THEN 'written' ELSE 'unchanged' END;
END;
$$;

-- Ranking reads current vectors for published stories and filters by exact model version.
-- This excludes a vector immediately when its source input changes or approval is revoked.
CREATE VIEW public.current_testimony_embeddings
WITH (security_invoker = true, security_barrier = true) AS
SELECT e.*
FROM public.testimony_embeddings e
JOIN public.published_testimonies published ON published.id = e.testimony_id
JOIN public.testimonies t ON t.id = e.testimony_id
WHERE e.input_sha256 = encode(
  sha256(convert_to(public.testimony_embedding_passage(t, e.input_field), 'UTF8')), 'hex'
);

REVOKE ALL ON public.current_testimony_embeddings FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.current_testimony_embeddings TO service_role;
GRANT USAGE ON SCHEMA extensions TO service_role;
REVOKE ALL ON FUNCTION public.testimony_embedding_passage(public.testimonies, text)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.read_testimony_embedding_input(uuid, text, text, text, text)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.write_testimony_embedding(uuid, text, text, text, text, text, extensions.vector)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.testimony_embedding_passage(public.testimonies, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.read_testimony_embedding_input(uuid, text, text, text, text)
  TO service_role;
GRANT EXECUTE ON FUNCTION public.write_testimony_embedding(uuid, text, text, text, text, text, extensions.vector)
  TO service_role;
