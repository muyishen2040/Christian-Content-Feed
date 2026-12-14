import assert from "node:assert/strict";
import { test } from "node:test";
import {
  fanIllustrationSlot,
  storySummary,
  storyVisual,
} from "../lib/story-visual.ts";
import { storySchema } from "../lib/contracts.ts";
import { mockStories } from "../lib/mock-data.ts";

const real = {
  ...mockStories[0],
  isMock: false,
  sourceUrl: "https://publisher.example/story",
};

test("fictional fixtures use distinct, clearly illustrative demo backgrounds", () => {
  assert.equal(storyVisual(mockStories[0], 1).className, "story-cover--0");
  assert.equal(storyVisual(mockStories[1], 2).className, "story-cover--1");
});

test("adjacent deck cards use different illustration slots even when wrapping", () => {
  for (let count = 2; count <= 20; count++) {
    const slots = Array.from({ length: count }, (_, index) =>
      fanIllustrationSlot(index, count),
    );
    slots.forEach((slot, index) =>
      assert.notEqual(slot, slots[(index + 1) % count]),
    );
  }
});

test("unapproved or missing thumbnails use a stable bundled cover", () => {
  const visual = storyVisual(real, 1);
  assert.match(visual.backgroundImage, /\/testimony-covers\/[^/]+\.webp/);
  for (const story of [
    real,
    { ...real, thumbnailUrl: "https://images.example/cover.png" },
    {
      ...real,
      thumbnailUrl: "https://images.example/cover.png",
      thumbnailApproved: false,
    },
    {
      ...real,
      thumbnailUrl: "http://images.example/cover.png",
      thumbnailApproved: true,
    },
  ]) {
    assert.deepEqual(storyVisual(story, 3), visual);
  }
  const other = { ...real, id: "00000000-0000-4000-8000-000000000002" };
  assert.notEqual(
    storyVisual(other, 1).backgroundImage,
    visual.backgroundImage,
  );
});

test("approved HTTPS thumbnail is allowed and non-mock source attribution is required", () => {
  const approved = {
    ...real,
    thumbnailUrl: "https://images.example/approved.jpg",
    thumbnailApproved: true,
  };
  assert.ok(storySchema.safeParse(approved).success);
  const image = storyVisual(approved, 2);
  assert.equal(image.hasImage, true);
  assert.equal(image.className, "story-cover--authorized-image");
  assert.match(image.backgroundImage, /images\.example\/approved\.jpg/);
  assert.equal(
    storySchema.safeParse({ ...approved, sourceUrl: null }).success,
    false,
  );
});

test("returns null when the server omits a reviewed summary and keeps reviewed summaries", () => {
  assert.equal(storySummary({ summary: null }), null);
  assert.equal(storySummary({ summary: "   " }), null);
  assert.equal(
    storySummary({ summary: "Editorial summary" }),
    "Editorial summary",
  );
});
