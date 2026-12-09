export const FEED_STYLES = ["polaroid", "liquid", "book"] as const;

export type FeedStyleId = (typeof FEED_STYLES)[number];

export const DEFAULT_FEED_STYLE: FeedStyleId = "polaroid";
export const FEED_STYLE_STORAGE_KEY = "testimony-feed:style";
const STYLE_CHANGE_EVENT = "testimony-feed:style-changed";

export const FEED_STYLE_OPTIONS: ReadonlyArray<{
  id: FeedStyleId;
  name: string;
  subtitle: string;
  swatch: string;
}> = [
  {
    id: "polaroid",
    name: "典藏底片",
    subtitle: "棉紙相簿角貼 · 暖色拍立得",
    swatch: "linear-gradient(135deg, #efe8dc 50%, #915239 50%)",
  },
  {
    id: "liquid",
    name: "流光琉璃",
    subtitle: "動態極光背景 · 透明折射玻璃",
    swatch: "linear-gradient(135deg, #0d161b 50%, #8cd9b8 50%)",
  },
  {
    id: "book",
    name: "線裝直排",
    subtitle: "直排書脊印記 · 書腰大字摘要",
    swatch: "linear-gradient(135deg, #f6f2e8 50%, #b13a2d 50%)",
  },
];

let inMemoryStyle: FeedStyleId = DEFAULT_FEED_STYLE;

export function parseFeedStyle(value: unknown): FeedStyleId {
  if (typeof value === "string") {
    const found = FEED_STYLES.find((style) => style === value);
    if (found) return found;
  }
  return DEFAULT_FEED_STYLE;
}

type StorageLike = Pick<Storage, "getItem" | "setItem">;

// Only a non-sensitive visual style enum is persisted. Personal text,
// preference vectors, and identity data never enter browser storage here.
export function readFeedStyle(storage?: StorageLike | null): FeedStyleId {
  const target =
    storage !== undefined
      ? storage
      : typeof window !== "undefined"
        ? safeLocalStorage()
        : null;
  if (!target) return inMemoryStyle;
  try {
    const raw = target.getItem(FEED_STYLE_STORAGE_KEY);
    if (raw === null) return inMemoryStyle;
    const parsed = parseFeedStyle(raw);
    inMemoryStyle = parsed;
    return parsed;
  } catch {
    return inMemoryStyle;
  }
}

export function saveFeedStyle(
  style: FeedStyleId,
  storage?: StorageLike | null,
): FeedStyleId {
  const valid = parseFeedStyle(style);
  inMemoryStyle = valid;
  const target =
    storage !== undefined
      ? storage
      : typeof window !== "undefined"
        ? safeLocalStorage()
        : null;
  if (target) {
    try {
      target.setItem(FEED_STYLE_STORAGE_KEY, valid);
    } catch {
      // Browsing without storage (private mode / quota) must still work.
    }
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(STYLE_CHANGE_EVENT));
  }
  return valid;
}

export function subscribeFeedStyle(listener: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === FEED_STYLE_STORAGE_KEY) {
      listener();
    }
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(STYLE_CHANGE_EVENT, listener);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(STYLE_CHANGE_EVENT, listener);
  };
}

export function resetFeedStyleForTests(): void {
  inMemoryStyle = DEFAULT_FEED_STYLE;
}

function safeLocalStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
