"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Bookmark, SlidersHorizontal, X } from "lucide-react";
import { useFeedSession } from "./feed-session-provider";
import { useFeedStyle } from "./use-feed-style";
import { StyleSwitcherOrb } from "./style-switcher";
import { WideFanCard } from "./wide-fan-card";
import { UnfoldStoryReader } from "./unfold-story-reader";
import { WelcomePrompt } from "./welcome-prompt";
import { warmPublishedStory } from "./use-published-story";
import { fanIllustrationSlot } from "@/lib/story-visual";
import {
  computeFanSlot,
  createWheelStepTracker,
  cyclicOffset,
  normalizeIndex,
  resolveHorizontalDragTarget,
  shouldHandleFanKey,
  stepCriticallyDamped,
  stepExponential,
} from "@/lib/wide-fan-math";

export function FeedExperience() {
  const feed = useFeedSession();
  const [styleId] = useFeedStyle();
  const {
    entries,
    feedback,
    status,
    hasLoaded,
    nextCursor,
    loadMore,
    recordEvent,
    sendFeedback,
    savedStories,
    savedLoading,
    savedError,
    refreshSaved,
    lastFeedbackError,
    dismissFeedbackError,
    safetyState,
    isMock,
    error,
  } = feed;

  const visibleEntries = entries.filter(
    (entry) => feedback[entry.story.id]?.reaction !== "not_for_me",
  );
  const count = visibleEntries.length;

  const shellRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLElement>(null);
  const cardRefs = useRef<(HTMLElement | null)[]>([]);
  const haloSaveRef = useRef<HTMLDivElement>(null);
  const haloPassRef = useRef<HTMLDivElement>(null);

  // Continuous 60fps spring animation refs (avoid per-frame React re-renders)
  const targetPosRef = useRef(0);
  const currentPosRef = useRef(0);
  const posVelRef = useRef(0);
  const peekTargetRef = useRef(0);
  const peekCurRef = useRef(0);
  const vertOffsetRef = useRef(0);
  const vertTiltRef = useRef(0);
  const isDraggingXRef = useRef(false);
  const countRef = useRef(count);
  const activeIdxRef = useRef(0);

  const [activeIndex, setActiveIndex] = useState(0);
  const [peekingIndex, setPeekingIndex] = useState<number | null>(null);
  const [unfoldedStoryId, setUnfoldedStoryId] = useState<string | null>(null);

  useEffect(() => {
    countRef.current = count;
    if (count > 0) {
      const clamped = normalizeIndex(Math.round(targetPosRef.current), count);
      if (activeIdxRef.current >= count) {
        activeIdxRef.current = clamped;
        targetPosRef.current = clamped;
        currentPosRef.current = clamped;
      }
    }
  }, [count]);

  const safeActiveIndex = count > 0 ? normalizeIndex(activeIndex, count) : 0;
  const activeEntry = count > 0 ? visibleEntries[safeActiveIndex] : undefined;
  const unfoldedEntry = unfoldedStoryId
    ? (visibleEntries.find((entry) => entry.story.id === unfoldedStoryId) ??
      entries.find((entry) => entry.story.id === unfoldedStoryId) ??
      null)
    : null;
  const unfoldedIndex = visibleEntries.findIndex(
    ({ story }) => story.id === unfoldedStoryId,
  );

  const activeStoryId = activeEntry?.story.isMock
    ? undefined
    : activeEntry?.story.id;
  useEffect(() => {
    if (!activeStoryId || unfoldedStoryId) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === "visible")
        warmPublishedStory(activeStoryId);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [activeStoryId, unfoldedStoryId]);

  // Initial feed fetch
  useEffect(() => {
    if (status === "idle") void loadMore();
  }, [status, loadMore]);

  // Keep the infinite wide fan filled: prefetch next page when count is small
  // or when the reader approaches the end of loaded stories.
  useEffect(() => {
    if (!nextCursor || status !== "ready") return;
    if (count < 6 || safeActiveIndex >= count - 2) {
      void loadMore();
    }
  }, [count, loadMore, nextCursor, safeActiveIndex, status]);

  // Emit a measured impression once the centered card remains in view for 1s.
  useEffect(() => {
    if (!activeEntry || unfoldedStoryId) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === "visible") {
        recordEvent(activeEntry, "impression");
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [activeEntry, recordEvent, unfoldedStoryId]);

  const openStory = (entry: (typeof visibleEntries)[number]) => {
    recordEvent(entry, "open");
    setUnfoldedStoryId(entry.story.id);
  };

  // Frame-rate-independent critically-damped loop (zero overshoot, zero shake)
  useEffect(() => {
    if (count === 0) return;
    let rafId = 0;
    let lastFrameMs = performance.now();
    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const tick = (nowMs: number) => {
      const dt = (nowMs - lastFrameMs) / 1000;
      lastFrameMs = nowMs;
      const len = countRef.current;
      if (len > 0) {
        if (reducedMotion) {
          currentPosRef.current = targetPosRef.current;
          posVelRef.current = 0;
          peekCurRef.current = peekTargetRef.current;
        } else {
          const stepped = stepCriticallyDamped(
            currentPosRef.current,
            posVelRef.current,
            targetPosRef.current,
            dt,
            isDraggingXRef.current ? 0.042 : 0.135,
          );
          currentPosRef.current = stepped.value;
          posVelRef.current = stepped.velocity;
          peekCurRef.current = stepExponential(
            peekCurRef.current,
            peekTargetRef.current,
            dt,
            0.09,
          );
        }

        const shellW = shellRef.current?.clientWidth || 390;
        const nearest = normalizeIndex(Math.round(currentPosRef.current), len);
        if (nearest !== activeIdxRef.current) {
          activeIdxRef.current = nearest;
          setActiveIndex(nearest);
        }

        for (let i = 0; i < len; i++) {
          const el = cardRefs.current[i];
          if (!el) continue;
          const slot = computeFanSlot({
            index: i,
            currentPos: currentPosRef.current,
            length: len,
            viewportWidth: shellW,
            peekProgress: peekCurRef.current,
            activeVertOffset: vertOffsetRef.current,
            activeVertTilt: vertTiltRef.current,
          });
          if (!slot.visible) {
            el.style.opacity = "0";
            el.style.pointerEvents = "none";
            continue;
          }
          el.classList.toggle("wf-depth-top", slot.depthBand === "top");
          el.classList.toggle("wf-depth-near", slot.depthBand === "near");
          el.classList.toggle("wf-depth-mid", slot.depthBand === "mid");
          el.classList.toggle("wf-depth-far", slot.depthBand === "far");
          el.style.pointerEvents = slot.pointerEvents;
          el.style.opacity = slot.opacity.toFixed(3);
          el.style.zIndex = String(slot.zIndex);
          el.style.transform = `translate3d(${slot.tx.toFixed(2)}px, ${slot.ty.toFixed(2)}px, 0) rotate(${slot.rot.toFixed(3)}deg) scale(${slot.scale.toFixed(4)})`;
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [count, styleId]);

  // Scoped keyboard navigation: NEVER hijacks focused buttons, links, inputs, or dialogs
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (unfoldedStoryId || count === 0) return;
      if (!shouldHandleFanKey(event.target as HTMLElement | null, event.key)) {
        return;
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        targetPosRef.current = Math.round(targetPosRef.current) + 1;
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        targetPosRef.current = Math.round(targetPosRef.current) - 1;
      } else if (event.key === "Enter" || event.key === " ") {
        const entry =
          visibleEntries[
            normalizeIndex(Math.round(targetPosRef.current), count)
          ];
        if (entry) {
          event.preventDefault();
          recordEvent(entry, "open");
          setUnfoldedStoryId(entry.story.id);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [count, recordEvent, unfoldedStoryId, visibleEntries]);

  // Wheel / trackpad browsing: clean integer stepping with momentum-tail
  // absorption so cards glide smoothly without wobbling or snapping back on stop.
  useEffect(() => {
    const stage = stageRef.current;
    if (!stage || count === 0) return;
    const trackWheel = createWheelStepTracker();
    const onWheel = (event: WheelEvent) => {
      if (unfoldedStoryId) return;
      event.preventDefault();
      const step = trackWheel({
        deltaX: event.deltaX,
        deltaY: event.deltaY,
        deltaMode: event.deltaMode,
        nowMs: performance.now(),
      });
      if (step !== 0) {
        targetPosRef.current = Math.round(targetPosRef.current) + step;
      }
    };
    stage.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      stage.removeEventListener("wheel", onWheel);
    };
  }, [count, unfoldedStoryId]);

  // Unified pointer gesture engine:
  // - Horizontal drag: endless wide-fan scrub
  // - Hold 250ms on center card: live in-card Peek + curtain parting
  // - Drag UP on center card: Save (with undo via global FeedbackNotice)
  // - Drag DOWN on center card: Not for me (hides cleanly with undo)
  // - Tap center card: seamless Unfold reading view; Tap side card: glide to center
  const dragRef = useRef<{
    x: number;
    y: number;
    lastX: number;
    lastT: number;
    vx: number;
    dx: number;
    dy: number;
    axis: "x" | "y" | null;
    startPos: number;
    hitIdx: number | null;
    isCenter: boolean;
  } | null>(null);
  const holdTimerRef = useRef<number | null>(null);
  const isPeekingRef = useRef(false);

  const clearHalos = () => {
    haloSaveRef.current?.classList.remove("show", "hot");
    haloPassRef.current?.classList.remove("show", "hot");
  };

  const handleStagePointerDown = (event: React.PointerEvent<HTMLElement>) => {
    if (count === 0 || unfoldedStoryId) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const hitCard = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-fan-index]",
    );
    const hitIdx = hitCard ? Number(hitCard.dataset.fanIndex) : null;
    const centerIdx = normalizeIndex(Math.round(targetPosRef.current), count);
    const isCenter = hitIdx === centerIdx;

    dragRef.current = {
      x: event.clientX,
      y: event.clientY,
      lastX: event.clientX,
      lastT: performance.now(),
      vx: 0,
      dx: 0,
      dy: 0,
      axis: null,
      startPos: targetPosRef.current,
      hitIdx,
      isCenter,
    };
    event.currentTarget.setPointerCapture(event.pointerId);

    if (isCenter) {
      const story = visibleEntries[centerIdx]?.story;
      if (story && !story.isMock) warmPublishedStory(story.id);

      holdTimerRef.current = window.setTimeout(() => {
        if (dragRef.current && !dragRef.current.axis) {
          isPeekingRef.current = true;
          peekTargetRef.current = 1;
          setPeekingIndex(centerIdx);
        }
      }, 250);
    }
  };

  const handleStagePointerMove = (event: React.PointerEvent<HTMLElement>) => {
    // Pointer-reactive caustic light sheen for Liquid Glass style
    if (styleId === "liquid" && count > 0) {
      const topEl =
        cardRefs.current[
          normalizeIndex(Math.round(targetPosRef.current), count)
        ];
      if (topEl) {
        const rect = topEl.getBoundingClientRect();
        const gx =
          ((event.clientX - rect.left) / Math.max(1, rect.width)) * 100;
        const gy =
          ((event.clientY - rect.top) / Math.max(1, rect.height)) * 100;
        topEl.style.setProperty("--gx", `${Math.max(0, Math.min(100, gx))}%`);
        topEl.style.setProperty("--gy", `${Math.max(0, Math.min(100, gy))}%`);
      }
    }

    const drag = dragRef.current;
    if (!drag) return;

    const now = performance.now();
    const dt = Math.max(8, now - drag.lastT);
    drag.vx = (event.clientX - drag.lastX) / dt;
    drag.lastX = event.clientX;
    drag.lastT = now;
    drag.dx = event.clientX - drag.x;
    drag.dy = event.clientY - drag.y;

    if (!drag.axis && (Math.abs(drag.dx) > 9 || Math.abs(drag.dy) > 9)) {
      if (holdTimerRef.current !== null) {
        window.clearTimeout(holdTimerRef.current);
        holdTimerRef.current = null;
      }
      if (isPeekingRef.current) {
        isPeekingRef.current = false;
        peekTargetRef.current = 0;
        setPeekingIndex(null);
      }
      drag.axis =
        drag.isCenter && Math.abs(drag.dy) > Math.abs(drag.dx) * 1.05
          ? "y"
          : "x";
    }

    if (drag.axis === "x") {
      isDraggingXRef.current = true;
      const shellW = shellRef.current?.clientWidth || 390;
      const sensitivity = shellW > 560 ? 220 : 145;
      targetPosRef.current = drag.startPos - drag.dx / sensitivity;
    } else if (drag.axis === "y") {
      vertOffsetRef.current = drag.dy;
      vertTiltRef.current = drag.dx * 0.04;
      haloSaveRef.current?.classList.toggle("show", drag.dy < -18);
      haloPassRef.current?.classList.toggle("show", drag.dy > 18);
      haloSaveRef.current?.classList.toggle("hot", drag.dy < -88);
      haloPassRef.current?.classList.toggle("hot", drag.dy > 92);
    }
  };

  const finishStagePointer = () => {
    if (holdTimerRef.current !== null) {
      window.clearTimeout(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    const drag = dragRef.current;
    if (!drag) return;
    dragRef.current = null;
    isDraggingXRef.current = false;
    clearHalos();

    if (isPeekingRef.current) {
      isPeekingRef.current = false;
      peekTargetRef.current = 0;
      setPeekingIndex(null);
      return;
    }

    if (!drag.axis) {
      if (drag.hitIdx !== null && !drag.isCenter) {
        const off = cyclicOffset(drag.hitIdx, targetPosRef.current, count);
        targetPosRef.current = Math.round(targetPosRef.current + off);
      } else if (drag.isCenter) {
        const entry =
          visibleEntries[
            normalizeIndex(Math.round(targetPosRef.current), count)
          ];
        if (entry) openStory(entry);
      }
      return;
    }

    if (drag.axis === "x") {
      targetPosRef.current = resolveHorizontalDragTarget(
        drag.startPos,
        targetPosRef.current,
        drag.vx,
      );
      return;
    }

    if (drag.axis === "y") {
      const centerIdx = normalizeIndex(Math.round(targetPosRef.current), count);
      const entry = visibleEntries[centerIdx];
      vertOffsetRef.current = 0;
      vertTiltRef.current = 0;
      if (!entry) return;

      if (drag.dy < -88) {
        const isAlreadySaved = Boolean(feedback[entry.story.id]?.saved);
        if (!isAlreadySaved) {
          void sendFeedback(entry.story, "save");
        }
        targetPosRef.current = Math.round(targetPosRef.current) + 1;
      } else if (drag.dy > 92) {
        void sendFeedback(entry.story, "not_for_me");
      }
    }
  };

  const unfoldedFeedback = unfoldedEntry
    ? (feedback[unfoldedEntry.story.id] ?? {
        reaction: null,
        saved: false,
        busy: false,
        error: null,
      })
    : null;

  return (
    <div
      ref={shellRef}
      className="wf-shell"
      data-feed-style={styleId}
      data-testid="wide-fan-shell"
    >
      {/* Moving liquid aurora backdrop (visible only when styleId === "liquid") */}
      <div className="wf-liquid-bg" aria-hidden="true">
        <div className="wf-liq-blob wf-liq-1" />
        <div className="wf-liq-blob wf-liq-2" />
        <div className="wf-liq-blob wf-liq-3" />
      </div>

      {/* Background stage container marked inert while reading dialog is open */}
      <div
        className="wf-backdrop"
        inert={Boolean(unfoldedEntry)}
        aria-hidden={Boolean(unfoldedEntry) || undefined}
      >
        {/* Semantic page title (hidden visually so canvas stays clean & full-screen) */}
        <h1 className="visually-hidden">為你挑選的故事</h1>

        {/* Floating Minimal Corner Chrome */}
        <header className="wf-corner-header">
          <Link
            href="/"
            className="wf-corner-brand"
            aria-label="見證故事，探索動態"
          >
            <i aria-hidden="true" />
            <span>見證</span>
          </Link>

          <nav className="wf-corner-actions" aria-label="主要導覽">
            <StyleSwitcherOrb />
            <Link
              href="/saved"
              className="wf-float-icon"
              aria-label="我的收藏"
              data-testid="nav-saved"
            >
              <Bookmark size={17} strokeWidth={1.75} aria-hidden="true" />
              {savedStories.length > 0 ? (
                <span className="wf-float-badge" aria-hidden="true">
                  {savedStories.length}
                </span>
              ) : null}
            </Link>
            <Link
              href="/personalize"
              className="wf-float-icon"
              aria-label="調整推薦"
              data-testid="nav-personalize"
            >
              <SlidersHorizontal
                size={17}
                strokeWidth={1.75}
                aria-hidden="true"
              />
            </Link>
          </nav>
        </header>

        {/* Optional dismissible welcome overlay for first-time visitors */}
        <div className="wf-welcome-overlay">
          <WelcomePrompt />
        </div>

        {safetyState === "support" ? (
          <aside className="wf-floating-banner" role="status">
            如果你正經歷艱難時刻，除了閱讀故事，也可以尋求身邊可信任的人陪伴與支持。
          </aside>
        ) : null}

        {entries[0]?.feedVariant === "baseline" ? (
          <p className="visually-hidden">精選故事 · 從這裡開始探索</p>
        ) : null}

        {/* Main Wide-Fan Stage / Loading / Error / Empty States */}
        {!hasLoaded && (status === "loading" || status === "idle") ? (
          <main
            id="feed"
            className="wf-state-wrap"
            role="status"
            aria-live="polite"
            data-testid="feed-loading"
          >
            <div className="wf-skeleton-card" aria-hidden="true" />
            <p className="wf-state-caption">正在準備故事…</p>
          </main>
        ) : entries.length === 0 && status === "error" ? (
          <main id="feed" className="wf-state-wrap" data-testid="feed-error">
            <div className="wf-state-card" role="alert">
              <h2>暫時無法取得故事</h2>
              <p>{error}</p>
              <button
                type="button"
                className="ui-button ui-button--primary"
                onClick={() => void loadMore()}
              >
                重試載入
              </button>
            </div>
          </main>
        ) : hasLoaded && count === 0 ? (
          <main id="feed" className="wf-state-wrap" data-testid="feed-empty">
            <div className="wf-state-card">
              <h2>
                {entries.length > 0
                  ? "這些故事已暫時隱藏"
                  : "目前沒有可顯示的故事"}
              </h2>
              <p>
                {entries.length > 0
                  ? "你可以復原上次操作，或稍後再回來看看新的見證。"
                  : "請稍後再來看看。"}
              </p>
              {nextCursor ? (
                <button
                  type="button"
                  className="ui-button ui-button--primary"
                  onClick={() => void loadMore()}
                >
                  載入更多故事
                </button>
              ) : null}
            </div>
          </main>
        ) : (
          <main
            id="feed"
            ref={stageRef}
            className="wf-fan-stage"
            aria-label="探索見證卡片"
            onPointerDown={handleStagePointerDown}
            onPointerMove={handleStagePointerMove}
            onPointerUp={finishStagePointer}
            onPointerCancel={finishStagePointer}
            onContextMenu={(event) => {
              if ((event.target as HTMLElement).closest("[data-fan-index]"))
                event.preventDefault();
            }}
          >
            {visibleEntries.map((entry, index) => {
              const story = entry.story;
              const isSaved = Boolean(feedback[story.id]?.saved);
              const isTop = index === safeActiveIndex;
              const offset = cyclicOffset(index, safeActiveIndex, count);
              const absO = Math.abs(offset);
              const depthBand = isTop
                ? "top"
                : absO <= 1.45
                  ? "near"
                  : absO <= 2.35
                    ? "mid"
                    : "far";

              return (
                <WideFanCard
                  key={story.id}
                  story={story}
                  index={index}
                  rank={story.rank || index + 1}
                  illustrationSlot={fanIllustrationSlot(index, count)}
                  styleId={styleId}
                  saved={isSaved}
                  isTop={isTop}
                  depthBand={depthBand}
                  isPeeking={peekingIndex === index}
                  onCardRef={(el) => {
                    cardRefs.current[index] = el;
                  }}
                />
              );
            })}
          </main>
        )}

        {/* Silent Vertical Toss Halos (only appear while dragging UP/DOWN) */}
        <div ref={haloSaveRef} className="wf-toss-halo top" aria-hidden="true">
          <Bookmark size={21} fill="currentColor" strokeWidth={1.75} />
        </div>
        <div
          ref={haloPassRef}
          className="wf-toss-halo bottom"
          aria-hidden="true"
        >
          <X size={21} strokeWidth={2} />
        </div>

        {!unfoldedEntry && lastFeedbackError ? (
          <div
            className="wf-stage-error"
            role="alert"
            data-testid="stage-feedback-error"
          >
            <span>{lastFeedbackError}</span>
            <button
              type="button"
              className="wf-stage-error-close"
              aria-label="關閉錯誤提示"
              onClick={dismissFeedbackError}
            >
              <X size={16} strokeWidth={1.75} aria-hidden="true" />
            </button>
          </div>
        ) : null}

        {/* Quiet bottom micro-footer (support link + mock notice + optional load-more button) */}
        <footer className="wf-micro-footer">
          {isMock ? (
            <span className="wf-micro-note" role="note">
              開發預覽：所有故事與圖片均為示意
            </span>
          ) : null}
          {nextCursor && status !== "loading" ? (
            <button
              type="button"
              className="wf-micro-link"
              data-testid="load-more"
              onClick={() => void loadMore()}
            >
              載入更多故事
            </button>
          ) : null}
          <Link href="/support" className="wf-micro-link">
            現在需要幫助？
          </Link>
        </footer>
      </div>

      {/* Seamless Unfold Full-Screen Reading View */}
      <UnfoldStoryReader
        entry={unfoldedEntry}
        illustrationSlot={
          unfoldedIndex >= 0
            ? fanIllustrationSlot(unfoldedIndex, count)
            : undefined
        }
        reaction={unfoldedFeedback?.reaction ?? null}
        saved={Boolean(unfoldedFeedback?.saved)}
        busy={Boolean(unfoldedFeedback?.busy)}
        saveBusy={Boolean(unfoldedFeedback?.busy) || savedLoading}
        savedError={savedError}
        onRetrySaved={() => void refreshSaved()}
        error={unfoldedFeedback?.error ?? null}
        onClose={() => setUnfoldedStoryId(null)}
        onInterested={() => {
          if (unfoldedEntry)
            void sendFeedback(unfoldedEntry.story, "interested");
        }}
        onNotForMe={() => {
          if (unfoldedEntry)
            void sendFeedback(unfoldedEntry.story, "not_for_me");
        }}
        onSaveToggle={() => {
          if (!unfoldedEntry) return;
          void sendFeedback(
            unfoldedEntry.story,
            unfoldedFeedback?.saved ? "unsave" : "save",
          );
        }}
        onExternalOpen={() => {
          if (unfoldedEntry) recordEvent(unfoldedEntry, "click");
        }}
      />
    </div>
  );
}
