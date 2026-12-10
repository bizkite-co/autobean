"""Syntax highlighting for file previews.

The preview widget renders Textual ``Content``. Rich ``Syntax`` keeps its own
background and washed-out ANSI colors, so a TOML file looks uncolored in the
Miller pane. Pygments still chooses the tokens. CSV and USV have no lexer.
USV uses the same control pictures as the Yazi previewer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pygments.lexer import Lexer, RegexLexer
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
from pygments.token import Name, Punctuation, String, Whitespace
from pygments.util import ClassNotFound
from textual.content import Content, Span
from textual.highlight import HighlightTheme

from src.browse.station import read_preview_text

if TYPE_CHECKING:
    from pathlib import Path

_MAX_CHARS = 200_000

_USV_MARKS = {
    "\x1f": ("␟", "bold $text-accent"),
    "\x1e": ("␞", "bold $text-warning"),
    "\x1d": ("␝", "bold $text-secondary"),
    "\x1c": ("␜", "bold $text-primary"),
}


class CsvLexer(RegexLexer):
    """Quotes, fields, and commas. The header stays ordinary text."""

    name = "CSV"
    aliases = ["csv"]
    filenames = ["*.csv"]
    tokens = {
        "root": [
            (r'"(?:[^"]|"")*"', String),
            (",", Punctuation),
            ("[^\n,]+", Name),
            ("\n", Whitespace),
        ],
    }


def highlight_preview(path: Path) -> str | Content:
    """Colored preview of a text file. PDFs and other binary files stay one line."""
    text = read_preview_text(path)
    if _is_binary_note(path, text):
        return text
    if len(text) > _MAX_CHARS:
        text = text[:_MAX_CHARS] + "\n\n… preview truncated"
    suffix = path.suffix.lower()
    if suffix == ".usv":
        return highlight_usv(text)
    if suffix == ".csv":
        return _content_from_lexer(text, CsvLexer())
    try:
        lexer = get_lexer_for_filename(path.name, text)
    except ClassNotFound:
        return text
    if lexer.aliases == ["text"]:
        return text
    language = lexer.aliases[0]
    try:
        named = get_lexer_by_name(language, stripnl=False, ensurenl=False)
    except ClassNotFound:
        named = lexer
    return _content_from_lexer(text, named)


def highlight_usv(text: str) -> Content:
    """Show USV separators as colored control pictures."""
    rendered = Content("")
    index = 0
    while index < len(text):
        mark = _USV_MARKS.get(text[index])
        if mark is None:
            end = index + 1
            while end < len(text) and text[end] not in _USV_MARKS:
                end += 1
            rendered = rendered.append(text[index:end])
            index = end
            continue
        picture, style = mark
        rendered = rendered.append_text(picture, style)
        index += 1
        if text[index - 1] == "\x1f":
            continue
        if index >= len(text) or text[index] != "\n":
            rendered = rendered.append("\n")
    return rendered


def preview_plain(content: object) -> str:
    """Text of a preview renderable, without color codes."""
    if isinstance(content, str):
        return content
    if isinstance(content, Content):
        return content.plain
    return str(content)


def _content_from_lexer(code: str, lexer: Lexer) -> Content:
    """Map Pygments tokens onto the Textual highlight theme."""
    styles = HighlightTheme.STYLES
    spans: list[Span] = []
    start = 0
    for token_type, token in lexer.get_tokens(code):
        end = start + len(token)
        current = token_type
        while current is not None:
            if style := styles.get(current):
                spans.append(Span(start, end, style))
                break
            current = current.parent
        start = end
    return Content(code, spans=spans).stylize_before("$text")


def _is_binary_note(path: Path, text: str) -> bool:
    if path.suffix.lower() == ".pdf" or text.startswith("PDF, "):
        return True
    return text.startswith("Binary file, ")
