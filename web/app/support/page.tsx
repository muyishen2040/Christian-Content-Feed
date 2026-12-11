import Link from "next/link";
import type { Metadata } from "next";
import { StyledPageShell } from "@/components/styled-page-shell";

export const metadata: Metadata = {
  title: "即時支持 · 見證故事",
  description: "尋求即時協助並繼續安全地探索故事",
};

export default function SupportPage() {
  return (
    <StyledPageShell activePage="support" statusLabel="關心與支持">
      <main className="sp-main sp-main--narrow">
        <Link href="/" className="sp-back-link">
          ← 返回故事
        </Link>
        <section className="sp-surface-card sp-support-card">
          <div className="sp-book-spine" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <p className="sp-kicker">你不必獨自面對</p>
          <h1 className="sp-title">需要有人陪你走過此刻嗎？</h1>
          <div className="sp-rule" aria-hidden="true" />
          <p className="sp-lead-copy">
            如果你正面臨很難受的情況，可以先找一位信任的人談談，
            或聯繫所在地的心理健康與危機支援服務。
          </p>
          <p className="sp-lead-copy">
            若你或其他人正處於立即危險中，請立即聯繫當地的緊急服務。
          </p>
          <div className="sp-action-row">
            <Link href="/" className="sp-btn sp-btn--primary">
              先看看故事
            </Link>
            <Link href="/personalize" className="sp-btn sp-btn--quiet">
              返回設定
            </Link>
          </div>
          <aside className="sp-notice-box">
            此頁提供一般性支持資訊，並不能取代專業或緊急協助。
            依地區提供的具體支援資源仍在開發中。
          </aside>
        </section>
      </main>
    </StyledPageShell>
  );
}
