import assert from "node:assert/strict";
import test from "node:test";
import { handleEditorialFeed } from "../lib/editorial-feed.ts";

const stage = "https://ejvymlkjxcupnkxtzdtv.supabase.co";
const now = Date.parse("2026-12-09T18:00:00Z");
const env = {
  VERCEL_ENV: "preview",
  NEXT_PUBLIC_SUPABASE_URL: stage,
  NEXT_PUBLIC_SUPABASE_ANON_KEY: "sb_publishable_example",
  FEED_CURSOR_SECRET: Buffer.alloc(32, 42).toString("base64"),
};
const app = "https://preview.example.test/api/feed";
const row = (number) => ({
  id: "00000000-0000-4000-8000-00000000000" + number,
  content_type: "testimony",
  title: "Fictional story " + number,
  excerpt: "Approved summary",
  source_name: "Fictional publisher",
  source_url: "https://example.invalid/story/" + number,
  topics: ["peace"],
  published_at: "2026-12-01T03:00:00.123456+00:00",
});

test("reads only the approved public projection and paginates ties without repeating stories", async () => {
  const calls = [];
  const fetcher = async (url, init) => {
    calls.push({ url, init });
    return Response.json(
      calls.length === 1
        ? [
            {
              ...row(1),
              body: "Private text",
              processed_body: "Private formatted text",
            },
            row(2),
          ]
        : [row(2)],
    );
  };
  const request = new Request(app + "?limit=1");
  const first = await handleEditorialFeed(request, env, fetcher, now);
  assert.equal(first.status, 200);
  assert.equal(first.headers.get("Cache-Control"), "no-store");
  const body = await first.json();
  assert.deepEqual(body.items, [
    {
      id: row(1).id,
      contentType: "testimony",
      title: "Fictional story 1",
      summary: "Approved summary",
      sourceName: "Fictional publisher",
      sourceUrl: "https://example.invalid/story/1",
      topics: ["peace"],
      publishedAt: "2026-12-01T03:00:00.123Z",
      isMock: false,
      rank: 1,
    },
  ]);
  assert.equal(body.feedVariant, "baseline");
  assert.equal(body.mock, false);

  const second = await handleEditorialFeed(
    new Request(app + "?limit=1&cursor=" + body.nextCursor),
    env,
    fetcher,
    now + 1000,
  );
  assert.equal(second.status, 200);
  const next = await second.json();
  assert.deepEqual(
    next.items.map(({ id, rank }) => ({ id, rank })),
    [{ id: row(2).id, rank: 2 }],
  );
  assert.equal(next.nextCursor, null);
  assert.notEqual(next.batchId, body.batchId);
  assert.equal(calls[0].url.origin, stage);
  assert.equal(calls[0].url.pathname, "/rest/v1/published_testimonies");
  assert.equal(
    calls[0].url.searchParams.get("select"),
    "id,content_type,title,excerpt,source_name,source_url,topics,published_at",
  );
  assert.equal(
    calls[0].url.searchParams.get("order"),
    "published_at.desc,id.asc",
  );
  assert.equal(calls[0].url.searchParams.get("limit"), "2");
  assert.equal(calls[0].init.redirect, "error");
  assert.deepEqual(calls[0].init.headers, {
    apikey: env.NEXT_PUBLIC_SUPABASE_ANON_KEY,
  });
  assert.equal(
    calls[1].url.searchParams.get("published_at"),
    calls[0].url.searchParams.get("published_at"),
  );
  assert.equal(
    calls[1].url.searchParams.get("or"),
    '(published_at.lt."' +
      row(1).published_at +
      '",and(published_at.eq."' +
      row(1).published_at +
      '",id.gt.' +
      row(1).id +
      "))",
  );
});

test("refuses altered, expired, or differently signed cursors before querying", async () => {
  const first = await handleEditorialFeed(
    new Request(app + "?limit=1"),
    env,
    async () => Response.json([row(1), row(2)]),
    now,
  );
  const { nextCursor } = await first.json();
  const changed =
    nextCursor.slice(0, -1) + (nextCursor.endsWith("A") ? "B" : "A");
  let requests = 0;
  const failIfFetched = async () => {
    requests++;
    return Response.json([]);
  };
  for (const [token, config, time] of [
    [changed, env, now],
    [nextCursor, env, now + 2 * 24 * 60 * 60 * 1000],
    [
      nextCursor,
      { ...env, FEED_CURSOR_SECRET: Buffer.alloc(32, 9).toString("base64") },
      now,
    ],
  ]) {
    const result = await handleEditorialFeed(
      new Request(app + "?cursor=" + token),
      config,
      failIfFetched,
      time,
    );
    assert.equal(result.status, 400);
    assert.equal((await result.json()).error.code, "invalid_cursor");
  }
  assert.equal(requests, 0);
});

test("rejects invalid limits and won't send a key to a different Preview database", async () => {
  let requests = 0;
  const failIfFetched = async () => {
    requests++;
    return Response.json([]);
  };
  assert.equal(
    (
      await handleEditorialFeed(
        new Request(app + "?limit=21"),
        env,
        failIfFetched,
        now,
      )
    ).status,
    400,
  );
  assert.equal(
    (
      await handleEditorialFeed(
        new Request(app),
        {
          ...env,
          NEXT_PUBLIC_SUPABASE_URL: "https://production.example.test",
        },
        failIfFetched,
        now,
      )
    ).status,
    503,
  );
  assert.equal(
    (
      await handleEditorialFeed(
        new Request(app),
        {
          ...env,
          NEXT_PUBLIC_SUPABASE_ANON_KEY: "sb_secret_private",
        },
        failIfFetched,
        now,
      )
    ).status,
    503,
  );
  assert.equal(requests, 0);
});

test("returns an empty baseline for an empty catalog and keeps upstream errors private", async () => {
  const request = new Request(app);
  const response = await handleEditorialFeed(
    request,
    env,
    async () => Response.json([]),
    now,
  );
  const empty = await response.json();
  assert.equal(response.status, 200);
  assert.deepEqual(empty.items, []);
  assert.equal(empty.nextCursor, null);

  const failed = await handleEditorialFeed(
    request,
    env,
    async () => new Response("internal database details", { status: 500 }),
    now,
  );
  assert.equal(failed.status, 503);
  assert.deepEqual(await failed.json(), {
    error: {
      code: "feed_unavailable",
      message: "Feed temporarily unavailable",
    },
  });
});
