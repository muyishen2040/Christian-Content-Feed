import assert from "node:assert/strict";
import { test } from "node:test";
import { storyTopicLabel } from "../lib/story-topics.ts";

test("story topics display the same Traditional Chinese label for slugs and legacy labels", () => {
  assert.equal(storyTopicLabel(["peace_anxiety"]), "平安與焦慮");
  assert.equal(storyTopicLabel(["家庭与婚姻"]), "家庭與婚姻");
  assert.equal(storyTopicLabel(["unknown", "感恩與恩典"]), "感恩與恩典");
  assert.equal(storyTopicLabel(["unknown"]), "生命見證");
  assert.equal(storyTopicLabel([]), "生命見證");
});
