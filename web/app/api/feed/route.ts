import { connection } from "next/server";
import { handleEditorialFeed } from "@/lib/editorial-feed";
import { handleMockFeedGet } from "@/lib/mock-feed-route";

export async function GET(request: Request): Promise<Response> {
  await connection();
  return process.env.ENABLE_DATABASE_FEED === "true"
    ? handleEditorialFeed(request, process.env)
    : handleMockFeedGet(request, process.env);
}
