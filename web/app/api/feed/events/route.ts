import {
  databaseFeedSettings,
  feedError,
  handleFeedEvent,
} from "@/lib/feed-api";
import { createFeedDeps } from "@/lib/feed-server";

export async function POST(request: Request): Promise<Response> {
  if (process.env.ENABLE_DATABASE_FEED !== "true") {
    return feedError(404, "not_found", "Feed events are unavailable");
  }

  const settings = databaseFeedSettings(process.env);
  if (!settings)
    return feedError(503, "feed_unavailable", "Feed temporarily unavailable");
  return handleFeedEvent(request, createFeedDeps(settings, false));
}
