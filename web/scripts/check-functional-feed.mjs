import assert from "node:assert/strict";
import { chromium } from "playwright";

const baseUrl = process.env.FEED_TEST_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch({ headless: true });
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const importPlaceholder = "來源連結見證，摘要待人工撰寫。";
const longArticleEnding = "這是一段用於測試截斷的文章內容。".repeat(22);
const stories = Array.from({ length: 6 }, (_, i) => ({
  id: uuid(i + 401),
  contentType: "testimony",
  title: `測試見證故事 ${i + 1}`,
  summary:
    i === 5
      ? importPlaceholder
      : `第 ${i + 1} 篇測試摘要，僅用於檢查分頁和來源連結。`,
  sourceName: `測試出版者 ${i + 1}`,
  sourceUrl: `https://example.org/story/${i + 1}`,
  ...(i < 2
    ? {
        thumbnailUrl: "https://images.example.org/scene.jpg",
        thumbnailApproved: i === 0,
      }
    : {}),
  topics: [i === 0 ? "peace_anxiety" : "家庭与婚姻"],
  publishedAt: "2026-01-01T00:00:00.000Z",
  isMock: false,
}));

function payload(indices, token = null, batch = 501) {
  return {
    items: indices.map((index) => ({ ...stories[index], rank: index + 1 })),
    nextCursor: token,
    batchId: uuid(batch),
    feedVariant: "baseline",
    safetyState: "normal",
    mock: false,
  };
}

function feedPath(url) {
  return new URL(url).pathname === "/api/feed";
}
function eventPath(url) {
  return new URL(url).pathname === "/api/feed/events";
}

async function newPage() {
  const page = await browser.newPage({
    viewport: { width: 375, height: 820 },
    locale: "zh-TW",
    reducedMotion: "reduce",
  });
  await page.route(
    (url) => url.pathname === "/api/saved",
    (route) => route.fulfill({ json: { items: [], nextCursor: null } }),
  );
  return page;
}

try {
  // Full production-mode HTTP adapter, with network responses intercepted
  // before reaching any real service or publisher. No authentic content used.
  const page = await newPage();
  const events = [];
  const articleRequests = [];
  const cursors = [];
  // Hold the first mocked response until the loading state has actually been
  // observed. An immediately fulfilled mock can skip the transient skeleton.
  let releaseInitialResponse;
  const initialResponseGate = new Promise((resolve) => {
    releaseInitialResponse = resolve;
  });
  await page.route(feedPath, async (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    cursors.push(cursor);
    const response = cursor
      ? payload([3, 4, 5], null, 502) // overlap tests client deduplication
      : payload([0, 1, 2, 3], "next-page", 501);
    if (!cursor) await initialResponseGate;
    await route.fulfill({ status: 200, json: response });
  });
  await page.route(eventPath, async (route) => {
    const event = JSON.parse(route.request().postData() || "{}");
    events.push(event);
    await route.fulfill({
      status: 200,
      json: { accepted: true, eventId: event.eventId },
    });
  });
  await page.route(
    (url) => url.pathname.startsWith("/api/stories/"),
    (route) => {
      const id = new URL(route.request().url()).pathname.split("/").at(-1);
      articleRequests.push(id);
      const story = stories.find((item) => item.id === id);
      if (!story) return route.fulfill({ status: 404 });

      return route.fulfill({
        json: {
          story,
          articleText:
            story === stories[0]
              ? `[H1] 測試章節\n\n核准顯示的第一段。\n\n[H2] 測試小節\n\n核准顯示的第二段。\n\n${longArticleEnding}`
              : null,
        },
      });
    },
  );

  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await page.getByTestId("feed-loading").waitFor();
  releaseInitialResponse();

  // Wide-fan prefetches the second page automatically when fewer than 6 cards
  // are loaded, so all 6 deduplicated stories settle cleanly.
  await page.locator('[data-testid="testimony-card"]').nth(5).waitFor();
  const skipWelcome = page.getByRole("button", { name: "略過，直接探索" });
  if (await skipWelcome.isVisible()) await skipWelcome.click();

  assert.equal(await page.locator('[data-testid="testimony-card"]').count(), 6);
  assert.ok(
    cursors.includes("next-page"),
    "The next opaque cursor must be sent unchanged",
  );
  assert.equal(await page.getByTestId("load-more").count(), 0);
  assert.equal(await page.locator(".story-cover--authorized-image").count(), 1);
  const bundledCovers = await page
    .locator(".story-cover--illustration")
    .evaluateAll((covers) =>
      covers.map((cover) => cover.style.backgroundImage),
    );
  assert.equal(bundledCovers.length, 5);
  assert.ok(
    bundledCovers.every((image) => image.includes("/testimony-covers/")),
  );
  assert.equal(new Set(bundledCovers).size, 4);
  const deckCovers = await page
    .locator('[data-testid="testimony-card"] .story-cover')
    .evaluateAll((covers) =>
      covers.map((cover) => cover.style.backgroundImage),
    );
  deckCovers.forEach((cover, index) =>
    assert.notEqual(cover, deckCovers[(index + 1) % deckCovers.length]),
  );
  assert.equal(await page.getByText("精選故事 · 從這裡開始探索").count(), 1);

  // Centered first card emits a single batch-attributed impression after 1s
  await page.waitForTimeout(1400);
  assert.ok(
    events.some(
      (event) =>
        event.eventName === "impression" &&
        event.testimonyId === stories[0].id &&
        event.rank === 1 &&
        event.batchId === uuid(501) &&
        event.feedVariant === "baseline",
    ),
    "At least the first centered card should emit a batch-attributed impression",
  );
  assert.equal(
    events.filter(
      (event) =>
        event.eventName === "impression" && event.testimonyId === stories[0].id,
    ).length,
    1,
    "An already measured story must not emit duplicate impressions",
  );

  // The first card has approved full text and keeps its publisher link.
  const activeCard = page.locator('[data-fan-card-active="true"]').first();
  assert.equal(
    await activeCard.locator(".pl-kicker-row").textContent(),
    "平安與焦慮",
  );
  assert.doesNotMatch(await activeCard.innerText(), /No\.\s*\d+/);
  assert.equal(
    await activeCard.locator(".pl-sum").textContent(),
    stories[0].summary,
  );
  const box = await activeCard.boundingBox();
  assert.ok(box);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  const peek = activeCard.getByTestId("peek-article");
  await peek.waitFor();
  assert.equal(
    await peek.getByRole("heading").first().textContent(),
    "測試章節",
  );
  assert.equal(
    await peek.locator("p").first().textContent(),
    "核准顯示的第一段。",
  );
  assert.ok((await peek.textContent()).endsWith(longArticleEnding));
  await activeCard
    .locator('[data-testid="peek-article"][data-clipped="true"]')
    .waitFor();
  assert.ok(
    await peek.evaluate(
      (element) =>
        element.scrollHeight > element.clientHeight &&
        getComputedStyle(element).overflow === "hidden" &&
        element.getBoundingClientRect().bottom >
          element.closest(".wf-peek-veil").getBoundingClientRect().bottom - 80,
    ),
  );
  await page.mouse.up();
  await peek.waitFor({ state: "detached" });

  assert.equal(articleRequests.filter((id) => id === stories[0].id).length, 1);
  await activeCard.click();
  await page.getByTestId("unfold-reader").waitFor();
  const original = page.getByRole("link", {
    name: /前往原始見證：測試見證故事 1/,
  });
  assert.equal(
    await original.getAttribute("href"),
    "https://example.org/story/1",
  );
  assert.equal(await original.getAttribute("target"), "_blank");
  const article = page
    .getByTestId("unfold-reader")
    .locator(".story-article-text");
  await article.getByRole("heading", { name: "測試章節", level: 2 }).waitFor();
  await article.getByRole("heading", { name: "測試小節", level: 3 }).waitFor();
  assert.deepEqual(await article.locator("p").allTextContents(), [
    "核准顯示的第一段。",
    "核准顯示的第二段。",
    longArticleEnding,
  ]);
  assert.equal(articleRequests.filter((id) => id === stories[0].id).length, 1);
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });

  // Navigate to story 6 on the infinite wide fan (1 step left from card 1 wraps to card 6)
  await page.keyboard.press("ArrowLeft");
  await page.waitForFunction(
    () =>
      document
        .querySelector('[data-fan-card-active="true"]')
        ?.getAttribute("aria-label") === "閱讀故事：測試見證故事 6",
  );
  await page.locator('[data-fan-card-active="true"]').first().click();
  await page.getByTestId("unfold-reader").waitFor();
  await page.getByRole("heading", { name: "測試見證故事 6" }).waitFor();
  await page
    .getByText("完整見證請前往原始網站閱讀。", { exact: true })
    .waitFor();
  assert.equal(
    await page.getByTestId("unfold-reader").locator(".wf-unfold-lead").count(),
    0,
    "A source-only story must not be labeled as having a reviewed summary",
  );
  assert.equal(
    await page.getByText(importPlaceholder, { exact: true }).count(),
    0,
  );

  assert.equal(
    await page.locator(".story-article-text").count(),
    0,
    "A link-only story must not display full text",
  );
  assert.equal(
    await page
      .getByRole("link", { name: /前往原始見證：測試見證故事 6/ })
      .getAttribute("href"),
    "https://example.org/story/6",
  );
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });
  assert.equal(
    await page
      .locator('[data-fan-card-active="true"]')
      .first()
      .getAttribute("aria-label"),
    "閱讀故事：測試見證故事 6",
    "Closing the reader must preserve the active card position in the fan",
  );
  await page.goto(`${baseUrl}/stories/${stories[0].id}`);
  await page
    .locator(".story-article-text")
    .getByRole("heading", { name: "測試章節", level: 2 })
    .waitFor();
  assert.match(await page.locator(".sp-kicker").textContent(), /^平安與焦慮/);
  console.log(
    "PASS: pagination, impressions, covers, approved text, link-only fallback, standalone reader, and position preservation",
  );
  await page.close();

  const empty = await newPage();
  await empty.route(feedPath, (route) =>
    route.fulfill({ json: payload([], null, 503) }),
  );
  await empty.goto(baseUrl);
  await empty.getByTestId("feed-empty").waitFor();
  console.log("PASS: accessible empty state");
  await empty.close();

  const failed = await newPage();
  let calls = 0;
  await failed.route(feedPath, (route) => {
    calls++;
    return calls === 1
      ? route.fulfill({
          status: 503,
          json: { error: "Simulated unavailable" },
        })
      : route.fulfill({ json: payload([0, 1], null, 504) });
  });
  await failed.goto(baseUrl);
  await failed.getByTestId("feed-error").waitFor();
  await failed.getByRole("button", { name: "重試載入" }).click();
  await failed.locator('[data-testid="testimony-card"]').nth(1).waitFor();
  assert.equal(calls, 2);
  console.log("PASS: accessible error and retry state");
  await failed.close();

  // Verify MUY-59: /stories/[id] distinguishes 404 (not available) vs 503 (retryable error)
  const storyNotFound = await newPage();
  await storyNotFound.route(
    (url) => url.pathname.startsWith("/api/stories/"),
    (route) => route.fulfill({ status: 404, json: { error: "not_found" } }),
  );
  await storyNotFound.goto(`${baseUrl}/stories/does-not-exist`);
  await storyNotFound.getByTestId("story-not-found").waitFor();
  await storyNotFound
    .getByRole("heading", { name: "這則故事目前已無法閱讀" })
    .waitFor();
  assert.equal(
    await storyNotFound.getByRole("link", { name: "前往我的收藏" }).count(),
    1,
  );
  assert.equal(
    await storyNotFound.getByRole("button", { name: "重試載入" }).count(),
    0,
  );
  await storyNotFound.close();

  const storyTransient = await newPage();
  let storyAttempts = 0;
  await storyTransient.route(
    (url) => url.pathname.startsWith("/api/stories/"),
    (route) => {
      storyAttempts++;
      if (storyAttempts === 1) {
        return route.fulfill({
          status: 503,
          json: { error: "story_unavailable" },
        });
      }
      return route.fulfill({
        json: {
          story: stories[0],
          articleText: "[H1] 重試成功章節\n\n重試後成功載入的全文。",
        },
      });
    },
  );
  await storyTransient.goto(`${baseUrl}/stories/${stories[0].id}`);
  await storyTransient.getByTestId("story-load-error").waitFor();
  await storyTransient
    .getByRole("heading", { name: "暫時無法載入這則故事" })
    .waitFor();
  await storyTransient.getByRole("button", { name: "重試載入" }).click();
  await storyTransient
    .locator(".story-article-text")
    .getByRole("heading", { name: "重試成功章節", level: 2 })
    .waitFor();
  assert.equal(storyAttempts, 2);
  console.log("PASS: story 404 vs retryable server error states");
  await storyTransient.close();
} finally {
  await browser.close();
}
