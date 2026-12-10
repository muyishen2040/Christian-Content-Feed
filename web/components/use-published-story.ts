"use client";

import { useEffect, useState } from "react";
import { publishedStorySchema, type PublishedStory } from "@/lib/contracts";

export type StoryLoad =
  | { status: "loading" | "error" | "idle" }
  | { status: "loaded"; detail: PublishedStory };

export function usePublishedStory(id: string | null): StoryLoad {
  const [result, setResult] = useState<{ id: string; load: StoryLoad }>();

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();

    async function loadStory(storyId: string) {
      try {
        const response = await fetch(
          `/api/stories/${encodeURIComponent(storyId)}`,
          {
            cache: "no-store",
            signal: controller.signal,
          },
        );
        if (!response.ok) {
          await response.body?.cancel();
          throw new Error("Story unavailable");
        }
        const detail = publishedStorySchema.parse(await response.json());
        if (!controller.signal.aborted)
          setResult({ id: storyId, load: { status: "loaded", detail } });
      } catch {
        if (!controller.signal.aborted)
          setResult({ id: storyId, load: { status: "error" } });
      }
    }

    void loadStory(id);
    return () => controller.abort();
  }, [id]);

  if (!id) return { status: "idle" };
  return result?.id === id ? result.load : { status: "loading" };
}
