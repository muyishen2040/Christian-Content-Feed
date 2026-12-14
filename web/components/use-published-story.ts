"use client";

import { useCallback, useEffect, useState } from "react";
import { publishedStorySchema, type PublishedStory } from "@/lib/contracts";

export type StoryLoad =
  | { status: "loading" | "not_found" | "error" | "idle" }
  | { status: "loaded"; detail: PublishedStory };

export type StoryLoadState = StoryLoad & { retry: () => void };

class StoryFetchError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// Share the active card's article between hold preview and the reader.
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
    throw new StoryFetchError(
      response.status,
      response.status === 404 ? "Story not found" : "Story unavailable",
    );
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

export function usePublishedStory(id: string | null): StoryLoadState {
  const [retryState, setRetryState] = useState<{
    id: string | null;
    count: number;
  }>({
    id,
    count: 0,
  });
  const attempt = retryState.id === id ? retryState.count : 0;
  const [result, setResult] = useState<{
    id: string;
    attempt: number;
    load: StoryLoad;
  }>();

  const retry = useCallback(() => {
    if (id && warmed?.id === id) {
      warmed = undefined;
    }
    setRetryState((current) => ({
      id,
      count: current.id === id ? current.count + 1 : 1,
    }));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();

    async function loadStory(storyId: string) {
      try {
        let detail: PublishedStory | null = null;
        if (
          attempt === 0 &&
          warmed?.id === storyId &&
          Date.now() - warmed.startedAt < WARM_WINDOW_MS
        ) {
          detail = await warmed.story;
          if (controller.signal.aborted) return;
        }
        detail ??= await fetchPublishedStory(storyId, controller.signal);
        if (!controller.signal.aborted)
          setResult({
            id: storyId,
            attempt,
            load: { status: "loaded", detail },
          });
      } catch (err) {
        if (!controller.signal.aborted) {
          const status =
            err instanceof StoryFetchError && err.status === 404
              ? "not_found"
              : "error";
          setResult({ id: storyId, attempt, load: { status } });
        }
      }
    }

    void loadStory(id);
    return () => controller.abort();
  }, [attempt, id]);

  if (!id) return { status: "idle", retry };
  const load =
    result?.id === id && result.attempt === attempt
      ? result.load
      : ({ status: "loading" } as const);
  return { ...load, retry };
}
