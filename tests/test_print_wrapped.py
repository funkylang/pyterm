#!/usr/bin/env python3
"""Tests for char_width/display_width and Terminal.print_wrapped streaming."""

import io
import sys
import os
from pathlib import Path

# Import from local repo
sys.path.insert(0, str(Path(__file__).parent.parent))

from pyterm.terminal import Terminal, char_width, display_width


class TestBuffer(io.StringIO):
    """A write-only string buffer that captures all output."""
    def isatty(self):
        return False


def make_terminal(width=80, height=24):
    """Create a Terminal with controlled size and a capture buffer."""
    buf = TestBuffer()
    t = Terminal(stream=buf)
    # Override the size query to control width/height in tests
    t._width = width
    t._height = height
    return t, buf


def strip_escapes(text):
    """Remove ANSI escape sequences for readability assertions."""
    import re
    return re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][0-9A-B]|\x1b[=>]', '', text)


def test_char_width_basic():
    """ASCII chars are width 1."""
    for ch in "abcXYZ 019!@#":
        assert char_width(ch) == 1, f"Expected {ch!r} to have width 1, got {char_width(ch)}"


def test_char_width_cjk():
    """CJK characters are width 2."""
    for ch in "日本語한국어中文":
        w = char_width(ch)
        assert w == 2, f"Expected CJK char {ch!r} to have width 2, got {w}"


def test_char_width_zero_width():
    """Combining marks and zero-width joiners are width 0."""
    # Combining acute accent
    assert char_width('\u0301') == 0
    # Zero-width space
    assert char_width('\u200b') == 0
    # Zero-width joiner
    assert char_width('\u200d') == 0


def test_display_width():
    """display_width sums char widths correctly."""
    assert display_width("hello") == 5
    assert display_width("日本語") == 6  # three CJK chars, each width 2
    assert display_width("hi! 🌍") >= 4  # emoji treated as width 1


def test_print_wrapped_short_text():
    """Very short text doesn't emit immediately (no whitespace or newline yet)."""
    t, buf = make_terminal()
    
    # Single word without whitespace - should not emit
    result = t.print_wrapped("hello")
    assert result == "", f"Expected no emission for first word, got {result!r}"
    pending = t.pending_wrapped()
    assert pending == "hello", f"Expected 'hello' in buffer, got {pending!r}"
    
    # Add space and another word - should emit up to the last whitespace
    result2 = t.print_wrapped(" world")
    assert result2 == "hello ", f"Expected 'hello ' emitted, got {result2!r}"
    
    pending2 = t.pending_wrapped()
    assert pending2 == "world", f"Expected 'world' still pending, got {pending2!r}"


def test_print_wrapped_with_finish():
    """finish_wrapped flushes remaining content."""
    t, buf = make_terminal()
    
    t.print_wrapped("hello ")
    t.print_wrapped("world")
    
    # Check pending before finish
    assert t.pending_wrapped() == "world"
    
    # Finish should return the pending content with a newline
    result = t.finish_wrapped()
    assert result is not None
    assert result.endswith("\n")
    assert "world" in result
    
    # Buffer should be cleared after finish
    assert t.pending_wrapped() == ""


def test_print_wrapped_multiple_lines():
    """Handles multiple lines correctly."""
    t, buf = make_terminal()
    
    # First line with whitespace - gets emitted immediately
    result1 = t.print_wrapped("Hello, ")
    assert "Hello," in result1
    
    # Second chunk without trailing space - should be held pending
    result2 = t.print_wrapped("world!")  # No trailing space!
    pending_before_newline = t.pending_wrapped()
    assert "world!" in pending_before_newline
    
    # Add newline + more text - the newline causes emission of previous content
    result3 = t.print_wrapped("\nSecond")
    # result should include the first line ending with \n
    assert "\n" in result3
    
    # Second line content is still pending (no trailing whitespace yet)
    pending2 = t.pending_wrapped()
    assert "Second" in pending2


def test_print_wrapped_wide_chars():
    """Properly measures CJK width for word boundaries."""
    t, buf = make_terminal(width=10)  # narrow terminal
    
    # Test that we correctly track wide character widths
    result = t.print_wrapped("日本")
    
    # "日本" is 4 cells wide (2 each), doesn't have whitespace/newline
    # so it should be held back until finish
    assert result == "", f"Expected no emission for CJK without space, got {result!r}"
    
    pending = t.pending_wrapped()
    assert "日本" in pending


def test_write_text_wide_chars():
    """_write_text correctly tracks position with wide characters."""
    t, buf = make_terminal(width=10, height=5)
    
    # Start at col 1, write a wide char (2 cells)
    t.print("日")
    
    # After writing one wide char (2 cells), cursor should be at col 3
    assert t.col == 3, f"Expected col 3 after wide char, got {t.col}"
    
    # Write another character - should advance by 1 cell
    t.print("a")
    assert t.col == 4, f"Expected col 4, got {t.col}"


def test_write_text_at_edge():
    """Tests edge case for wide char at right margin."""
    t, buf = make_terminal(width=5, height=10)
    
    # Move to col 4 (position W-1 in 1-based indexing)
    # Write a wide char - should wrap to next line
    # Set up position artificially
    t.row = 2
    t.col = 4
    
    # Write a wide char that needs 2 cells at edge
    output_before = buf.getvalue()
    t.print("日")
    output_after = buf.getvalue()
    
    # The wide char was written and we moved to col 3 of next row (if possible)
    # OR it set pending_wrap (if at bottom margin)
    assert "日" in output_after


def test_streaming_simulation():
    """Simulate streaming tokens and verify output behavior."""
    t, buf = make_terminal(width=80)
    
    # Simulate streaming "Hello world from pyterm!"
    chunks = ["Hello", " ", "world", " ", "from", " ", "pyterm!"]
    
    for chunk in chunks:
        t.print_wrapped(chunk)
    
    # Finish the stream (writes the flush to the stream itself)
    t.finish_wrapped()
    
    # The stream must contain all content, exactly once
    content = strip_escapes(buf.getvalue()).replace("\n", "")
    assert "Hello" in content
    assert "world" in content
    assert "pyterm!" in content
    assert content.count("Hello") == 1
    assert content.count("world") == 1
    assert content.count("pyterm!") == 1
    
    # Pending should be empty after finish
    assert t.pending_wrapped() == ""


# ----------------------------------------------------------------------
# Regression tests: physical-layout checks via a tiny VT emulator.
# These guard the word-safe streaming contract: content must be preserved
# exactly once, and no word may be split across display lines unless it is
# longer than the terminal itself.
# ----------------------------------------------------------------------

def reconstruct_screen(raw, width, height=40):
    """Emulate cursor movement/autowrap to rebuild visible screen lines."""
    import re as _re
    rows = [[] for _ in range(height)]
    r, c = 1, 1
    i = 0
    pending_wrap = False
    while i < len(raw):
        ch = raw[i]
        if ch == "\x1b":
            m = _re.match(r'\x1b\[([0-9;?]*)([a-zA-Z])', raw[i:])
            if m:
                params, cmd = m.group(1), m.group(2)
                i += m.end()
                if cmd == "H" and params:
                    rr, cc = (int(x) for x in params.split(";"))
                    r, c = rr, cc
                    pending_wrap = False
                elif cmd == "J":
                    rows = [[] for _ in range(height)]
                elif cmd == "K":
                    rows[r-1] = rows[r-1][:c-1] if c > 1 else []
                continue
        if ch == "\n":
            if pending_wrap:
                pending_wrap = False
            r = min(r + 1, height); c = 1
        elif ch == "\r":
            c = 1
        else:
            w = char_width(ch)
            if pending_wrap:
                pending_wrap = False
                r = min(r + 1, height); c = 1
            if c + w - 1 > width and w > 0:
                r = min(r + 1, height); c = 1
            rows[r-1].append(ch)
            c += w
            if c > width:
                c = width; pending_wrap = True
        i += 1
    return ["".join(row).rstrip() for row in rows]


def screen_content(screen):
    """Concatenated visible characters (leading spaces per line stripped)."""
    return "".join(l.lstrip() for l in screen)


def test_regression_no_stall_word_needs_fresh_line():
    """A word that cannot fit in the line's remainder must move to a fresh
    line instead of stalling or splitting (regression: streaming froze when
    only 5 cells remained and an 11-char word was incoming)."""
    t, buf = make_terminal(width=20)
    t.print("Hello there friend, \nhow is the day ")
    # Cursor is now at col 16: 5 cells left on this line.
    for tok in ["progr", "essin", "g ove", "rall "]:
        t.print_wrapped(tok)
    t.finish_wrapped()
    screen = reconstruct_screen(buf.getvalue(), 20)
    lines = [l for l in screen if l]
    # "progressing" must appear whole on its own line, not split.
    assert any("progressing" in l for l in lines), \
        f"'progressing' split or stalled: {lines}"
    assert "progr\n" not in buf.getvalue() and not any(
        l.endswith("progr") for l in screen if l
    ), f"word split mid-stream: {screen}"
    # Content preserved exactly once.
    assert screen_content(screen).replace(" ", "") == \
        "Hellotherefriend,howisthedayprogressingoverall".replace(" ", "")


def test_regression_finish_does_not_split_word_at_edge():
    """finish_wrapped must not flush text that would split a word at the line
    edge: it moves the run to a fresh line (regression: 'test' held at col 43
    on a width-45 screen was flushed raw, splitting into tes/t)."""
    t, buf = make_terminal(width=45)
    # Fill the line so the cursor lands at col 43 with "jumps  " before it.
    t.print_wrapped("world test. foxxxxxxx python hello jumps  ")
    # Now stream "test" — only 3 cells remain; it cannot complete on this line.
    t.print_wrapped("test")
    assert t.pending_wrapped() == "test"  # correctly held back
    t.finish_wrapped()
    screen = reconstruct_screen(buf.getvalue(), 45)
    assert "jumps  test" not in "".join(screen), \
        f"'test' would split across the edge: {screen}"
    assert any(l.strip() == "test" for l in screen), \
        f"'test' must land whole on its own line: {screen}"


def test_regression_word_ends_exactly_at_edge():
    """A word that fills the line exactly (last char in cell N) plus the
    following space must not leave the next word stranded or duplicated
    (regression: off-by-one in the scan's fit condition — a char in the last
    cell was miscounted as overflowing)."""
    t, buf = make_terminal(width=20)
    t.print_wrapped("abcdefghijklmnopqrst ")  # 20-char run + space
    t.print_wrapped("vwxyz")
    t.finish_wrapped()
    screen = reconstruct_screen(buf.getvalue(), 20)
    content = screen_content(screen).replace(" ", "")
    assert content == "abcdefghijklmnopqrst" + "vwxyz", \
        f"content corrupted: {screen}"
    # 'vwxyz' (5 chars) must not have been split.
    assert any("vwxyz" in l for l in screen), \
        f"'vwxyz' split: {screen}"


def test_regression_interleaved_cup_does_not_desync():
    """Streaming through a real Window (activate()'s CUP+colour between every
    token) must not desync the cursor model from the physical terminal.

    Reproducer of a live bug: with deferred-wrap, a line-filling emission left
    the physical terminal in pending-wrap state; the next token's activate()
    CUP cleared that flag, so the following character overwrote/repositioned
    wrongly — mid-word splits and lost characters on screen.
    """
    buf = TestBuffer()
    t = Terminal(stream=buf)
    t._width, t._height = 35, 24
    win = t.window(1, 22)
    toks = ['consectetur', ' ', 'cillu', 'm ', 'dolo', 'r ', 'voluptat', 'e ',
            'paria', 'tur ', '漢', '字 ', 'x' * 40]
    for tok in toks:
        win.print_wrapped(tok)
    win.finish_wrapped()
    screen = reconstruct_screen(buf.getvalue(), 35)
    joined = "\n".join(screen)
    # Every word must survive whole — no mid-word splits.
    for w_ in ("consectetur", "cillum", "dolor", "voluptate", "pariatur"):
        assert w_ in joined, f"'{w_}' split/lost: {screen}"
    got = "".join(l.strip() for l in screen).replace(" ", "")
    want = ("consecteturcillumdolorvoluptatepariatur漢字" + "x" * 40)
    assert got == want, f"content corrupted: {screen}"


def test_fuzz_window_streaming_random():
    """Randomized fuzz: stream random token chunks (mixed ASCII/CJK, with
    oversized runs that force fills/autowrap) through a real Window so
    activate()'s CUP+colour writes interleave exactly as in live streaming.
    Assert via the VT emulator that content is preserved exactly once and no
    word is split across display lines."""
    import random as _random

    rng = _random.Random(42)
    vocab = ["lorem", "ipsum", "dolor", "sit", "amet", "consectetur",
             "adipiscing", "elit", "sed", "tempor", "incididunt", "labore",
             "voluptate", "cillum", "fugiat", "nulla", "pariatur"]
    cjk = ["漢字", "テスト", "世界"]

    for trial in range(40):
        width = rng.choice([35, 47, 60, 80])
        words = []
        buf = TestBuffer()
        t = Terminal(stream=buf)
        t._width, t._height = width, 24
        win = t.window(1, 22)

        # Build a token stream with deliberate awkward boundaries: whole words,
        # random mid-word cuts (as SSE deltas arrive), plus one oversized run.
        toks = []
        for _ in range(rng.randrange(5, 9)):
            w_ = rng.choice(vocab + cjk)
            words.append(w_)
            seg = w_ + " "
            cut = rng.randrange(1, len(seg))
            toks.append(seg[:cut])
            if cut < len(seg):
                toks.append(seg[cut:])
        toks.append("x" * (width + 5))  # forces the autowrap path

        for tok in toks:
            win.print_wrapped(tok)
        win.finish_wrapped()

        screen = reconstruct_screen(buf.getvalue(), width, height=24)
        got = "".join(l.strip() for l in screen).replace(" ", "")
        want = "".join(words + ["x" * (width + 5)]).replace(" ", "")
        assert got == want, (
            f"trial {trial} w={width}: content mismatch\n"
            f"want {len(want)} chars, got {len(got)}\n"
            f"screen: {screen}"
        )
        # Word integrity: every word was written contiguously in the stream and
        # wrapping only cuts at whitespace, so each must appear whole.
        joined = "\n".join(screen)
        for w_ in words:
            assert w_ in joined, \
                f"trial {trial}: '{w_}' split across lines:\n{screen}"



def main():
    tests = [
        test_char_width_basic,
        test_char_width_cjk,
        test_char_width_zero_width,
        test_display_width,
        test_print_wrapped_short_text,
        test_print_wrapped_with_finish,
        test_print_wrapped_multiple_lines,
        test_print_wrapped_wide_chars,
        test_write_text_wide_chars,
        test_write_text_at_edge,
        test_streaming_simulation,
        test_regression_no_stall_word_needs_fresh_line,
        test_regression_finish_does_not_split_word_at_edge,
        test_regression_word_ends_exactly_at_edge,
        test_regression_interleaved_cup_does_not_desync,
        test_fuzz_window_streaming_random,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            print(f"✓ {test.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"✗ {test.__name__}: {e}")
            failed += 1
        except Exception as e:
            import traceback
            print(f"✗ {test.__name__} (uncaught):")
            traceback.print_exc()
            failed += 1
    
    print(f"\n{'='*40}\n{passed}/{passed+failed} tests passed")
    
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
