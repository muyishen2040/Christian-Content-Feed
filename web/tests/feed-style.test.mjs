import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import {
  DEFAULT_FEED_STYLE,
  FEED_STYLES,
  FEED_STYLE_OPTIONS,
  FEED_STYLE_STORAGE_KEY,
  parseFeedStyle,
  readFeedStyle,
  resetFeedStyleForTests,
  saveFeedStyle,
} from "../lib/feed-style.ts";

beforeEach(() => {
  resetFeedStyleForTests();
});

test("defaults to 典藏底片 (polaroid) and validates style values strictly", () => {
  assert.equal(DEFAULT_FEED_STYLE, "polaroid");
  assert.deepEqual(FEED_STYLES, ["polaroid", "liquid", "book"]);
  assert.equal(FEED_STYLE_OPTIONS[0].id, "polaroid");
  assert.equal(FEED_STYLE_OPTIONS.length, 3);

  assert.equal(parseFeedStyle("polaroid"), "polaroid");
  assert.equal(parseFeedStyle("liquid"), "liquid");
  assert.equal(parseFeedStyle("book"), "book");
  assert.equal(parseFeedStyle("unknown"), "polaroid");
  assert.equal(parseFeedStyle(""), "polaroid");
  assert.equal(parseFeedStyle(null), "polaroid");
  assert.equal(parseFeedStyle(42), "polaroid");
});

test("persists selected style in storage and restores across reloads", () => {
  const store = new Map();
  const mockStorage = {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => {
      store.set(key, value);
    },
  };

  assert.equal(readFeedStyle(mockStorage), "polaroid");
  assert.equal(saveFeedStyle("liquid", mockStorage), "liquid");
  assert.equal(store.get(FEED_STYLE_STORAGE_KEY), "liquid");
  assert.equal(store.size, 1);

  // Simulate a fresh page load with cleared in-memory cache
  resetFeedStyleForTests();
  assert.equal(readFeedStyle(mockStorage), "liquid");

  saveFeedStyle("book", mockStorage);
  resetFeedStyleForTests();
  assert.equal(readFeedStyle(mockStorage), "book");

  // Corrupted storage value safely falls back to polaroid
  store.set(FEED_STYLE_STORAGE_KEY, "invalid-theme");
  resetFeedStyleForTests();
  assert.equal(readFeedStyle(mockStorage), "polaroid");
});

test("falls back gracefully in memory when browser storage throws", () => {
  const throwingStorage = {
    getItem: () => {
      throw new Error("storage blocked");
    },
    setItem: () => {
      throw new Error("quota exceeded");
    },
  };

  assert.equal(readFeedStyle(throwingStorage), "polaroid");
  assert.equal(saveFeedStyle("book", throwingStorage), "book");
  assert.equal(readFeedStyle(throwingStorage), "book");
});
