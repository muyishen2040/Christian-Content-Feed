import Link from "next/link";
import { Compass } from "lucide-react";
import { StyledPageShell } from "@/components/styled-page-shell";

export default function NotFound() {
  return (
    <StyledPageShell activePage="not-found" statusLabel="找不到頁面">
      <main className="sp-main sp-main--narrow" data-testid="not-found-page">
        <Link href="/" className="sp-back-link">
          ← 返回故事
        </Link>
        <div className="sp-surface-card sp-empty-card">
          <div className="sp-book-spine" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <div className="sp-empty-medallion" aria-hidden="true">
            <Compass size={22} strokeWidth={1.6} />
          </div>
          <p className="sp-kicker">404</p>
          <h1 className="sp-empty-title">找不到這個頁面</h1>
          <p className="sp-lead-copy">
            這個連結可能已失效，或頁面已經移動。你可以回到故事動態繼續探索，或查看我的收藏。
          </p>
          <div className="sp-action-row">
            <Link className="sp-btn sp-btn--primary" href="/">
              返回故事動態
            </Link>
            <Link className="sp-btn sp-btn--secondary" href="/saved">
              前往我的收藏
            </Link>
          </div>
        </div>
      </main>
    </StyledPageShell>
  );
}
