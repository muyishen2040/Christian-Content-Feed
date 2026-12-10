"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Bookmark, ExternalLink, ThumbsDown, ThumbsUp } from "lucide-react";
import type { FeedEntry } from "@/lib/feed-pagination";
import { storySummary, storyVisual } from "@/lib/story-visual";
import { storyTopicLabel } from "@/lib/story-topics";
import { mockArticleParagraphs } from "@/data/mock-articles";
import { PublishedArticle } from "./story-article-text";
import { usePublishedStory } from "./use-published-story";

type UnfoldStoryReaderProps = {
  entry: FeedEntry | null;
  illustrationSlot?: number;
  reaction: "interested" | "not_for_me" | null;
  saved: boolean;
  busy: boolean;
  error: string | null;
  savedError?: string | null;
  onRetrySaved?: () => void;
  onClose: () => void;
  onInterested: () => void;
  onNotForMe: () => void;
  onSaveToggle: () => void;
  onExternalOpen: () => void;
};

function UnfoldPublishedArticle({ id }: { id: string }) {
  const article = usePublishedStory(id);
  return (
    <PublishedArticle article={article} noticeClassName="wf-unfold-notice" />
  );
}

export function UnfoldStoryReader({
  entry,
  illustrationSlot,
  reaction,
  saved,
  busy,
  error,
  savedError,
  onRetrySaved,
  onClose,
  onInterested,
  onNotForMe,
  onSaveToggle,
  onExternalOpen,
}: UnfoldStoryReaderProps) {
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const dragRef = useRef<{ startY: number; dy: number } | null>(null);
  const [dragY, setDragY] = useState(0);
  const [dragging, setDragging] = useState(false);

  const isOpen = entry !== null;

  useEffect(() => {
    if (isOpen) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      const frame = window.requestAnimationFrame(() => {
        closeButtonRef.current?.focus();
      });
      return () => window.cancelAnimationFrame(frame);
    }
    if (previousFocusRef.current) {
      previousFocusRef.current.focus();
      previousFocusRef.current = null;
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!entry) return null;

  const { story } = entry;
  const summary = storySummary(story);
  const visual = storyVisual(story, Math.max(1, story.rank), illustrationSlot);
  const paragraphs = story.isMock
    ? (mockArticleParagraphs[story.id] ?? [])
    : [];
  const topicLabel = storyTopicLabel(story.topics);
  const scale = Math.max(0.82, 1 - dragY / 800);
  const radius = Math.min(28, dragY / 3.5);

  return (
    <section
      className={`wf-unfold-view open ${dragging ? "is-dragging" : ""}`}
      role="dialog"
      aria-modal="true"
      aria-labelledby="unfold-story-title"
      data-testid="unfold-reader"
      style={
        dragY > 0
          ? {
              transform: `translateY(${dragY}px) scale(${scale})`,
              borderRadius: `${radius}px`,
            }
          : undefined
      }
    >
      <div
        className="wf-unfold-top"
        onPointerDown={(event) => {
          if ((event.target as HTMLElement).closest("button")) return;
          dragRef.current = { startY: event.clientY, dy: 0 };
          event.currentTarget.setPointerCapture(event.pointerId);
          setDragging(true);
        }}
        onPointerMove={(event) => {
          if (!dragRef.current) return;
          const dy = Math.max(0, event.clientY - dragRef.current.startY);
          dragRef.current.dy = dy;
          setDragY(dy);
        }}
        onPointerUp={() => {
          if (!dragRef.current) return;
          const dy = dragRef.current.dy;
          dragRef.current = null;
          setDragging(false);
          setDragY(0);
          if (dy > 85) onClose();
        }}
        onPointerCancel={() => {
          dragRef.current = null;
          setDragging(false);
          setDragY(0);
        }}
      >
        <div className="wf-unfold-grip" aria-hidden="true" />
        <div className="wf-unfold-bar">
          <button
            ref={closeButtonRef}
            type="button"
            className="wf-text-btn"
            onClick={onClose}
            data-testid="unfold-close"
          >
            ← 返回手牌
          </button>
          <span className="wf-unfold-source-name">
            {story.isMock ? "虛構範例" : story.sourceName}
          </span>
        </div>
      </div>

      <div className="wf-unfold-scroll">
        <article className="wf-unfold-inner">
          {visual.hasImage ? (
            <div
              className={`wf-unfold-hero ${visual.className}`}
              style={
                visual.backgroundImage
                  ? { backgroundImage: visual.backgroundImage }
                  : undefined
              }
              role="img"
              aria-label="故事氣氛示意圖片，非見證人物或場景的實況照"
            />
          ) : null}

          <p className="wf-unfold-kicker">
            {story.isMock ? `${topicLabel} · 虛構示例` : topicLabel}
          </p>
          <h1 id="unfold-story-title" className="wf-unfold-title">
            {story.title}
          </h1>

          <div className="wf-unfold-source-box">
            <span>來源：{story.sourceName}</span>
            {story.sourceUrl ? (
              <a
                href={story.sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                onClick={onExternalOpen}
                aria-label={`前往原始見證：${story.title}`}
              >
                前往原始見證 <ExternalLink size={13} aria-hidden="true" />
              </a>
            ) : (
              <Link href={`/stories/${story.id}`} scroll={false}>
                獨立閱讀頁 ↗
              </Link>
            )}
          </div>

          {summary ? <p className="wf-unfold-lead">{summary}</p> : null}
          <div className="wf-unfold-rule" aria-hidden="true" />

          {!story.isMock ? (
            <UnfoldPublishedArticle key={story.id} id={story.id} />
          ) : null}
          {paragraphs.map((paragraph, index) => (
            <p key={index} className="wf-unfold-p">
              {paragraph}
            </p>
          ))}

          {story.isMock ? (
            <aside className="wf-unfold-notice">
              這篇是為展示閱讀介面而撰寫的虛構內容，非真實人物見證。
            </aside>
          ) : null}
        </article>
      </div>

      <footer className="wf-unfold-foot">
        <div
          className="wf-unfold-foot-inner"
          role="group"
          aria-label={`${story.title}的回饋`}
        >
          <button
            type="button"
            className={`wf-act-btn ${reaction === "interested" ? "is-on" : ""}`}
            aria-pressed={reaction === "interested"}
            disabled={busy || reaction === "interested"}
            onClick={onInterested}
          >
            <ThumbsUp size={15} strokeWidth={1.75} aria-hidden="true" />
            <span>{reaction === "interested" ? "已感興趣" : "感興趣"}</span>
          </button>
          <button
            type="button"
            className="wf-act-btn"
            aria-pressed={reaction === "not_for_me"}
            disabled={busy}
            onClick={() => {
              onNotForMe();
              onClose();
            }}
          >
            <ThumbsDown size={15} strokeWidth={1.75} aria-hidden="true" />
            <span>不適合我</span>
          </button>
          <button
            type="button"
            className={`wf-act-btn is-primary ${saved ? "is-saved" : ""}`}
            aria-pressed={saved}
            disabled={busy}
            onClick={onSaveToggle}
          >
            <Bookmark
              size={15}
              strokeWidth={1.75}
              fill={saved ? "currentColor" : "none"}
              aria-hidden="true"
            />
            <span>{saved ? "已收藏" : "收藏"}</span>
          </button>
        </div>
        {error ? (
          <p className="wf-unfold-error" role="alert">
            {error}
          </p>
        ) : savedError ? (
          <p className="wf-unfold-error" role="alert">
            <span>{savedError}</span>
            {onRetrySaved ? (
              <>
                {" "}
                <button
                  type="button"
                  className="wf-unfold-retry"
                  onClick={onRetrySaved}
                >
                  重試
                </button>
              </>
            ) : null}
          </p>
        ) : null}
      </footer>
    </section>
  );
}
