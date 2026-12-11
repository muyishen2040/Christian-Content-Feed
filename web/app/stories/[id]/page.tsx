import type { Metadata } from "next";
import { mockStories } from "@/lib/mock-data";
import { StyledPageShell } from "@/components/styled-page-shell";
import { StoryReadingView } from "@/components/story-reading-view";

type PageProps = { params: Promise<{ id: string }> };

export function generateStaticParams() {
  return mockStories.map((story) => ({ id: story.id }));
}

export async function generateMetadata({
  params,
}: PageProps): Promise<Metadata> {
  const { id } = await params;
  const story = mockStories.find((item) => item.id === id);
  return {
    title: story ? `${story.title} · 見證故事` : "見證故事 · 閱讀",
  };
}

export default async function StoryDetailPage({ params }: PageProps) {
  const { id } = await params;
  return (
    <StyledPageShell activePage="story" statusLabel="見證閱讀">
      <StoryReadingView storyId={id} />
    </StyledPageShell>
  );
}
