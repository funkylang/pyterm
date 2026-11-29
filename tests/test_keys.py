#!/usr/bin/env python3
"""Key parser tests: raw input bytes → symbolic keys.

Verifies KeyScanner against known sequences including fragmented delivery.
Run:  python3 tests/test_keys.py
"""

import sys
sys.path.insert(0, ".")   # repo/ on path without installation

from pyterm.keys import Key, KeyScanner


def check(name, got, want):
    ok = got == want
    print(f"{'ok ' if ok else 'FAIL'} {name}: {got!r} (want {want!r})")
    return ok


def main():
    results = []

    # ── Basic characters ──────────────────────────────────────────────
    s = KeyScanner()
    results.append(check("printable passthrough", s.feed("abc"), ["a", "b", "c"]))

    s = KeyScanner()
    results.append(check("RETURN (CR)", s.feed("\r"), [Key.RETURN]))

    s = KeyScanner()
    results.append(check("BACKSPACE (DEL default)", s.feed("\x7f"), [Key.BACKSPACE]))

    # With backspace_char=0x7f, a 0x08 is CTRL_BACKSPACE... no: Funky maps
    # 0x08 via ctrl_key(8) = CTRL_BACKSPACE in the list. Verify both.
    s = KeyScanner()
    results.append(check("CTRL_BACKSPACE (0x08)", s.feed("\x08"), [Key.CTRL_BACKSPACE]))

    # Alternative backspace mapping: some terminals send 0x08 for backspace.
    s = KeyScanner(backspace_character="\x08")
    results.append(check("BACKSPACE (BS configured)", s.feed("\x08"), [Key.BACKSPACE]))

    # ── Control characters ────────────────────────────────────────────
    s = KeyScanner()
    results.append(check("CTRL_C", s.feed("\x03"), [Key.CTRL_C]))

    s = KeyScanner()
    results.append(check("TABULATOR", s.feed("\t"), [Key.TABULATOR]))

    # ── CSI sequences (arrow keys, F-keys, ...) ───────────────────────
    for seq, want_key in [
        ("\x1b[A", Key.CURSOR_UP),
        ("\x1b[B", Key.CURSOR_DOWN),
        ("\x1b[C", Key.CURSOR_RIGHT),
        ("\x1b[D", Key.CURSOR_LEFT),
        ("\x1b[H", Key.HOME),
        ("\x1b[F", Key.END),
        ("\x1b[5~", Key.PAGE_UP),
        ("\x1b[6~", Key.PAGE_DOWN),
        ("\x1b[3~", Key.DELETE),
        ("\x1b[Z", Key.SHIFT_TABULATOR),
    ]:
        s = KeyScanner()
        results.append(check(f"CSI {want_key}", s.feed(seq), [want_key]))

    # Screen utility variant.
    s = KeyScanner()
    results.append(check("CSI END (screen 4~)", s.feed("\x1b[4~"), [Key.END]))

    # Modified keys.
    for seq, want_key in [
        ("\x1b[1;5A", Key.CTRL_CURSOR_UP),
        ("\x1b[1;2A", Key.SHIFT_CURSOR_UP),
        ("\x1b[1;3A", Key.ALT_CURSOR_UP),
        ("\x1b[15~", Key.F5),
        ("\x1b[17~", Key.F6),
    ]:
        s = KeyScanner()
        results.append(check(f"CSI {want_key}", s.feed(seq), [want_key]))

    # ── Application-mode arrows and F-keys (ESC O ...) ────────────────
    for seq, want_key in [
        ("\x1bOA", Key.CURSOR_UP),
        ("\x1bOB", Key.CURSOR_DOWN),
        ("\x1bOC", Key.CURSOR_RIGHT),
        ("\x1bOD", Key.CURSOR_LEFT),
        ("\x1bOH", Key.HOME),
        ("\x1bOF", Key.END),
        ("\x1bOP", Key.F1),
        ("\x1bOS", Key.F4),
    ]:
        s = KeyScanner()
        results.append(check(f"ESC-O {want_key}", s.feed(seq), [want_key]))

    # ── Alt combinations (ESC + char) ─────────────────────────────────
    for seq, want_key in [
        ("\x1ba", Key.ALT_A),
        ("\x1bz", Key.ALT_Z),
        ("\x1b ", Key.ALT_SPACE),
        ("\x1b\r", Key.ALT_RETURN),
    ]:
        s = KeyScanner()
        results.append(check(f"ALT {want_key}", s.feed(seq), [want_key]))

    # ── Fragmented delivery (split across reads) ──────────────────────
    for seq, want_key in [
        ("\x1b[A", Key.CURSOR_UP),        # split after ESC, after '[', mid-params
        ("\x1b[1;5A", Key.CTRL_CURSOR_UP),
        ("\x1bOA", Key.CURSOR_UP),
    ]:
        keys = []
        for i in range(1, len(seq)):  # every possible split point
            s = KeyScanner()
            got = s.feed(seq[:i]) + s.feed(seq[i:])
            ok = got == [want_key]
            results.append(ok)
            if not ok:
                print(f"FAIL fragmented {want_key} at {i}: {got!r}")
                break

    # ── Mixed input stream ────────────────────────────────────────────
    s = KeyScanner()
    got = s.feed("hi\x1b[A\x7f\r")
    results.append(check(
        "mixed stream", got,
        ["h", "i", Key.CURSOR_UP, Key.BACKSPACE, Key.RETURN]))

    # ── Unknown CSI sequences are dropped ─────────────────────────────
    s = KeyScanner()
    results.append(check("unknown CSI dropped", s.feed("\x1b[99X"), []))

    # ── Window size report ────────────────────────────────────────────
    s = KeyScanner()
    got = s.feed("\x1b[8;24;80t")
    results.append(check("window size", got, [(Key.NEW_WINDOW_SIZE, 80, 24)]))

    # ── Bytes input type ──────────────────────────────────────────────
    s = KeyScanner()
    results.append(check("bytes input", s.feed(b"ab\r"), ["a", "b", Key.RETURN]))

    passed, failed = results.count(True), results.count(False)
    print(f"\n{passed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
