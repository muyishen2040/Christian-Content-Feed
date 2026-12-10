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
