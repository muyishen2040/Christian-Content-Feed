"use client";

import { useEffect, useState } from "react";
import { publishedStorySchema, type PublishedStory } from "@/lib/contracts";

export type StoryLoad =
  | { status: "loading" | "error" | "idle" }
  | { status: "loaded"; detail: PublishedStory };

// Reuse one speculative read for the active card, within a short window.
let warmed:
  | { id: string; startedAt: number; story: Promise<PublishedStory | null> }
  | undefined;
const WARM_WINDOW_MS = 5000;

async function fetchPublishedStory(id: string, signal: AbortSignal) {
  const response = await fetch(`/api/stories/${encodeURIComponent(id)}`, {
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    await response.body?.cancel();
    throw new Error("Story unavailable");
  }
  return publishedStorySchema.parse(await response.json());
}

export function warmPublishedStory(id: string) {
  const startedAt = Date.now();
  if (warmed?.id === id && startedAt - warmed.startedAt < WARM_WINDOW_MS)
    return;
  warmed = {
    id,
    startedAt,
    story: fetchPublishedStory(id, AbortSignal.timeout(WARM_WINDOW_MS)).catch(
      () => null,
    ),
  };
}

export function usePublishedStory(id: string | null): StoryLoad {
  const [result, setResult] = useState<{ id: string; load: StoryLoad }>();

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();

    async function loadStory(storyId: string) {
      try {
        let detail: PublishedStory | null = null;
        if (
          warmed?.id === storyId &&
          Date.now() - warmed.startedAt < WARM_WINDOW_MS
        ) {
          const pending = warmed.story;
          warmed = undefined;
          detail = await pending;
          if (controller.signal.aborted) return;
        }
        detail ??= await fetchPublishedStory(storyId, controller.signal);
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
