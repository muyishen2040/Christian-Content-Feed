import assert from "node:assert/strict";
import { test } from "node:test";
import { articleBlocks } from "../lib/article-blocks.ts";

test("formats headings and paragraphs while preserving the stored text", () => {
  assert.deepEqual(
    articleBlocks(
      "[H1] 文章段落\r\n\r\n第一段。\r\n[H2]小標題\r\n第二段。\r\n## 再出發\r\n#### 小節\r\n<原本的文字>",
    ),
    [
      { kind: "section", text: "文章段落" },
      { kind: "paragraph", text: "第一段。" },
      { kind: "subsection", text: "小標題" },
      { kind: "paragraph", text: "第二段。" },
      { kind: "section", text: "再出發" },
      { kind: "subsection", text: "小節" },
      { kind: "paragraph", text: "<原本的文字>" },
    ],
  );
});
