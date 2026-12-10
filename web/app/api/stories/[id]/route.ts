import { createClient } from "@supabase/supabase-js";
import { connection } from "next/server";
import { z } from "zod";
import { publishedStorySchema } from "@/lib/contracts";
import { databaseFeedSettings, feedError } from "@/lib/feed-api";
import {
  mapPublishedStory,
  publishedStoryRow,
} from "@/lib/recommendation-catalog";

const articleRow = publishedStoryRow.extend({
  article_text: z.string().nullable(),
});

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  await connection();
  const { id } = await params;
  if (
    process.env.ENABLE_DATABASE_FEED !== "true" ||
    !z.uuid().safeParse(id).success
  )
    return feedError(404, "story_not_found", "Story not found");

  const settings = databaseFeedSettings(process.env);
  if (!settings)
    return feedError(503, "story_unavailable", "Story temporarily unavailable");

  try {
    const client = createClient(settings.url, settings.access, {
      auth: { persistSession: false, autoRefreshToken: false },
    });
    const { data, error } = await client
      .rpc("read_published_story", { p_id: id })
      .abortSignal(AbortSignal.timeout(5000))
      .maybeSingle();
    if (error) throw error;
    if (!data) return feedError(404, "story_not_found", "Story not found");
    const row = articleRow.parse(data);
    const result = publishedStorySchema.parse({
      story: mapPublishedStory(row),
      articleText: row.article_text,
    });
    return Response.json(result, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return feedError(503, "story_unavailable", "Story temporarily unavailable");
  }
}
