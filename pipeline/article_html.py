"""Extract visible article text and preserve headings from the two supported sites."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

_HEADINGS = {f"h{level}" for level in range(1, 7)}
_BLOCKS = _HEADINGS | {"p", "div", "section", "blockquote", "li", "tr", "pre", "figure", "figcaption"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_IGNORED = {"aside", "footer", "form", "nav", "noscript", "script", "style", "template"}
_BOILERPLATE = {"notice_content", "share_posts", "post_nav", "related-posts"}
_INCOMPLETE = {"page-links", "post-page-numbers", "more-link"}


class ArticleError(ValueError):
    """Fixed diagnostic labels only. Never includes page text."""


@dataclass(frozen=True)
class Extracted:
    body: str
    processed_body: str
    incomplete: bool


@dataclass(frozen=True)
class Frame:
    tag: str
    in_article: bool
    in_body: bool
    ignored: bool
    root: bool


class _ArticleParser(HTMLParser):
    def __init__(self, source: str, article_id: str) -> None:
        super().__init__(convert_charrefs=True)
        self.source = source
        self.article_id = article_id
        self.frames: list[Frame] = []
        self.fragments: list[str] = []
        self.blocks: list[tuple[str, str]] = []
        self.heading = ""
        self.roots = 0
        self.closed_roots = 0
        self.incomplete = False

    def flush(self) -> None:
        text = "".join(self.fragments)
        lines = [self._space(line).strip() for line in text.split("\n")]
        text = "\n".join(line for line in lines if line)
        if text:
            self.blocks.append((self.heading, text))
        self.fragments.clear()

    @staticmethod
    def _space(text: str) -> str:
        return re.sub(r"[^\S\n]+", " ", text)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        parent = self.frames[-1] if self.frames else Frame("", False, False, False, False)
        in_article = parent.in_article or (
            tag == "article" and (
                self.source == "luke54" or attributes.get("id") == f"post-{self.article_id}"
            )
        )
        body_class = "article-content" if self.source == "luke54" else "cmsmasters_post_content"
        root = in_article and not parent.in_body and body_class in classes and tag in {"div", "section"}
        in_body = root or parent.in_body
        ignored = parent.ignored or tag in _IGNORED or bool(classes & _BOILERPLATE) or (
            "hidden" in attributes or attributes.get("aria-hidden") == "true"
        )
        if in_body and not ignored:
            if root:
                self.roots += 1
            if tag in _BLOCKS:
                self.flush()
            if tag in _HEADINGS:
                # A testimony has its own title on the app, so body headings start at H2.
                self.heading = "#" * max(2, int(tag[1]))
            if tag == "br":
                self.fragments.append("\n")
            if tag in {"td", "th"}:
                self.fragments.append(" ")
            if tag in {"iframe", "embed"} or classes & _INCOMPLETE:
                self.incomplete = True
        if tag not in _VOID:
            self.frames.append(Frame(tag, in_article, in_body, ignored, root and not ignored))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.frames) - 1, -1, -1):
            frame = self.frames[index]
            if frame.tag != tag:
                continue
            if frame.in_body and not frame.ignored and (frame.root or tag in _BLOCKS):
                self.flush()
            if frame.in_body and not frame.ignored and tag in _HEADINGS:
                self.heading = ""
            self.closed_roots += frame.root
            del self.frames[index:]
            break

    def handle_data(self, text):
        if self.frames and self.frames[-1].in_body and not self.frames[-1].ignored:
            self.fragments.append(re.sub(r"\s+", " ", text))

    def handle_comment(self, comment):
        if self.frames and self.frames[-1].in_body and comment.strip().casefold() == "nextpage":
            self.incomplete = True


def extract(html: str, external_id: str) -> Extracted:
    source, article_id = external_id.split("-", 1)
    parser = _ArticleParser(source, article_id)
    parser.feed(html)
    parser.close()
    if parser.roots != 1 or parser.closed_roots != 1:
        raise ArticleError("missing_or_incomplete_article")
    if not parser.blocks or not any(not heading for heading, _ in parser.blocks):
        raise ArticleError("missing_article_text")
    body = "\n\n".join(text for _, text in parser.blocks)
    processed = "\n\n".join(f"{heading} {text}" if heading else text for heading, text in parser.blocks)
    return Extracted(body, processed, parser.incomplete or "\ufffd" in body)
