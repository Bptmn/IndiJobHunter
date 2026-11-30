"""HTML helpers shared by sources."""

import re

from bs4 import BeautifulSoup, Tag
from markdownify import MarkdownConverter

_BLOCK_TAGS = [
    "p", "div", "li", "ul", "ol", "tr", "table", "section", "article", "blockquote",
    "h1", "h2", "h3", "h4", "h5", "h6",
]  # fmt: skip
_BLANK_LINES = re.compile(r"\n{3,}")
# A line of only "-" or "=" right under text would turn that text into a heading (setext).
_SETEXT_UNDERLINE = re.compile(r"(?<=[^\n]\n)([-=]+)$", re.MULTILINE)


def html_to_text(html: str | None) -> str:
    """Plain text of an HTML fragment: one line per block, entities decoded, no blank line."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup("br"):
        br.replace_with("\n")
    for block in soup(_BLOCK_TAGS):
        block.insert_before("\n")
        block.append("\n")
    text = soup.get_text().replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


class _OfferMarkdownConverter(MarkdownConverter):
    """Markdown that keeps an offer's layout (paragraphs, headings, lists, bold, italics).

    Links keep their text only and images are dropped: the offer comes from third parties, and
    the interface links only to the offer's own addresses. The overrides keep markdownify's
    signature, which passes `parent_tags` by name.
    """

    def convert_a(self, el: Tag, text: str, parent_tags: set[str]) -> str:  # noqa: ARG002
        return text

    def convert_img(self, el: Tag, text: str, parent_tags: set[str]) -> str:  # noqa: ARG002
        return ""

    def convert_br(self, el: Tag, text: str, parent_tags: set[str]) -> str:  # noqa: ARG002
        # A plain newline: the interface renders single newlines as line breaks. Where a
        # newline cannot go (a heading, a table cell), a space keeps the words apart.
        return " " if "_inline" in parent_tags else "\n"


def html_to_markdown(html: str | None) -> str:
    """Markdown of an HTML fragment, its layout kept: what an offer's text is stored as.

    Blank lines separate blocks, a single newline is a line break, and at most one blank line
    follows another block. Underscores are not escaped, as within words they never mark emphasis
    and the LLM steps read this text: `snake_case` costs no backslash.
    """
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    converter = _OfferMarkdownConverter(heading_style="ATX", bullets="-", escape_underscores=False)
    lines = [
        line.rstrip() for line in converter.convert_soup(soup).replace("\xa0", " ").splitlines()
    ]
    markdown = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    return _SETEXT_UNDERLINE.sub(r"\\\1", markdown)
