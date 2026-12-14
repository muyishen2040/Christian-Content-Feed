import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright";

const baseUrl = process.env.DESIGN_PREVIEW_URL || "http://127.0.0.1:3000";
const output = "artifacts/design-preview";
const widths = [320, 375, 768, 1280];
const browser = await chromium.launch({ headless: true });

try {
  await mkdir(output, { recursive: true });
  for (const width of widths) {
    const page = await browser.newPage({
      viewport: { width, height: 820 },
      deviceScaleFactor: 1,
      reducedMotion: "reduce",
      locale: "zh-TW",
    });
    const response = await page.goto(baseUrl, { waitUntil: "networkidle" });
    assert.equal(response?.status(), 200, `HTTP 200 at ${width}px`);
    await page.getByTestId("wide-fan-shell").waitFor();
    await page.locator('[data-testid="testimony-card"]').first().waitFor();

    // Dismiss the optional welcome overlay so the full-screen wide-fan stage is visible
    const skipWelcome = page.getByRole("button", { name: "略過，直接探索" });
    if (await skipWelcome.isVisible()) {
      await skipWelcome.click();
    }

    const shell = page.getByTestId("wide-fan-shell");
    assert.equal(
      await shell.getAttribute("data-feed-style"),
      "polaroid",
      `Default style must be 典藏底片 (polaroid) at ${width}px`,
    );

    const cardCount = await page
      .locator('[data-testid="testimony-card"]')
      .count();
    assert.ok(cardCount >= 4, `Expected at least 4 cards at ${width}px`);
    assert.equal(
      await page.getByText("所有故事與圖片均為示意", { exact: false }).count(),
      1,
    );

    const layout = await page.evaluate(() => {
      const viewport = window.innerWidth;
      const activeCard = document.querySelector('[data-fan-card-active="true"]');
      const activeRect = activeCard?.getBoundingClientRect();
      const headerRect = document
        .querySelector(".wf-corner-header")
        ?.getBoundingClientRect();
      const stageRect = document
        .querySelector(".wf-fan-stage")
        ?.getBoundingClientRect();
      const footerRect = document
        .querySelector(".wf-micro-footer")
        ?.getBoundingClientRect();
      const saveHaloRect = document
        .querySelector(".wf-toss-halo.top")
        ?.getBoundingClientRect();
      const covers = [...document.querySelectorAll(".story-cover")];
      const backgrounds = covers.map(
        (el) => getComputedStyle(el).backgroundImage,
      );
      const hasBackground =
        backgrounds.length >= 4 &&
        backgrounds.every((value) => value !== "none");
      return {
        viewport,
        scrollWidth: document.documentElement.scrollWidth,
        activeFits:
          Boolean(activeRect) &&
          activeRect.left >= -2 &&
          activeRect.right <= viewport + 2,
        headerFits:
          Boolean(headerRect) &&
          headerRect.left >= -2 &&
          headerRect.right <= viewport + 2,
        headerClearsCard:
          Boolean(activeRect && headerRect) &&
          activeRect.top >= headerRect.bottom - 1,
        haloClearsHeader:
          Boolean(saveHaloRect && headerRect) &&
          saveHaloRect.top >= headerRect.bottom - 1,
        stageClearsFooter:
          Boolean(stageRect && footerRect) &&
          stageRect.bottom <= footerRect.top + 1,
        hasBackground,
      };
    });
    assert.ok(
      layout.scrollWidth <= width + 1 && layout.activeFits && layout.headerFits,
      `Layout overflow at ${width}px: ${JSON.stringify(layout)}`,
    );
    assert.ok(
      layout.headerClearsCard &&
        layout.haloClearsHeader &&
        layout.stageClearsFooter,
      `Header/footer overlap at ${width}px: ${JSON.stringify(layout)}`,
    );
    assert.ok(layout.hasBackground, "All story cards require a cover visual");

    await page.screenshot({
      path: `${output}/feed-${width}.png`,
      fullPage: false,
      animations: "disabled",
    });

    // Unfold active card into full-screen reader and verify focus + save toggle
    const activeCard = page.locator('[data-fan-card-active="true"]').first();
    await activeCard.click();
    await page.getByTestId("unfold-reader").waitFor();
    await page.waitForFunction(
      () =>
        document.activeElement?.getAttribute("data-testid") === "unfold-close",
    );

    const buttons = page.getByRole("group", { name: /的回饋/ }).first();
    const save = buttons.getByRole("button", { name: "收藏" });
    assert.equal(await save.getAttribute("aria-pressed"), "false");
    await save.click();
    assert.equal(
      await buttons.getByRole("button", { name: "已收藏" }).getAttribute("aria-pressed"),
      "true",
    );
    await buttons.getByRole("button", { name: "已收藏" }).click();
    assert.equal(await save.getAttribute("aria-pressed"), "false");

    await page.keyboard.press("Escape");
    await page.getByTestId("unfold-reader").waitFor({ state: "detached" });

    // Verify dedicated /stories/[id] route still renders cleanly without overflow
    const storyRes = await page.goto(
      `${baseUrl}/stories/00000000-0000-4000-8000-000000000101`,
      { waitUntil: "networkidle" },
    );
    assert.equal(storyRes?.status(), 200);
    await page.getByRole("heading", { name: "在新的地方，重新找到盼望" }).waitFor();
    const articleWidth = await page.evaluate(
      () => document.documentElement.scrollWidth,
    );
    assert.ok(articleWidth <= width + 1, `Article overflow at ${width}px`);
    await page.screenshot({
      path: `${output}/article-${width}.png`,
      fullPage: true,
      animations: "disabled",
    });
    await page.getByRole("link", { name: "← 返回故事" }).click();
    await page.getByTestId("wide-fan-shell").waitFor();
    console.log(
      `PASS ${width}px: wide-fan feed, unfold reader, article, images, actions, no overflow`,
    );
    await page.close();
  }

  // Verify style switcher persistence, scoped keyboard handling, and visible focus outline
  const page = await browser.newPage({
    viewport: { width: 375, height: 820 },
    reducedMotion: "reduce",
    locale: "zh-TW",
  });
  await page.goto(baseUrl, { waitUntil: "networkidle" });
  const skipWelcome = page.getByRole("button", { name: "略過，直接探索" });
  if (await skipWelcome.isVisible()) await skipWelcome.click();

  const switcher = page.getByTestId("style-switcher-trigger");
  await switcher.focus();
  await page.keyboard.press("Space");
  await page.getByTestId("style-switcher-popover").waitFor();
  assert.equal(
    await page.getByTestId("unfold-reader").count(),
    0,
    "Space on focused button must not hijack and unfold a story",
  );
  await page.getByTestId("style-option-liquid").click();
  assert.equal(
    await page.getByTestId("wide-fan-shell").getAttribute("data-feed-style"),
    "liquid",
  );
  await page.reload({ waitUntil: "networkidle" });
  await page.locator('[data-fan-card-active="true"]').first().waitFor();
  assert.equal(
    await page.getByTestId("wide-fan-shell").getAttribute("data-feed-style"),
    "liquid",
    "Chosen style must persist across page reloads",
  );

  // Switch to book style too, and wait for the popover to close & restore focus to trigger
  await page.getByTestId("style-switcher-trigger").click();
  await page.getByTestId("style-option-book").click();
  await page
    .getByTestId("style-switcher-popover")
    .waitFor({ state: "detached" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("data-testid") ===
      "style-switcher-trigger",
  );
  assert.equal(
    await page.getByTestId("wide-fan-shell").getAttribute("data-feed-style"),
    "book",
  );

  // Verify iPhone 13 (390x664) header/footer clearance (MUY-56, MUY-57)
  await page.setViewportSize({ width: 390, height: 664 });
  const iphoneClearance = await page.evaluate(() => {
    const header = document
      .querySelector(".wf-corner-header")
      .getBoundingClientRect();
    const card = document
      .querySelector('[data-fan-card-active="true"]')
      .getBoundingClientRect();
    const stage = document
      .querySelector(".wf-fan-stage")
      .getBoundingClientRect();
    const footer = document
      .querySelector(".wf-micro-footer")
      .getBoundingClientRect();
    const saveHalo = document
      .querySelector(".wf-toss-halo.top")
      .getBoundingClientRect();
    return {
      headerBottom: header.bottom,
      cardTop: card.top,
      haloTop: saveHalo.top,
      stageBottom: stage.bottom,
      footerTop: footer.top,
    };
  });
  assert.ok(
    iphoneClearance.cardTop >= iphoneClearance.headerBottom &&
      iphoneClearance.haloTop >= iphoneClearance.headerBottom &&
      iphoneClearance.stageBottom <= iphoneClearance.footerTop + 1,
    `iPhone 13 clearance failed: ${JSON.stringify(iphoneClearance)}`,
  );

  await page.setViewportSize({ width: 320, height: 568 });
  const bookLayout = await page
    .locator('[data-fan-card-active="true"]')
    .evaluate((card) => {
      const cover = card
        .querySelector(".bk-visual-col .story-cover")
        .getBoundingClientRect();
      const title = card.querySelector(".bk-title").getBoundingClientRect();
      const summary = card.querySelector(".bk-obi").getBoundingClientRect();
      return {
        coverBottom: cover.bottom,
        titleBottom: title.bottom,
        summaryTop: summary.top,
      };
    });
  assert.ok(
    Math.max(bookLayout.coverBottom, bookLayout.titleBottom) <=
      bookLayout.summaryTop,
    `Book cover and title must stay above the summary: ${JSON.stringify(bookLayout)}`,
  );
  await page.setViewportSize({ width: 375, height: 820 });

  // Verify secondary pages (/saved, /personalize, /support) inherit the persisted style with no overflow
  await page.getByTestId("nav-saved").click();
  await page.getByTestId("styled-page-shell").waitFor();
  assert.equal(
    await page.getByTestId("styled-page-shell").getAttribute("data-feed-style"),
    "book",
    "/saved must inherit the persisted feed style",
  );
  const savedWidth = await page.evaluate(
    () => document.documentElement.scrollWidth,
  );
  assert.ok(savedWidth <= 376, `/saved overflow at 375px: ${savedWidth}`);
  await page.getByRole("link", { name: "← 返回故事" }).click();
  await page.locator('[data-fan-card-active="true"]').first().waitFor();

  // Verify Chinese 404 page inherits persisted style and links back to feed & saved (MUY-58)
  const notFoundRes = await page.goto(`${baseUrl}/nope`, {
    waitUntil: "networkidle",
  });
  assert.equal(notFoundRes?.status(), 404, "Unknown URL must return HTTP 404");
  await page.getByTestId("not-found-page").waitFor();
  assert.equal(
    await page.getByTestId("styled-page-shell").getAttribute("data-feed-style"),
    "book",
    "404 page must inherit the reader's chosen style",
  );
  await page.getByRole("heading", { name: "找不到這個頁面" }).waitFor();
  assert.equal(
    await page.getByRole("link", { name: "返回故事動態" }).getAttribute("href"),
    "/",
  );
  assert.equal(
    await page.getByRole("link", { name: "前往我的收藏" }).getAttribute("href"),
    "/saved",
  );
  await page.getByRole("link", { name: "返回故事動態" }).click();
  await page.locator('[data-fan-card-active="true"]').first().waitFor();

  // Verify visible keyboard focus outline on the active fan card via real Tab navigation
  // (+ Enter to unfold + Escape focus restoration)
  const activeCard = page.locator('[data-fan-card-active="true"]').first();
  for (let step = 0; step < 12; step++) {
    const onActive = await page.evaluate(
      () =>
        document.activeElement?.getAttribute("data-fan-card-active") === "true",
    );
    if (onActive) break;
    await page.keyboard.press("Tab");
  }
  assert.ok(
    await page.evaluate(
      () =>
        document.activeElement?.getAttribute("data-fan-card-active") === "true",
    ),
    "Tab navigation must reach the active fan card",
  );
  const focusDebug = await activeCard.evaluate((element) => {
    const style = getComputedStyle(element);
    return {
      outlineStyle: style.outlineStyle,
      outlineWidth: style.outlineWidth,
      focus: element.matches(":focus"),
      focusVisible: element.matches(":focus-visible"),
      activeTestId: document.activeElement?.getAttribute("data-testid"),
    };
  });
  assert.ok(
    focusDebug.outlineStyle !== "none" &&
      Number.parseFloat(focusDebug.outlineWidth) >= 2,
    `Active fan card needs a visible keyboard focus outline: ${JSON.stringify(focusDebug)}`,
  );
  await page.keyboard.press("Enter");
  await page.getByTestId("unfold-reader").waitFor();
  await page.keyboard.press("Escape");
  await page.getByTestId("unfold-reader").waitFor({ state: "detached" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("data-fan-card-active") === "true",
  );
  console.log(
    "PASS: style switcher persistence, scoped keyboard handling, and focus restoration",
  );
  await page.close();
} finally {
  await browser.close();
}
