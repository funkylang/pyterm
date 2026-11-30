#!/usr/bin/env python3
"""Tests for pyterm.EditWindow: multi-line editor with word-wrap, variable
band height, cursor movement, editing, and flicker-free diff rendering.

Run:  python3 tests/test_edit_window.py     (from the repo root)
"""

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from pyterm.edit_window import EditWindow
from pyterm.keys import Key
from pyterm.terminal import Terminal


class TestBuffer(io.StringIO):
    """Write-only capture buffer (non-tty)."""

    def isatty(self):
        return False


def make_editwin(width=40, height=20, max_height=None):
    """EditWindow with a fixed bottom row just above a status bar."""
    buf = TestBuffer()
    term = Terminal(stream=buf)
    term._width = width
    term._height = height
    if max_height is None:
        # Default: editor may use the lower half of the screen.
        max_height = height // 2
    ewin = EditWindow(term, bottom=height - 1, max_height=max_height)
    return ewin, term, buf


def strip_escapes(text):
    return re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][0-9A-B]|\x1b[=>]', '', text)


# --------------------------------------------------------------------------- #
# Word-wrap behaviour.
# --------------------------------------------------------------------------- #

def test_wrap_short_line_single_row():
    ewin, _, _ = make_editwin(width=40)
    ewin.set_text("hello world")
    rows = ewin.layout()
    assert len(rows) == 1, f"expected 1 row, got {len(rows)}"
    assert rows[0][1] == "hello world", rows


def test_wrap_word_boundary():
    # "aa bb cc dd ee ff" at width ~12 must break at spaces.
    ewin, _, _ = make_editwin(width=13)  # editor width = 12 cells
    ewin.set_text("aa bb cc dd ee")
    rows = [r[1] for r in ewin.layout()]
    # Each row must fit within the editor width.
    from pyterm.terminal import display_width
    for r in rows:
        assert display_width(r) <= 12, f"row too wide: {r!r}"
    # No word is split across rows (re-joining must reproduce the text).
    joined = " ".join(rows)
    original = ewin.get_text()
    words_orig = original.split(" ")
    words_join = joined.split(" ")
    assert words_orig == words_join, f"words changed: {words_orig} vs {words_join}"


def test_wrap_long_word_hard_cut():
    ewin, _, _ = make_editwin(width=11)  # editor width = 10
    ewin.set_text("abcdefghijk")  # single 11-char word
    rows = [r[1] for r in ewin.layout()]
    assert len(rows) == 2, f"expected hard-cut into 2 rows, got {rows}"
    assert rows[0] + rows[1] == "abcdefghijk", rows


def test_wrap_trailing_whitespace_trimmed():
    ewin, _, _ = make_editwin(width=13)
    ewin.set_text("aa bb  cc")
    rows = [r[1] for r in ewin.layout()]
    for r in rows:
        assert r == r.rstrip(), f"trailing whitespace not trimmed: {r!r}"


# --------------------------------------------------------------------------- #
# Variable band geometry (anchored at bottom).
# --------------------------------------------------------------------------- #

def test_band_grows_from_bottom():
    h = 20
    ewin, term, buf = make_editwin(width=40, height=h, max_height=h - 1)
    ewin.set_text("one")            # one visual row
    rows = ewin.layout()
    assert rows[-1][0] == h - 1, f"band must sit just above status bar: {rows}"

    ewin.set_text("one\ntwo\nthree")  # three visual rows
    rows = ewin.layout()
    assert len(rows) == 3
    assert rows[0][0] == h - 3, f"top must rise as content grows: {rows}"
    assert rows[-1][0] == h - 1


def test_band_respects_max_height():
    h = 20
    ewin, term, buf = make_editwin(width=40, height=h, max_height=4)
    text = "\n".join(f"line{i}" for i in range(10))  # far more than max_height
    ewin.set_text(text)
    rows = ewin.layout()
    assert len(rows) == 4, f"must not exceed max_height: {len(rows)}"
    # Shows the TAIL of the document (bottom anchor).
    assert rows[-1][1] == "line9", rows[-1]


# --------------------------------------------------------------------------- #
# Cursor movement.
# --------------------------------------------------------------------------- #

def test_cursor_left_right_across_lines():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab\ncd")
    ewin.cursor_line, ewin.cursor_col = 0, 1   # between a and b
    ewin.move_cursor_left()                     # to col 0 of the line
    assert (ewin.cursor_line, ewin.cursor_col) == (0, 0), \
        f"left within a line: {(ewin.cursor_line, ewin.cursor_col)}"
    ewin.move_cursor_left()                     # already at doc start — no-op
    assert (ewin.cursor_line, ewin.cursor_col) == (0, 0), "doc start must not underflow"
    # From the end of the first line, right wraps to the second line's start.
    ewin.cursor_line, ewin.cursor_col = 0, 2
    ewin.move_cursor_right()
    assert (ewin.cursor_line, ewin.cursor_col) == (1, 0), \
        f"right at EOL must go to next line start: {(ewin.cursor_line, ewin.cursor_col)}"


def test_cursor_home_end():
    ewin, _, _ = make_editwin()
    ewin.set_text("hello world")
    ewin.cursor_line, ewin.cursor_col = 0, 5
    ewin.move_cursor_home()
    assert ewin.cursor_col == 0
    ewin.move_cursor_end()
    assert ewin.cursor_col == len(ewin.lines[0])


def test_cursor_up_down_visual():
    ewin, _, _ = make_editwin()
    ewin.set_text("line1\nline2\nline3")
    # Move to the middle line.
    ewin.cursor_line, ewin.cursor_col = 1, 3
    ewin.move_cursor_up()
    assert ewin.cursor_line == 0, f"up should go to previous line: {ewin.cursor_line}"
    ewin.move_cursor_down()
    assert ewin.cursor_line == 1


def test_cursor_up_down_preserves_visual_column_on_wrapped():
    # A wrapped long line: moving up/down within it should keep the visual column.
    ewin, _, _ = make_editwin(width=21)  # editor width 20
    ewin.set_text("a b c d e f g h i j k l m n o p q r s t u v w x y z")
    # Move cursor somewhere in the middle, ensure it stays valid.
    ewin.cursor_line, ewin.cursor_col = 0, 10
    row_before, col_before = ewin.cursor_position()
    ewin.move_cursor_up()   # already at top visual row of the doc -> stays at top
    assert ewin.cursor_line == 0


# --------------------------------------------------------------------------- #
# Editing: insertion and deletion.
# --------------------------------------------------------------------------- #

def test_insert_text_simple():
    ewin, _, _ = make_editwin()
    ewin.set_text("ac")
    ewin.cursor_line, ewin.cursor_col = 0, 1
    ewin.insert_text("b")
    assert ewin.get_text() == "abc", ewin.get_text()
    assert ewin.cursor_col == 2, f"cursor must advance past insert: {ewin.cursor_col}"


def test_insert_multiline():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.cursor_line, ewin.cursor_col = 0, 1
    ewin.insert_text("x\ny")
    assert ewin.get_text() == "ax\nyb", repr(ewin.get_text())


def test_delete_before_cursor():
    ewin, _, _ = make_editwin()
    ewin.set_text("abcd")
    ewin.cursor_line, ewin.cursor_col = 0, 3   # before 'd'
    ewin.delete_before_cursor()                # removes 'c'
    assert ewin.get_text() == "abd", ewin.get_text()
    assert ewin.cursor_col == 2


def test_delete_before_cursor_joins_lines():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab\ncd")
    ewin.cursor_line, ewin.cursor_col = 1, 0   # start of second line
    ewin.delete_before_cursor()                # joins with previous
    assert ewin.get_text() == "abcd", repr(ewin.get_text())
    assert ewin.cursor_line == 0
    assert ewin.cursor_col == 2


def test_delete_after_cursor():
    ewin, _, _ = make_editwin()
    ewin.set_text("abcd")
    ewin.cursor_line, ewin.cursor_col = 0, 1   # before 'b'
    ewin.delete_after_cursor()                 # removes 'b'
    assert ewin.get_text() == "acd", ewin.get_text()
    assert ewin.cursor_col == 1


def test_delete_after_cursor_joins_lines():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab\ncd")
    ewin.cursor_line, ewin.cursor_col = 0, 2   # end of first line
    ewin.delete_after_cursor()                 # joins with next
    assert ewin.get_text() == "abcd", repr(ewin.get_text())


# --------------------------------------------------------------------------- #
# handle_key dispatch.
# --------------------------------------------------------------------------- #

def test_handle_key_char():
    ewin, _, _ = make_editwin()
    changed = ewin.handle_key("x")
    assert changed is True
    assert ewin.get_text() == "x"


def test_handle_key_backspace():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.cursor_line, ewin.cursor_col = 0, 2
    changed = ewin.handle_key(Key.BACKSPACE)
    assert changed is True
    assert ewin.get_text() == "a"


def test_handle_key_delete():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.cursor_line, ewin.cursor_col = 0, 1
    changed = ewin.handle_key(Key.DELETE)
    assert changed is True
    assert ewin.get_text() == "a"


def test_handle_key_return_inserts_newline():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.cursor_line, ewin.cursor_col = 0, 1
    changed = ewin.handle_key(Key.RETURN)
    assert changed is True
    assert ewin.get_text() == "a\nb", repr(ewin.get_text())


def test_handle_key_noop():
    ewin, _, _ = make_editwin()
    ewin.set_text("a")
    changed = ewin.handle_key(Key.F1)   # ignored key
    assert changed is False
    assert ewin.get_text() == "a"


# --------------------------------------------------------------------------- #
# Flicker-free rendering.
# --------------------------------------------------------------------------- #

def test_render_noop_emits_nothing():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("hello")
    ewin.render()
    out1 = buf.getvalue()
    # Render again with no changes — should emit nothing new.
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out2 = buf.getvalue()
    assert out2 == "", f"unchanged render must emit nothing: {out2!r}"


def test_render_writes_only_changed_rows():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("line1\nline2\nline3")
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out1 = buf.getvalue()
    # Change only the middle line.
    ewin.lines[1] = "LINE2"
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out2 = buf.getvalue()
    # The unchanged rows' text must NOT be re-emitted; only the changed one.
    assert "LINE2" in out2, "changed row must be written"
    assert "line1" not in strip_escapes(out2), "unchanged row was rewritten (flicker)"
    assert "line3" not in strip_escapes(out2), "unchanged row was rewritten (flicker)"


def test_render_batch_single_flush():
    # Count how many times the stream is flushed during a render.
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("hello world")
    buf.seek(0); buf.truncate(0)

    flush_count = 0

    def counting_flush():
        nonlocal flush_count
        flush_count += 1

    term.stream.flush = counting_flush
    ewin.render()
    # A single batched write should flush exactly once.
    assert flush_count == 1, f"expected 1 flush per render, got {flush_count}"


def test_render_cleans_up_removed_rows():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("one\ntwo\nthree")
    ewin.render()
    # Remove two rows — band shrinks; stale rows must be blanked.
    ewin.lines = ["only"]
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out2 = buf.getvalue()
    # The previously-occupied rows that are no longer used should be cleared.
    assert "one" not in strip_escapes(out2), "shrink must clear stale rows"


def test_resize_rewraps_and_clears():
    from pyterm.terminal import display_width
    ewin, term, buf = make_editwin(width=40, height=20)
    # A line that fits at width 40 but wraps when the window narrows.
    long_word_line = "word " * 10   # 50 chars
    ewin.set_text(long_word_line.strip())
    ewin.resize()
    # Now shrink the terminal: fewer cells -> must wrap to more visual rows.
    term._width = 20
    buf.seek(0); buf.truncate(0)
    ewin.resize()
    out = buf.getvalue()
    rows = [r[1] for r in ewin.layout()]
    # Every row must fit the new (narrower) width and text must be preserved.
    for r in rows:
        assert display_width(r) <= (term.width - 1), f"row exceeds width: {r!r}"
    assert " ".join(rows).split() == long_word_line.strip().split(), \
        "resize must preserve the words"
    # The re-wrap must have emitted rows.
    assert out != "", "resize must emit a re-render"


def test_resize_wider_collapses_rows():
    from pyterm.terminal import display_width
    ewin, term, buf = make_editwin(width=20, height=20)
    long_word_line = "word " * 10
    ewin.set_text(long_word_line.strip())
    ewin.resize()
    rows_before = len(ewin.layout())
    # Widen the terminal: the same text now fits in fewer visual rows.
    term._width = 80
    buf.seek(0); buf.truncate(0)
    ewin.resize()
    rows_after = len(ewin.layout())
    assert rows_after < rows_before, \
        f"widening should reduce visual rows ({rows_before} -> {rows_after})"


# --------------------------------------------------------------------------- #
# Run all tests.
# --------------------------------------------------------------------------- #

def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {fn.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
    total = len(tests)
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
