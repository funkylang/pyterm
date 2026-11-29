#!/usr/bin/env python3
"""Visual test: single-line Editor with KeyScanner on a real TTY.

Run:  python3 tests/test_editor.py
Type text, use BACKSPACE and RETURN; Ctrl-D to quit.
Expect:
  - prompt line at the bottom with visible blinking cursor,
  - typed characters appear immediately (no Enter needed),
  - BACKSPACE removes characters,
  - RETURN echoes a confirmation above and resets the line.

Layout (fixed rows):
  1        title
  3..5     last three submissions (history)
  height   editor input line
"""

import os
import select
import sys

sys.path.insert(0, ".")   # repo/ on path without installation

from pyterm import Terminal
from pyterm.editor import Editor
from pyterm.keys import KeyScanner, Key

HISTORY_TOP = 3          # first history row
HISTORY_ROWS = 3         # how many submissions are shown


def main():
    if not sys.stdin.isatty():
        print("needs a real terminal (TTY) on stdin", file=sys.stderr)
        return 1

    term = Terminal()
    editor = Editor(term, top_row=term.height, prompt="❯ ")
    scanner = KeyScanner()
    history = []

    # Static parts of the screen.
    term.clear_screen()
    term.set_draw_colour((200, 200, 220))
    term.put(f"editor test ({term.width}x{term.height})", 1, 1)
    term.reset_colours()

    term.enter()          # raw mode + saved cursor position
    editor.render()
    editor.focus()

    def draw_history():
        for r in range(HISTORY_TOP, HISTORY_TOP + HISTORY_ROWS):
            term.put("", 1, r)
            term.clear_line()
        visible = history[-HISTORY_ROWS:]
        offset = len(history) - len(visible)   # sequence numbers stay correct
        for i, text in enumerate(visible):
            row = HISTORY_TOP + HISTORY_ROWS - len(visible) + i  # bottom-aligned
            term.set_draw_colour((140, 180, 255))
            term.put(f"{offset + i + 1:3d} | {text}", 1, row)
            term.reset_colours()

    try:
        while True:
            # Multiplex stdin only — superhermes will add sockets here.
            ready, _, _ = select.select([0], [], [], 0.2)
            if not ready:
                continue

            keys = scanner.feed(os.read(0, 1024))
            changed = False
            quit_now = False
            for key in keys:
                if key == Key.CTRL_D or key == Key.ESCAPE:
                    quit_now = True
                    break
                c, s = editor.handle_key(key)
                changed = changed or c
                if s and editor.submitted_text:
                    history.append(editor.submitted_text)
                    draw_history()

            if quit_now:
                break
            if changed:
                editor.render()
    except KeyboardInterrupt:
        pass
    finally:
        editor.blur()
        term.exit()       # restore termios + cursor position


if __name__ == "__main__":
    sys.exit(main())
