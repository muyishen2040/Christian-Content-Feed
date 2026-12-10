-- Keep dedicated staging fixtures visible to the staging health check only.
ALTER TABLE public.testimonies ADD COLUMN is_test_fixture boolean NOT NULL DEFAULT false;
UPDATE public.testimonies SET is_test_fixture=true
WHERE (id,external_id) IN (
  ('00000000-0000-4000-8000-0000000000f1'::uuid,'synthetic-1'),
  ('00000000-0000-4000-8000-0000000000f2'::uuid,'synthetic-2'),
  ('00000000-0000-4000-8000-0000000000f3'::uuid,'synthetic-3')
);

CREATE VIEW public.feed_testimony_ids
WITH (security_invoker=true, security_barrier=true) AS
SELECT p.id, t.source_id
FROM public.published_testimonies p JOIN public.testimonies t ON t.id=p.id
WHERE NOT t.is_test_fixture;
REVOKE ALL ON public.feed_testimony_ids FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.feed_testimony_ids TO service_role;

CREATE OR REPLACE FUNCTION public.retrieve_testimony_candidates(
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
    SELECT e.testimony_id, scope.source_id, t.topics, t.published_at, e.embedding
    FROM public.current_testimony_embeddings e
    JOIN public.published_testimonies t ON t.id = e.testimony_id
    JOIN public.feed_testimony_ids scope ON scope.id = e.testimony_id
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
CREATE OR REPLACE FUNCTION public.list_editorial_testimony_candidates(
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
  JOIN public.feed_testimony_ids t ON t.id = published.id
  WHERE published.source_url ~ '^https?://[^/[:space:]]'
    AND NOT published.id = ANY(coalesce(array_remove(p_excluded_ids, NULL), '{}'::uuid[]))
  ORDER BY published.published_at DESC, published.id ASC
  LIMIT greatest(0, least(200, coalesce(p_limit, 200)));
$$;

-- Resolve the next part of a private snapshot against current publication rights.
CREATE OR REPLACE FUNCTION public.read_ranked_testimonies(p_ids uuid[], p_limit integer)
RETURNS SETOF public.published_testimonies
LANGUAGE sql STABLE SET search_path = ''
AS $$
  SELECT published.*
  FROM unnest(p_ids) WITH ORDINALITY AS candidate(id, position)
  JOIN public.published_testimonies published ON published.id = candidate.id
  JOIN public.feed_testimony_ids scope ON scope.id = candidate.id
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

-- Snapshot and batch records validate pagination and impressions independently.
CREATE TABLE public.feed_snapshots (
  id uuid PRIMARY KEY,
  viewer_key text NOT NULL CHECK (viewer_key ~ '^[0-9a-f]{64}$'),
  user_id uuid REFERENCES auth.users(id) ON DELETE CASCADE,
  story_ids uuid[] NOT NULL CHECK (cardinality(story_ids) <= 200),
  variant text NOT NULL CHECK (variant IN ('baseline','personalized')),
  recommendation_version text NOT NULL,
  expires_at timestamptz NOT NULL DEFAULT now() + interval '1 hour'
);
CREATE INDEX feed_snapshots_expiry_idx ON public.feed_snapshots (expires_at);
ALTER TABLE public.feed_snapshots ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.feed_snapshots FROM PUBLIC, anon, authenticated;
GRANT ALL ON public.feed_snapshots TO service_role;

CREATE TABLE public.feed_served_batches (
  id uuid PRIMARY KEY,
  snapshot_id uuid NOT NULL REFERENCES public.feed_snapshots(id) ON DELETE CASCADE,
  placements jsonb NOT NULL CHECK (jsonb_typeof(placements)='object')
);
CREATE INDEX feed_served_batches_snapshot_idx ON public.feed_served_batches (snapshot_id);
ALTER TABLE public.feed_served_batches ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.feed_served_batches FROM PUBLIC, anon, authenticated;
GRANT ALL ON public.feed_served_batches TO service_role;

ALTER TABLE public.feed_events
  ADD COLUMN client_event_id uuid,
  ADD COLUMN batch_id uuid,
  ADD COLUMN feed_variant text CHECK (feed_variant IN ('baseline','personalized')),
  ADD COLUMN recommendation_version text;
-- Null client IDs in existing rows need no migration.
CREATE UNIQUE INDEX feed_events_client_id_idx ON public.feed_events (user_id,client_event_id);
REVOKE INSERT, UPDATE, DELETE ON public.feed_events FROM anon, authenticated;

CREATE FUNCTION public.save_feed_snapshot(
  p_id uuid, p_viewer_key text, p_user_id uuid, p_story_ids uuid[],
  p_variant text, p_recommendation_version text
)
RETURNS void LANGUAGE plpgsql SET search_path='' AS $$
BEGIN
  -- Bound cleanup work and keep expiry predictable without a separate scheduler.
  DELETE FROM public.feed_snapshots WHERE id IN (
    SELECT id FROM public.feed_snapshots WHERE expires_at <= now()
    ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED
  );
  INSERT INTO public.feed_snapshots (id,viewer_key,user_id,story_ids,variant,recommendation_version)
  VALUES (p_id,p_viewer_key,p_user_id,p_story_ids,p_variant,p_recommendation_version);
END;
$$;

CREATE FUNCTION public.read_feed_viewer(p_user_id uuid)
RETURNS TABLE (preference_vector text, model_version text, dismissed_ids uuid[], recently_shown_ids uuid[])
LANGUAGE sql STABLE SET search_path='' AS $$
  SELECT
    CASE WHEN profile.consent_to_personalization THEN profile.preference_embedding::text END,
    CASE WHEN profile.consent_to_personalization THEN profile.preference_model_version END,
    ARRAY(
      SELECT current_feedback.testimony_id
      FROM (
        SELECT DISTINCT ON (f.testimony_id) f.testimony_id, f.action
        FROM public.feedback f
        WHERE f.user_id=p_user_id AND f.action IN ('interested','not_for_me')
          AND NOT EXISTS (
            SELECT 1 FROM public.feedback undo
            WHERE undo.user_id=p_user_id AND undo.action='undo' AND undo.undo_event_id=f.id
          )
        ORDER BY f.testimony_id, f.created_at DESC, f.id DESC
      ) current_feedback WHERE current_feedback.action='not_for_me'
      ORDER BY current_feedback.testimony_id
    ),
    ARRAY(
      SELECT e.testimony_id
      FROM public.feed_events e
      WHERE e.user_id=p_user_id AND e.event_name='impression'
        AND e.created_at > now() - interval '24 hours'
      GROUP BY e.testimony_id
      ORDER BY max(e.created_at) DESC, e.testimony_id
      LIMIT 200
    )
  FROM (VALUES (p_user_id)) AS viewer(id)
  LEFT JOIN public.user_profiles profile ON profile.user_id=viewer.id;
$$;

CREATE FUNCTION public.record_ranked_feed_event(
  p_user_id uuid, p_event_id uuid, p_testimony_id uuid, p_batch_id uuid,
  p_page_view_id uuid, p_rank integer, p_variant text, p_event_name text
)
RETURNS text LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  existing public.feed_events%ROWTYPE;
  batch_version text;
BEGIN
  SELECT * INTO existing FROM public.feed_events
  WHERE user_id=p_user_id AND client_event_id=p_event_id;

  IF NOT FOUND THEN
    SELECT snapshot.recommendation_version INTO batch_version
    FROM public.feed_served_batches batch
    JOIN public.feed_snapshots snapshot ON snapshot.id=batch.snapshot_id
    WHERE batch.id=p_batch_id AND snapshot.user_id=p_user_id
      AND snapshot.expires_at > now() AND snapshot.variant=p_variant
      AND batch.placements ->> p_testimony_id::text = p_rank::text;
    IF NOT FOUND THEN RETURN 'batch_mismatch'; END IF;

    INSERT INTO public.feed_events (
      user_id,client_event_id,testimony_id,batch_id,page_view_id,position,
      feed_variant,event_name,recommendation_version
    )
    VALUES (
      p_user_id,p_event_id,p_testimony_id,p_batch_id,p_page_view_id,p_rank,
      p_variant,p_event_name,batch_version
    )
    ON CONFLICT (user_id,client_event_id) DO NOTHING
    RETURNING * INTO existing;
    IF NOT FOUND THEN
      SELECT * INTO STRICT existing FROM public.feed_events
      WHERE user_id=p_user_id AND client_event_id=p_event_id;
    END IF;
  END IF;

  IF (existing.testimony_id,existing.batch_id,existing.page_view_id,existing.position,
      existing.feed_variant,existing.event_name)
    IS DISTINCT FROM (p_testimony_id,p_batch_id,p_page_view_id,p_rank,p_variant,p_event_name)
  THEN RETURN 'conflict'; END IF;

  RETURN 'accepted';
END;
$$;

REVOKE ALL ON FUNCTION public.save_feed_snapshot(uuid,text,uuid,uuid[],text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.read_feed_viewer(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_ranked_feed_event(uuid,uuid,uuid,uuid,uuid,integer,text,text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_feed_snapshot(uuid,text,uuid,uuid[],text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.read_feed_viewer(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.record_ranked_feed_event(uuid,uuid,uuid,uuid,uuid,integer,text,text) TO service_role;
