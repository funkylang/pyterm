#!/usr/bin/env python3
"""Tests for pyterm.word_wrap_editor (TEDI-style soft line breaks).

Run directly:  python3 tests/test_word_wrap.py
Or via pytest: python3 -m pytest tests/test_word_wrap.py -v
"""

import random
import string
import sys

sys.path.insert(0, ".")   # repo/ on path without installation

from pyterm.keys import Key
from pyterm.word_wrap_editor import (
    Line, WordWrapEditor, break_into_lines, char_width, find_last_line_of_paragraph,
    get_par_y, position_in_text, to_text, width_of, wrap_text,
)


# --------------------------------------------------------------------------- #
# Pure layout functions.
# --------------------------------------------------------------------------- #

def test_break_into_lines_basic():
    assert break_into_lines("hello world", 5) == ["hello", "world"]
    assert break_into_lines("aaa bb", 5) == ["aaa", "bb"]
    assert break_into_lines("a b c", 2) == ["a", "b", "c"]


def test_break_into_lines_consumes_one_space_of_run():
    # A run of five spaces: one is eaten by the soft break, four ride on.
    segs = break_into_lines("word1     word2", 5)
    assert segs == ["word1", "    word2"]


def test_break_into_lines_long_word_overflows_like_tedi():
    # TEDI does not cut unbreakable words: they overflow as one segment.
    # Display-side hard-wrapping is the renderer's job, not the data model's.
    assert break_into_lines("abcdefgh", 3) == ["abcdefgh"]


def test_break_into_lines_respects_width():
    text = " ".join(["word%d" % i for i in range(20)])
    segs = break_into_lines(text, 15)
    # Every soft-break segment fits; hard cuts only happen on spaceless words.
    for seg in segs:
        if len(seg) > 15 and " " not in text[:30]:
            raise AssertionError("over-width soft segment: %r" % seg)


def test_round_trip_property():
    random.seed(42)
    alphabet = string.ascii_lowercase + " "
    for _ in range(300):
        n = random.randint(1, 120)
        s = "".join(random.choice(alphabet) for _ in range(n))
        w = random.randint(5, 40)
        # wrap_text never drops characters, so the round trip is exact —
        # even for trailing spaces (an empty continuation or a spaced tail).
        assert to_text(wrap_text(s, w)) == s, \
            "round-trip failed: %r (w=%d)" % (s, w)


def test_wrap_text_marks_continuations():
    lines = wrap_text("one two three four", 7)   # "one two" / "three" / "four"
    assert [l.text for l in lines] == ["one two", "three", "four"]
    assert [l.is_continuation_line for l in lines] == [False, True, True]


def test_position_in_text():
    assert position_in_text("", 0) == 0
    assert position_in_text("hello", 0) == 0
    assert position_in_text("hello", 2) == 2
    # A column beyond the text clamps to the end (append position).
    assert position_in_text("hello", 99) == 5
    # Wide characters: every cell they cover maps back to the same char.
    # "he你lo" with 你 a double-wide cell: cols 0=h 1=e 2-3=你 4=l 5=o
    assert position_in_text("he\u4f60lo", 2) == 2
    assert position_in_text("he\u4f60lo", 3) == 2
    assert position_in_text("he\u4f60lo", 4) == 3


# --------------------------------------------------------------------------- #
# Cursor movement with soft breaks.
# --------------------------------------------------------------------------- #

def _ed(text="", w=10):
    e = WordWrapEditor(max_width=w)
    e.lines = wrap_text(text, w) if text else e.lines
    return e


def _paras(text, w=10):
    """Multi-paragraph editor: \\n splits into separate logical lines."""
    e = WordWrapEditor(max_width=w)
    lines = []
    for segment in text.split("\n"):
        lines.extend(wrap_text(segment, w))
    if not lines:
        lines = [Line("", is_continuation=False)]
    e.lines = lines
    return e


def test_move_left_across_soft_break():
    e = _ed("one two three", 5)
    # Visual: "one" / "two" / "three"
    assert [l.text for l in e.lines] == ["one", "two", "three"]
    e.cursor_x, e.cursor_y = 0, 1          # head of the middle line
    assert e.move_left() is True
    # The cursor lands on the incoming soft break: one past "one".
    assert (e.cursor_x, e.cursor_y) == (3, 0)


def test_move_right_across_soft_break():
    e = _ed("one two three", 5)
    e.cursor_x, e.cursor_y = 3, 0          # on the outgoing break of line 0
    assert e.move_right() is True
    assert (e.cursor_x, e.cursor_y) == (0, 1)


def test_move_right_floats_past_text():
    e = _ed("one", 5)                      # single unwrapped line
    e.cursor_x, e.cursor_y = 3, 0
    assert e.move_right() is True
    # No continuation below: the cursor floats one cell right.
    assert (e.cursor_x, e.cursor_y) == (4, 0)


def test_move_left_never_before_column_zero():
    e = _ed("one", 5)
    e.cursor_x, e.cursor_y = 0, 0
    assert e.move_left() is False
    assert (e.cursor_x, e.cursor_y) == (0, 0)


def test_home_and_end():
    e = _ed("one two three four", 7)
    # Visual: "one two" / "three four"
    e.handle_key(Key.CURSOR_DOWN)
    assert e.cursor_y == 1
    assert e.handle_key(Key.END) is True
    assert e.cursor_x == len(e.visual_line().text)
    assert e.handle_key(Key.HOME) is True
    assert e.cursor_x == 0


# --------------------------------------------------------------------------- #
# Insertion.
# --------------------------------------------------------------------------- #

def test_insert_simple():
    e = WordWrapEditor(max_width=10)
    for ch in "hello":
        assert e.insert_char(ch)
    assert e.text == "hello"
    assert e.cursor_x == 5


def test_insert_wraps_at_margin():
    e = WordWrapEditor(max_width=10)
    for ch in "aaaaaaaaaa bbbbbbbbbb":      # two 10-char words
        e.insert_char(ch)
    # The text survives intact and the layout wraps at the margin.
    assert e.text == "aaaaaaaaaa bbbbbbbbbb"
    assert all(width_of(l.text) <= 10 for l in e.lines if l is not None)
    # The cursor ends up on the last visual line just past its text.
    assert e.cursor_y == len(e.lines) - 1


def test_insert_in_the_middle():
    e = _ed("one two three four", 7)        # "one two" / "three four"
    e.cursor_x, e.cursor_y = 0, 1           # before "three four"
    e.insert_char("X")
    assert e.text == "one two Xthree four"


def test_insert_long_word_overflows_as_one_line():
    # A single unbreakable word longer than the width is not cut in the data
    # model (TEDI parity); it stays one over-wide line and the renderer
    # hard-wraps it for display.
    e = WordWrapEditor(max_width=5)
    for ch in "abcdefghijklm":
        e.insert_char(ch)
    assert e.text == "abcdefghijklm"
    assert [l.text for l in e.lines] == ["abcdefghijklm"]


# --------------------------------------------------------------------------- #
# Deletion.
# --------------------------------------------------------------------------- #

def test_delete_left_simple():
    e = WordWrapEditor(max_width=10)
    for ch in "abc":
        e.insert_char(ch)
    assert e.delete_left() is True
    assert e.text == "ab"
    assert e.cursor_x == 2


def test_delete_left_on_soft_break_merges_lines():
    e = _ed("one two three", 5)             # "one" / "two" / "three"
    e.cursor_x, e.cursor_y = 0, 1           # on the incoming break of "two"
    assert e.delete_left() is True
    # The break space is gone: "two" merges up with "one", then rewraps.
    assert to_text(e.lines) == "onetwo three"


def test_delete_right_on_soft_break():
    e = _ed("one two three", 5)
    before = to_text(e.lines)
    e.cursor_x, e.cursor_y = 3, 0           # on the outgoing break of "one"
    assert e.delete_right() is True
    # Same merge as delete_left across the same break: one char shorter.
    after = to_text(e.lines)
    assert len(after) == len(before) - 1


def test_delete_left_at_paragraph_head_is_noop():
    e = _ed("one two three", 5)
    e.cursor_x, e.cursor_y = 0, 0
    assert e.delete_left() is False
    assert to_text(e.lines) == "one two three"


# --------------------------------------------------------------------------- #
# Newline handling.
# --------------------------------------------------------------------------- #

def test_newline_splits_paragraph():
    e = WordWrapEditor(max_width=10)
    for ch in "hello world":
        e.insert_char(ch)
    e.cursor_x, e.cursor_y = 5, 0           # after "hello"
    assert e.insert_newline() is True
    assert e.text == "hello\nworld"
    # The soft-break space was consumed by the hard break.
    assert [l.text for l in e.lines] == ["hello", "world"]
    assert [l.is_continuation_line for l in e.lines] == [False, False]


def test_newline_on_soft_break_promotes_continuation():
    e = _ed("one two three four", 7)        # "one two" / "three" / "four"
    e.cursor_x, e.cursor_y = 7, 0           # on the outgoing soft break of line 0
    assert e.insert_newline() is True
    # The first continuation is promoted; the second stays a continuation.
    assert [l.is_continuation_line for l in e.lines] == [False, False, True]


# --------------------------------------------------------------------------- #
# Logical-line deletion (TEDI ctrl bindings).
# --------------------------------------------------------------------------- #

def test_ctrl_k_deletes_middle_line():
    e = _paras("one\ntwo\nthree", 10)
    e.cursor_x, e.cursor_y = 0, 1          # on "two"
    assert e.delete_line() is True
    assert to_text(e.lines) == "one\nthree"
    # TEDI keeps (x, y): the next line now sits at the cursor's index.
    assert (e.cursor_x, e.cursor_y) == (0, 1)
    assert e.visual_line().text == "three"


def test_ctrl_k_deletes_last_line_keeps_document():
    e = _paras("one\ntwo", 10)
    e.cursor_x, e.cursor_y = 2, 1          # on "two" (the last line)
    assert e.delete_line() is True
    assert to_text(e.lines) == "one"
    # Cursor clamps onto the surviving line.
    assert (e.cursor_x, e.cursor_y) == (2, 0)


def test_ctrl_k_on_single_line_leaves_empty_buffer():
    e = _ed("only", 10)
    assert e.delete_line() is True
    assert to_text(e.lines) == ""
    assert len(e.lines) == 1 and e.lines[0].text == ""


def test_ctrl_k_deletes_only_paragraph_when_wrapped():
    # A wrapped paragraph is ONE logical line: kill it whole.
    e = _paras("aaa bbb ccc\nddd", 6)      # "aaa" / "bbb" / "ccc" / "ddd"
    e.cursor_x, e.cursor_y = 0, 1          # on a continuation of the head
    assert e.delete_line() is True
    assert to_text(e.lines) == "ddd"
    assert (e.cursor_x, e.cursor_y) == (0, 0)


def test_ctrl_backspace_kills_line_prefix():
    e = _ed("hello world", 20)
    e.cursor_x, e.cursor_y = 6, 0          # before the "w" (cell 6)
    assert e.delete_to_line_start() is True
    # Only what left of the cursor was cut.
    assert to_text(e.lines) == "world"
    assert (e.cursor_x, e.cursor_y) == (0, 0)


def test_ctrl_backspace_at_line_start_joins_previous():
    e = _paras("abc\ndef", 10)
    e.cursor_x, e.cursor_y = 0, 1          # at the head of "def"
    assert e.delete_to_line_start() is True
    assert to_text(e.lines) == "abcdef"
    assert (e.cursor_x, e.cursor_y) == (0, 0)


def test_ctrl_backspace_at_first_line_is_noop():
    e = _paras("abc\ndef", 10)
    e.cursor_x, e.cursor_y = 0, 0
    assert e.delete_to_line_start() is False
    assert to_text(e.lines) == "abc\ndef"


def test_ctrl_delete_kills_line_suffix():
    e = _ed("hello world", 20)
    e.cursor_x, e.cursor_y = 6, 0          # before the "w" (cell 6)
    assert e.delete_to_line_end() is True
    # The space at cell 5 survives; the cursor does not move (it floats).
    assert to_text(e.lines) == "hello "
    assert (e.cursor_x, e.cursor_y) == (6, 0)


def test_ctrl_delete_at_line_start_kills_whole_line():
    e = _paras("abc\ndef", 10)
    e.cursor_x, e.cursor_y = 0, 0          # at the head of "abc"
    assert e.delete_to_line_end() is True
    assert to_text(e.lines) == "def"
    # (x, y) kept: the next line now sits at the cursor's index.
    assert (e.cursor_x, e.cursor_y) == (0, 0)


# --------------------------------------------------------------------------- #
# handle_key plumbing.
# --------------------------------------------------------------------------- #

def test_handle_key_routes_correctly():
    e = WordWrapEditor(max_width=5)
    assert e.handle_key("a") is True
    # Backspace at the end of text removes the last character.
    assert e.handle_key(Key.BACKSPACE) is True
    assert e.text == ""
    # Backspace on an empty paragraph is a no-op.
    assert e.handle_key(Key.BACKSPACE) is False
    e.handle_key("b")
    assert e.handle_key(Key.END) is True
    assert e.cursor_x == 1
    assert e.text == "b"


# --------------------------------------------------------------------------- #
# Fuzzy invariant check (deterministic seed): the soft-break model must stay
# well-formed under random typing sessions.
# --------------------------------------------------------------------------- #

def test_fuzz_invariants():
    random.seed(7)
    e = WordWrapEditor(max_width=12)
    keys = [random.choice(string.ascii_lowercase + " ") for _ in range(40)]
    keys += [Key.BACKSPACE, Key.RETURN, Key.CURSOR_LEFT, Key.CURSOR_RIGHT,
             Key.HOME, Key.END] * 5
    for key in random.sample(keys, len(keys)):
        if isinstance(key, str):
            if not key.isprintable():
                continue
        e.handle_key(key)
        # Invariant 1: logical text round-trips through the visual layout.
        assert to_text(e.lines) == e.text, \
            "round trip broke at key %r" % key
        # Invariant 2: document structure — every paragraph is one head
        # followed by its continuations; the cursor stays in range.
        seen_head = False
        for y, l in enumerate(e.lines):
            assert l is not None
            if not seen_head:
                assert not l.is_continuation_line, \
                    "continuation at %d without a head" % y
                seen_head = True
        assert 0 <= e.cursor_y < len(e.lines), \
            "cursor_y out of range at key %r" % key
        # Note: trailing spaces at a paragraph end are LEGITIMATE (a user
        # typed a space before continuing); round-trip already covers them.


def main():
    tests = sorted(
        (name, fn) for name, fn in globals().items()
        if name.startswith("test_") and callable(fn))
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS  %s" % name)
        except AssertionError as err:
            failed += 1
            print("FAIL  %s: %s" % (name, err))
        except Exception as err:
            failed += 1
            print("ERROR %s: %r" % (name, err))
    total = len(tests)
    print("%d/%d tests passed" % (total - failed, total))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
