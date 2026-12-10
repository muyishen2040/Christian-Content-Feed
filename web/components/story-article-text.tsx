import { articleBlocks } from "@/lib/article-blocks";
import type { StoryLoad } from "./use-published-story";

export function StoryArticleText({ text }: { text: string }) {
  return (
    <div className="story-article-text">
      {articleBlocks(text).map(({ kind, text }, index) => {
        if (kind === "section") return <h2 key={index}>{text}</h2>;
        if (kind === "subsection") return <h3 key={index}>{text}</h3>;
        return <p key={index}>{text}</p>;
      })}
    </div>
  );
}

export function PublishedArticle({
  article,
  noticeClassName,
}: {
  article: StoryLoad;
  noticeClassName: string;
}) {
  if (article.status === "idle") return null;
  if (article.status === "loaded" && article.detail.articleText)
    return <StoryArticleText text={article.detail.articleText} />;

  return (
    <p className={noticeClassName} role="status">
      {article.status === "loading"
        ? "載入見證全文中…"
        : "完整見證請前往原始網站閱讀。"}
    </p>
  );
}
