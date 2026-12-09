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
