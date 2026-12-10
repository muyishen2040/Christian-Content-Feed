-- Exact cosine retrieval over the private, current published embedding view.
CREATE FUNCTION public.retrieve_testimony_candidates(
  p_query extensions.vector,
  p_model_name text,
  p_model_version text,
  p_excluded_ids uuid[] DEFAULT '{}',
  p_limit integer DEFAULT 50
)
RETURNS TABLE (
  testimony_id uuid,
  source_id uuid,
  topics text[],
  published_at timestamptz,
  similarity double precision
)
LANGUAGE sql STABLE SET search_path = ''
AS $$
  WITH eligible AS MATERIALIZED (
    SELECT e.testimony_id, t.source_id, t.topics, t.published_at, e.embedding
    FROM public.current_testimony_embeddings e
    JOIN public.testimonies t ON t.id = e.testimony_id
    WHERE e.model_name = p_model_name
      AND e.model_version = p_model_version
      AND e.embedding_dim = extensions.vector_dims(p_query)
      AND t.source_url ~ '^https?://[^/[:space:]]'
      AND extensions.vector_norm(p_query) > 0
      AND extensions.vector_norm(e.embedding) > 0
      AND NOT e.testimony_id = ANY(coalesce(array_remove(p_excluded_ids, NULL), '{}'::uuid[]))
  )
  SELECT eligible.testimony_id, eligible.source_id, eligible.topics, eligible.published_at,
         1 - (eligible.embedding OPERATOR(extensions.<=>) p_query) AS similarity
  FROM eligible
  ORDER BY similarity DESC, eligible.published_at DESC, eligible.testimony_id ASC
  LIMIT greatest(0, least(200, coalesce(p_limit, 50)));
$$;

REVOKE ALL ON FUNCTION public.retrieve_testimony_candidates(extensions.vector, text, text, uuid[], integer)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.retrieve_testimony_candidates(extensions.vector, text, text, uuid[], integer)
  TO service_role;

-- Editorial order is based on approved publication time, with UUID as a stable tie break.
CREATE FUNCTION public.list_editorial_testimony_candidates(
  p_excluded_ids uuid[] DEFAULT '{}',
  p_limit integer DEFAULT 200
)
RETURNS TABLE (
  testimony_id uuid,
  source_id uuid,
  topics text[],
  published_at timestamptz
)
LANGUAGE sql STABLE SET search_path = ''
AS $$
  SELECT published.id, t.source_id, published.topics, published.published_at
  FROM public.published_testimonies published
  JOIN public.testimonies t ON t.id = published.id
  WHERE published.source_url ~ '^https?://[^/[:space:]]'
    AND NOT published.id = ANY(coalesce(array_remove(p_excluded_ids, NULL), '{}'::uuid[]))
  ORDER BY published.published_at DESC, published.id ASC
  LIMIT greatest(0, least(200, coalesce(p_limit, 200)));
$$;

-- Resolve the next part of a private snapshot against current publication rights.
CREATE FUNCTION public.read_ranked_testimonies(p_ids uuid[], p_limit integer)
RETURNS SETOF public.published_testimonies
LANGUAGE sql STABLE SET search_path = ''
AS $$
  SELECT published.*
  FROM unnest(p_ids) WITH ORDINALITY AS candidate(id, position)
  JOIN public.published_testimonies published ON published.id = candidate.id
  WHERE published.source_url ~ '^https?://[^/[:space:]]'
  ORDER BY candidate.position
  LIMIT greatest(0, least(21, coalesce(p_limit, 0)));
$$;

REVOKE ALL ON FUNCTION public.list_editorial_testimony_candidates(uuid[], integer)
  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.read_ranked_testimonies(uuid[], integer)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_editorial_testimony_candidates(uuid[], integer)
  TO service_role;
GRANT EXECUTE ON FUNCTION public.read_ranked_testimonies(uuid[], integer)
  TO service_role;
