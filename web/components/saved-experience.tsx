"use client";

import Link from "next/link";
import { Bookmark } from "lucide-react";
import { useFeedSession } from "./feed-session-provider";
import { TestimonyCard } from "./ui/testimony-card";
import { FeedbackActions } from "./ui/feedback-actions";

export function SavedExperience() {
  const feed = useFeedSession();
  if (feed.savedLoading)
    return (
      <div className="sp-surface-card sp-empty-card" role="status">
        <p className="sp-lead-copy">正在載入收藏…</p>
      </div>
    );
  if (feed.savedError)
    return (
      <div className="sp-surface-card sp-empty-card" role="alert">
        <p className="sp-lead-copy">{feed.savedError}</p>
        <button
          type="button"
          className="sp-btn sp-btn--secondary"
          onClick={() => void feed.refreshSaved()}
        >
          重試
        </button>
      </div>
    );
  if (!feed.savedStories.length)
    return (
      <div className="sp-surface-card sp-empty-card">
        <div className="sp-empty-medallion" aria-hidden="true">
          <Bookmark size={22} strokeWidth={1.6} />
        </div>
        <h2 className="sp-empty-title">還沒有收藏的故事</h2>
        <p className="sp-lead-copy">
          遇到想再讀的故事時，可以點選書籤或將卡片往上輕推收藏。
        </p>
        <Link className="sp-btn sp-btn--primary" href="/">
          探索故事
        </Link>
      </div>
    );
  return (
    <>
      <div className="sp-saved-bar">
        <span>共收藏 {feed.savedStories.length} 篇見證</span>
      </div>
      <div className="sc-grid" data-testid="saved-grid">
        {feed.savedStories.map((story, index) => {
          const state = feed.feedback[story.id] ?? {
            reaction: null,
            saved: true,
            busy: false,
            error: null,
          };
          return (
            <TestimonyCard
              key={story.id}
              story={story}
              number={index + 1}
              actions={
                <>
                  <FeedbackActions
                    label={`${story.title}的回饋`}
                    reaction={state.reaction}
                    saved={state.saved}
                    busy={state.busy}
                    onInterested={() =>
                      void feed.sendFeedback(story, "interested")
                    }
                    onNotForMe={() =>
                      void feed.sendFeedback(story, "not_for_me")
                    }
                    onSave={() =>
                      void feed.sendFeedback(
                        story,
                        state.saved ? "unsave" : "save",
                      )
                    }
                  />
                  {state.error ? (
                    <p className="feedback-error" role="alert">
                      {state.error}
                    </p>
                  ) : null}
                </>
              }
            />
          );
        })}
      </div>
      {feed.dataSource === "mock" ? (
        <p className="sp-footnote">開發預覽：收藏僅保留於本次瀏覽。</p>
      ) : feed.feedbackLocalOnly ? (
        <p className="sp-footnote">目前收藏僅保留於本次瀏覽。</p>
      ) : null}
    </>
  );
}
