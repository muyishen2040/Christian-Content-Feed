import assert from "node:assert/strict";
import { chromium } from "playwright";

const browser = await chromium.launch({
  headless: true,
  ...(process.env.FEEDBACK_CHROME_PATH
    ? { executablePath: process.env.FEEDBACK_CHROME_PATH }
    : {}),
});
const baseUrl = process.env.FEED_TEST_URL ?? "http://127.0.0.1:3000";
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const stories = Array.from({ length: 6 }, (_, i) => ({
  id: uuid(901 + i),
  contentType: "testimony",
  title: `測試故事 ${i + 1}`,
  summary: "虛構的測試摘要",
  sourceName: "測試來源",
  sourceUrl: "https://example.org/story",
  topics: ["希望"],
  publishedAt: "2026-01-01T00:00:00.000Z",
  isMock: false,
}));
const states = new Map();
const events = new Map();
const replies = new Map();
const requestIds = [];
let nextEvent = 1100;
let failNext = false;
let failAfterCommit = false;
let holdUndo = false;
let releaseUndo;
const undoGate = new Promise((resolve) => {
  releaseUndo = resolve;
});

async function focusAndOpenStory(page, title) {
  await page.locator('[data-fan-card-active="true"]').first().focus();
  for (let i = 0; i < 8; i++) {
    const label = await page
      .locator('[data-fan-card-active="true"]')
      .first()
      .getAttribute("aria-label");
    if (label === `閱讀故事：${title}`) break;
    await page.keyboard.press("ArrowRight");
    await page.waitForTimeout(80);
  }
  await page.waitForFunction(
    (expected) =>
      document
        .querySelector('[data-fan-card-active="true"]')
        ?.getAttribute("aria-label") === expected,
    `閱讀故事：${title}`,
  );
  await page.locator('[data-fan-card-active="true"]').first().click();
  await page.getByTestId("unfold-reader").waitFor();
}

try {
  const page = await browser.newPage({
    viewport: { width: 375, height: 820 },
    locale: "zh-TW",
    reducedMotion: "reduce",
  });
  await page.route("**/api/feed**", async (route) => {
    if (new URL(route.request().url()).pathname !== "/api/feed")
      return route.fulfill({
        status: 200,
        json: { accepted: true, eventId: uuid(999) },
      });
    const start = new URL(route.request().url()).searchParams.has("cursor")
      ? 4
      : 0;
    const batch = start
      ? [stories[0], ...stories.slice(4)]
      : stories.slice(0, 4);
    const items = batch.map((story, i) => ({ ...story, rank: start + i + 1 }));
    await route.fulfill({
      json: {
        items,
        nextCursor: start ? null : "next-page",
        batchId: uuid(start ? 1202 : 1201),
        feedVariant: "baseline",
        safetyState: "normal",
        mock: false,
      },
    });
  });
  await page.route("**/api/saved**", async (route) => {
    await route.fulfill({
      json: {
        items: stories.filter((story) => states.get(story.id)?.saved),
        nextCursor: null,
      },
    });
  });
  await page.route("**/api/feedback", async (route) => {
    if (failNext) {
      failNext = false;
      return route.fulfill({ status: 503, json: {} });
    }
    const input = route.request().postDataJSON();
    if (input.action === "undo" && holdUndo) {
      holdUndo = false;
      await undoGate;
    }
    requestIds.push(input.requestId);
    if (replies.has(input.requestId))
      return route.fulfill({ json: replies.get(input.requestId) });
    const previous = {
      reaction: null,
      saved: false,
      ...states.get(input.testimonyId),
    };
    const next = { ...previous };
    if (input.action === "undo")
      Object.assign(next, events.get(input.undoEventId));
    if (input.action === "interested" || input.action === "not_for_me")
      next.reaction = input.action;
    if (input.action === "save" || input.action === "unsave")
      next.saved = input.action === "save";
    const eventId = uuid(nextEvent++);
    events.set(eventId, previous);
    states.set(input.testimonyId, next);
    const result = { eventId, testimonyId: input.testimonyId, ...next };
    replies.set(input.requestId, result);
    if (failAfterCommit) {
      failAfterCommit = false;
      return route.abort();
    }
    await route.fulfill({ json: result });
  });

  await page.goto(baseUrl);
  await page.locator('[data-testid="testimony-card"]').nth(5).waitFor();
  const skipWelcome = page.getByRole("button", { name: "略過，直接探索" });
  if (await skipWelcome.isVisible()) await skipWelcome.click();

  // Save story 1 inside unfolded reader -> verify persistence on /saved across reload
  await focusAndOpenStory(page, "測試故事 1");
  const firstGroup = page.getByRole("group", { name: "測試故事 1的回饋" });
  await firstGroup.getByRole("button", { name: "收藏", exact: true }).click();
  await firstGroup.getByRole("button", { name: "已收藏" }).waitFor();
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });

  await page.getByRole("link", { name: "我的收藏" }).click();
  await page.getByTestId("saved-grid").waitFor();
  await page.reload();
  await page.getByTestId("saved-grid").waitFor();
  assert.equal(
    await page.getByTestId("saved-grid").getByText("測試故事 1").count(),
    1,
  );
  await page.getByTestId("saved-grid").getByTestId("story-open").click();
  await page.getByRole("heading", { name: "測試故事 1" }).waitFor();
  assert.equal(
    await page
      .getByRole("link", { name: "前往原始見證 ↗" })
      .getAttribute("href"),
    "https://example.org/story",
  );
  await page.goBack();
  await page.getByTestId("saved-grid").waitFor();
  await page.getByRole("button", { name: "已收藏" }).click();
  await page.getByText("還沒有收藏的故事").waitFor();
  await page.getByRole("button", { name: "復原" }).click();
  await page.getByTestId("saved-grid").waitFor();
  await page.getByRole("link", { name: "← 返回故事" }).click();
  await page.waitForURL(baseUrl + "/");
  await page.locator('[data-testid="testimony-card"]').nth(5).waitFor();

  // Dismiss story 1 -> hides cleanly across deduplicated 6-card deck -> undo restores it
  const fanCard1 = page.locator(
    '[data-fan-index][aria-label="閱讀故事：測試故事 1"]',
  );
  const fanCard6 = page.locator(
    '[data-fan-index][aria-label="閱讀故事：測試故事 6"]',
  );
  await focusAndOpenStory(page, "測試故事 1");
  await firstGroup.getByRole("button", { name: "不適合我" }).click();
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });
  await fanCard1.waitFor({ state: "detached" });
  assert.equal(await fanCard1.count(), 0);
  assert.equal(await fanCard6.count(), 1);
  await page.getByRole("button", { name: "復原" }).click();
  await fanCard1.waitFor();

  // Open story 2 -> verify 503 recovery on Interested, idempotent retry on Save, and delayed undo race safety
  await focusAndOpenStory(page, "測試故事 2");
  const secondGroup = page.getByRole("group", { name: "測試故事 2的回饋" });
  failNext = true;
  await secondGroup.getByRole("button", { name: "感興趣" }).click();
  await page.getByRole("alert").filter({ hasText: "無法更新" }).waitFor();
  assert.equal(
    await secondGroup
      .getByRole("button", { name: "感興趣" })
      .getAttribute("aria-pressed"),
    "false",
  );
  await secondGroup.getByRole("button", { name: "感興趣" }).click();
  const interestedBtn = secondGroup.getByRole("button", {
    name: /感興趣/,
    pressed: true,
  });
  await interestedBtn.waitFor();
  assert.equal(await interestedBtn.isDisabled(), true);
  assert.equal(await interestedBtn.getAttribute("aria-pressed"), "true");

  failAfterCommit = true;
  await secondGroup.getByRole("button", { name: "收藏", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "無法更新" }).waitFor();
  await secondGroup.getByRole("button", { name: "收藏", exact: true }).click();
  await secondGroup.getByRole("button", { name: "已收藏" }).waitFor();
  assert.equal(
    requestIds.at(-1),
    requestIds.at(-2),
    "retry must reuse the original request ID",
  );

  // Trigger delayed undo of story 2's save while marking story 1 Interested
  holdUndo = true;
  const undoRequest = page.waitForRequest(
    (request) =>
      request.url().endsWith("/api/feedback") &&
      request.postDataJSON()?.action === "undo",
  );
  await page.getByRole("button", { name: "復原" }).click();
  await undoRequest;
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });

  await focusAndOpenStory(page, "測試故事 1");
  await firstGroup.getByRole("button", { name: "感興趣" }).click();
  await firstGroup
    .getByRole("button", { name: /感興趣/, pressed: true })
    .waitFor();
  releaseUndo();

  // Verify delayed undo reverted story 2's save without erasing story 1's newer undo notice
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });
  await focusAndOpenStory(page, "測試故事 2");
  await secondGroup.getByRole("button", { name: "收藏", exact: true }).waitFor();
  assert.equal(
    await page.getByRole("button", { name: "復原" }).count(),
    1,
    "a delayed undo must not erase a newer action's undo",
  );
  console.log(
    "PASS: feedback, undo, Saved reload, pagination, and failed-request recovery",
  );
  await page.close();

  // Verify MUY-61: transient /api/saved 503 does not disable reader feedback buttons,
  // and disabled buttons visibly look disabled.
  const saved503Page = await browser.newPage({
    viewport: { width: 375, height: 820 },
    locale: "zh-TW",
    reducedMotion: "reduce",
  });
  await saved503Page.route("**/api/feed**", async (route) => {
    if (new URL(route.request().url()).pathname !== "/api/feed")
      return route.fulfill({
        status: 200,
        json: { accepted: true, eventId: uuid(998) },
      });
    return route.fulfill({
      json: {
        items: stories.slice(0, 4).map((story, i) => ({ ...story, rank: i + 1 })),
        nextCursor: null,
        batchId: uuid(1301),
        feedVariant: "baseline",
        safetyState: "normal",
        mock: false,
      },
    });
  });
  await saved503Page.route("**/api/saved**", (route) =>
    route.fulfill({ status: 503, json: { error: "temporary" } }),
  );
  await saved503Page.route("**/api/feedback", (route) => {
    const input = route.request().postDataJSON();
    return route.fulfill({
      json: {
        eventId: uuid(1401),
        testimonyId: input.testimonyId,
        reaction: input.action === "interested" ? "interested" : null,
        saved: input.action === "save",
      },
    });
  });
  await saved503Page.goto(baseUrl);
  await saved503Page.locator('[data-testid="testimony-card"]').first().waitFor();
  const skip503 = saved503Page.getByRole("button", { name: "略過，直接探索" });
  if (await skip503.isVisible()) await skip503.click();
  await focusAndOpenStory(saved503Page, "測試故事 1");
  const group503 = saved503Page.getByRole("group", { name: "測試故事 1的回饋" });
  assert.equal(
    await group503.getByRole("button", { name: "感興趣" }).isDisabled(),
    false,
    "savedError must not disable 感興趣",
  );
  assert.equal(
    await group503.getByRole("button", { name: "不適合我" }).isDisabled(),
    false,
    "savedError must not disable 不適合我",
  );
  assert.equal(
    await group503.getByRole("button", { name: "收藏", exact: true }).isDisabled(),
    false,
    "savedError must not disable 收藏",
  );
  await group503.getByRole("button", { name: "感興趣" }).click();
  const pressed503 = group503.getByRole("button", {
    name: /感興趣/,
    pressed: true,
  });
  await pressed503.waitFor();
  const disabledOpacity = await pressed503.evaluate((el) =>
    Number.parseFloat(getComputedStyle(el).opacity),
  );
  assert.ok(
    disabledOpacity < 1,
    `Disabled reader button must look visually disabled, got opacity=${disabledOpacity}`,
  );
  await saved503Page.close();

  // Verify MUY-61: missing /api/saved 404 (pre-MUY-29 prod) falls back to local-only
  // session feedback & saved list cleanly without errors.
  const prod404Page = await browser.newPage({
    viewport: { width: 375, height: 820 },
    locale: "zh-TW",
    reducedMotion: "reduce",
  });
  await prod404Page.route("**/api/feed**", async (route) => {
    if (new URL(route.request().url()).pathname !== "/api/feed")
      return route.fulfill({
        status: 200,
        json: { accepted: true, eventId: uuid(997) },
      });
    return route.fulfill({
      json: {
        items: stories.slice(0, 4).map((story, i) => ({ ...story, rank: i + 1 })),
        nextCursor: null,
        batchId: uuid(1302),
        feedVariant: "baseline",
        safetyState: "normal",
        mock: false,
      },
    });
  });
  await prod404Page.route("**/api/saved**", (route) =>
    route.fulfill({
      status: 404,
      contentType: "text/html; charset=utf-8",
      body: "<!doctype html><html>404</html>",
    }),
  );
  await prod404Page.goto(baseUrl);
  await prod404Page.locator('[data-testid="testimony-card"]').first().waitFor();
  const skip404 = prod404Page.getByRole("button", { name: "略過，直接探索" });
  if (await skip404.isVisible()) await skip404.click();
  await focusAndOpenStory(prod404Page, "測試故事 1");
  const group404 = prod404Page.getByRole("group", { name: "測試故事 1的回饋" });
  await group404.getByRole("button", { name: "收藏", exact: true }).click();
  await group404.getByRole("button", { name: "已收藏" }).waitFor();
  await prod404Page.keyboard.press("Escape");
  await prod404Page.getByTestId("unfold-reader").waitFor({ state: "detached" });
  await prod404Page.getByRole("link", { name: "我的收藏" }).click();
  await prod404Page.getByTestId("saved-grid").waitFor();
  assert.equal(
    await prod404Page.getByTestId("saved-grid").getByText("測試故事 1").count(),
    1,
  );
  await prod404Page.getByText("目前收藏僅保留於本次瀏覽。").waitFor();
  console.log("PASS: MUY-61 savedError non-blocking + pre-MUY-29 local fallback");
  await prod404Page.close();
} finally {
  await browser.close();
}
