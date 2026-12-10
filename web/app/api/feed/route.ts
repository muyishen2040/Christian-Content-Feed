import { connection } from "next/server";
import { databaseFeedSettings, feedError, handleGetFeed } from "@/lib/feed-api";
import { createFeedDeps } from "@/lib/feed-server";
import { handleMockFeedGet } from "@/lib/mock-feed-route";

export async function GET(request: Request): Promise<Response> {
  await connection();
  if (process.env.ENABLE_DATABASE_FEED !== "true") {
    return handleMockFeedGet(request, process.env);
  }

  const settings = databaseFeedSettings(process.env);
  if (!settings)
    return feedError(503, "feed_unavailable", "Feed temporarily unavailable");
  return handleGetFeed(request, createFeedDeps(settings, true), settings.key);
}
