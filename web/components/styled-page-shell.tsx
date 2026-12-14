"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Bookmark, SlidersHorizontal } from "lucide-react";
import { useFeedStyle } from "./use-feed-style";
import { useFeedSession } from "./feed-session-provider";
import { StyleSwitcherOrb } from "./style-switcher";

type StyledPageShellProps = {
  activePage: "saved" | "personalize" | "story" | "support" | "not-found";
  statusLabel?: string;
  children: ReactNode;
};

export function StyledPageShell({
  activePage,
  statusLabel,
  children,
}: StyledPageShellProps) {
  const [styleId] = useFeedStyle();
  const { savedStories } = useFeedSession();

  return (
    <div
      className="sp-shell"
      data-feed-style={styleId}
      data-testid="styled-page-shell"
    >
      {/* Pure-viewport fixed aurora backdrop for 流光琉璃 (never overflows horizontally) */}
      <div className="sp-liquid-bg" aria-hidden="true" />

      <header className="sp-header">
        <div className="sp-header-inner">
          <div className="sp-header-left">
            <Link
              href="/"
              scroll={activePage === "story" ? false : undefined}
              className="wf-corner-brand"
              aria-label="見證故事，回到動態"
            >
              <i aria-hidden="true" />
              <span>見證</span>
            </Link>
            {statusLabel ? (
              <span className="sp-header-crumb">{statusLabel}</span>
            ) : null}
          </div>

          <nav className="wf-corner-actions" aria-label="主要導覽">
            <StyleSwitcherOrb />
            {activePage !== "saved" ? (
              <Link
                href="/saved"
                className="wf-float-icon"
                aria-label="我的收藏"
                data-testid="nav-saved"
              >
                <Bookmark size={17} strokeWidth={1.75} aria-hidden="true" />
                {savedStories.length > 0 ? (
                  <span className="wf-float-badge" aria-hidden="true">
                    {savedStories.length}
                  </span>
                ) : null}
              </Link>
            ) : null}
            {activePage !== "personalize" ? (
              <Link
                href="/personalize"
                className="wf-float-icon"
                aria-label="調整推薦"
                data-testid="nav-personalize"
              >
                <SlidersHorizontal
                  size={17}
                  strokeWidth={1.75}
                  aria-hidden="true"
                />
              </Link>
            ) : null}
          </nav>
        </div>
      </header>

      <div className="sp-content">{children}</div>
    </div>
  );
}
