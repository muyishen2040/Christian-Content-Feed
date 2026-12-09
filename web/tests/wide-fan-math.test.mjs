import assert from "node:assert/strict";
import { test } from "node:test";
import {
  chineseVolumeNumeral,
  computeFanSlot,
  createWheelStepTracker,
  cyclicOffset,
  normalizeIndex,
  resolveHorizontalDragTarget,
  shouldHandleFanKey,
  stepCriticallyDamped,
  stepExponential,
} from "../lib/wide-fan-math.ts";

test("normalizeIndex wraps positive, negative, and empty lengths", () => {
  assert.equal(normalizeIndex(0, 6), 0);
  assert.equal(normalizeIndex(7, 6), 1);
  assert.equal(normalizeIndex(-1, 6), 5);
  assert.equal(normalizeIndex(-7, 6), 5);
  assert.equal(normalizeIndex(3, 0), 0);
});

test("cyclicOffset computes shortest ring distance for decks of 5+ cards", () => {
  assert.equal(cyclicOffset(0, 0, 6), 0);
  assert.equal(cyclicOffset(5, 0, 6), -1);
  assert.equal(cyclicOffset(0, 5, 6), 1);
  // Short deck (< 5) does not wrap around to avoid phantom duplicates
  assert.equal(cyclicOffset(3, 0, 4), 3);
});

test("computeFanSlot positions center card, wings, curtain peek, and toss offsets", () => {
  const desktopTop = computeFanSlot({
    index: 0,
    currentPos: 0,
    length: 8,
    viewportWidth: 1280,
    peekProgress: 0,
    activeVertOffset: 0,
    activeVertTilt: 0,
  });
  assert.equal(desktopTop.visible, true);
  assert.equal(desktopTop.isTop, true);
  assert.equal(desktopTop.depthBand, "top");
  assert.equal(desktopTop.tx, 0);
  assert.equal(desktopTop.rot, 0);
  assert.equal(desktopTop.zIndex, 50);

  const desktopRight = computeFanSlot({
    index: 1,
    currentPos: 0,
    length: 8,
    viewportWidth: 1280,
    peekProgress: 0,
    activeVertOffset: 0,
    activeVertTilt: 0,
  });
  const mobileRight = computeFanSlot({
    index: 1,
    currentPos: 0,
    length: 8,
    viewportWidth: 375,
    peekProgress: 0,
    activeVertOffset: 0,
    activeVertTilt: 0,
  });
  assert.equal(desktopRight.depthBand, "near");
  assert.ok(
    desktopRight.tx > mobileRight.tx,
    "Desktop wide fan should spread wings wider than mobile",
  );

  // Peeking parts neighboring cards outward like curtains
  const peekingRight = computeFanSlot({
    index: 1,
    currentPos: 0,
    length: 8,
    viewportWidth: 1280,
    peekProgress: 1,
    activeVertOffset: 0,
    activeVertTilt: 0,
  });
  assert.ok(peekingRight.tx > desktopRight.tx + 90);

  // Far cards beyond absO > 3.6 stay hidden
  const hiddenFar = computeFanSlot({
    index: 5,
    currentPos: 0,
    length: 12,
    viewportWidth: 1280,
    peekProgress: 0,
    activeVertOffset: 0,
    activeVertTilt: 0,
  });
  assert.equal(hiddenFar.visible, false);
  assert.equal(hiddenFar.opacity, 0);
  assert.equal(hiddenFar.pointerEvents, "none");

  // Vertical toss moves only the active center card
  const tossingTop = computeFanSlot({
    index: 0,
    currentPos: 0,
    length: 8,
    viewportWidth: 390,
    peekProgress: 0,
    activeVertOffset: -100,
    activeVertTilt: 2,
  });
  assert.ok(tossingTop.ty < -90);
  assert.equal(tossingTop.rot, 2);
});

test("shouldHandleFanKey never hijacks interactive controls or dialogs", () => {
  assert.equal(shouldHandleFanKey({ tagName: "BUTTON" }, "Enter"), false);
  assert.equal(shouldHandleFanKey({ tagName: "A" }, " "), false);
  assert.equal(shouldHandleFanKey({ tagName: "INPUT" }, "ArrowRight"), false);
  assert.equal(shouldHandleFanKey({ tagName: "TEXTAREA" }, " "), false);
  assert.equal(shouldHandleFanKey({ isContentEditable: true }, "Enter"), false);

  // Descendant inside a button or dialog
  assert.equal(
    shouldHandleFanKey(
      { tagName: "SPAN", closest: (sel) => sel.includes("button") },
      "Enter",
    ),
    false,
  );
  assert.equal(
    shouldHandleFanKey(
      { tagName: "DIV", closest: (sel) => sel.includes('[role="dialog"]') },
      "ArrowLeft",
    ),
    false,
  );

  // Non-card role="button" or role="radio" must not trigger story unfold
  assert.equal(
    shouldHandleFanKey(
      {
        tagName: "DIV",
        getAttribute: (name) => (name === "role" ? "radio" : null),
      },
      " ",
    ),
    false,
  );

  // Active fan card itself DOES handle Enter, Space, and Arrow keys
  const activeCardTarget = {
    tagName: "ARTICLE",
    closest: () => null,
    getAttribute: (name) => {
      if (name === "role") return "button";
      if (name === "data-fan-card-active") return "true";
      return null;
    },
  };
  assert.equal(shouldHandleFanKey(activeCardTarget, "Enter"), true);
  assert.equal(shouldHandleFanKey(activeCardTarget, " "), true);
  assert.equal(shouldHandleFanKey(activeCardTarget, "ArrowRight"), true);

  // Inactive fan card must not trigger Enter/Space
  const inactiveCardTarget = {
    tagName: "ARTICLE",
    closest: () => null,
    getAttribute: (name) => {
      if (name === "role") return "button";
      if (name === "data-fan-card-active") return "false";
      return null;
    },
  };
  assert.equal(shouldHandleFanKey(inactiveCardTarget, "Enter"), false);

  // Neutral stage / body allows Arrow navigation
  assert.equal(
    shouldHandleFanKey({ tagName: "BODY", closest: () => null }, "ArrowRight"),
    true,
  );
});

test("chineseVolumeNumeral formats 1..10 in traditional numerals and falls back cleanly", () => {
  assert.equal(chineseVolumeNumeral(1), "壹");
  assert.equal(chineseVolumeNumeral(6), "陸");
  assert.equal(chineseVolumeNumeral(10), "拾");
  assert.equal(chineseVolumeNumeral(11), "11");
  assert.equal(chineseVolumeNumeral(0), "壹");
});

test("stepCriticallyDamped converges monotonically with zero overshoot across 60Hz and 120Hz", () => {
  for (const dt of [1 / 60, 1 / 120]) {
    let val = 0;
    let vel = 0;
    let prev = val;
    let settled = false;
    for (let frame = 0; frame < 180; frame++) {
      const next = stepCriticallyDamped(val, vel, 1, dt, 0.135);
      assert.ok(
        next.value >= prev - 1e-9,
        "Critically damped spring must not oscillate backward",
      );
      assert.ok(
        next.value <= 1,
        `Critically damped spring must never overshoot target (got ${next.value})`,
      );
      prev = next.value;
      val = next.value;
      vel = next.velocity;
      if (next.settled) {
        settled = true;
        break;
      }
    }
    assert.equal(settled, true);
    assert.equal(val, 1);
    assert.equal(vel, 0);
  }
});

test("stepExponential converges smoothly without overshoot", () => {
  let val = 0;
  for (let i = 0; i < 90; i++) {
    val = stepExponential(val, 1, 1 / 60, 0.09);
    assert.ok(val <= 1);
  }
  assert.equal(val, 1);
});

test("resolveHorizontalDragTarget commits deliberate drags and ignores tiny jitter", () => {
  assert.equal(resolveHorizontalDragTarget(2, 2.08, 0), 2);
  assert.equal(resolveHorizontalDragTarget(2, 2.3, 0), 3);
  assert.equal(resolveHorizontalDragTarget(2, 1.7, 0), 1);
  assert.equal(resolveHorizontalDragTarget(2, 2.1, -1.2), 3);
});

test("createWheelStepTracker advances cleanly on wheel notches and absorbs trackpad inertia tails", () => {
  const track = createWheelStepTracker();

  // Single discrete mouse wheel notch advances immediately by +1
  assert.equal(track({ deltaX: 0, deltaY: 100, deltaMode: 0, nowMs: 1000 }), 1);
  // Rapid duplicate tick inside cooldown is ignored
  assert.equal(track({ deltaX: 0, deltaY: 100, deltaMode: 0, nowMs: 1050 }), 0);

  // Trackpad two-finger swipe with long decaying inertia tail produces exactly 1 step
  const trackpad = createWheelStepTracker();
  const tailSamples = [24, 34, 30, 26, 22, 18, 14, 10, 7, 4, 2];
  const steps = tailSamples.map((d, i) =>
    trackpad({ deltaX: d, deltaY: 0, deltaMode: 0, nowMs: 2000 + i * 16 }),
  );
  assert.deepEqual(
    steps.filter((s) => s !== 0),
    [1],
    "Trackpad swipe + momentum tail must step once with no double-jump",
  );

  // Reversing direction responds promptly without waiting out the full tail
  assert.equal(
    trackpad({ deltaX: -65, deltaY: 0, deltaMode: 0, nowMs: 2500 }),
    -1,
  );

  // Line-mode wheel (deltaMode = 1, e.g. Firefox) normalizes cleanly
  const lineTrack = createWheelStepTracker();
  assert.equal(
    lineTrack({ deltaX: 0, deltaY: 3, deltaMode: 1, nowMs: 3000 }),
    1,
  );
});
