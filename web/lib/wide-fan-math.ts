export function normalizeIndex(value: number, length: number): number {
  if (length <= 0) return 0;
  return ((value % length) + length) % length;
}

export function cyclicOffset(
  index: number,
  position: number,
  length: number,
): number {
  let delta = index - position;
  if (length >= 5) {
    const half = length / 2;
    while (delta > half) delta -= length;
    while (delta < -half) delta += length;
  }
  return delta;
}

export type FanCardTransform = {
  visible: boolean;
  isTop: boolean;
  depthBand: "top" | "near" | "mid" | "far";
  tx: number;
  ty: number;
  rot: number;
  scale: number;
  opacity: number;
  zIndex: number;
  pointerEvents: "auto" | "none";
};

export function computeFanSlot(params: {
  index: number;
  currentPos: number;
  length: number;
  viewportWidth: number;
  peekProgress: number;
  activeVertOffset: number;
  activeVertTilt: number;
}): FanCardTransform {
  const {
    index,
    currentPos,
    length,
    viewportWidth,
    peekProgress,
    activeVertOffset,
    activeVertTilt,
  } = params;

  const offset = cyclicOffset(index, currentPos, length);
  const absO = Math.abs(offset);
  if (absO > 3.6) {
    return {
      visible: false,
      isTop: false,
      depthBand: "far",
      tx: 0,
      ty: 0,
      rot: 0,
      scale: 0.84,
      opacity: 0,
      zIndex: 0,
      pointerEvents: "none",
    };
  }

  const isDesktop = viewportWidth > 560;
  const cardW = Math.min(viewportWidth * 0.88, 432);
  const spreadX = isDesktop ? cardW * 0.44 : cardW * 0.19;
  const angleStep = isDesktop ? 6.8 : 5.2;
  const dropY = isDesktop ? 16 : 12;

  const nearestIdx = normalizeIndex(Math.round(currentPos), length);
  const isTop = index === nearestIdx && absO < 0.5;
  const curtainPush = isTop
    ? 0
    : Math.sign(offset) * peekProgress * (isDesktop ? 110 : 62);

  let tx = offset * spreadX + curtainPush;
  let ty = absO * absO * dropY + (isTop ? -6 : 6);
  let rot =
    offset * angleStep + (isTop ? 0 : Math.sign(offset) * peekProgress * 4);
  let scale = isTop
    ? 1 + peekProgress * 0.032
    : Math.max(0.84, 0.965 - absO * 0.035 - peekProgress * 0.03);

  if (isTop && activeVertOffset !== 0) {
    ty += activeVertOffset;
    tx += activeVertTilt * 3;
    rot += activeVertTilt;
    scale = Math.max(0.92, 1 - Math.abs(activeVertOffset) / 1400);
  }

  const opacity = absO > 2.8 ? Math.max(0, 1 - (absO - 2.8) * 1.25) : 1;
  const depthBand = isTop
    ? "top"
    : absO <= 1.45
      ? "near"
      : absO <= 2.35
        ? "mid"
        : "far";

  return {
    visible: true,
    isTop,
    depthBand,
    tx,
    ty,
    rot,
    scale,
    opacity,
    zIndex: Math.round(50 - absO * 10),
    pointerEvents: absO < 3.1 ? "auto" : "none",
  };
}

const INTERACTIVE_TAGS = new Set([
  "BUTTON",
  "A",
  "INPUT",
  "TEXTAREA",
  "SELECT",
  "SUMMARY",
]);

const INTERACTIVE_ROLES = new Set([
  "button",
  "link",
  "radio",
  "menuitem",
  "menuitemradio",
  "checkbox",
  "switch",
  "tab",
]);

type EventTargetLike = {
  tagName?: string;
  isContentEditable?: boolean;
  getAttribute?: (name: string) => string | null;
  closest?: (selector: string) => unknown;
};

// Prevent Enter/Space/Arrow keys from hijacking focused buttons, links, form
// fields, or radio options outside the card stage itself.
export function shouldHandleFanKey(
  target: EventTargetLike | null | undefined,
  key: string,
): boolean {
  if (!target) return true;
  if (target.isContentEditable) return false;
  const tag = target.tagName?.toUpperCase();
  if (tag && INTERACTIVE_TAGS.has(tag)) return false;

  if (typeof target.closest === "function") {
    if (
      target.closest(
        'button, a[href], input, textarea, select, [contenteditable="true"], [role="dialog"], [role="radiogroup"]',
      )
    ) {
      return false;
    }
  }

  const role = target.getAttribute?.("role")?.toLowerCase();
  if (role && INTERACTIVE_ROLES.has(role) && (key === "Enter" || key === " ")) {
    // Allow Enter/Space ONLY when the focused element is explicitly the active fan card.
    return target.getAttribute?.("data-fan-card-active") === "true";
  }

  return true;
}

const CN_NUMERALS = [
  "壹",
  "貳",
  "參",
  "肆",
  "伍",
  "陸",
  "柒",
  "捌",
  "玖",
  "拾",
];

export function chineseVolumeNumeral(rank: number): string {
  const idx = Math.max(1, Math.floor(rank)) - 1;
  if (idx < CN_NUMERALS.length) return CN_NUMERALS[idx];
  return String(idx + 1);
}

// Analytical critically-damped spring (zeta = 1.0): approaches target
// monotonically with smooth ease-out, zero overshoot, and frame-rate
// independence across 60Hz / 120Hz / 144Hz displays.
export function stepCriticallyDamped(
  current: number,
  velocity: number,
  target: number,
  dtSeconds: number,
  smoothTime: number,
): { value: number; velocity: number; settled: boolean } {
  const dt = Math.min(0.05, Math.max(0.001, dtSeconds));
  const safeSmooth = Math.max(0.001, smoothTime);
  const omega = 2 / safeSmooth;
  const x = omega * dt;
  const exp = 1 / (1 + x + 0.48 * x * x + 0.235 * x * x * x);
  const change = current - target;
  const temp = (velocity + omega * change) * dt;
  let nextVel = (velocity - omega * temp) * exp;
  let nextVal = target + (change + temp) * exp;

  // Guard against any numerical overshoot past the target.
  if (target !== current && target - current > 0 === nextVal > target) {
    nextVal = target;
    nextVel = 0;
  }

  if (Math.abs(target - nextVal) < 0.0004 && Math.abs(nextVel) < 0.002) {
    return { value: target, velocity: 0, settled: true };
  }

  return { value: nextVal, velocity: nextVel, settled: false };
}

export function stepExponential(
  current: number,
  target: number,
  dtSeconds: number,
  smoothTime: number,
): number {
  const dt = Math.min(0.05, Math.max(0.001, dtSeconds));
  const factor = 1 - Math.exp(-dt / Math.max(0.001, smoothTime));
  const next = current + (target - current) * factor;
  return Math.abs(target - next) < 0.001 ? target : next;
}

export function resolveHorizontalDragTarget(
  startPos: number,
  currentTarget: number,
  velocityPxPerMs: number,
): number {
  const base = Math.round(startPos);
  const moved = currentTarget - base;
  const flick = Math.max(-2, Math.min(2, -velocityPxPerMs * 0.45));
  const projected = moved + flick;

  if (Math.abs(projected) < 0.18) {
    return base;
  }
  if (Math.abs(projected) < 1) {
    return base + Math.sign(projected);
  }
  return base + Math.round(projected);
}

export type WheelStepInput = {
  deltaX: number;
  deltaY: number;
  deltaMode?: number;
  nowMs: number;
};

// Converts mouse-wheel notches and trackpad swipes into clean integer card
// steps (-1 | 0 | 1) while absorbing macOS/Windows momentum tails so cards
// never wobble while scrolling or snap back a second time on stop.
export function createWheelStepTracker() {
  const STEP_THRESHOLD = 54;
  const COOLDOWN_MS = 230;
  const IDLE_RESET_MS = 170;
  const TAIL_WINDOW_MS = 460;

  let accum = 0;
  let lastDir = 0;
  let lastEventMs = -Infinity;
  let lastStepMs = -Infinity;
  let lastAbsDelta = 0;
  let absorbingTail = false;

  return function onWheelSample(input: WheelStepInput): -1 | 0 | 1 {
    const { deltaX, deltaY, deltaMode = 0, nowMs } = input;
    const raw = Math.abs(deltaX) > Math.abs(deltaY) ? deltaX : deltaY;
    if (raw === 0) return 0;

    const scale = deltaMode === 1 ? 40 : deltaMode === 2 ? 320 : 1;
    const delta = raw * scale;
    const absDelta = Math.abs(delta);
    const dir = Math.sign(delta) as -1 | 1;

    const sinceLast = nowMs - lastEventMs;
    const sinceStep = nowMs - lastStepMs;
    lastEventMs = nowMs;

    if (sinceLast > IDLE_RESET_MS) {
      accum = 0;
      absorbingTail = false;
      lastAbsDelta = 0;
    }

    if (lastDir !== 0 && dir !== lastDir) {
      accum = 0;
      absorbingTail = false;
      lastAbsDelta = 0;
    }
    lastDir = dir;

    if (absorbingTail) {
      const deliberateRestart =
        sinceStep >= 180 && absDelta >= 22 && absDelta > lastAbsDelta * 1.45;
      lastAbsDelta = absDelta;

      if (!deliberateRestart && sinceStep < TAIL_WINDOW_MS) {
        return 0;
      }
      if (sinceStep < COOLDOWN_MS) {
        return 0;
      }
      absorbingTail = false;
      accum = 0;
    }

    lastAbsDelta = absDelta;
    if (sinceStep < COOLDOWN_MS) {
      return 0;
    }

    accum += delta;
    if (Math.abs(accum) >= STEP_THRESHOLD) {
      const step = Math.sign(accum) as -1 | 1;
      accum = 0;
      lastStepMs = nowMs;
      absorbingTail = true;
      return step;
    }

    return 0;
  };
}
