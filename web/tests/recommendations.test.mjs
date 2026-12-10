import assert from "node:assert/strict";
import test from "node:test";

import { BGE_MODEL, PREFERENCE_MODEL_VERSION } from "../lib/embedding-model.ts";
import { createRecommendationEngine } from "../lib/recommendations.ts";

const viewerKey = "trusted-reader-session";
const preference = {
  modelVersion: PREFERENCE_MODEL_VERSION,
  vector: [1, ...Array(BGE_MODEL.dimension - 1).fill(0)],
};
const candidate = (id, sourceId, topics, similarity, day = 1) => ({
  id,
  sourceId,
  topics,
  similarity,
  publishedAt: "2026-11-0" + day + "T00:00:00Z",
});
const candidates = [
  candidate("lead", "a", ["hope"], 0.95),
  candidate("same", "a", ["hope"], 0.94),
  candidate("other-topic", "a", ["peace"], 0.53),
  candidate("other-source", "b", ["hope"], 0.53),
  candidate("dismissed", "c", ["family"], 1),
  candidate("seen", "d", ["peace"], 1),
];
const createCatalog = ({
  similar = candidates,
  editorial = candidates,
} = {}) => {
  const visible = new Set([...similar, ...editorial].map((item) => item.id));
  const calls = [];
  return {
    calls,
    visible,
    async similar(vector, exclusions) {
      calls.push({ method: "similar", vector, exclusions });
      return similar;
    },
    async editorial(exclusions) {
      calls.push({ method: "editorial", exclusions });
      return editorial;
    },
    async published(ids, limit) {
      calls.push({ method: "published", limit, ids });
      return ids
        .filter((id) => visible.has(id))
        .slice(0, limit)
        .map((id) => ({ id, title: id }));
    },
  };
};

test("keeps the strongest match first while covering source and topic alternatives in the first batch", async () => {
  const store = createCatalog();
  const engine = createRecommendationEngine(store);
  const first = await engine.start({
    viewerKey,
    preference,
    firstPageSize: 3,
    dismissedIds: ["dismissed"],
    recentlyShownIds: ["seen"],
  });
  assert.equal(first.storyIds[0], "lead");
  assert.equal(first.variant, "personalized");
  assert.deepEqual(
    new Set(first.storyIds.slice(1, 3)),
    new Set(["other-source", "other-topic"]),
  );
  assert.deepEqual(first.storyIds.slice(3), ["same"]);
  assert.deepEqual(store.calls[0].exclusions, ["dismissed", "seen"]);
});

test("uses deterministic tie breaking independent of retrieval order", async () => {
  const a = candidate("a", "same-publisher", ["hope"], 0.71, 1);
  const b = candidate("b", "same-publisher", ["hope"], 0.71, 2);
  const c = candidate("c", "same-publisher", ["hope"], 0.71, 2);
  const options = { viewerKey, firstPageSize: 2, preference };
  for (const similar of [
    [a, b, c],
    [c, a, b],
  ]) {
    const snapshot = await createRecommendationEngine(
      createCatalog({ similar }),
    ).start(options);
    assert.deepEqual(snapshot.storyIds, ["b", "c", "a"]);
  }
});

test("falls back to currently approved editorial content without a compatible preference, with no matches, or after a timeout", async () => {
  const editorial = [
    candidate("newest", "source", ["peace"], 0, 2),
    candidate("older", "source", ["hope"], 0, 1),
  ];
  for (const input of [
    null,
    { ...preference, modelVersion: "old" },
    { ...preference, vector: [0] },
  ]) {
    const store = createCatalog({ editorial });
    const snapshot = await createRecommendationEngine(store).start({
      viewerKey,
      firstPageSize: 2,
      preference: input,
    });
    assert.equal(snapshot.variant, "baseline");
    assert.deepEqual(snapshot.storyIds, ["newest", "older"]);
    assert.deepEqual(
      store.calls.map(({ method }) => method),
      ["editorial"],
    );
  }
  const empty = createCatalog({ similar: [], editorial });
  const timeout = createCatalog({ editorial });
  timeout.similar = async () => {
    throw new Error("Simulated upstream timeout");
  };
  for (const store of [empty, timeout]) {
    const snapshot = await createRecommendationEngine(store).start({
      viewerKey,
      firstPageSize: 2,
      preference,
      dismissedIds: ["older"],
    });
    assert.equal(snapshot.variant, "baseline");
    assert.deepEqual(snapshot.storyIds, ["newest"]);
  }
});

test("paginates the same snapshot, fills around live exclusions and revocations, and checks ownership", async () => {
  const similar = Array.from({ length: 6 }, (_, i) =>
    candidate("story-" + i, "publisher", ["peace"], 1 - i / 10),
  );
  const store = createCatalog({ similar });
  const engine = createRecommendationEngine(store);
  const snapshot = await engine.start({
    viewerKey,
    firstPageSize: 2,
    preference,
  });
  const first = await engine.page(snapshot, { viewerKey, offset: 0, limit: 2 });
  assert.deepEqual(
    first.items.map(({ id, rank }) => [id, rank]),
    [
      ["story-0", 1],
      ["story-1", 2],
    ],
  );
  assert.equal(first.nextOffset, 2);

  store.visible.delete("story-2");
  store.visible.add("newly-published-story");
  const next = await engine.page(snapshot, {
    viewerKey,
    offset: first.nextOffset,
    limit: 2,
    dismissedIds: ["story-3"],
  });
  assert.deepEqual(
    next.items.map(({ id, rank }) => [id, rank]),
    [
      ["story-4", 5],
      ["story-5", 6],
    ],
  );
  assert.equal(next.nextOffset, null);
  assert.equal(next.variant, "personalized");
  assert.equal(
    store.calls.filter(({ method }) => method === "similar").length,
    1,
  );
  const count = store.calls.length;
  await assert.rejects(
    engine.page(snapshot, { viewerKey: "other-session", offset: 0, limit: 2 }),
    /Invalid recommendation page/,
  );
  await assert.rejects(
    engine.page(snapshot, { viewerKey, offset: 7, limit: 2 }),
    /Invalid recommendation page/,
  );
  assert.equal(store.calls.length, count);
});
