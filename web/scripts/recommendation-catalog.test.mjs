import assert from "node:assert/strict";
import test from "node:test";

import { createClient } from "@supabase/supabase-js";
import {
  BGE_MODEL,
  PREFERENCE_MODEL_VERSION,
  TESTIMONY_MODEL_VERSION,
} from "../lib/embedding-model.ts";
import {
  createSupabaseRecommendationEngine,
  mapPublishedStory,
  reviewedSummary,
} from "../lib/recommendation-catalog.ts";

const id = "00000000-0000-4000-8000-000000000001";
const sourceId = "00000000-0000-4000-8000-000000000002";
const publishedAt = "2026-12-03T08:00:00+00:00";
const candidate = {
  testimony_id: id,
  source_id: sourceId,
  topics: ["peace"],
  published_at: publishedAt,
};

test("adapter sends the exact testimony model/export, falls back on a database error, and returns public metadata only", async () => {
  const calls = [];
  const fakeFetch = async (input, init) => {
    const path = new URL(input).pathname;
    calls.push({ path, args: JSON.parse(init.body) });
    if (path.endsWith("/retrieve_testimony_candidates"))
      return new Response("upstream error", { status: 500 });
    if (path.endsWith("/list_editorial_testimony_candidates"))
      return Response.json([candidate]);
    assert.ok(path.endsWith("/read_ranked_testimonies"));
    return Response.json([
      {
        id,
        content_type: "testimony",
        title: "Fictional story",
        excerpt: "Editorial summary",
        source_name: "Fictional source",
        source_url: "https://example.invalid/story/1",
        topics: ["peace"],
        published_at: publishedAt,
        body: "PRIVATE",
        processed_body: "PRIVATE",
      },
    ]);
  };
  const client = createClient("https://test.supabase.co", "sb_secret_mock", {
    auth: { persistSession: false, autoRefreshToken: false },
    global: { fetch: fakeFetch },
  });
  const engine = createSupabaseRecommendationEngine(client);
  const vector = [1, ...Array(BGE_MODEL.dimension - 1).fill(0)];
  const snapshot = await engine.start({
    viewerKey: "fixture-session",
    firstPageSize: 4,
    preference: { vector, modelVersion: PREFERENCE_MODEL_VERSION },
  });
  const { items, variant } = await engine.page(snapshot, {
    viewerKey: "fixture-session",
    offset: 0,
    limit: 4,
  });
  assert.equal(variant, "baseline");
  assert.equal(items[0].summary, "Editorial summary");
  assert.equal(items[0].publishedAt, "2026-12-03T08:00:00.000Z");
  assert.ok(!("body" in items[0]) && !("processed_body" in items[0]));
  assert.deepEqual(
    calls.map(({ args }) => args),
    [
      {
        p_query: JSON.stringify(vector),
        p_model_name: BGE_MODEL.name,
        p_model_version: TESTIMONY_MODEL_VERSION,
        p_excluded_ids: [],
        p_limit: 200,
      },
      { p_excluded_ids: [], p_limit: 200 },
      { p_ids: [id], p_limit: 5 },
    ],
  );
});

test("server nulls out common, Canaan (靈友), and blank placeholder excerpts before returning API stories", () => {
  for (const placeholder of [
    "來源連結見證，摘要待人工撰寫。",
    "《靈友》第12期（2024.5）第7頁。摘要待人工撰寫。",
    "《靈友》第900期（2030.1）第?頁。摘要待人工撰寫。",
    "   ",
    null,
  ]) {
    assert.equal(reviewedSummary(placeholder), null);
    const mapped = mapPublishedStory({
      id,
      content_type: "testimony",
      title: "Fictional story",
      excerpt: placeholder,
      source_name: "迦南會北部大專團契・靈友雙月刊",
      source_url: "https://example.invalid/story/2",
      topics: ["peace"],
      published_at: publishedAt,
    });
    assert.equal(mapped.summary, null);
  }

  assert.equal(reviewedSummary("  Editorial summary  "), "Editorial summary");
});
