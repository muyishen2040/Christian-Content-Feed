import { createHmac, randomUUID, timingSafeEqual } from "node:crypto";
import { z } from "zod";
import {
  feedEventRequestSchema,
  feedQuerySchema,
  feedResponseSchema,
  type FeedEventRequest,
} from "./contracts.ts";
import { isTrustedMutation } from "./csrf.ts";
import type {
  createRecommendationEngine,
  RecommendationSnapshot,
} from "./recommendations.ts";
import { PREFERENCE_MODEL_VERSION } from "./embedding-model.ts";
import { STAGING_URL } from "./staging-check.ts";

type RecommendationEngine = ReturnType<typeof createRecommendationEngine>;
export type Viewer = {
  key: string;
  userId: string | null;
  preference: { vector: number[]; modelVersion: string } | null;
  dismissedIds: string[];
  recentlyShownIds: string[];
};

export interface FeedDeps {
  viewer(): Promise<Viewer>;
  userId(): Promise<string | null>;
  recommendations: RecommendationEngine;
  saveSnapshot(
    snapshot: RecommendationSnapshot,
    userId: string | null,
  ): Promise<void>;
  loadSnapshot(
    id: string,
    viewerKey: string,
  ): Promise<RecommendationSnapshot | null>;
  saveBatch(
    batchId: string,
    snapshotId: string,
    placements: Record<string, number>,
  ): Promise<void>;
  recordEvent(
    userId: string,
    event: FeedEventRequest,
  ): Promise<"accepted" | "conflict" | "batch_mismatch">;
}

const NO_STORE = { "Cache-Control": "no-store" };
const MAX_EVENT_BYTES = 4096;
const cursorSchema = z
  .object({
    id: z.uuid(),
    offset: z.number().int().min(1).max(200),
  })
  .strict();
type Cursor = z.infer<typeof cursorSchema>;

export type FeedSettings = { url: string; access: string; key: Buffer };

export function databaseFeedSettings(
  env: Record<string, string | undefined>,
): FeedSettings | null {
  const url = env.NEXT_PUBLIC_SUPABASE_URL;
  const secret = env.FEED_CURSOR_SECRET;
  const access = env.SUPABASE_SECRET_KEY || env.SUPABASE_SERVICE_ROLE_KEY;
  if (
    !url ||
    !secret ||
    !/^[A-Za-z0-9+/]{43}=$/.test(secret) ||
    !access ||
    access.startsWith("sb_publishable_")
  )
    return null;
  try {
    const parsed = new URL(url);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(
      parsed.hostname,
    );
    if (
      (parsed.protocol !== "https:" &&
        !(loopback && parsed.protocol === "http:")) ||
      parsed.username ||
      parsed.password ||
      parsed.pathname !== "/" ||
      parsed.search ||
      parsed.hash ||
      (env.VERCEL_ENV === "preview" && parsed.origin !== STAGING_URL) ||
      (env.VERCEL_ENV === "production" && parsed.origin === STAGING_URL)
    )
      return null;
    return { url: parsed.origin, access, key: Buffer.from(secret, "base64") };
  } catch {
    return null;
  }
}

export function signViewer(
  secret: Buffer,
  userId: string | null,
  guestId: string,
): string {
  return createHmac("sha256", secret)
    .update(userId ? "user:" + userId : "guest:" + guestId)
    .digest("hex");
}

function mac(serialized: string, viewerKey: string, key: Buffer): string {
  return createHmac("sha256", key)
    .update("feed-snapshot-v1:" + viewerKey + ":" + serialized)
    .digest("base64url");
}

function encodeCursor(cursor: Cursor, viewerKey: string, key: Buffer): string {
  const payload = Buffer.from(JSON.stringify(cursor)).toString("base64url");
  return payload + "." + mac(payload, viewerKey, key);
}

function decodeCursor(
  token: string,
  viewerKey: string,
  key: Buffer,
): Cursor | null {
  const parts = /^([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]{43})$/.exec(token);
  if (!parts) return null;
  const [, payload, signature] = parts;
  if (
    !timingSafeEqual(
      Buffer.from(mac(payload, viewerKey, key)),
      Buffer.from(signature),
    )
  )
    return null;
  try {
    const result = cursorSchema.safeParse(
      JSON.parse(Buffer.from(payload, "base64url").toString("utf8")),
    );
    return result.success ? result.data : null;
  } catch {
    return null;
  }
}

export function feedError(
  status: number,
  code: string,
  message: string,
): Response {
  return Response.json(
    { error: { code, message } },
    { status, headers: NO_STORE },
  );
}

const invalidCursor = () =>
  feedError(400, "invalid_cursor", "Restart the feed to get a new cursor");

export async function handleGetFeed(
  request: Request,
  deps: FeedDeps,
  key: Buffer,
): Promise<Response> {
  const parsed = feedQuerySchema.safeParse(
    Object.fromEntries(new URL(request.url).searchParams),
  );
  if (!parsed.success)
    return feedError(
      400,
      "invalid_pagination",
      "Invalid pagination parameters",
    );

  try {
    const viewer = await deps.viewer();
    const query = parsed.data;
    const cursor = query.cursor
      ? decodeCursor(query.cursor, viewer.key, key)
      : null;
    if (query.cursor && !cursor) return invalidCursor();
    const preference =
      viewer.preference?.modelVersion === PREFERENCE_MODEL_VERSION
        ? viewer.preference
        : null;
    const exclusions = {
      dismissedIds: viewer.dismissedIds,
      recentlyShownIds: viewer.recentlyShownIds,
    };
    const snapshot = cursor
      ? await deps.loadSnapshot(cursor.id, viewer.key)
      : await deps.recommendations.start({
          viewerKey: viewer.key,
          preference,
          firstPageSize: query.limit,
          ...exclusions,
        });
    if (
      !snapshot ||
      (snapshot.variant === "personalized" && !preference) ||
      (cursor && cursor.offset > snapshot.storyIds.length)
    )
      return invalidCursor();

    const [page] = await Promise.all([
      deps.recommendations.page(snapshot, {
        viewerKey: viewer.key,
        offset: cursor?.offset ?? 0,
        limit: query.limit,
        ...exclusions,
      }),
      cursor ? undefined : deps.saveSnapshot(snapshot, viewer.userId),
    ]);
    const batchId = randomUUID();
    if (viewer.userId && page.items.length) {
      await deps.saveBatch(
        batchId,
        snapshot.id,
        Object.fromEntries(page.items.map(({ id, rank }) => [id, rank])),
      );
    }
    return Response.json(
      feedResponseSchema.parse({
        items: page.items,
        batchId,
        feedVariant: page.variant,
        mock: false,
        safetyState: "normal",
        nextCursor:
          page.nextOffset === null
            ? null
            : encodeCursor(
                { id: snapshot.id, offset: page.nextOffset },
                viewer.key,
                key,
              ),
      }),
      { headers: NO_STORE },
    );
  } catch {
    return feedError(503, "feed_unavailable", "Feed temporarily unavailable");
  }
}

async function readEvent(request: Request): Promise<FeedEventRequest | null> {
  if (
    Number(request.headers.get("content-length")) > MAX_EVENT_BYTES ||
    !request.body
  )
    return null;
  const reader = request.body.getReader();
  const decoder = new TextDecoder();
  let length = 0,
    text = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      length += value.byteLength;
      if (length > MAX_EVENT_BYTES) {
        await reader.cancel();
        return null;
      }
      text += decoder.decode(value, { stream: true });
    }
    const parsed = feedEventRequestSchema.safeParse(
      JSON.parse(text + decoder.decode()),
    );
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  } finally {
    reader.releaseLock();
  }
}

export async function handleFeedEvent(
  request: Request,
  deps: FeedDeps,
): Promise<Response> {
  if (!isTrustedMutation(request))
    return feedError(403, "forbidden_origin", "Cross-site request refused");
  try {
    const userId = await deps.userId();
    if (!userId) return feedError(401, "no_session", "No visitor session");
    const event = await readEvent(request);
    if (!event) return feedError(400, "invalid_event", "Invalid feed event");
    const status = await deps.recordEvent(userId, event);
    if (status === "conflict")
      return feedError(
        409,
        "event_conflict",
        "Event ID was reused with different details",
      );
    if (status === "batch_mismatch")
      return feedError(
        400,
        "batch_mismatch",
        "Event does not match a served batch",
      );
    return Response.json(
      { accepted: true, eventId: event.eventId },
      { headers: NO_STORE },
    );
  } catch {
    return feedError(503, "feed_unavailable", "Feed temporarily unavailable");
  }
}
