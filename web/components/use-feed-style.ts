"use client";

import { useCallback, useSyncExternalStore } from "react";
import {
  DEFAULT_FEED_STYLE,
  readFeedStyle,
  saveFeedStyle,
  subscribeFeedStyle,
  type FeedStyleId,
} from "@/lib/feed-style";

export function useFeedStyle(): [FeedStyleId, (next: FeedStyleId) => void] {
  const style = useSyncExternalStore(
    subscribeFeedStyle,
    () => readFeedStyle(),
    () => DEFAULT_FEED_STYLE,
  );
  const setStyle = useCallback((next: FeedStyleId) => {
    saveFeedStyle(next);
  }, []);
  return [style, setStyle];
}
