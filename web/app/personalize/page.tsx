import Link from "next/link";
import type { Metadata } from "next";
import { StyledPageShell } from "@/components/styled-page-shell";
import { OnboardingForm } from "@/components/onboarding-form";

export const metadata: Metadata = {
  title: "個人化故事推薦 · 見證故事",
  description: "自願分享近況，或略過設定直接探索見證故事",
};

export default function PersonalizePage() {
  return (
    <StyledPageShell activePage="personalize" statusLabel="個人化探索">
      <main className="sp-main sp-main--form">
        <Link href="/" className="sp-back-link">
          ← 返回故事
        </Link>
        <OnboardingForm />
      </main>
    </StyledPageShell>
  );
}
