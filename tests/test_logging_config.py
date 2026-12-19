"""Logfmt renderer escaping tests."""
from chore_tracker.logging_config import _render


def test_render_plain_value():
    assert _render("Kitchen") == "Kitchen"
    assert _render(True) == "True"


def test_render_quotes_empty_string():
    assert _render("") == '""'


def test_render_escapes_special_characters():
    assert _render('a "quoted" val') == '"a \\"quoted\\" val"'
    assert _render("line1\nline2\r\t") == '"line1\\nline2\\r\\t"'
    assert _render("path\\to\\file") == '"path\\\\to\\\\file"'
    assert _render("k=v") == '"k=v"'
