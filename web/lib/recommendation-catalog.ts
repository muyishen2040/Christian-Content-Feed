import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";
import { z } from "zod";
import { storySchema } from "./contracts.ts";
import { BGE_MODEL, TESTIMONY_MODEL_VERSION } from "./embedding-model.ts";
import {
  createRecommendationEngine,
  MAX_RECOMMENDATIONS,
  type RecommendationCandidate,
  type RecommendationCatalog,
} from "./recommendations.ts";

const timestamp = z.iso.datetime({ offset: true });
const candidate = z.object({
  testimony_id: z.uuid(),
  source_id: z.uuid(),
  topics: z.array(z.string()),
  published_at: timestamp,
});
const similar = candidate.extend({ similarity: z.number() });
// Shared suffix written by both pipeline/importers/common.py and
// pipeline/importers/canaan_magazine.py until a human reviews a summary.
const PENDING_SUMMARY_PATTERN = /摘要待人工撰寫[。.]?\s*$/;

export function reviewedSummary(
  excerpt: string | null | undefined,
): string | null {
  const trimmed = excerpt?.trim();
  if (!trimmed || PENDING_SUMMARY_PATTERN.test(trimmed)) return null;
  return trimmed;
}

export const publishedStoryRow = z.object({
  id: z.uuid(),
  content_type: z.literal("testimony"),
  title: z.string(),
  excerpt: z.string().nullable(),
  source_name: z.string(),
  source_url: z.url({ protocol: /^https?$/ }),
  topics: z.array(z.string()),
  published_at: timestamp,
});

export function mapPublishedStory(row: z.infer<typeof publishedStoryRow>) {
  return storySchema.parse({
    id: row.id,
    contentType: row.content_type,
    title: row.title,
    summary: reviewedSummary(row.excerpt),
    sourceName: row.source_name,
    sourceUrl: row.source_url,
    topics: row.topics,
    publishedAt: new Date(row.published_at).toISOString(),
    isMock: false,
  });
}

function asCandidate(row: z.infer<typeof candidate>): RecommendationCandidate {
  return {
    id: row.testimony_id,
    sourceId: row.source_id,
    topics: row.topics,
    publishedAt: row.published_at,
  };
}

export function createSupabaseRecommendationCatalog(
  client: SupabaseClient,
): RecommendationCatalog {
  async function rpc(
    name: string,
    args: Record<string, unknown>,
  ): Promise<unknown> {
    const { data, error } = await client
      .rpc(name, args)
      .abortSignal(AbortSignal.timeout(5000));
    if (error) throw new Error("Recommendation catalog unavailable");
    return data;
  }

  return {
    async similar(vector, exclude) {
      const rows = await rpc("retrieve_testimony_candidates", {
        p_query: JSON.stringify(vector),
        p_model_name: BGE_MODEL.name,
        p_model_version: TESTIMONY_MODEL_VERSION,
        p_excluded_ids: exclude,
        p_limit: MAX_RECOMMENDATIONS,
      });
      return z
        .array(similar)
        .parse(rows)
        .map((row) => ({
          ...asCandidate(row),
          similarity: row.similarity,
        }));
    },
    async editorial(exclude) {
      const rows = await rpc("list_editorial_testimony_candidates", {
        p_excluded_ids: exclude,
        p_limit: MAX_RECOMMENDATIONS,
      });
      return z.array(candidate).parse(rows).map(asCandidate);
    },
    async published(ids, limit) {
      const rows = await rpc("read_ranked_testimonies", {
        p_ids: ids,
        p_limit: limit,
      });
      return z.array(publishedStoryRow).parse(rows).map(mapPublishedStory);
    },
  };
}

export function createSupabaseRecommendationEngine(
  serviceClient: SupabaseClient,
) {
  return createRecommendationEngine(
    createSupabaseRecommendationCatalog(serviceClient),
  );
}
