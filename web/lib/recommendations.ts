import { randomUUID } from "node:crypto";
import type { FeedResponse, Story } from "./contracts.ts";
import { BGE_MODEL, PREFERENCE_MODEL_VERSION } from "./embedding-model.ts";

export const RECOMMENDATION_VERSION = "bge-diverse-v1";
export const MAX_RECOMMENDATIONS = 200;
const RECENT_WINDOW = 4;
const SOURCE_PENALTY = 0.12;
const TOPIC_PENALTY = 0.08;

type Variant = FeedResponse["feedVariant"];

export type RecommendationCandidate = {
  id: string;
  sourceId: string;
  topics: readonly string[];
  publishedAt: string;
};

export type SimilarCandidate = RecommendationCandidate & { similarity: number };

export interface RecommendationCatalog {
  similar(
    vector: readonly number[],
    exclude: readonly string[],
  ): Promise<SimilarCandidate[]>;
  editorial(exclude: readonly string[]): Promise<RecommendationCandidate[]>;
  published(ids: readonly string[], limit: number): Promise<Story[]>;
}

type Exclusions = {
  dismissedIds?: readonly string[];
  recentlyShownIds?: readonly string[];
};

type Preference = { vector: readonly number[]; modelVersion: string };

type StartOptions = Exclusions & {
  viewerKey: string;
  preference: Preference | null;
  firstPageSize: number;
};

// Store this privately on the server and resolve it using the verified viewer.
export type RecommendationSnapshot = Readonly<{
  id: string;
  viewerKey: string;
  storyIds: readonly string[];
  variant: Variant;
  recommendationVersion: string;
}>;

type PageOptions = Exclusions & {
  viewerKey: string;
  offset: number;
  limit: number;
};

function exclusionSet(options: Exclusions): Set<string> {
  return new Set([
    ...(options.dismissedIds ?? []),
    ...(options.recentlyShownIds ?? []),
  ]);
}

function validPreference(
  preference: Preference | null,
): preference is Preference {
  if (
    !preference ||
    preference.modelVersion !== PREFERENCE_MODEL_VERSION ||
    preference.vector.length !== BGE_MODEL.dimension ||
    !preference.vector.every(Number.isFinite)
  )
    return false;
  const norm = Math.hypot(...preference.vector);
  return norm > 0 && Number.isFinite(norm);
}

function byPublication(
  a: RecommendationCandidate,
  b: RecommendationCandidate,
): number {
  return (
    Date.parse(b.publishedAt) - Date.parse(a.publishedAt) ||
    a.id.localeCompare(b.id)
  );
}

function limitIsValid(limit: number): boolean {
  return Number.isInteger(limit) && limit >= 1 && limit <= 20;
}

function rerank<T extends RecommendationCandidate>(
  candidates: T[],
  exclude: Set<string>,
  firstPageSize: number,
  relevance: (candidate: T, index: number, size: number) => number,
): string[] {
  const seenIds = new Set(exclude);
  const pool = candidates
    .flatMap((candidate, index) => {
      if (seenIds.has(candidate.id)) return [];
      seenIds.add(candidate.id);
      return [
        {
          candidate,
          relevance: relevance(candidate, index, candidates.length),
        },
      ];
    })
    .slice(0, MAX_RECOMMENDATIONS);
  const selected: T[] = [];
  const firstSources = new Set<string>();
  const firstTopics = new Set<string>();

  while (pool.length) {
    const recent = selected.slice(-RECENT_WINDOW);
    const recentSources = new Set(recent.map((story) => story.sourceId));
    const recentTopics = new Set(recent.flatMap((story) => story.topics));
    const slots = firstPageSize - selected.length;
    const needSource =
      slots > 0 &&
      firstSources.size === 1 &&
      pool.some(({ candidate }) => !firstSources.has(candidate.sourceId));
    const needTopic =
      slots > 0 &&
      selected.length > 0 &&
      firstTopics.size < 2 &&
      pool.some(({ candidate }) =>
        candidate.topics.some((topic) => !firstTopics.has(topic)),
      );
    const reserveCoverage =
      slots > 0 && slots <= Number(needSource) + Number(needTopic);
    const scored = pool.map(({ candidate, relevance }, index) => {
      const topics = new Set(candidate.topics);
      const overlap = [...topics].filter((topic) =>
        recentTopics.has(topic),
      ).length;
      const score =
        relevance -
        (recentSources.has(candidate.sourceId) ? SOURCE_PENALTY : 0) -
        (TOPIC_PENALTY * overlap) / Math.max(1, topics.size);
      const coverage =
        Number(needSource && !firstSources.has(candidate.sourceId)) +
        Number(
          needTopic && [...topics].some((topic) => !firstTopics.has(topic)),
        );
      return { candidate, index, score, coverage };
    });
    const best = scored.reduce((a, b) => {
      if (reserveCoverage && a.coverage !== b.coverage)
        return a.coverage > b.coverage ? a : b;
      const difference =
        b.score - a.score || byPublication(a.candidate, b.candidate);
      return difference <= 0 ? a : b;
    });

    selected.push(best.candidate);
    pool.splice(best.index, 1);
    if (slots > 0) {
      firstSources.add(best.candidate.sourceId);
      best.candidate.topics.forEach((topic) => firstTopics.add(topic));
    }
  }
  return selected.map((story) => story.id);
}

export function createRecommendationEngine(catalog: RecommendationCatalog) {
  return {
    async start(options: StartOptions): Promise<RecommendationSnapshot> {
      if (!options.viewerKey || !limitIsValid(options.firstPageSize)) {
        throw new Error("Invalid recommendation context");
      }
      const exclude = exclusionSet(options);
      const preference = options.preference;
      let candidates: SimilarCandidate[] = [];
      if (validPreference(preference)) {
        try {
          candidates = await catalog.similar(preference.vector, [...exclude]);
        } catch {
          // Retrieval can time out. Fall back without logging the preference.
        }
      }
      let storyIds = rerank(
        candidates,
        exclude,
        options.firstPageSize,
        (item) => item.similarity,
      );
      const variant: Variant = storyIds.length ? "personalized" : "baseline";
      if (variant === "baseline") {
        const editorial = await catalog.editorial([...exclude]);
        storyIds = rerank(
          [...editorial].sort(byPublication),
          exclude,
          options.firstPageSize,
          (_item, index, size) => 1 - index / Math.max(size - 1, 1),
        );
      }
      return Object.freeze({
        id: randomUUID(),
        viewerKey: options.viewerKey,
        variant,
        storyIds: Object.freeze(storyIds),
        recommendationVersion: RECOMMENDATION_VERSION,
      });
    },

    async page(snapshot: RecommendationSnapshot, options: PageOptions) {
      const { viewerKey, offset, limit } = options;
      if (
        !viewerKey ||
        viewerKey !== snapshot.viewerKey ||
        !limitIsValid(limit) ||
        !Number.isInteger(offset) ||
        offset < 0 ||
        offset > snapshot.storyIds.length
      ) {
        throw new Error("Invalid recommendation page");
      }

      const exclude = exclusionSet(options);
      const remaining = snapshot.storyIds
        .slice(offset)
        .map((id, index) => ({ id, rank: offset + index + 1 }))
        .filter(({ id }) => !exclude.has(id));
      const eligibleIds = remaining.map(({ id }) => id);
      const rows = eligibleIds.length
        ? await catalog.published(eligibleIds, limit + 1)
        : [];
      const storiesById = new Map(rows.map((story) => [story.id, story]));
      const current = remaining.flatMap(({ id, rank }) => {
        const story = storiesById.get(id);
        return story ? [{ ...story, rank }] : [];
      });
      const items = current.slice(0, limit);
      return {
        items,
        nextOffset:
          current.length > limit ? (items.at(-1)?.rank ?? null) : null,
        variant: snapshot.variant,
        recommendationVersion: snapshot.recommendationVersion,
      };
    },
  };
}
