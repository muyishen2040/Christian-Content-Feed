"use client";

import type { FeedStyleId } from "@/lib/feed-style";
import type { Story } from "@/lib/contracts";
import { storySummary, storyVisual } from "@/lib/story-visual";
import { mockArticleParagraphs } from "@/data/mock-articles";
import { articleBlocks } from "@/lib/article-blocks";
import { chineseVolumeNumeral } from "@/lib/wide-fan-math";
import { usePublishedStory } from "./use-published-story";

type WideFanCardProps = {
  story: Story;
  index: number;
  rank: number;
  illustrationSlot: number;
  styleId: FeedStyleId;
  saved: boolean;
  isTop: boolean;
  depthBand: "top" | "near" | "mid" | "far";
  isPeeking: boolean;
  onCardRef?: (element: HTMLElement | null) => void;
};

function PublishedArticlePeek({ id }: { id: string }) {
  const article = usePublishedStory(id);
  if (article.status === "loading")
    return (
      <p className="wf-peek-prose" role="status">
        載入見證全文中…
      </p>
    );

  const text = article.status === "loaded" ? article.detail.articleText : null;
  if (!text)
    return <p className="wf-peek-prose">完整見證請前往原始網站閱讀。</p>;

  return (
    <p className="wf-peek-prose" data-testid="peek-article">
      {articleBlocks(text)
        .map(({ text }) => text)
        .join("\n\n")}
    </p>
  );
}

export function WideFanCard({
  story,
  index,
  rank,
  illustrationSlot,
  styleId,
  saved,
  isTop,
  depthBand,
  isPeeking,
  onCardRef,
}: WideFanCardProps) {
  const visual = storyVisual(story, rank, illustrationSlot);
  const topicLabel = story.topics[0] ?? "生命見證";
  const numberLabel = String(rank).padStart(2, "0");
  const cnVolume = chineseVolumeNumeral(rank);
  const sourceLabel = story.isMock ? "虛構範例" : story.sourceName;
  const mockParagraphs = story.isMock
    ? (mockArticleParagraphs[story.id] ?? [])
    : [];
  const summary = storySummary(story);

  const coverStyle = visual.backgroundImage
    ? { backgroundImage: visual.backgroundImage }
    : undefined;

  return (
    <article
      ref={onCardRef}
      className={`wf-hero-card wf-depth-${depthBand} ${saved ? "is-saved" : ""} ${isPeeking ? "is-peeking" : ""}`}
      data-testid="testimony-card"
      data-fan-index={index}
      data-fan-card-active={isTop ? "true" : "false"}
      role="button"
      tabIndex={isTop ? 0 : -1}
      aria-label={`閱讀故事：${story.title}`}
    >
      <div className="wf-card-ribbon" aria-hidden="true" />

      <div className="wf-card-face">
        {styleId === "polaroid" ? (
          <>
            <div className="pl-mount">
              <div className="pl-print">
                <div className="pl-corner tl" aria-hidden="true" />
                <div className="pl-corner br" aria-hidden="true" />
                {visual.hasImage ? (
                  <div className="pl-photo-well">
                    <div
                      className={`pl-photo story-cover ${visual.className}`}
                      style={coverStyle}
                      aria-hidden="true"
                    />
                  </div>
                ) : (
                  <div
                    className={`pl-quote-well story-cover ${visual.className}`}
                  >
                    {summary ? (
                      <>
                        <span className="pl-quote-mark" aria-hidden="true">
                          “
                        </span>
                        <blockquote className="pl-quote">{summary}</blockquote>
                      </>
                    ) : null}
                  </div>
                )}
                <div className="pl-caption-strip">
                  <span>No. {numberLabel}</span>
                  <span>{sourceLabel}</span>
                </div>
              </div>
            </div>
            <div className="pl-body">
              <div className="pl-kicker-row">
                <span>{topicLabel}</span>
              </div>
              <h2 className="pl-title">{story.title}</h2>
              {summary ? <p className="pl-sum">{summary}</p> : null}
              <div className="pl-foot">
                <span>{story.isMock ? "示意故事" : story.sourceName}</span>
                <span className="pl-arrow" aria-hidden="true">
                  ↗
                </span>
              </div>
            </div>
          </>
        ) : styleId === "liquid" ? (
          <>
            <div className="lq-caustic" aria-hidden="true" />
            <div className="lq-shell">
              {visual.hasImage ? (
                <div
                  className={`lq-photo-pane story-cover ${visual.className}`}
                  style={coverStyle}
                >
                  <div className="lq-top-pills">
                    <span className="lq-pill">{topicLabel}</span>
                    <span className="lq-pill">
                      {story.isMock ? "示意影像" : "見證"}
                    </span>
                  </div>
                </div>
              ) : (
                <div
                  className={`lq-crystal-pane story-cover ${visual.className}`}
                >
                  <div className="lq-top-pills">
                    <span className="lq-pill">{topicLabel}</span>
                    <span className="lq-pill">純文字見證</span>
                  </div>
                  {summary ? (
                    <blockquote className="lq-crystal-quote">
                      {summary}
                    </blockquote>
                  ) : null}
                  <div className="lq-crystal-source">{sourceLabel}</div>
                </div>
              )}
              <div className="lq-glass-dock">
                <h2 className="lq-title">{story.title}</h2>
                {summary ? <p className="lq-sum">{summary}</p> : null}
                <div className="lq-meta">
                  <span>{sourceLabel}</span>
                  <span aria-hidden="true">↗</span>
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="bk-spine" aria-hidden="true">
              <span className="bk-stitch" />
              <span className="bk-stitch" />
              <span className="bk-stitch" />
            </div>
            <div className="bk-shell">
              <div className="bk-upper">
                <div className="bk-visual-col">
                  {visual.hasImage ? (
                    <div
                      className={`bk-photo story-cover ${visual.className}`}
                      style={coverStyle}
                      aria-hidden="true"
                    />
                  ) : (
                    <div
                      className={`bk-manuscript story-cover ${visual.className}`}
                    >
                      {summary ? <blockquote>{summary}</blockquote> : null}
                    </div>
                  )}
                </div>
                <div className="bk-title-col">
                  <div className="bk-seal" aria-hidden="true">
                    見證
                  </div>
                  <h2 className="bk-title">{story.title}</h2>
                  <span className="bk-topic">{topicLabel}</span>
                </div>
              </div>
              <div className="bk-obi">
                <div className="bk-obi-label">
                  卷{cnVolume}
                  {summary ? " · 內容提要" : ""}
                </div>
                {summary ? <p className="bk-sum">{summary}</p> : null}
                <div className="bk-foot">
                  <span>{sourceLabel}</span>
                  <strong>展讀 ↗</strong>
                </div>
              </div>
            </div>
          </>
        )}
      </div>

      <div className="wf-peek-veil" aria-hidden={!isPeeking}>
        <span className="wf-peek-kicker">
          {topicLabel} · {sourceLabel}
        </span>
        <h3 className="wf-peek-title">{story.title}</h3>
        <div className="wf-peek-rule" aria-hidden="true" />
        {isPeeking &&
          (story.isMock ? (
            <p className="wf-peek-prose" data-testid="peek-article">
              {mockParagraphs.join("\n\n")}
            </p>
          ) : (
            <PublishedArticlePeek id={story.id} />
          ))}
      </div>
    </article>
  );
}
