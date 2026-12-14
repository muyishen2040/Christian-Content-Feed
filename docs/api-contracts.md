# API contracts

These versioned contracts are intentionally **ahead of backend persistence** so frontend and backend can work in parallel. Types live in `web/lib/contracts.ts`. The `ApiClient` interface is implemented by an in-memory `MockApiClient` and an HTTP adapter.

The table covers implemented endpoints and endpoints awaiting backend work. The feed supports an opt-in Supabase ranking engine and a separate local mock mode.
The session and consent endpoints (MUY-26) and the profile endpoints (MUY-27) have server implementations.

## Privacy / anonymous identity

- A visitor can browse published content without registration. Persistent user-owned preferences and saved items require a signed-in Supabase **anonymous-auth** session. The public `anon` key alone has no owner identity.
- `description` is nullable; skip onboarding without an error. `ageRange` and `gender` are optional UI fields and **not used in ranking**. Store them only with a separately documented, consented requirement.
- Two separate consents: `consentStorePreferences` authorizes durable preference vectors and saved preferences; `consentKeepText` additionally opts in to keeping the original description, and is valid only when preference storage is consented. **Default: do not persist raw free text.**
- The profile backend must encrypt retained descriptions before database access and delete ciphertext when consent is withdrawn. See the [database guide](../supabase/README.md) for key and access requirements.
- In the mock adapter, `saveProfile` returns a sanitized `profile` (without raw text unless consented), and `getProfile` returns only opt-in retained data. The API response must never echo a flagged description.
- **MUY-27 behaviour** (see [session-and-consent.md](session-and-consent.md#profile-api-muy-27)): the server never claims
  the description was screened. Automatic crisis-signal detection does not exist yet, so the real API always returns
  `safetyState:"normal"` and never `feedMode:"support"`; the support-state paragraph below describes the mock only.
- `ProfileResponse` includes `safetyState: "normal" | "support"` and `feedMode: "default" | "personalized" | "support"`. When safety checks signal support, drop the description without logging, storing, or embedding it; return `profile: null` and `feedMode: "support"`, then show support messaging before a curated feed. The mock detector is synthetic.
- Raw descriptions must never go to analytics, client error capture, audit logs or third-party inference APIs.

## Route contract

| Route | Method | Request | Response | Ownership / errors |
| --- | --- | --- | --- | --- |
| `/api/session` | GET | none | `{ "hasSession": boolean }` | Never creates a session (see [session-and-consent.md](session-and-consent.md)) |
| `/api/session` | POST | none | `{ "hasSession": true }` | Creates an anonymous session; same-origin only, 403 otherwise; 503 if Auth is unavailable |
| `/api/consent` | GET | none | `{ "consent": { consentStorePreferences, consentKeepText } }` | 401 without a session; own flags only |
| `/api/consent` | PUT | `{ consentStorePreferences, consentKeepText }` | `{ "consent": ... }` | 400 invalid (keep-text needs preference consent, unknown keys); 401; 403 cross-site; withdrawing clears what the consent covered |
| `/api/profile` | GET | none | `ProfileResponse` | No session or nothing retained: `profile:null`, `feedMode:"default"`. Returns the description only if the visitor opted in to keeping it; 503 `retention_unavailable` if it cannot be decrypted |
| `/api/profile` | PUT | `ProfileInput` (max 16 KB) | `ProfileResponse` | 400 invalid, 401 session required for opt-in, 403 cross-site, 409 profile changed during the save, 503 `retention_unavailable` or `profile_unavailable` |
| `/api/profile` | DELETE | none | `{ "ok": true }` | Idempotent; 401 without a session; 403 cross-site. Removes the visitor's profile row, including preferences and retained ciphertext |
| `/api/feed?limit=2&cursor=...` | GET | opaque `cursor`, limit 1–20 | `FeedResponse` | 400 invalid pagination or cursor, 503 feed unavailable |
| `/api/feed/events` | POST | `FeedEventRequest` | `FeedEventResponse` | 400 invalid or batch mismatch, 401 no session, 403 cross-site, 409 conflicting retry, 503 unavailable |
| `/api/feedback` | POST | `FeedbackRequest` | `FeedbackResponse` | 400 invalid, 401, 404 missing story, 409 request-id conflict or stale undo |
| `/api/saved?limit=2&cursor=...` | GET | pagination | `SavedResponse` | 401; only the current visitor's saved items |
| `/api/profile/reset` | POST | none | `{ "ok": true }` | 401; clears owned profile preferences, feedback and saved items |
| `/api/safety` | GET | none | `SafetyResponse` | Vetted support resources; no raw description in response |

All successful responses are JSON. `ApiError` from the HTTP adapter exposes `status` and `code` for UI recovery without reflecting arbitrary server error bodies.

## Stories, ranked feed and measurement

- All story IDs and `testimonyId` values are UUIDs, matching `public.testimonies.id`. Real published stories require `sourceUrl` and `sourceName`. Only fictional `isMock:true` records may have `sourceUrl:null`.
- API field `summary` means **our original, approved editorial summary** (or `null` when no reviewed summary exists yet — the server nulls out unreviewed importer placeholders instead of exposing them to clients), not copied publisher text. The SQL column is `testimonies.excerpt`; map it to `summary` and verify licensing before serving real stories.
- `FeedResponse` includes `batchId` (UUID), `feedVariant` (`baseline` or `personalized`) and `rank` (1-based on each item) to evaluate first-ten relevance and source opens. `nextCursor` is **opaque**, not a story ID or offset exposed to the client. Clients must only pass it back unchanged.
- The development adapter encodes an opaque, reversible fixture offset. **This is not a production-security mechanism or ranked snapshot**; production requires a stable, authenticated/signed ranking snapshot cursor that preserves ordering when feedback changes.
- `FeedEventRequest`: `{ "eventId": UUID, "testimonyId": UUID, "batchId": UUID, "pageViewId": UUID, "rank": 1, "feedVariant": "baseline", "eventName": "impression" }`. Client sends *impression* only after an agreed viewability threshold, not when the response is fetched; source opens/clicks are distinct. Deduplicate by `(user_id, event_id)` and ensure recorded batch/rank/variant match the served feed.
- The `feed_events` schema has `position`/`page_view_id` but lacks `batch_id`, `feed_variant` and a dedupe request ID. Add migration fields and/or an event ledger mapping before implementing feed events.

## Idempotent feedback

`FeedbackRequest`:

```json
{
  "testimonyId": "00000000-0000-4000-8000-000000000102",
  "action": "save",
  "requestId": "00000000-0000-4000-8000-000000000002"
}
```

`FeedbackResponse`: `{ "eventId": "feedback-row-uuid", "testimonyId": "<uuid>", "reaction": null, "saved": true }` (eventId is a UUID in actual requests).

- `requestId` is a client-generated UUID for one logical operation, retained across retries. A repeat with **identical** payload returns the original response. A repeat with a **different** payload must fail **409 Conflict** without side effects.
- `FeedbackResponse.eventId` is the server's `public.feedback.id`, **not** `requestId`.
- `undo` supplies `undoEventId` pointing to the previous feedback **row's `id`**. Undo of an old, superseded event fails 409. Undo is itself idempotent by its own `requestId`.
- Save is an independent boolean alongside Interested/Not for me, so saving a story does not silently overwrite the reaction.
- The backend must enforce these guarantees transactionally and use ownership checks; mock memory is not authoritative.

## CSRF, deletion and backend responsibility

- Authenticated mutations (`POST`, `PUT`, `DELETE`) that use cookies must require a valid same-origin `Origin` header (or a carefully specified and tested fallback), verify a synchronizer/double-submit CSRF token when applicable, reject cross-site requests, and use `SameSite=Lax/Strict` and secure, HttpOnly session cookies. CORS configuration must not expose credentialed endpoints to arbitrary origins. **Do not rely on SameSite alone**.
- Account-free does not mean unauthenticated deletion. Use the visitor's signed-in anonymous session, verify ownership server-side, then invoke the Supabase **Admin Auth API server-side** to delete their `auth.users` row and cascade protected owned data as appropriate. The browser must never receive the service-role key. Include browser-local cleanup, retries and RLS tests.
- Restrict public access to full testimony bodies through a reviewed published-content projection; prevent user text from appearing in failed database-constraint logs; avoid cascade-deleting user feedback on unpublication; and add rights/audit fields as ingestion requirements solidify.

## Database-backed feed

Set `ENABLE_DATABASE_FEED=true` and `NEXT_PUBLIC_FEED_API_MODE=http` for [local staging](staging-database.md) or [Production](deployment.md#repurpose-the-hosted-project-for-production). Configure that environment's Supabase URL, publishable key, server key, and random 32-byte base64 `FEED_CURSOR_SECRET`. Vercel Production accepts the exact host identified by `SUPABASE_PRODUCTION_PROJECT_REF`. Vercel Preview uses the mock feed.

The engine uses [the approved catalog and ranking snapshot](recommendations.md). The feed excludes explicitly marked staging fixtures. Responses contain approved metadata and source attribution.

`GET /api/stories/:id` returns `{ story, articleText }` for an eligible published record. The response is uncached. The server returns the processed text when its saved display approval matches the current version. Otherwise `articleText` is null. Missing or ineligible stories return 404, and database outages return 503. Raw article text stays private.

Browsing the editorial feed creates no Auth user. A guest's cursor is bound to a temporary HttpOnly cookie. A signed-in visitor's cursor is bound to their verified identity. Snapshots expire after one hour, preserve ranking across pages, and recheck publication and exclusions before each page. A personalized cursor expires immediately when the visitor no longer has a compatible consented preference. Invalid cursors return 400, and database or configuration outages return 503.

Page responses carry a batch ID. The server records the served IDs and their ranks for signed-in viewers. An event is counted only after the client reports it and the server validates its batch, viewer, rank, variant, and request ID. Identical retries return the same response. A conflicting reuse returns 409. The server stores the recommendation version from the served snapshot.

## Mock route opt-in and adapter usage

With the database feed flag disabled, `GET /api/feed` serves **fictional** records only when:

- `ENABLE_MOCK_FEED=true`, **and**
- process is local development, or the deployment has `VERCEL_ENV=preview`, **and**
- `VERCEL_ENV` is **not** `production`.

A production deployment without an explicit approved preview context responds 404, even if the flag is accidentally set. Replace the mock route before a pilot and do not enable it in a real pilot environment. `MockApiClient` is for test-only browser UI state and never stores text in local storage.

```ts
import { createApiClient } from "@/lib/api-client";

const api = createApiClient("mock"); // local UI tests
const first = await api.getFeed({ limit: 2 });
const next = await api.getFeed({ limit: 2, cursor: first.nextCursor ?? undefined });

// Use "http" only after the handlers, session and CSRF checks work.
```

The API adapter tests use a fake `fetch`; contract tests include 2000-character and 12-topic limits, strict unknown-key rejection, support-state omission, UUIDs, idempotency, missing stories, cursor validation and batch event semantics. None of these tests claim a deployed production backend.
