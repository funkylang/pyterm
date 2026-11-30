#!/usr/bin/env python3
"""Visual test: multi-line EditWindow on a real TTY.

Run:  python3 tests/test_edit_window_live.py
Type text; use arrows/Home/End/Backspace/Delete/Ctrl-D. Ctrl-D or Escape quits.
Expect:
  - an editor band anchored just above the status bar,
  - it grows upward from one row as you add lines (capped at half the screen),
  - word-wrap on long lines (breaks at spaces; hard-cut for long words),
  - a visible cursor you can move in all directions,
  - no flicker: unchanged rows are not redrawn.

Layout (fixed rows):
  1                  title
  height-<n>..height-1  editor band (variable, bottom-anchored)
  height             status bar
"""

import os
import select
import sys

sys.path.insert(0, ".")   # repo/ on path without installation

from pyterm import Terminal, EditWindow
from pyterm.keys import KeyScanner, Key
from pyterm.colors import GREY, CYAN_LIGHT


def main():
    if not sys.stdin.isatty():
        print("needs a real terminal (TTY) on stdin", file=sys.stderr)
        return 1

    term = Terminal()
    w, h = term.width, term.height

    # Editor band: anchored at row height-1, may grow up to half the screen.
    max_height = max(3, h // 2 - 1)
    ewin = EditWindow(term, bottom=h - 1, max_height=max_height)
    scanner = KeyScanner()

    # Static chrome.
    term.clear_screen()
    term.set_draw_colour((200, 200, 220))
    term.put(f"edit_window test ({w}x{h})", 1, 1)
    term.reset_colours()

    def draw_status(text):
        term.put("", 1, h)
        term.clear_line()
        term.set_draw_colour(GREY)
        term.put(text.ljust(w), 1, h)
        term.reset_colours()

    term.enter()            # raw mode + saved cursor position
    ewin.render()
    ewin.focus()
    draw_status("ready — Ctrl-D / Esc to quit")

    try:
        while True:
            ready, _, _ = select.select([0], [], [], 0.2)
            if not ready:
                continue
            keys = scanner.feed(os.read(0, 1024))
            changed = False
            quit_now = False
            for key in keys:
                if key in (Key.CTRL_D, Key.ESCAPE):
                    quit_now = True
                    break
                # EditWindow only consumes editing keys; everything else falls
                # through here so the caller can act on it (e.g. RETURN).
                changed = ewin.handle_key(key) or changed
            if quit_now:
                break
            if changed:
                ewin.render()
    except KeyboardInterrupt:
        pass
    finally:
        ewin.blur()
        term.exit()


if __name__ == "__main__":
    sys.exit(main())
