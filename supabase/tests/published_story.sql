BEGIN;

INSERT INTO public.sources (id, name, rights_status)
VALUES ('00000000-0000-4000-8000-000000001010','Reader test source','approved');

INSERT INTO public.testimonies
  (id, source_id, content_hash, title, excerpt, body, processed_body,
   source_name, source_url, review_status, rights_status, publication_status)
VALUES ('00000000-0000-4000-8000-000000001011',
  '00000000-0000-4000-8000-000000001010','reader-test','Synthetic story',
  'Reviewed summary','Private raw text','Reviewed processed text','Reader test source',
  'https://example.invalid/story','approved','approved','published');

DO $$
BEGIN
  IF has_function_privilege('anon','public.read_published_story(uuid)','EXECUTE')
    OR has_function_privilege('authenticated','public.read_published_story(uuid)','EXECUTE')
    OR has_column_privilege('anon','public.testimonies','processed_body','SELECT')
    OR has_column_privilege('authenticated','public.testimonies','body','SELECT')
  THEN RAISE EXCEPTION 'story text must be served through the server'; END IF;
END;
$$;

SET LOCAL ROLE service_role;
DO $$
DECLARE
  story CONSTANT uuid := '00000000-0000-4000-8000-000000001011';
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM public.read_published_story(story) WHERE article_text IS NULL
  ) THEN RAISE EXCEPTION 'a link-only story must keep its metadata'; END IF;

  UPDATE public.testimonies
  SET display_body_sha256 = encode(sha256(convert_to(processed_body, 'UTF8')), 'hex')
  WHERE id = story;
  IF NOT EXISTS (
    SELECT 1 FROM public.read_published_story(story) WHERE article_text = 'Reviewed processed text'
  ) THEN RAISE EXCEPTION 'the approved version must be readable'; END IF;

  UPDATE public.testimonies SET processed_body = 'Edited without approval' WHERE id = story;
  IF EXISTS (
    SELECT 1 FROM public.read_published_story(story) WHERE article_text IS NOT NULL
  ) THEN RAISE EXCEPTION 'an edit must invalidate the approval'; END IF;

  UPDATE public.testimonies SET is_test_fixture = true WHERE id = story;
  IF EXISTS (SELECT 1 FROM public.read_published_story(story))
  THEN RAISE EXCEPTION 'health-check fixtures must stay hidden'; END IF;

  UPDATE public.testimonies SET is_test_fixture = false, publication_status = 'draft' WHERE id = story;
  IF EXISTS (SELECT 1 FROM public.read_published_story(story))
  THEN RAISE EXCEPTION 'unpublished stories must stay hidden'; END IF;
END;
$$;

ROLLBACK;
