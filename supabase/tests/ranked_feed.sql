BEGIN;

INSERT INTO auth.users (id, instance_id, aud, role, created_at, updated_at)
VALUES
  ('00000000-0000-4000-8000-000000002800','00000000-0000-0000-0000-000000000000','authenticated','authenticated',now(),now()),
  ('00000000-0000-4000-8000-000000002801','00000000-0000-0000-0000-000000000000','authenticated','authenticated',now(),now());
INSERT INTO public.sources (id,name,rights_status)
VALUES ('00000000-0000-4000-8000-000000002810','Fictional feed test source','approved');
INSERT INTO public.testimonies
  (id,source_id,content_hash,title,excerpt,body,source_name,source_url,
   review_status,rights_status,publication_status,is_test_fixture)
VALUES
  ('00000000-0000-4000-8000-000000002811','00000000-0000-4000-8000-000000002810',
   'feed-test-1','Sample eligible story','Reviewed summary','Private opening','Sample source',
   'https://example.invalid/story/a','approved','approved','published',false),
  ('00000000-0000-4000-8000-000000002812','00000000-0000-4000-8000-000000002810',
   'feed-test-2','Sample smoke fixture','Reviewed fixture','Private fixture','Sample source',
   'https://example.invalid/story/b','approved','approved','published',true);

DO $$
BEGIN
  IF has_table_privilege('anon','public.feed_snapshots','SELECT')
    OR has_table_privilege('authenticated','public.feed_served_batches','SELECT')
    OR has_table_privilege('authenticated','public.feed_events','INSERT')
    OR has_function_privilege('authenticated','public.record_ranked_feed_event(uuid,uuid,uuid,uuid,uuid,integer,text,text)','EXECUTE')
  THEN RAISE EXCEPTION 'feed state must be validated on the server'; END IF;
END;
$$;

SET LOCAL ROLE service_role;
DO $$
DECLARE
  visitor CONSTANT uuid := '00000000-0000-4000-8000-000000002800';
  other_visitor CONSTANT uuid := '00000000-0000-4000-8000-000000002801';
  story CONSTANT uuid := '00000000-0000-4000-8000-000000002811';
  fixture CONSTANT uuid := '00000000-0000-4000-8000-000000002812';
  snapshot CONSTANT uuid := '00000000-0000-4000-8000-000000002820';
  expired CONSTANT uuid := '00000000-0000-4000-8000-000000002821';
  batch CONSTANT uuid := '00000000-0000-4000-8000-000000002830';
  event CONSTANT uuid := '00000000-0000-4000-8000-000000002840';
  page CONSTANT uuid := '00000000-0000-4000-8000-000000002850';
  q CONSTANT extensions.vector := '[1,0,0]'::extensions.vector;
BEGIN
  PERFORM public.write_testimony_embedding(t.id,'body',i.input_sha256,'bge-fixture','r','e',q)
  FROM public.testimonies t
  CROSS JOIN LATERAL public.read_testimony_embedding_input(t.id,'body','bge-fixture','r:e') i
  WHERE t.id IN (story,fixture);

  IF NOT EXISTS (SELECT 1 FROM public.published_testimonies WHERE id=fixture)
     OR EXISTS (SELECT 1 FROM public.list_editorial_testimony_candidates() WHERE testimony_id=fixture)
     OR EXISTS (SELECT 1 FROM public.retrieve_testimony_candidates(q,'bge-fixture','r:e') WHERE testimony_id=fixture)
     OR EXISTS (SELECT 1 FROM public.read_ranked_testimonies(ARRAY[fixture,story],2) WHERE id=fixture)
     OR NOT EXISTS (SELECT 1 FROM public.read_ranked_testimonies(ARRAY[fixture,story],2) WHERE id=story)
  THEN RAISE EXCEPTION 'staging fixtures must remain visible to health checks only'; END IF;

  INSERT INTO public.user_profiles(user_id,consent_to_personalization,preference_embedding,preference_model_version)
  VALUES (visitor,true,q,'bge-fixture@r/e');
  IF NOT EXISTS (
    SELECT 1 FROM public.read_feed_viewer(visitor)
    WHERE preference_vector=q::text AND model_version='bge-fixture@r/e'
  ) OR EXISTS (
    SELECT 1 FROM public.read_feed_viewer(other_visitor) WHERE preference_vector IS NOT NULL
  ) THEN RAISE EXCEPTION 'the feed must read only the verified visitor preference'; END IF;
  UPDATE public.user_profiles SET consent_to_personalization=false,
    preference_embedding=NULL,preference_model_version=NULL WHERE user_id=visitor;
  IF EXISTS (SELECT 1 FROM public.read_feed_viewer(visitor) WHERE preference_vector IS NOT NULL)
  THEN RAISE EXCEPTION 'withdrawn preference must not be returned'; END IF;

  INSERT INTO public.feed_snapshots(id,viewer_key,user_id,story_ids,variant,recommendation_version,expires_at)
    VALUES(expired,repeat('a',64),visitor,ARRAY[story],'baseline','prior',now()-interval '1 hour');
  PERFORM public.save_feed_snapshot(snapshot,repeat('a',64),visitor,ARRAY[story],'baseline','test-version');
  INSERT INTO public.feed_served_batches(id,snapshot_id,placements)
    VALUES (batch,snapshot,jsonb_build_object(story::text,2));
  IF EXISTS (SELECT 1 FROM public.feed_snapshots WHERE id=expired)
     OR EXISTS (SELECT 1 FROM public.feed_events WHERE user_id=visitor)
  THEN RAISE EXCEPTION 'snapshot expiry or separation of ranking and impression failed'; END IF;

  IF public.record_ranked_feed_event(other_visitor,event,story,batch,page,2,'baseline','impression') <> 'batch_mismatch'
    OR public.record_ranked_feed_event(visitor,event,story,batch,page,1,'baseline','impression') <> 'batch_mismatch'
    OR public.record_ranked_feed_event(visitor,event,fixture,batch,page,2,'baseline','impression') <> 'batch_mismatch'
  THEN RAISE EXCEPTION 'invalid feed events must not be accepted'; END IF;

  IF public.record_ranked_feed_event(visitor,event,story,batch,page,2,'baseline','impression') <> 'accepted'
    OR public.record_ranked_feed_event(visitor,event,story,batch,page,2,'baseline','impression') <> 'accepted'
    OR public.record_ranked_feed_event(visitor,event,story,batch,page,2,'baseline','open') <> 'conflict'
  THEN RAISE EXCEPTION 'idempotent event behavior differs'; END IF;

  IF (SELECT count(*) FROM public.feed_events WHERE user_id=visitor AND recommendation_version='test-version') <> 1
    OR NOT EXISTS (
      SELECT 1 FROM public.read_feed_viewer(visitor) d WHERE story=ANY(d.recently_shown_ids)
    )
    OR EXISTS (
      SELECT 1 FROM public.read_feed_viewer(other_visitor) d WHERE story=ANY(d.recently_shown_ids)
    )
  THEN RAISE EXCEPTION 'exactly one owner-scoped impression should affect the feed'; END IF;
END;
$$;

ROLLBACK;
