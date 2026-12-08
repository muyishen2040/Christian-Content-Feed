# Wide-fan testimony card stack & 3 style directions

A standalone, fictional-data prototype for reviewing our evolved mobile-first feed interaction (**infinite wide-fan card deck**) alongside **3 finalist visual styles**. It does not connect to the application, database, or recommendation service.

## Run locally

Open a terminal in this folder and run:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
```

On Windows, use `python` instead of `python3` if needed. Open <http://127.0.0.1:8765/> on the same laptop. Use the browser's responsive mode (or the built-in **`📱 390px`** toggle on the bottom dock) for a phone-sized view. Stop the server with Ctrl+C. If port 8765 is in use, choose another port.

You can also open `index.html` directly in a modern browser. No package installation, account, database, or credentials are needed. Photos are bundled; the optional Google Fonts request falls back to system fonts if unavailable.

## Try it

### Core interaction (shared across all 3 styles)
- **Drag left / right** (or use mouse wheel / `←` `→` keys / tap a peeking side card) to scrub continuously along the infinite wide fan.
- **Hold ~0.25s** on the center card to peek at the opening paragraphs while the side cards softly part outward; release to return.
- **Tap** (or press `Enter`) on the center card to unfold it into the full-screen reading view; **pull down on the top grip** to fold it smoothly back into the fan.
- **Drag UP** on the center card to save & mark Interested (adds a bookmark ribbon and advances; includes Undo).
- **Drag DOWN** on the center card to hide (`不適合我`, with Undo).
- Tap the floating **top-right bookmark icon** anytime to open **我的收藏**.

### Compare the 3 visual styles (bottom switcher dock)
Use the collapsible bottom dock to switch live between the 3 finalist styles, click **`Aa 看純文字卡`** to jump directly to a non-photo testimony card, **`📱 390px`** to preview mobile proportions on desktop, or **`收合`** to hide the dock while evaluating:

1. **典藏底片 (Fine-Art Polaroid Monograph)** — Warm archival cotton paper, vintage photo-album corner mounts, recessed analog Polaroid framing, and `LXGW WenKai TC` + `Chiron Sung HK` typography.
2. **流光琉璃 (Living Liquid Glass)** — Animated drifting aurora liquid background with transparent refractive glass cards, live pointer-reactive caustic sheen, and clear crystal panes for text-only stories.
3. **線裝直排 (Taiwanese Literary Bookbinding & Obi-Band)** — Left stab-bound spine stitches, vertical `Shippori Mincho` titles with a vermilion seal (`見證`) and `烏絲欄` manuscript rules on text-only cards, plus a contrasting lower obi-band (`書腰`) with larger readable summary text.

The stories are fictional and saved items are held only in page memory; reloading clears them. This is a design/interaction experiment, not production code.

The four bundled atmospheric photos are the same Pexels images used for fictional stories in the existing app design: [1](https://www.pexels.com/photo/40735592/), [2](https://www.pexels.com/photo/30322590/), [3](https://www.pexels.com/photo/33314069/), [4](https://www.pexels.com/photo/32039473/).
