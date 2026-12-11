import type { Story } from "./contracts.ts";

// Metadata-only imports use this placeholder until a summary is reviewed.
const IMPORT_SUMMARY_PLACEHOLDER = "來源連結見證，摘要待人工撰寫。";

export function storySummary(story: Story): string | null {
  return story.summary === IMPORT_SUMMARY_PLACEHOLDER ? null : story.summary;
}

const illustrativeCovers = [
  "coastal-dawn",
  "forest-path",
  "river-valley",
  "window-light",
] as const;

export function storyVisual(
  story: Story,
  rank: number,
  illustrationSlot?: number,
): {
  className: string;
  backgroundImage?: string;
  hasImage: boolean;
} {
  if (story.isMock) {
    return {
      className: `story-cover--${(rank - 1) % 4}`,
      hasImage: true,
    };
  }
  if (story.thumbnailApproved === true && story.thumbnailUrl) {
    try {
      const url = new URL(story.thumbnailUrl);
      if (url.protocol === "https:") {
        return {
          className: "story-cover--authorized-image",
          backgroundImage: `linear-gradient(180deg, rgb(13 23 23 / 28%) 0%, rgb(12 24 21 / 86%) 100%), url(${JSON.stringify(url.href)})`,
          hasImage: true,
        };
      }
    } catch {
      // Invalid source metadata uses a bundled illustrative cover.
    }
  }
  const index =
    illustrationSlot ??
    Number.parseInt(story.id.slice(-8), 16) % illustrativeCovers.length;
  return {
    className: "story-cover--illustration",
    backgroundImage: `linear-gradient(180deg, rgb(13 23 23 / 12%) 0%, rgb(12 24 21 / 75%) 100%), url("/testimony-covers/${illustrativeCovers[index]}.webp")`,
    hasImage: true,
  };
}

export function fanIllustrationSlot(index: number, count: number): number {
  const slot = index % illustrativeCovers.length;
  // Keep both ends distinct when the deck wraps.
  return index > 0 && index === count - 1 && slot === 0 ? 1 : slot;
}
