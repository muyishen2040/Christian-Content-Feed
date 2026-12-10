import "server-only";

import { randomUUID } from "node:crypto";
import { cookies } from "next/headers";
import { createClient } from "@supabase/supabase-js";
import { z } from "zod";
import { signViewer, type FeedDeps, type FeedSettings } from "./feed-api.ts";
import { BGE_MODEL } from "./embedding-model.ts";
import { createSupabaseRecommendationEngine } from "./recommendation-catalog.ts";
import { createSessionDeps } from "./supabase-server.ts";

const GUEST_COOKIE = "feed-guest";
const eventStatus = z.enum(["accepted", "conflict", "batch_mismatch"]);
const snapshotRow = z.object({
  id: z.uuid(),
  viewer_key: z.string(),
  story_ids: z.array(z.uuid()).max(200),
  variant: z.enum(["baseline", "personalized"]),
  recommendation_version: z.string(),
});
const viewerRow = z.object({
  preference_vector: z.string().nullable(),
  model_version: z.string().nullable(),
  dismissed_ids: z.array(z.uuid()),
  recently_shown_ids: z.array(z.uuid()),
});

function parsePreference(vector: string | null, modelVersion: string | null) {
  if (!vector || !modelVersion) return null;
  try {
    const numbers = z
      .array(z.number())
      .length(BGE_MODEL.dimension)
      .parse(JSON.parse(vector));
    return { vector: numbers, modelVersion };
  } catch {
    return null;
  }
}

export function createFeedDeps(
  settings: FeedSettings,
  guestBrowsing: boolean,
): FeedDeps {
  const { url, access, key } = settings;
  const client = createClient(url, access, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  async function rpc(
    name: string,
    payload: Record<string, unknown>,
  ): Promise<unknown> {
    const { data, error } = await client
      .rpc(name, payload)
      .abortSignal(AbortSignal.timeout(5000));
    if (error) throw new Error("Feed data request failed");
    return data;
  }

  async function authenticatedId(store: Awaited<ReturnType<typeof cookies>>) {
    if (!store.getAll().some(({ name }) => name.startsWith("sb-"))) return null;
    return (await createSessionDeps().getUser())?.id ?? null;
  }

  return {
    async userId() {
      return authenticatedId(await cookies());
    },
    recommendations: createSupabaseRecommendationEngine(client),
    async viewer() {
      const store = await cookies();
      const userId = await authenticatedId(store);
      if (userId) {
        const [context] = z
          .array(viewerRow)
          .length(1)
          .parse(await rpc("read_feed_viewer", { p_user_id: userId }));
        return {
          key: signViewer(key, userId, ""),
          userId,
          preference: parsePreference(
            context.preference_vector,
            context.model_version,
          ),
          dismissedIds: context.dismissed_ids,
          recentlyShownIds: context.recently_shown_ids,
        };
      }
      let guestId = store.get(GUEST_COOKIE)?.value;
      if (guestBrowsing && !z.uuid().safeParse(guestId).success) {
        guestId = randomUUID();
        store.set(GUEST_COOKIE, guestId, {
          httpOnly: true,
          sameSite: "lax",
          secure: process.env.NODE_ENV === "production",
          path: "/api/feed",
          maxAge: 3600,
        });
      }
      return {
        key: signViewer(key, null, guestId ?? ""),
        userId: null,
        preference: null,
        dismissedIds: [],
        recentlyShownIds: [],
      };
    },
    async saveSnapshot(snapshot, userId) {
      await rpc("save_feed_snapshot", {
        p_id: snapshot.id,
        p_viewer_key: snapshot.viewerKey,
        p_user_id: userId,
        p_story_ids: snapshot.storyIds,
        p_variant: snapshot.variant,
        p_recommendation_version: snapshot.recommendationVersion,
      });
    },
    async loadSnapshot(id, viewerKey) {
      const { data, error } = await client
        .from("feed_snapshots")
        .select("id,viewer_key,story_ids,variant,recommendation_version")
        .eq("id", id)
        .eq("viewer_key", viewerKey)
        .gt("expires_at", new Date().toISOString())
        .abortSignal(AbortSignal.timeout(5000))
        .maybeSingle();
      if (error) throw new Error("Feed snapshot unavailable");
      if (!data) return null;
      const row = snapshotRow.parse(data);
      return {
        id: row.id,
        viewerKey: row.viewer_key,
        storyIds: row.story_ids,
        variant: row.variant,
        recommendationVersion: row.recommendation_version,
      };
    },
    async saveBatch(id, snapshotId, placements) {
      const { error } = await client
        .from("feed_served_batches")
        .insert({ id, snapshot_id: snapshotId, placements })
        .abortSignal(AbortSignal.timeout(5000));
      if (error) throw new Error("Feed batch unavailable");
    },
    async recordEvent(userId, event) {
      return eventStatus.parse(
        await rpc("record_ranked_feed_event", {
          p_user_id: userId,
          p_event_id: event.eventId,
          p_testimony_id: event.testimonyId,
          p_batch_id: event.batchId,
          p_page_view_id: event.pageViewId,
          p_rank: event.rank,
          p_variant: event.feedVariant,
          p_event_name: event.eventName,
        }),
      );
    },
  };
}
