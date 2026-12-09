import Link from "next/link";
import type { Metadata } from "next";
import { StyledPageShell } from "@/components/styled-page-shell";
import { SavedExperience } from "@/components/saved-experience";

export const metadata: Metadata = { title: "我的收藏 · 見證故事" };

export default function SavedPage() {
  return (
    <StyledPageShell activePage="saved" statusLabel="典藏書籤">
      <main className="sp-main sp-main--wide">
        <Link href="/" className="sp-back-link">
          ← 返回故事
        </Link>
        <div className="sp-page-hero">
          <p className="sp-kicker">留下想再讀的故事</p>
          <h1 className="sp-title">我的收藏</h1>
          <p className="sp-subtitle">在這裡，慢慢重溫陪伴過你的故事</p>
        </div>
        <SavedExperience />
      </main>
    </StyledPageShell>
  );
}
