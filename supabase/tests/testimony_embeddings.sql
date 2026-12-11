BEGIN;

INSERT INTO public.sources (id, name, rights_status)
VALUES ('00000000-0000-4000-8000-00000000e200', 'Fictional embedding fixture', 'approved');
INSERT INTO public.testimonies
  (id, source_id, content_hash, title, excerpt, body, source_name,
   review_status, rights_status, publication_status)
VALUES
  ('00000000-0000-4000-8000-00000000e201', '00000000-0000-4000-8000-00000000e200',
   'fictional-embedding-1', 'Synthetic title', 'Approved excerpt', 'Original opening', 'Fictional embedding fixture',
   'approved', 'approved', 'published'),
  ('00000000-0000-4000-8000-00000000e202', '00000000-0000-4000-8000-00000000e200',
   'fictional-embedding-2', 'Pending draft', 'Pending excerpt', 'Pending opening', 'Fictional embedding fixture',
   'approved', 'pending', 'draft');

DO $$
BEGIN
  IF has_table_privilege('anon', 'public.current_testimony_embeddings', 'SELECT')
     OR has_table_privilege('authenticated', 'public.current_testimony_embeddings', 'SELECT')
     OR has_function_privilege('anon', 'public.read_testimony_embedding_input(uuid,text,text,text,text)', 'EXECUTE')
     OR has_function_privilege('authenticated', 'public.write_testimony_embedding(uuid,text,text,text,text,text,extensions.vector)', 'EXECUTE')
  THEN RAISE EXCEPTION 'embedding reads and writes must stay private'; END IF;
END;
$$;

SET LOCAL ROLE service_role;
DO $$
DECLARE
  story uuid := '00000000-0000-4000-8000-00000000e201';
  pending uuid := '00000000-0000-4000-8000-00000000e202';
  source uuid := '00000000-0000-4000-8000-00000000e200';
  initial_sha text := encode(sha256(convert_to(E'Synthetic title\n\nOriginal opening', 'UTF8')), 'hex');
  edited_sha text;
  result text;
  lookup record;
  samples extensions.vector := '[1,0,0]'::extensions.vector;
BEGIN
  SELECT * INTO lookup FROM public.read_testimony_embedding_input(story, 'body', 'fixture', 'r1:e1');
  IF lookup.input_sha256 IS DISTINCT FROM initial_sha OR lookup.passage IS NOT NULL OR lookup.already_current
  THEN RAISE EXCEPTION 'dry run must only return current hash and status'; END IF;
  SELECT * INTO lookup FROM public.read_testimony_embedding_input(story, 'body', 'fixture', 'r1:e1', initial_sha);
  IF lookup.passage IS DISTINCT FROM E'Synthetic title\n\nOriginal opening'
  THEN RAISE EXCEPTION 'approved opening must be readable'; END IF;
  IF EXISTS (SELECT 1 FROM public.read_testimony_embedding_input(pending, 'body', 'fixture', 'r1:e1', initial_sha))
  THEN RAISE EXCEPTION 'pending rights must not expose inputs'; END IF;

  result := public.write_testimony_embedding(story, 'body', initial_sha, 'fixture', 'r1', 'e1', samples);
  IF result <> 'written' THEN RAISE EXCEPTION 'first embedding was not written'; END IF;
  result := public.write_testimony_embedding(story, 'body', initial_sha, 'fixture', 'r1', 'e1', samples);
  IF result <> 'unchanged' THEN RAISE EXCEPTION 'identical rerun updated the vector'; END IF;
  SELECT * INTO lookup FROM public.read_testimony_embedding_input(story, 'body', 'fixture', 'r1:e1', initial_sha);
  IF NOT lookup.already_current OR lookup.passage IS NOT NULL
  THEN RAISE EXCEPTION 'current vector must not reload article text'; END IF;
  result := public.write_testimony_embedding(story, 'body', initial_sha, 'fixture', 'r1', 'e2', samples);
  IF result <> 'written' OR (SELECT count(*) FROM public.current_testimony_embeddings WHERE testimony_id = story) <> 2
  THEN RAISE EXCEPTION 'model export versions must coexist'; END IF;

  UPDATE public.testimonies SET body = 'Edited opening' WHERE id = story;
  IF EXISTS (SELECT 1 FROM public.current_testimony_embeddings WHERE testimony_id = story)
  THEN RAISE EXCEPTION 'stale vectors must disappear before re-embedding'; END IF;
  result := public.write_testimony_embedding(story, 'body', initial_sha, 'fixture', 'r1', 'e2', samples);
  IF result <> 'changed_or_ineligible' THEN RAISE EXCEPTION 'stale approval must fail'; END IF;
  SELECT x.input_sha256 INTO edited_sha FROM public.read_testimony_embedding_input(story, 'body', 'fixture', 'r1:e2') x;
  result := public.write_testimony_embedding(story, 'body', edited_sha, 'fixture', 'r1', 'e2', samples);
  IF result <> 'written' OR (SELECT count(*) FROM public.current_testimony_embeddings WHERE testimony_id = story AND model_version = 'r1:e2') <> 1
  THEN RAISE EXCEPTION 'edited text must replace the same model/export row'; END IF;

  UPDATE public.sources SET rights_status = 'revoked' WHERE id = source;
  IF EXISTS (SELECT 1 FROM public.current_testimony_embeddings WHERE testimony_id = story)
     OR EXISTS (SELECT 1 FROM public.read_testimony_embedding_input(story, 'body', 'fixture', 'r1:e2', edited_sha))
  THEN RAISE EXCEPTION 'revocation must block embedding reads'; END IF;
END;
$$;

ROLLBACK;
