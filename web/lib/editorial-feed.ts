import { createHmac, randomUUID, timingSafeEqual } from "node:crypto";
import { z } from "zod";
import { feedQuerySchema, feedResponseSchema } from "./contracts.ts";
import { STAGING_URL } from "./staging-check.ts";

const NO_STORE = { "Cache-Control": "no-store" };
const CURSOR_LIFETIME_MS = 24 * 60 * 60 * 1000;
const uuid = z.uuid();
const timestamp = z.iso.datetime({ offset: true });
const cursorSchema = z
  .object({
    cutoff: timestamp,
    publishedAt: timestamp,
    id: uuid,
    rank: z.number().int().positive(),
  })
  .strict();
type Cursor = z.infer<typeof cursorSchema>;

const publishedRowSchema = z.object({
  id: uuid,
  content_type: z.literal("testimony"),
  title: z.string().min(1),
  excerpt: z.string().min(1),
  source_name: z.string().min(1),
  source_url: z.url({ protocol: /^https?$/ }),
  topics: z.array(z.string()),
  published_at: timestamp,
});
const publishedRowsSchema = z.array(publishedRowSchema);

function sign(payload: string, key: Buffer): Buffer {
  // Include a purpose so future personalized cursors can use a distinct format.
  return createHmac("sha256", key)
    .update("editorial-feed-v1:")
    .update(payload)
    .digest();
}

function encodeCursor(cursor: Cursor, key: Buffer): string {
  const payload = Buffer.from(JSON.stringify(cursor)).toString("base64url");
  return [payload, sign(payload, key).toString("base64url")].join(".");
}

function decodeCursor(token: string, key: Buffer, now: number): Cursor | null {
  const match = /^([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]{43})$/.exec(token);
  if (!match) return null;
  const [, payload, signature] = match;
  const expected = sign(payload, key).toString("base64url");
  if (
    !timingSafeEqual(
      Buffer.from(expected, "ascii"),
      Buffer.from(signature, "ascii"),
    )
  ) {
    return null;
  }
  try {
    const result = cursorSchema.safeParse(
      JSON.parse(Buffer.from(payload, "base64url").toString("utf8")),
    );
    if (!result.success) return null;
    const cutoff = Date.parse(result.data.cutoff);
    if (cutoff > now || now - cutoff > CURSOR_LIFETIME_MS) return null;
    return result.data;
  } catch {
    return null;
  }
}

function error(status: number, code: string, message: string): Response {
  return Response.json(
    { error: { code, message } },
    { status, headers: NO_STORE },
  );
}

export async function handleEditorialFeed(
  request: Request,
  env: Record<string, string | undefined>,
  fetcher: typeof fetch = fetch,
  now: number = Date.now(),
): Promise<Response> {
  const query = feedQuerySchema.safeParse(
    Object.fromEntries(new URL(request.url).searchParams),
  );
  if (!query.success) {
    return error(400, "invalid_pagination", "Invalid pagination parameters");
  }

  const url = env.NEXT_PUBLIC_SUPABASE_URL;
  const publicKey = env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const rawKey = env.FEED_CURSOR_SECRET;
  if (
    !url ||
    (env.VERCEL_ENV === "preview" && url !== STAGING_URL) ||
    !publicKey ||
    !/^sb_publishable_[A-Za-z0-9_-]+$/.test(publicKey) ||
    !rawKey ||
    !/^[A-Za-z0-9+/]{43}=$/.test(rawKey)
  ) {
    return error(503, "feed_unavailable", "Feed temporarily unavailable");
  }
  const key = Buffer.from(rawKey, "base64");
  const cursor = query.data.cursor
    ? decodeCursor(query.data.cursor, key, now)
    : null;
  if (query.data.cursor && !cursor) {
    return error(400, "invalid_cursor", "Restart the feed to get a new cursor");
  }
  const cutoff = cursor?.cutoff ?? new Date(now).toISOString();

  try {
    // The public projection enforces source approval and never contains bodies.
    const endpoint = new URL("/rest/v1/published_testimonies", url);
    endpoint.searchParams.set(
      "select",
      "id,content_type,title,excerpt,source_name,source_url,topics,published_at",
    );
    endpoint.searchParams.set("order", "published_at.desc,id.asc");
    endpoint.searchParams.set("published_at", "lte." + cutoff);
    endpoint.searchParams.set("source_url", "not.is.null");
    endpoint.searchParams.set("limit", String(query.data.limit + 1));
    if (cursor) {
      const publishedAt = '"' + cursor.publishedAt + '"';
      endpoint.searchParams.set(
        "or",
        "(published_at.lt." +
          publishedAt +
          ",and(published_at.eq." +
          publishedAt +
          ",id.gt." +
          cursor.id +
          "))",
      );
    }

    const response = await fetcher(endpoint, {
      headers: { apikey: publicKey },
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) throw new Error("Published feed query failed");
    const rows = publishedRowsSchema.parse(await response.json());
    const page = rows.slice(0, query.data.limit);
    const offset = cursor?.rank ?? 0;
    const last = page.at(-1);
    const nextCursor =
      last && rows.length > page.length
        ? encodeCursor(
            {
              cutoff,
              publishedAt: last.published_at,
              id: last.id,
              rank: offset + page.length,
            },
            key,
          )
        : null;
    return Response.json(
      feedResponseSchema.parse({
        batchId: randomUUID(),
        feedVariant: "baseline",
        safetyState: "normal",
        mock: false,
        nextCursor,
        items: page.map((row, index) => ({
          id: row.id,
          contentType: row.content_type,
          title: row.title,
          summary: row.excerpt,
          sourceName: row.source_name,
          sourceUrl: row.source_url,
          topics: row.topics,
          publishedAt: new Date(row.published_at).toISOString(),
          rank: offset + index + 1,
          isMock: false,
        })),
      }),
      { headers: NO_STORE },
    );
  } catch {
    return error(503, "feed_unavailable", "Feed temporarily unavailable");
  }
}
