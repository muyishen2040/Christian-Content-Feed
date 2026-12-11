type ArticleBlock = {
  kind: "paragraph" | "section" | "subsection";
  text: string;
};

export function articleBlocks(text: string): ArticleBlock[] {
  const blocks: ArticleBlock[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const heading = /^(\[H[12]\]|#{1,6}\s+)\s*(\S.*)$/i.exec(line);
    if (!heading) {
      blocks.push({ kind: "paragraph", text: line });
      continue;
    }
    const marker = heading[1].trim().toUpperCase();
    const kind =
      marker === "[H2]" || marker.startsWith("###") ? "subsection" : "section";
    blocks.push({ kind, text: heading[2] });
  }
  return blocks;
}
