"use client";

import Link from "next/link";
import { useFeedSession } from "./feed-session-provider";
import { mockStories } from "@/lib/mock-data";
import { mockArticleParagraphs } from "@/data/mock-articles";
import { storySummary, storyVisual } from "@/lib/story-visual";
import { storyTopicLabel } from "@/lib/story-topics";
import { PublishedArticle } from "./story-article-text";
import { usePublishedStory } from "./use-published-story";

export function StoryReadingView({ storyId }: { storyId: string }) {
  const session = useFeedSession();
  const entry = session.lookup(storyId);
  const article = usePublishedStory(
    session.dataSource === "http" ? storyId : null,
  );
  const story =
    (article.status === "loaded" ? article.detail.story : undefined) ??
    entry?.story ??
    session.savedStories.find((item) => item.id === storyId) ??
    (session.dataSource === "mock"
      ? mockStories.find((item) => item.id === storyId)
      : undefined);

  if (!story) {
    if (article.status === "loading") {
      return (
        <main className="sp-main sp-main--narrow">
          <Link href="/" scroll={false} className="sp-back-link">
            ← 返回故事
          </Link>
          <div className="sp-surface-card sp-empty-card" role="status">
            <h1 className="sp-empty-title">載入見證中…</h1>
          </div>
        </main>
      );
    }

    if (article.status === "error") {
      return (
        <main className="sp-main sp-main--narrow">
          <Link href="/" scroll={false} className="sp-back-link">
            ← 返回故事
          </Link>
          <div
            className="sp-surface-card sp-empty-card"
            role="alert"
            data-testid="story-load-error"
          >
            <h1 className="sp-empty-title">暫時無法載入這則故事</h1>
            <p className="sp-lead-copy">
              目前連線不穩或伺服器忙碌中，請稍後再試一次。
            </p>
            <div className="sp-action-row">
              <button
                type="button"
                className="sp-btn sp-btn--primary"
                onClick={article.retry}
              >
                重試載入
              </button>
              <Link
                className="sp-btn sp-btn--secondary"
                href="/"
                scroll={false}
              >
                返回故事動態
              </Link>
            </div>
          </div>
        </main>
      );
    }

    return (
      <main className="sp-main sp-main--narrow">
        <Link href="/" scroll={false} className="sp-back-link">
          ← 返回故事
        </Link>
        <div
          className="sp-surface-card sp-empty-card"
          role="status"
          data-testid="story-not-found"
        >
          <h1 className="sp-empty-title">這則故事目前已無法閱讀</h1>
          <p className="sp-lead-copy">
            連結可能有誤，或這篇見證已下架而不再公開。你可以回到故事動態，或查看你的收藏。
          </p>
          <div className="sp-action-row">
            <Link className="sp-btn sp-btn--primary" href="/" scroll={false}>
              返回故事動態
            </Link>
            <Link className="sp-btn sp-btn--secondary" href="/saved">
              前往我的收藏
            </Link>
          </div>
        </div>
      </main>
    );
  }

  const rank =
    entry?.story.rank ??
    mockStories.findIndex((item) => item.id === storyId) + 1;
  const visual = storyVisual(story, Math.max(1, rank));
  const summary = storySummary(story);
  const paragraphs = story.isMock
    ? (mockArticleParagraphs[story.id] ?? [])
    : [];
  const topicLabel = storyTopicLabel(story.topics);

  return (
    <main className="sp-main sp-main--article">
      <Link href="/" scroll={false} className="sp-back-link">
        ← 返回故事
      </Link>

      <article className="sp-surface-card sp-article-sheet">
        <div className="sp-book-spine" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>

        <div className="sp-article-cover-frame">
          <div
            className={`sp-article-cover ${visual.className}`}
            style={
              visual.backgroundImage
                ? { backgroundImage: visual.backgroundImage }
                : undefined
            }
            role="img"
            aria-label={
              visual.hasImage
                ? "故事氣氛示意圖片，非見證人物或場景的實況照"
                : "文字閱讀封面"
            }
          >
            {visual.hasImage ? (
              <span className="sp-article-cover-tag">
                示意影像 · 非見證實況
              </span>
            ) : null}
          </div>
        </div>

        <div className="sp-article-body">
          <p className="sp-kicker">
            {story.isMock
              ? `${topicLabel} · 虛構示例`
              : `${topicLabel} · ${story.sourceName}`}
          </p>
          <h1 className="sp-article-title">{story.title}</h1>

          <div className="sp-source-bar">
            <span>來源：{story.sourceName}</span>
            {story.sourceUrl ? (
              <a
                className="sp-source-bar-link"
                href={story.sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                onClick={() => {
                  if (entry) session.recordEvent(entry, "click");
                }}
              >
                前往原始見證 ↗
              </a>
            ) : (
              <span className="sp-source-bar-muted">目前沒有真實來源連結</span>
            )}
          </div>

          {summary ? <p className="sp-article-lead">{summary}</p> : null}
          <div className="sp-rule" aria-hidden="true" />

          <PublishedArticle article={article} noticeClassName="sp-notice-box" />
          {paragraphs.map((paragraph, index) => (
            <p key={index} className="article-paragraph sp-article-paragraph">
              {paragraph}
            </p>
          ))}

          {story.isMock ? (
            <aside className="sp-notice-box">
              這篇是為展示閱讀介面而撰寫的虛構內容，非真實人物見證。
              正式版僅呈現已確認使用權的內容，並提供原始來源。
            </aside>
          ) : null}
        </div>
      </article>

      <Link
        href="/"
        scroll={false}
        className="sp-back-link sp-back-link--bottom"
      >
        ← 繼續探索故事
      </Link>
    </main>
  );
}
