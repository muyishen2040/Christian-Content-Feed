"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import type { Story } from "@/lib/contracts";
import { storyVisual } from "@/lib/story-visual";
import { chineseVolumeNumeral } from "@/lib/wide-fan-math";
import { useFeedStyle } from "../use-feed-style";

type TestimonyCardProps = {
  story: Story;
  number?: number;
  actions?: ReactNode;
  onOpen?: () => void;
  onExternalOpen?: () => void;
};

export function TestimonyCard({
  story,
  number = 1,
  actions,
  onOpen,
  onExternalOpen,
}: TestimonyCardProps) {
  const [styleId] = useFeedStyle();
  const visual = storyVisual(story, number);
  const topicLabel = story.topics[0] ?? "生命見證";
  const numberLabel = String(number).padStart(2, "0");
  const cnVolume = chineseVolumeNumeral(number);
  const sourceLabel = story.isMock ? "虛構範例" : story.sourceName;
  const coverStyle = visual.backgroundImage
    ? { backgroundImage: visual.backgroundImage }
    : undefined;

  return (
    <article
      className={`sc-card sc-card--${styleId}`}
      data-testid="testimony-card"
    >
      {styleId === "book" ? (
        <div className="sp-book-spine" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
      ) : null}

      <Link
        href={`/stories/${story.id}`}
        className={`sc-link-block story-cover ${visual.className}`}
        onClick={onOpen}
        aria-label={`閱讀故事：${story.title}`}
        data-testid="story-open"
      >
        {styleId === "polaroid" ? (
          <>
            <div className="sc-pl-mount">
              <div className="sc-pl-print">
                <div className="pl-corner tl" aria-hidden="true" />
                <div className="pl-corner br" aria-hidden="true" />
                {visual.hasImage ? (
                  <div className="sc-pl-photo-well">
                    <div
                      className={`sc-pl-photo ${visual.className}`}
                      style={coverStyle}
                      aria-hidden="true"
                    />
                  </div>
                ) : (
                  <div className={`sc-pl-quote-well ${visual.className}`}>
                    <span className="sc-pl-quote-mark" aria-hidden="true">
                      “
                    </span>
                    <span className="sc-pl-quote">{story.summary}</span>
                  </div>
                )}
                <div className="sc-pl-caption">
                  <span>No. {numberLabel}</span>
                  <span>{sourceLabel}</span>
                </div>
              </div>
            </div>
            <div className="sc-body">
              <div className="sc-kicker-row">
                <span>{topicLabel}</span>
                <span className="sc-read-cue" aria-hidden="true">
                  展讀 ↗
                </span>
              </div>
              <h2 className="sc-title">{story.title}</h2>
              <p className="sc-summary">{story.summary}</p>
            </div>
          </>
        ) : styleId === "liquid" ? (
          <>
            <div className="sc-lq-media-wrap">
              {visual.hasImage ? (
                <div
                  className={`sc-lq-photo ${visual.className}`}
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
                <div className={`sc-lq-crystal ${visual.className}`}>
                  <div className="lq-top-pills">
                    <span className="lq-pill">{topicLabel}</span>
                    <span className="lq-pill">純文字見證</span>
                  </div>
                  <span className="sc-lq-quote">{story.summary}</span>
                </div>
              )}
            </div>
            <div className="sc-body">
              <h2 className="sc-title">{story.title}</h2>
              <p className="sc-summary">{story.summary}</p>
            </div>
          </>
        ) : (
          <div className="sc-bk-wrap">
            <div className="sc-bk-head">
              {visual.hasImage ? (
                <div
                  className={`sc-bk-thumb ${visual.className}`}
                  style={coverStyle}
                  aria-hidden="true"
                />
              ) : (
                <div className="sc-bk-folio" aria-hidden="true">
                  <span>卷{cnVolume}</span>
                </div>
              )}
              <div className="sc-bk-meta">
                <div className="sc-bk-kicker-row">
                  <span className="sc-bk-seal" aria-hidden="true">
                    見證
                  </span>
                  <span className="sc-bk-topic">
                    卷{cnVolume} · {topicLabel}
                  </span>
                </div>
                <h2 className="sc-title">{story.title}</h2>
              </div>
            </div>
            <div className="sc-bk-obi">
              <p className="sc-summary">{story.summary}</p>
            </div>
          </div>
        )}
      </Link>

      <div className="sc-source-strip">
        {story.sourceUrl ? (
          <a
            href={story.sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={onExternalOpen}
            aria-label={`前往原始見證：${story.title}`}
            className="sc-source-link"
          >
            前往原始見證 <ExternalLink size={13} aria-hidden="true" />
          </a>
        ) : (
          <span className="sc-source-note">示意故事，無原始來源</span>
        )}
        <span className="sc-source-type">{sourceLabel}</span>
      </div>

      {actions ? <div className="sc-actions">{actions}</div> : null}
    </article>
  );
}
