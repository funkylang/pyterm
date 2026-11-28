#!/usr/bin/env python3
"""Visual test: window print/println with scroll confined to the band.

Run in konsole or gnome-terminal:  python3 tests/test_window_scroll.py
Expect:
  - title and footer lines OUTSIDE the band never move,
  - only lines 4..12 scroll as new lines appear,
  - the cursor blinks at the start (shown) and vanishes afterwards.
"""

import sys, time
sys.path.insert(0, ".")   # repo/ on path without installation

from pyterm import Terminal, BLUE, GREEN_LIGHT, GREY

def main():
    term = Terminal()
    print(f"# {term.width}x{term.height}")

    win = term.window(4, 12)          # band: rows 4..12
    win.draw_colour  = GREEN_LIGHT
    win.clear_colour = (30, 30, 40)

    term.put(f"window 4..12 scrolling test ({term.width}x{term.height})", 1, 2)
    term.set_draw_colour(BLUE)
    term.put("lines above and below must NOT move", 1, term.height - 1)

    for i in range(1, 30):
        win.println(f"line {i:02d}")
        time.sleep(0.4)

    # park cursor where we are; show it briefly so the window ends visibly
    time.sleep(1.0)
    term.show_cursor()

if __name__ == "__main__":
    main()
