"""Text from archived documents, and finding a quote in it.

Quotes are checked against the archived text as stored (technical-discovery §2.2): OCR errors are kept, only
whitespace and typographic quote marks are normalised when searching, and the locator points into the original.
"""

import io
import re
from html.parser import HTMLParser

PAGE_BREAK = "\n\f\n"          # between PDF pages; a locator's page is the number of breaks before it, plus one

_BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer",
          "table", "ul", "ol", "dd", "dt", "blockquote", "pre", "hr", "td", "th"}
_SKIP = {"script", "style", "noscript", "template", "svg", "head"}
_QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
                         "‘": "'", "’": "'", " ": " "})


class _HtmlText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str | None]:
    """Readable text and the <title>, if any."""
    parser = _HtmlText()
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    title = " ".join("".join(parser.title).split()) or None
    return text, title


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return PAGE_BREAK.join((page.extract_text() or "").strip() for page in reader.pages)


def extract(content_type: str, data: bytes) -> tuple[str, str | None, str]:
    """(text, title, extractor) for a fetched body."""
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct == "application/pdf" or data[:5] == b"%PDF-":
        return pdf_to_text(data), None, "pypdf"
    charset = _charset(content_type) or "utf-8"
    body = data.decode(charset, errors="replace")
    if ct in ("text/html", "application/xhtml+xml") or body.lstrip()[:15].lower().startswith(("<!doctype html", "<html")):
        text, title = html_to_text(body)
        return text, title, "html"
    if ct.startswith("text/") or ct in ("application/json", "application/xml", ""):
        return body, None, "text"
    raise ValueError(f"cannot extract text from {ct}")


def _charset(content_type: str) -> str | None:
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    return m.group(1) if m else None


def _normalise(text: str) -> tuple[str, list[int]]:
    """Text with whitespace runs collapsed and quote marks unified, and for each output char its index in `text`."""
    out: list[str] = []
    index: list[int] = []
    prev_space = True
    for i, ch in enumerate(text.translate(_QUOTES)):
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                index.append(i)
            prev_space = True
        else:
            out.append(ch)
            index.append(i)
            prev_space = False
    return "".join(out), index


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """[start, end) of `quote` in `text`, ignoring differences in whitespace and quote marks. None if absent."""
    needle, _ = _normalise(quote)
    needle = needle.strip()
    if len(needle) < 8:
        return None
    hay, index = _normalise(text)
    pos = hay.find(needle)
    if pos < 0:
        return None
    return index[pos], index[pos + len(needle) - 1] + 1


def page_of(text: str, offset: int) -> int:
    return text.count("\f", 0, offset) + 1
