"""Syntax highlighting for the file preview."""

from pathlib import Path

from textual.content import Content

from src.browse.highlight import highlight_preview, highlight_usv


def test_toml_json_yaml_and_markdown_are_highlighted(tmp_path: Path) -> None:
    samples = {
        "config.toml": '[invoice]\nid = "1064"\n',
        "accounts.json": '{"mask": "1966"}\n',
        "note.yaml": "title: Password security upgrade\n",
        "readme.md": "# Invoice\n\n- Extra work\n",
    }
    for name, body in samples.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        preview = highlight_preview(path)
        assert isinstance(preview, Content)
        assert preview.plain == body
        assert any(span.style.startswith("$text") for span in preview.spans)


def test_csv_highlights_quotes_and_commas(tmp_path: Path) -> None:
    path = tmp_path / "chase.csv"
    path.write_text('Date,Amount\n"2026-12-01","12.00"\n', encoding="utf-8")
    preview = highlight_preview(path)
    assert isinstance(preview, Content)
    assert '"12.00"' in preview.plain
    assert any("$text-success" in span.style for span in preview.spans)


def test_usv_separators_use_control_pictures(tmp_path: Path) -> None:
    path = tmp_path / "invoices.usv"
    path.write_text("1064\x1f2026-12\x1fpending\x1e", encoding="utf-8")
    preview = highlight_preview(path)
    assert isinstance(preview, Content)
    assert preview.plain == "1064␟2026-12␟pending␞\n"
    assert any("$text" in span.style for span in preview.spans)


def test_plain_text_and_binary_stay_uncolored(tmp_path: Path) -> None:
    note = tmp_path / "note.txt"
    note.write_text("hello\n", encoding="utf-8")
    assert highlight_preview(note) == "hello\n"
    binary = tmp_path / "scan.png"
    binary.write_bytes(b"\x89PNG\r\n\x1a\n\xff")
    assert highlight_preview(binary) == "Binary file, 9 bytes"
    assert "␟" in highlight_usv("a\x1fb").plain
