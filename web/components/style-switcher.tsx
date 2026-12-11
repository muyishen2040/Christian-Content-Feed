"use client";

import { useEffect, useRef, useState } from "react";
import { Palette, Check } from "lucide-react";
import { FEED_STYLE_OPTIONS, type FeedStyleId } from "@/lib/feed-style";
import { useFeedStyle } from "./use-feed-style";

export function StyleSwitcherOrb() {
  const [style, setStyle] = useFeedStyle();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const firstOptionRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    if (open) {
      wasOpen.current = true;
      firstOptionRef.current?.focus();
    } else if (wasOpen.current) {
      wasOpen.current = false;
      triggerRef.current?.focus();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
      }
    };
    const onPointerDown = (event: PointerEvent) => {
      if (
        containerRef.current &&
        event.target instanceof Node &&
        !containerRef.current.contains(event.target)
      ) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  const handleSelect = (next: FeedStyleId) => {
    setStyle(next);
    setOpen(false);
  };

  return (
    <div className="wf-style-wrap" ref={containerRef}>
      <button
        ref={triggerRef}
        type="button"
        className="wf-float-icon"
        aria-label="外觀風格"
        aria-haspopup="dialog"
        aria-expanded={open}
        data-testid="style-switcher-trigger"
        onClick={() => setOpen((current) => !current)}
      >
        <Palette size={17} strokeWidth={1.75} aria-hidden="true" />
      </button>

      {open ? (
        <div
          className="wf-style-popover"
          role="dialog"
          aria-label="選擇閱讀風格"
          data-testid="style-switcher-popover"
        >
          <p className="wf-style-heading">外觀風格</p>
          <div
            role="radiogroup"
            aria-label="閱讀風格選項"
            className="wf-style-list"
          >
            {FEED_STYLE_OPTIONS.map((option, index) => {
              const selected = option.id === style;
              return (
                <button
                  key={option.id}
                  ref={index === 0 ? firstOptionRef : undefined}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  className={`wf-style-option ${selected ? "is-selected" : ""}`}
                  data-testid={`style-option-${option.id}`}
                  onClick={() => handleSelect(option.id)}
                >
                  <span
                    className="wf-style-swatch"
                    style={{ background: option.swatch }}
                    aria-hidden="true"
                  />
                  <span className="wf-style-copy">
                    <strong>
                      {option.name}
                      {option.id === "polaroid" ? (
                        <span className="wf-style-default">預設</span>
                      ) : null}
                    </strong>
                    <small>{option.subtitle}</small>
                  </span>
                  {selected ? (
                    <Check
                      size={15}
                      strokeWidth={2.2}
                      className="wf-style-check"
                      aria-hidden="true"
                    />
                  ) : null}
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
