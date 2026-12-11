# Testimony recommendations

The server-side recommendation engine ranks the approved catalog and returns pages from a fixed order. It accepts a preference vector after the caller has checked the visitor's identity, consent, and safety state. The engine also supports browsing without a preference vector.

## Ranking and fallback

- Personalized retrieval uses exact cosine similarity. The database reads current embeddings from published, rights-approved testimonies that have a source link and match the pinned BGE model, export and dimension. An edited opening makes its old vector ineligible.
- The caller supplies dismissed IDs and recently shown IDs for the current visitor. Both lists are excluded from retrieval and from pages of an existing snapshot.
- The strongest match leads. Later candidates receive a 0.12 penalty for a source that appears in the preceding four cards and a penalty of up to 0.08 based on overlap with those cards' topics. When needed, the first page reserves room for a different source and topic where both are possible. Ties use publication time and then testimony UUID.
- If the preference is absent or incompatible, retrieval times out, or there are no eligible matches, the baseline uses approved editorial stories in reverse publication order, with the same diversity and exclusion rules. Baseline stories can appear without an embedding.

## Feed API integration

Construct the engine with `createSupabaseRecommendationEngine(serviceClient)` from `web/lib/recommendation-catalog.ts`. Use the privileged client only on the server. Supply the verified visitor's private session key as `viewerKey`. Anonymous browsing can use an opaque server-issued browsing session without creating an account.

`start` returns a snapshot of up to 200 ordered story IDs. The snapshot also contains its viewer key, feed variant, and recommendation version. Store the snapshot on the server for the lifetime of the browsing session. Match the owner when resolving a signed or server-stored cursor. Keep the viewer key and the ordered list of remaining personalized IDs out of API responses.

`page` takes the same snapshot, the verified viewer key, and a position. Start at zero and reuse `nextOffset` for later pages. It rechecks the publication and rights of each story before returning its approved title, summary, and source link. A revoked, unpublished, or newly dismissed item leaves a gap in the original ranks. Later items keep their original order, and new publications are picked up by the next snapshot.

Fetching a page does not record an impression. The feed API owns cursor authentication, snapshot storage, batch IDs, and event persistence. It should use the recommendation version returned by `page` when it validates and records events.

## Verify locally

```sh
cd web
npm test
npm run test:recommendation-catalog
```

The Supabase checks exercise cosine ordering, model compatibility, publication, revocation, and ordered page reads with fictional fixtures.
