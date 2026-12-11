import assert from "node:assert/strict";
import test from "node:test";
import { BGE_MODEL, PREFERENCE_MODEL_VERSION } from "../lib/embedding-model.ts";
import {
  databaseFeedSettings,
  handleFeedEvent,
  handleGetFeed,
  signViewer,
} from "../lib/feed-api.ts";
import { createRecommendationEngine } from "../lib/recommendations.ts";

const origin = "https://preview.example.test";
const key = Buffer.alloc(32, 42);
const uuid = (digit) => "00000000-0000-4000-8000-00000000000" + digit;
const preference = {
  modelVersion: PREFERENCE_MODEL_VERSION,
  vector: [1, ...Array(BGE_MODEL.dimension - 1).fill(0)],
};
const candidates = Array.from({ length: 3 }, (_, index) => ({
  id: uuid(index + 1),
  sourceId: uuid(index + 4),
  topics: ["peace"],
  similarity: 0.9 - index / 10,
  publishedAt: "2026-11-01T00:00:00Z",
}));
const userA = uuid(8),
  userB = uuid(9);

function fixture(userId = userA, initialPreference = preference) {
  const snapshots = new Map(),
    batches = new Map(),
    events = new Map();
  const state = {
    userId,
    preference: initialPreference,
    guestId: uuid(7),
    unavailable: false,
  };
  const viewer = async () => ({
    key: signViewer(key, state.userId, state.guestId),
    userId: state.userId,
    preference: state.preference,
    dismissedIds: [],
    recentlyShownIds: [],
  });
  const recommendations = createRecommendationEngine({
    async similar() {
      if (state.unavailable) throw new Error("temporary connection failure");
      return candidates;
    },
    async editorial() {
      return candidates;
    },
    async published(ids, limit) {
      return ids.slice(0, limit).map((id) => ({
        id,
        contentType: "testimony",
        title: "Fictional story",
        summary: "Editorial summary",
        sourceName: "Fictional source",
        sourceUrl: "https://example.invalid/story",
        topics: ["peace"],
        publishedAt: "2026-11-01T00:00:00Z",
        isMock: false,
      }));
    },
  });
  return {
    state,
    snapshots,
    batches,
    events,
    deps: {
      viewer,
      async userId() {
        return state.userId;
      },
      recommendations,
      async saveSnapshot(snapshot, id) {
        snapshots.set(snapshot.id, { snapshot, id });
      },
      async loadSnapshot(id, key) {
        const row = snapshots.get(id);
        return row?.snapshot.viewerKey === key ? row.snapshot : null;
      },
      async saveBatch(id, snapshotId, placements) {
        batches.set(id, { snapshotId, placements });
      },
      async recordEvent(userId, event) {
        const hash = userId + event.eventId;
        const previous = events.get(hash);
        if (previous)
          return JSON.stringify(previous) === JSON.stringify(event)
            ? "accepted"
            : "conflict";
        const batch = batches.get(event.batchId);
        const owner = batch ? snapshots.get(batch.snapshotId) : null;
        if (
          !batch ||
          owner.id !== userId ||
          owner.snapshot.variant !== event.feedVariant ||
          batch.placements[event.testimonyId] !== event.rank
        )
          return "batch_mismatch";
        events.set(hash, event);
        return "accepted";
      },
    },
  };
}

const get = (deps, query = "") =>
  handleGetFeed(new Request(origin + "/api/feed" + query), deps, key);
function post(deps, event, requestOrigin = origin) {
  return handleFeedEvent(
    new Request(origin + "/api/feed/events", {
      method: "POST",
      headers: { origin: requestOrigin, "content-type": "application/json" },
      body: JSON.stringify(event),
    }),
    deps,
  );
}
const queryFor = (value) => "?limit=1&cursor=" + encodeURIComponent(value);

test(
  "reads the first page while the snapshot write is pending",
  { timeout: 2000 },
  async () => {
    const { deps, snapshots } = fixture();
    const write = Promise.withResolvers();
    const pageStarted = Promise.withResolvers();
    const saveSnapshot = deps.saveSnapshot;
    const readPage = deps.recommendations.page;
    deps.saveSnapshot = async (...args) => {
      await write.promise;
      await saveSnapshot(...args);
    };
    deps.recommendations.page = async (...args) => {
      pageStarted.resolve();
      return readPage(...args);
    };

    const response = get(deps, "?limit=1");
    await pageStarted.promise;
    assert.equal(snapshots.size, 0);
    write.resolve();
    assert.equal((await response).status, 200);
    assert.equal(snapshots.size, 1);
  },
);

test("owns the signed snapshot and continues without re-ranking or recording impressions on GET", async () => {
  const { deps, state, events, snapshots, batches } = fixture();
  const first = await (await get(deps, "?limit=1")).json();
  assert.equal(first.feedVariant, "personalized");
  assert.deepEqual(
    first.items.map(({ id, rank }) => [id, rank]),
    [[uuid(1), 1]],
  );
  const next = await (await get(deps, queryFor(first.nextCursor))).json();
  assert.deepEqual(
    next.items.map(({ id, rank }) => [id, rank]),
    [[uuid(2), 2]],
  );
  assert.equal(snapshots.size, 1);
  assert.equal(batches.size, 2);
  assert.equal(events.size, 0);
  const changed =
    first.nextCursor.slice(0, -1) +
    (first.nextCursor.endsWith("A") ? "B" : "A");
  assert.equal((await get(deps, queryFor(changed))).status, 400);
  state.userId = userB;
  assert.equal((await get(deps, queryFor(first.nextCursor))).status, 400);
  state.userId = userA;
  state.preference = null;
  assert.equal((await get(deps, queryFor(first.nextCursor))).status, 400);
});

test("serves the editorial fallback without a profile or when retrieval times out", async () => {
  const { deps, state, batches } = fixture(null, null);
  const response = await get(deps, "?limit=1");
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  const first = await response.json();
  assert.equal(first.feedVariant, "baseline");
  assert.equal(first.mock, false);
  assert.equal((await get(deps, queryFor(first.nextCursor))).status, 200);
  assert.equal(batches.size, 0);
  state.guestId = uuid(6);
  assert.equal((await get(deps, queryFor(first.nextCursor))).status, 400);
  state.userId = userA;
  state.preference = preference;
  state.unavailable = true;
  assert.equal((await (await get(deps)).json()).feedVariant, "baseline");
  assert.equal((await get(deps, "?limit=21")).status, 400);
});

test("requires same origin and ownership for measurements and makes an identical retry idempotent", async () => {
  const { deps, state, events } = fixture();
  const page = await (await get(deps, "?limit=1")).json();
  const [story] = page.items;
  const event = {
    eventId: uuid(4),
    testimonyId: story.id,
    batchId: page.batchId,
    pageViewId: uuid(5),
    rank: story.rank,
    feedVariant: page.feedVariant,
    eventName: "impression",
  };
  assert.equal(
    (await post(deps, event, "https://other.example.test")).status,
    403,
  );
  state.userId = null;
  assert.equal((await post(deps, event)).status, 401);
  state.userId = userB;
  assert.equal((await post(deps, event)).status, 400);
  state.userId = userA;
  assert.equal(
    (await post(deps, { ...event, rank: event.rank + 1 })).status,
    400,
  );
  assert.equal(events.size, 0);
  assert.equal((await post(deps, event)).status, 200);
  assert.equal((await post(deps, event)).status, 200);
  assert.equal(
    (await post(deps, { ...event, eventName: "click" })).status,
    409,
  );
  assert.equal(
    (await post(deps, { ...event, unexpected: "x".repeat(4500) })).status,
    400,
  );
  assert.equal(events.size, 1);
});

test("database feeds use local Supabase or the designated production project", () => {
  const ref = "abcdefghijklmnopqrst";
  const url = `https://${ref}.supabase.co`;
  const config = {
    NEXT_PUBLIC_SUPABASE_URL: url + "/",
    SUPABASE_PRODUCTION_PROJECT_REF: ref,
    SUPABASE_SECRET_KEY: "sb_secret_fixture",
    FEED_CURSOR_SECRET: key.toString("base64"),
  };
  assert.equal(
    databaseFeedSettings({ ...config, VERCEL_ENV: "production" }).url,
    url,
  );
  assert.equal(
    databaseFeedSettings({ ...config, VERCEL_ENV: "preview" }),
    null,
  );
  assert.equal(databaseFeedSettings(config), null);
  assert.equal(
    databaseFeedSettings({
      ...config,
      VERCEL_ENV: "production",
      SUPABASE_PRODUCTION_PROJECT_REF: undefined,
    }),
    null,
  );
  assert.equal(
    databaseFeedSettings({
      ...config,
      VERCEL_ENV: "production",
      NEXT_PUBLIC_SUPABASE_URL: "https://example.invalid",
    }),
    null,
  );
  assert.equal(
    databaseFeedSettings({
      ...config,
      VERCEL_ENV: "production",
      SUPABASE_SECRET_KEY: "sb_publishable_fixture",
    }),
    null,
  );
  const local = {
    ...config,
    NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
  };
  assert.equal(databaseFeedSettings(local).url, local.NEXT_PUBLIC_SUPABASE_URL);
  assert.equal(
    databaseFeedSettings({ ...local, VERCEL_ENV: "production" }),
    null,
  );
  assert.equal(databaseFeedSettings({ ...local, VERCEL_ENV: "preview" }), null);
});
