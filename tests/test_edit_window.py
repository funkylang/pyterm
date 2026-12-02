#!/usr/bin/env python3
"""Tests for pyterm.EditWindow: a multi-line editor widget built on
WordWrapEditor — soft-break wrapping, up/down band growth, scrolling,
flicker-free rendering, and self-rendering key handling.

Run:  python3 tests/test_edit_window.py     (from the repo root)
"""

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from pyterm.edit_window import EditWindow
from pyterm.keys import Key
from pyterm.terminal import Terminal, display_width


class TestBuffer(io.StringIO):
    """Write-only capture buffer (non-tty)."""

    def isatty(self):
        return False


def make_term(width=40, height=20):
    buf = TestBuffer()
    term = Terminal(stream=buf)
    term._width = width
    term._height = height
    return term, buf


def make_editwin(width=40, height=20, max_height=None, grow="up"):
    """EditWindow in the classic composer placement: bottom edge fixed just
    above a status bar (grow='up', anchor at height-1)."""
    term, buf = make_term(width=width, height=height)
    if max_height is None:
        # Default: editor may use the lower half of the screen.
        max_height = height // 2
    ewin = EditWindow(term, anchor_row=height - 1, max_height=max_height,
                      grow=grow)
    return ewin, term, buf


def strip_escapes(text):
    return re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][0-9A-B]|\x1b[=>]', '', text)


# --------------------------------------------------------------------------- #
# Constructor validation and growth direction.
# --------------------------------------------------------------------------- #

def test_constructor_rejects_bad_grow():
    term, _ = make_term()
    try:
        EditWindow(term, 5, 3, grow="sideways")
        raise AssertionError("expected ValueError for bad grow")
    except ValueError:
        pass


def test_constructor_validates_up_growth():
    term, _ = make_term(height=20)
    # Band anchored at row 19 may use rows 1..19 -> max 19 rows.
    EditWindow(term, 19, 19, grow="up")       # fits exactly
    try:
        EditWindow(term, 19, 20, grow="up")   # would need row 0
        raise AssertionError("expected ValueError for too-large max_height")
    except ValueError:
        pass


def test_constructor_validates_down_growth():
    term, _ = make_term(height=20)
    # Band anchored at row 5 may use rows 5..20 -> max 16 rows.
    EditWindow(term, 5, 16, grow="down")      # fits exactly
    try:
        EditWindow(term, 5, 17, grow="down")  # would need row 21
        raise AssertionError("expected ValueError for too-large max_height")
    except ValueError:
        pass


# --------------------------------------------------------------------------- #
# Word-wrap behaviour (soft breaks; lossless text).
# --------------------------------------------------------------------------- #

def test_wrap_short_line_single_row():
    ewin, _, _ = make_editwin(width=40)
    ewin.set_text("hello world")
    rows = ewin.layout()
    assert len(rows) == 1, f"expected 1 row, got {len(rows)}"
    assert rows[0][1] == "hello world", rows


def test_wrap_word_boundary():
    # "aa bb cc dd ee" at width 13 must break at a space.
    ewin, _, _ = make_editwin(width=13)  # editor budget = 13 cells
    ewin.set_text("aa bb cc dd ee")      # 14 chars: must wrap
    rows = [r[1] for r in ewin.layout()]
    assert len(rows) >= 2, f"must wrap at width 13: {rows}"
    for r in rows:
        assert display_width(r) <= 13, f"row too wide: {r!r}"
    # Re-joining with single spaces must reproduce the text's words.
    assert " ".join(rows).split() == ewin.get_text().split(), \
        f"words changed: {rows} vs {ewin.get_text()!r}"


def test_wrap_long_word_overflows_not_cut():
    # WordWrapEditor follows TEDI: an unbreakable word is NOT cut by the
    # data model; only the display projection hard-cuts it (see the
    # overflow tests below).
    ewin, _, _ = make_editwin(width=10)   # budget 10 < 11-char word
    ewin.set_text("abcdefghijk")
    assert len(ewin.editor.lines) == 1 and \
        ewin.editor.lines[0].text == "abcdefghijk", \
        f"data model must not cut the word: {ewin.editor.lines}"
    assert ewin.get_text() == "abcdefghijk"


def test_wrap_fills_last_column():
    # No dead right-margin cell: a line of exactly `width` characters fits.
    ewin, _, _ = make_editwin(width=10)
    ewin.set_text("a" * 10)
    rows = [r[1] for r in ewin.layout()]
    assert len(rows) == 1 and display_width(rows[0]) == 10, \
        f"full-width line must not wrap: {rows}"


def test_wrap_preserves_extra_space_run():
    # Wrapping inside a run of spaces consumes one space as the soft break;
    # the rest ride as leading spaces of the continuation. Round-trip exact.
    ewin, _, _ = make_editwin(width=7)   # editor budget = 7
    ewin.set_text("aa bb  cc dd")
    assert ewin.get_text() == "aa bb  cc dd", repr(ewin.get_text())
    rows = [r[1] for r in ewin.layout()]
    assert len(rows) >= 2, f"must wrap: {rows}"
    for r in rows:
        assert r == r.rstrip(), f"trailing whitespace not trimmed: {r!r}"


def test_get_text_soft_breaks_rejoined_as_space():
    ewin, _, _ = make_editwin(width=8)   # editor budget = 8
    ewin.set_text("aa bb cc dd")         # 10 chars -> wraps
    assert len(ewin.layout()) == 2
    assert ewin.get_text() == "aa bb cc dd", repr(ewin.get_text())


# --------------------------------------------------------------------------- #
# Band geometry: grow up.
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


# --------------------------------------------------------------------------- #
# Band geometry: grow down.
# --------------------------------------------------------------------------- #

def test_band_grows_from_top_down():
    term, buf = make_term(width=40, height=20)
    ewin = EditWindow(term, anchor_row=3, max_height=5, grow="down")
    ewin.set_text("one")                    # one visual row at the anchor
    rows = ewin.layout()
    assert len(rows) == 1 and rows[0][0] == 3, f"top anchor must hold: {rows}"

    ewin.set_text("one\ntwo\nthree")        # three rows downwards
    rows = ewin.layout()
    assert [r[0] for r in rows] == [3, 4, 5], f"band must extend down: {rows}"


def test_band_grow_down_respects_terminal_bottom():
    term, buf = make_term(width=40, height=10)
    ewin = EditWindow(term, anchor_row=5, max_height=6, grow="down")
    ewin.set_text("\n".join(f"l{i}" for i in range(6)))
    rows = [r[0] for r in ewin.layout()]
    assert rows == [5, 6, 7, 8, 9, 10], f"band must stop at terminal bottom: {rows}"


# --------------------------------------------------------------------------- #
# Scrolling when the document outgrows max_height.
# --------------------------------------------------------------------------- #

def test_band_respects_max_height_and_cursor_view():
    h = 20
    ewin, term, buf = make_editwin(width=40, height=h, max_height=4)
    text = "\n".join(f"line{i}" for i in range(10))
    ewin.set_text(text)          # cursor lands at the end of the document
    rows = ewin.layout()
    assert len(rows) == 4, f"must not exceed max_height: {len(rows)}"
    # Cursor-at-end must be visible: the TAIL of the document is shown.
    assert rows[-1][1] == "line9", rows[-1]


def test_typing_at_bottom_edge_scrolls_up():
    # width 8 -> editor budget 8 cells: "aa bb cc dd ee ff gg hh ii jj"
    # typed char-by-char wraps into 4 visual lines (> the 3-row band); the
    # view must follow.
    h = 20
    ewin, term, buf = make_editwin(width=8, height=h, max_height=3)
    for ch in "aa bb cc dd ee ff gg hh ii jj":
        assert ewin.handle_key(ch)
    rows = [r[1] for r in ewin.layout()]
    assert rows == ["dd ee ff", "gg hh ii", "jj"], f"view must follow: {rows}"
    crow, ccol = ewin.cursor_position()
    layout_rows = {r for r, _t in ewin.layout()}
    assert crow in layout_rows, "cursor row must be inside the band"
    assert rows[-1].strip() == "jj", "cursor's line must be visible"


def test_backspacing_across_top_edge_scrolls_down():
    h = 20
    ewin, term, buf = make_editwin(width=8, height=h, max_height=3)
    for ch in "aa bb cc dd ee ff gg hh ii jj":
        ewin.handle_key(ch)
    assert [r[1] for r in ewin.layout()] == ["dd ee ff", "gg hh ii", "jj"]
    # Backspace until the document fits three rows again: the view must
    # scroll back down to the top.
    target = "aa bb cc dd ee ff"
    while ewin.get_text() != target:
        assert ewin.handle_key(Key.BACKSPACE)
    rows = [r[1] for r in ewin.layout()]
    assert rows[0] == "aa bb cc", f"view must follow back to the top: {rows}"


def test_scroll_offsets_clamp_when_document_shrinks():
    h = 20
    ewin, term, buf = make_editwin(width=8, height=h, max_height=3)
    for ch in "aa bb cc dd ee ff gg hh ii jj":
        ewin.handle_key(ch)
    assert ewin.scroll_offset == 1, f"offset should be 1, is {ewin.scroll_offset}"
    # Delete down to two visual lines: the offset must clamp back to zero.
    for _ in range(12):
        ewin.handle_key(Key.BACKSPACE)
    assert len(ewin.editor.lines) <= 3
    assert ewin.scroll_offset == 0, f"offset stuck at {ewin.scroll_offset}"


# --------------------------------------------------------------------------- #
# Cursor movement (delegated to WordWrapEditor; visual coordinates).
# --------------------------------------------------------------------------- #

def test_cursor_left_right_basic():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab\ncd")
    crow, ccol = ewin.cursor_position()       # end of document: row "cd"
    assert (crow, ccol) == (20 - 1, 3), f"cursor at doc end: {(crow, ccol)}"
    assert ewin.handle_key(Key.CURSOR_LEFT)   # to col 1 of "cd"
    _, ccol = ewin.cursor_position()
    assert ccol == 2, f"left within a line: {ccol}"


def test_cursor_right_at_end_of_document_floating():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.handle_key(Key.CURSOR_RIGHT)         # floats one cell past 'b'
    _, ccol = ewin.cursor_position()
    assert ccol == 4, f"cursor must float right: {ccol}"


def test_soft_break_jump_right_and_back():
    # width 8 -> editor budget 8 cells: "aa bb cc dd" wraps as
    # "aa bb cc" / "dd"; right from the break jumps onto the continuation,
    # and left returns.
    ewin, _, _ = make_editwin(width=8)
    ewin.set_text("aa bb cc dd")
    assert [r[1] for r in ewin.layout()] == ["aa bb cc", "dd"], ewin.layout()
    # Move the cursor to end of the first line (on the soft break).
    ewin.editor.cursor_y, ewin.editor.cursor_x = 0, 8
    ewin.handle_key(Key.CURSOR_RIGHT)         # jumps to continuation start
    crow, ccol = ewin.cursor_position()
    assert (crow, ccol) == (19, 1), f"soft-break jump down: {(crow, ccol)}"
    ewin.handle_key(Key.CURSOR_LEFT)          # steps back onto the break
    crow, ccol = ewin.cursor_position()
    assert (crow, ccol) == (18, 9), f"soft-break step back up: {(crow, ccol)}"


def test_cursor_up_down_visual_rows():
    ewin, _, _ = make_editwin(width=8)
    ewin.set_text("aa bb cc dd ee")           # wraps into several rows
    n_rows = len(ewin.layout())
    assert n_rows >= 2
    # From the bottom row, up must move one visual row.
    crow_before, _ = ewin.cursor_position()
    ewin.handle_key(Key.CURSOR_UP)
    crow_after, _ = ewin.cursor_position()
    assert crow_after == crow_before - 1, (crow_before, crow_after)


# --------------------------------------------------------------------------- #
# Editing via handle_key.
# --------------------------------------------------------------------------- #

def test_handle_key_char():
    ewin, _, _ = make_editwin()
    changed = ewin.handle_key("x")
    assert changed is True
    assert ewin.get_text() == "x"


def test_handle_key_backspace():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    changed = ewin.handle_key(Key.BACKSPACE)
    assert changed is True
    assert ewin.get_text() == "a", repr(ewin.get_text())


def test_handle_key_delete():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    # Move left of the 'b', then delete forward.
    ewin.handle_key(Key.CURSOR_LEFT)
    changed = ewin.handle_key(Key.DELETE)
    assert changed is True
    assert ewin.get_text() == "a", repr(ewin.get_text())


def test_handle_key_return_inserts_newline():
    ewin, _, _ = make_editwin()
    ewin.set_text("ab")
    ewin.handle_key(Key.CURSOR_LEFT)
    changed = ewin.handle_key(Key.RETURN)
    assert changed is True
    assert ewin.get_text() == "a\nb", repr(ewin.get_text())


def test_handle_key_noop():
    ewin, _, _ = make_editwin()
    ewin.set_text("a")
    changed = ewin.handle_key(Key.F1)   # ignored key
    assert changed is False
    assert ewin.get_text() == "a"


def test_insertion_triggers_rewrap():
    # A line that fills the width: typing one more char pushes a word down.
    ewin, _, _ = make_editwin(width=10)  # editor budget = 10
    ewin.set_text("aaaaaaa bb")          # exactly fills the row
    ewin.handle_key("c")                 # append to the end of the line
    assert ewin.get_text() == "aaaaaaa bbc", repr(ewin.get_text())
    rows = [r[1] for r in ewin.layout()]
    assert len(rows) == 2 and rows == ["aaaaaaa", "bbc"], \
        f"must wrap into 2 rows: {rows}"


def test_deleting_soft_break_merges_lines():
    # Cursor at the head of a continuation, BACKSPACE removes the implicit
    # break space: words join and the paragraph reflows.
    ewin, _, _ = make_editwin(width=8)   # wraps "aa bb cc dd" -> 2 lines
    ewin.set_text("aa bb cc dd")
    assert [r[1] for r in ewin.layout()] == ["aa bb cc", "dd"]
    ewin.editor.cursor_y, ewin.editor.cursor_x = 1, 0   # continuation head
    ewin.handle_key(Key.BACKSPACE)
    assert ewin.get_text() == "aa bb ccdd", repr(ewin.get_text())


# --------------------------------------------------------------------------- #
# Self-rendering: handle_key draws the band itself.
# --------------------------------------------------------------------------- #

def test_handle_key_renders_itself():
    ewin, term, buf = make_editwin(width=40, height=20)
    buf.seek(0); buf.truncate(0)
    ewin.handle_key("x")
    out = buf.getvalue()
    assert "x" in strip_escapes(out), \
        f"handle_key must render the typed char itself: {out!r}"


def test_handle_key_noop_renders_nothing():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("a")
    ewin.render()
    buf.seek(0); buf.truncate(0)
    ewin.handle_key(Key.F1)
    out = buf.getvalue()
    assert out == "", f"ignored key must not write: {out!r}"


# --------------------------------------------------------------------------- #
# Flicker-free rendering.
# --------------------------------------------------------------------------- #

def test_render_noop_emits_nothing():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("hello")
    ewin.render()
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out2 = buf.getvalue()
    assert out2 == "", f"unchanged render must emit nothing: {out2!r}"


def test_render_cursor_only_move_emits_cup():
    # No row diffs, but the hardware cursor still has to move.
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("hello world")
    ewin.render()
    buf.seek(0); buf.truncate(0)
    ewin.handle_key(Key.CURSOR_LEFT)      # cursor-only change via the widget
    out = buf.getvalue()
    assert re.search(r'\x1b\[\d+;\d+H', out), \
        f"cursor move must emit a CUP: {out!r}"
    text_part = strip_escapes(out)
    assert "hello" not in text_part, f"text must not be rewritten: {out!r}"


def test_render_writes_only_changed_rows():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("line1\nline2\nline3")
    ewin.render()
    buf.seek(0); buf.truncate(0)
    # Change only the middle line directly in the document model.
    ewin.editor.lines[1].text = "LINE2"
    ewin.render()
    out2 = buf.getvalue()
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
    assert flush_count == 1, f"expected 1 flush per render, got {flush_count}"


def test_render_cleans_up_removed_rows():
    ewin, term, buf = make_editwin(width=40, height=20)
    ewin.set_text("one\ntwo\nthree")
    ewin.render()
    # Remove two rows — band shrinks; stale rows must be blanked.
    from pyterm.word_wrap_editor import Line
    ewin.editor.lines = [Line("only")]
    buf.seek(0); buf.truncate(0)
    ewin.render()
    out2 = buf.getvalue()
    assert "one" not in strip_escapes(out2), "shrink must clear stale rows"


# --------------------------------------------------------------------------- #
# Resizing: reflow the stored wrapping at the new width.
# --------------------------------------------------------------------------- #

def test_resize_narrower_rewraps():
    ewin, term, buf = make_editwin(width=40, height=20)
    long_line = "word " * 10   # 50 chars
    ewin.set_text(long_line.strip())
    term._width = 20
    buf.seek(0); buf.truncate(0)
    ewin.resize()
    out = buf.getvalue()
    rows = [r[1] for r in ewin.layout()]
    for r in rows:
        assert display_width(r) <= term.width, f"row exceeds width: {r!r}"
    # Soft breaks rejoin as single spaces; words are preserved.
    assert " ".join(rows).split() == long_line.strip().split(), \
        "resize must preserve the words"
    assert out != "", "resize must emit a re-render"


def test_resize_wider_collapses_rows():
    ewin, term, buf = make_editwin(width=20, height=20)
    long_line = "word " * 10
    ewin.set_text(long_line.strip())
    rows_before = len(ewin.layout())
    term._width = 80
    buf.seek(0); buf.truncate(0)
    ewin.resize()
    rows_after = len(ewin.layout())
    assert rows_after < rows_before, \
        f"widening should reduce visual rows ({rows_before} -> {rows_after})"


# --------------------------------------------------------------------------- #
# Overflowing words: the renderer hard-cuts what the data model leaves whole.
# --------------------------------------------------------------------------- #

def test_overflow_word_hard_cut_for_display():
    # A single 23-char word at budget 10 overflows the data model (one
    # uncut visual line); the display must hard-cut it into <=10-cell rows.
    ewin, term, buf = make_editwin(width=10, max_height=5)
    ewin.set_text("a" * 23)
    assert len(ewin.editor.lines) == 1 and len(ewin.editor.lines[0].text) == 23
    rows = [r[1] for r in ewin.layout()]
    assert rows == ["a" * 10, "a" * 10, "a" * 3], f"display must hard-cut: {rows}"
    # No physical row may exceed the terminal width.
    for row_text in rows:
        assert display_width(row_text) <= term.width, f"row too wide: {row_text!r}"
    # Data model stays lossless.
    assert ewin.get_text() == "a" * 23


def test_overflow_cursor_lands_on_correct_physical_row():
    ewin, _, _ = make_editwin(width=10, max_height=5)
    ewin.set_text("a" * 23)
    # Cursor at the end (x=23) must map to physical row 2 of this line.
    crow, ccol = ewin.cursor_position()
    layout = ewin.layout()
    bottom_row = max(r for r, _t in layout)
    assert crow == bottom_row, f"cursor on the word's last chunk: {layout}"


def test_overflow_scrolls_by_physical_rows():
    # 23 a's -> 3 physical rows; band of 2 must scroll so the cursor stays in.
    ewin, _, _ = make_editwin(width=10, max_height=2)
    ewin.set_text("a" * 23)
    assert len(ewin.layout()) == 2
    crow, _ = ewin.cursor_position()
    layout_rows = {r for r, _t in ewin.layout()}
    assert crow in layout_rows, "cursor must be inside the band"
    # The visible slice shows the TAIL of the word (physical rows 2..3).
    texts = [t for _r, t in ewin.layout()]
    assert texts == ["a" * 10, "a" * 3], f"band should show the tail: {texts}"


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
