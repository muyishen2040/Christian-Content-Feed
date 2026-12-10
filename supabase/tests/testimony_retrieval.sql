BEGIN;

INSERT INTO public.sources (id, name, rights_status)
VALUES
  ('00000000-0000-4000-8000-000000002300', 'Fictional ranking source A', 'approved'),
  ('00000000-0000-4000-8000-000000002310', 'Fictional ranking source B', 'approved');

INSERT INTO public.testimonies
  (id, source_id, content_hash, title, excerpt, body, source_name, topics,
   review_status, rights_status, publication_status, published_at)
VALUES
  ('00000000-0000-4000-8000-000000002301', '00000000-0000-4000-8000-000000002300',
   'rank-1', 'Synthetic closest', 'Example', 'Closest input', 'Fictional A', ARRAY['hope'],
   'approved', 'approved', 'published', '2026-11-01T00:00:00Z'),
  ('00000000-0000-4000-8000-000000002302', '00000000-0000-4000-8000-000000002310',
   'rank-2', 'Synthetic less related', 'Example', 'Less related input', 'Fictional B', ARRAY['peace'],
   'approved', 'approved', 'published', '2026-11-02T00:00:00Z'),
  ('00000000-0000-4000-8000-000000002303', '00000000-0000-4000-8000-000000002300',
   'rank-3', 'Synthetic wrong model', 'Example', 'Wrong model input', 'Fictional A', ARRAY['hope'],
   'approved', 'approved', 'published', '2026-11-03T00:00:00Z'),
  ('00000000-0000-4000-8000-000000002304', '00000000-0000-4000-8000-000000002300',
   'rank-4', 'Synthetic draft', 'Example', 'Draft input', 'Fictional A', ARRAY['hope'],
   'approved', 'approved', 'draft', NULL),
  ('00000000-0000-4000-8000-000000002305', '00000000-0000-4000-8000-000000002300',
   'rank-5', 'Synthetic old opening', 'Example', 'Old opening', 'Fictional A', ARRAY['hope'],
   'approved', 'approved', 'published', '2026-11-05T00:00:00Z');

UPDATE public.testimonies SET source_url = 'https://example.invalid/story/' || content_hash
WHERE content_hash IN ('rank-1','rank-2','rank-3','rank-4','rank-5');

DO $$
BEGIN
  IF has_function_privilege('anon', 'public.retrieve_testimony_candidates(extensions.vector,text,text,uuid[],integer)', 'EXECUTE')
     OR has_function_privilege('authenticated', 'public.retrieve_testimony_candidates(extensions.vector,text,text,uuid[],integer)', 'EXECUTE')
     OR has_function_privilege('anon', 'public.list_editorial_testimony_candidates(uuid[],integer)', 'EXECUTE')
     OR has_function_privilege('authenticated', 'public.read_ranked_testimonies(uuid[],integer)', 'EXECUTE')
  THEN RAISE EXCEPTION 'vector retrieval must stay server-only'; END IF;
END;
$$;

SET LOCAL ROLE service_role;
DO $$
DECLARE
  matches uuid[];
  closest CONSTANT uuid := '00000000-0000-4000-8000-000000002301';
  less_related CONSTANT uuid := '00000000-0000-4000-8000-000000002302';
  changing CONSTANT uuid := '00000000-0000-4000-8000-000000002305';
  query_vector CONSTANT extensions.vector := '[1,0,0]'::extensions.vector;
BEGIN
  PERFORM public.write_testimony_embedding(
    t.id, 'body', i.input_sha256, 'fixture', 'r1',
    CASE WHEN t.content_hash='rank-3' THEN 'e2' ELSE 'e1' END,
    CASE WHEN t.id=less_related THEN '[0,1,0]'::extensions.vector ELSE query_vector END
  )
  FROM public.testimonies t
  CROSS JOIN LATERAL public.read_testimony_embedding_input(t.id,'body','fixture','r1:e1') i
  WHERE t.id IN (closest, less_related, changing, '00000000-0000-4000-8000-000000002303',
                '00000000-0000-4000-8000-000000002304');
  UPDATE public.testimonies SET body='Edited opening' WHERE id=changing;

  SELECT array_agg(r.testimony_id) INTO matches
  FROM public.retrieve_testimony_candidates(query_vector,'fixture','r1:e1') r;
  IF matches IS DISTINCT FROM ARRAY[closest,less_related] THEN
    RAISE EXCEPTION 'retrieval ordering or approval/version checks differ';
  END IF;

  SELECT array_agg(r.testimony_id) INTO matches
  FROM public.retrieve_testimony_candidates(query_vector,'fixture','r1:e1',ARRAY[closest,NULL]::uuid[],1) r;
  IF matches IS DISTINCT FROM ARRAY[less_related] THEN
    RAISE EXCEPTION 'excluded IDs must stay out of retrieval';
  END IF;

  SELECT array_agg(e.testimony_id) INTO matches
  FROM public.list_editorial_testimony_candidates(ARRAY[changing,closest], 4) e;
  IF matches IS DISTINCT FROM ARRAY['00000000-0000-4000-8000-000000002303'::uuid,less_related] THEN
    RAISE EXCEPTION 'editorial fallback must be ordered and exclude drafts and dismissed items';
  END IF;

  SELECT array_agg(p.id) INTO matches
  FROM public.read_ranked_testimonies(
    ARRAY[less_related,'00000000-0000-4000-8000-000000002304'::uuid,closest], 4
  ) p;
  IF matches IS DISTINCT FROM ARRAY[less_related,closest] THEN
    RAISE EXCEPTION 'page rehydration must preserve order and hide drafts';
  END IF;

  UPDATE public.sources SET rights_status='revoked' WHERE id='00000000-0000-4000-8000-000000002310';
  SELECT array_agg(p.id) INTO matches
  FROM public.read_ranked_testimonies(ARRAY[less_related,closest], 4) p;
  IF matches IS DISTINCT FROM ARRAY[closest] THEN
    RAISE EXCEPTION 'revoked sources must disappear from existing snapshots';
  END IF;

  IF EXISTS (SELECT 1 FROM public.retrieve_testimony_candidates('[1,0]'::extensions.vector,'fixture','r1:e1'))
     OR EXISTS (SELECT 1 FROM public.retrieve_testimony_candidates('[0,0,0]'::extensions.vector,'fixture','r1:e1'))
  THEN RAISE EXCEPTION 'invalid query vectors must return no candidates'; END IF;
END;
$$;

ROLLBACK;
