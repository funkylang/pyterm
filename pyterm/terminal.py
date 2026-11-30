"""The Terminal class: owns an output stream and the device state model.

Targets modern terminals (konsole, gnome-terminal family): truecolour, full
VT escape support, UTF-8. No degradation for older terminals is designed in.

The library tracks its own cursor position and scroll region in software so
that absolute placement and window switching stay correct without querying
the device.

Cursor visibility: hidden by default (programmatic rendering mode); show it
for user input with show_cursor().
"""

import atexit
import os
import sys
import termios
import threading
import unicodedata


# ANSI escape fragments.
ESC = "\x1b["


def char_width(ch):
    """Terminal cell width of a single character.

    Ported from the Hermes repo's VT test emulator (tests/e2e/core/terminal/_vt.py)
    so both codebases measure glyphs identically.

    - 0: combining marks and zero-width joiners/variation selectors — they attach
      to or modify a preceding glyph, occupying no cell of their own.
    - 2: East-Asian Wide (W) and Fullwidth (F) characters: CJK, wide forms of
      punctuation/digits, etc.
    - 1: everything else (ASCII, emoji in modern terminals, …).
    """
    if unicodedata.combining(ch) or ch in "\u200b\u200c\u200d\ufe0e\ufe0f":
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def display_width(text):
    """Total terminal cells needed to render text (0 for empty)."""
    return sum(char_width(ch) for ch in text)


class Terminal:

    def __init__(self, stream=None):
        self.stream = sys.stdout if stream is None else stream
        self._width, self._height = _query_size(self.stream)

        # Device state model (kept in sync with every write we emit).
        self.row = 1          # current cursor row   (1-based)
        self.col = 1          # current cursor column (1-based)
        self._pending_wrap = False   # char written in last col; wrap on next advance
        self.scroll_top = 1   # current scroll region top    (1-based, inclusive)
        self.scroll_bottom = self.height
        self.active_window = None
        self._windows = []
        # Reentrant lock guarding all stream writes and the state model.
        # RLock so a public primitive is safe on its own AND compound
        # operations (Window.print = activate + write) can hold it across
        # calls without deadlocking — those stay one critical section.
        self.lock = threading.RLock()

        # Rendering mode on a real tty: cursor hidden, autowrap on.
        # Autowrap is a precondition of our position model (characters written
        # at the last column wrap, they must not be dropped).
        self._owns_device_state = False
        # Application-mode state (set by enter()).
        self._app_mode = False
        self._original_termios = None
        # Whether exit() restores the pre-enter() cursor position (ESC u).
        # Disable for apps that deliberately leave content on screen and want
        # the shell prompt to continue after it.
        self.restore_cursor = True

        # Streaming wrap state: characters appended via print_wrapped that
        # have not been emitted yet (held back because no whitespace has
        # been seen after the last newline). The offset into _wrapping_buf
        # tells us how far we've already emitted; print_wrapped prints only
        # new characters from that offset forward, up to the latest newline.
        self._wrapping_buf = ""
        self._wrapping_offset = 0
        if self._is_tty():
            self.write_raw(ESC + "?25l" + ESC + "?7h")
            self._owns_device_state = True
            atexit.register(self.restore_terminal_state)

    # ------------------------------------------------------------------ #
    # Geometry.
    # ------------------------------------------------------------------ #

    @property
    def width(self):
        return self._width

    @property
    def height(self):
        return self._height

    def _is_tty(self):
        try:
            return self.stream.isatty()
        except Exception:
            return False

    def resize(self):
        """Re-query the terminal size (call on SIGWINCH)."""
        self._width, self._height = _query_size(self.stream)
        if self.scroll_bottom == 0 or self.scroll_bottom > self.height:
            self.reset_scroll_region()

    # ------------------------------------------------------------------ #
    # Raw writing and the position model.
    # ------------------------------------------------------------------ #

    def write_raw(self, text):
        """Write bytes to the stream without touching the state model."""
        self.stream.write(text)
        self.stream.flush()

    def print(self, text):
        """Print text at the current position; no trailing newline."""
        with self.lock:
            self._write_text(text)

    def println(self, text=""):
        """Print text at the current position followed by a newline."""
        with self.lock:
            if text:
                self._write_text(text)
            self._newline()

    # ------------------------------------------------------------------ #
    # Streaming word-safe output.
    #
    # For incremental content (e.g. model streams), print_wrapped buffers
    # pieces and emits them as soon as each line is complete: text up to the
    # last safe cut point is written immediately; anything beyond it is held
    # until a newline or finish_wrapped(). Long unbroken words still wrap
    # normally via the terminal's autowrap. Width-aware: full-width glyphs
    # (CJK) are accounted for when measuring how much fits on a line.
    #
    # The scan mirrors the physical device model of _write_text exactly: a
    # char occupies cells col..col+w-1, so it fits only when col+w-1 <=
    # width; a char ending in the last cell puts the next one on a fresh
    # line. Word-safety invariant: emitting text triggers physical autowrap
    # right after every cell-filling character — including at the end of an
    # emission, where the cursor lingers pending-wrap until the next write.
    # Each such wrap point must land on a word boundary of the stream (a
    # whitespace or newline), or words would split across display lines.
    # ------------------------------------------------------------------ #

    def _scan_wrapped(self, col_start, pending_start):
        """Furthest position in the held buffer we may safely emit up to.

        A cut after a whitespace/newline is safe when every physical wrap it
        causes lands on a word boundary of the stream. Returns the exclusive
        end index (or _wrapping_offset when nothing is safe yet).
        """
        emit_end = self._wrapping_offset
        # Once True, no further cut is accepted: a physical wrap has been left
        # mid-word, so emitting beyond the cuts already seen would split a
        # word across display lines. Cuts found before the freeze are always
        # safe (positions only move forward).
        frozen = False
        pos = self._wrapping_offset
        col = col_start
        pending = pending_start
        # A pending carried in from device state means the previous emission
        # already ended at the line edge: that wrap belongs to already-emitted
        # text, not to anything we cut here.
        inherited_crossing = pending
        while pos < len(self._wrapping_buf):
            ch = self._wrapping_buf[pos]
            w = char_width(ch)
            if pending:
                # About to cross into the next visual line. A crossing caused
                # by THIS buffer's own text splits a word unless the stream
                # has a boundary at this character; then freeze all further
                # cuts. Inherited crossings are fine.
                col = 1
                pending = False
                if not inherited_crossing and not (ch.isspace() or ch == "\n"):
                    frozen = True
                inherited_crossing = False
            if ch == "\n":
                # Explicit newline: complete word-safe line (only if no
                # mid-word wrap was left open before it).
                if not frozen:
                    emit_end = pos + 1
                col = 1  # next character starts at line beginning
            elif w > 0 and col + w - 1 > self.width:
                if not frozen and ch.isspace():
                    # A word-boundary space that does not fit on this visual
                    # line is still a valid cut: physically it lands in the
                    # first cell of the next line (a leading space — exactly
                    # what raw autowrap would also show), keeping breaks at
                    # word boundaries.
                    emit_end = pos + 1
                else:
                    # Non-space char past the edge, or past a frozen wrap:
                    # from here on, emission would split words.
                    frozen = True
                break  # hold everything from here on
            else:
                col += w
                if col - 1 >= self.width and w > 0:
                    pending = True  # filled the last cell; next below
                if not frozen and (ch.isspace() or ch == "\n" \
                        or pos + 1 < len(self._wrapping_buf) \
                        and self._wrapping_buf[pos + 1].isspace()):
                    # Word boundary at or right after this character: safe to
                    # emit up to here (any wrap it causes lands on a boundary —
                    # even if this char filled the last cell, the next stream
                    # char is a new word).
                    emit_end = pos + 1
            pos += 1
        return emit_end

    def _first_splitting_run(self, col_start, pending_start):
        """Locate the first run that physically wraps mid-word.

        A non-space run splits across display lines exactly when a physical
        wrap occurs in the middle of it (i.e., before its next whitespace).
        Returns (start_index, full_width) of the first such run, or None when
        nothing splits.
        """
        col = col_start
        pending = pending_start
        run_start = None
        pos = self._wrapping_offset
        while pos < len(self._wrapping_buf):
            ch = self._wrapping_buf[pos]
            w = char_width(ch)
            if pending:
                # A wrap happens right before this character. Mid-run, the
                # current run is split; measure its full width and report.
                if run_start is not None:
                    return run_start, self._run_width_from(run_start)
                col = 1
                pending = False
                run_start = None
            if ch == "\n":
                col = 1
                run_start = None
            elif w > 0 and col + w - 1 > self.width:
                # Cannot even start on its visual line (defensive; the tracking
                # above normally routes this case through pending first).
                return pos, w
            else:
                if not ch.isspace() and ch != "\n":
                    if run_start is None:
                        run_start = pos
                else:
                    run_start = None
                col += w
                if col - 1 >= self.width and w > 0:
                    pending = True
            pos += 1
        return None

    def _run_width_from(self, index):
        """Display width of the non-space run starting at `index`."""
        total = 0
        for ch in self._wrapping_buf[index:]:
            if ch.isspace() or ch == "\n":
                break
            total += char_width(ch)
        return total

    def print_wrapped(self, text):
        """Append streaming text and emit complete lines up to the last whitespace."""
        if not text:
            return ""
        with self.lock:
            self._wrapping_buf += text

            col_start = self.col if not self._pending_wrap else 1
            emit_end = self._scan_wrapped(col_start, self._pending_wrap)

            if emit_end <= self._wrapping_offset:
                # Nothing word-safe to show yet. The held run is complete only
                # up to its next whitespace (later tokens may extend it), so
                # judge by that segment.
                seg = self._wrapping_buf[self._wrapping_offset:]
                i = 0
                while i < len(seg) and not seg[i].isspace():
                    i += 1
                head_w = display_width(seg[:i])
                remaining = self.width - col_start + 1 if col_start >= 1 else self.width
                if head_w > remaining:
                    # The first word cannot be placed on this visual line
                    # without splitting, so it must not wait there.
                    if head_w <= self.width:
                        # It fits on a fresh line: force a newline and re-scan
                        # from col 1. A run that then fills the whole new line
                        # still leaves no split (it just waits, pending-wrap).
                        self._write_text("\n")
                        emit_end = self._scan_wrapped(1, False)
                    else:
                        # Longer than the full width: hand it to the terminal's
                        # autowrap (splits mid-word) instead of stalling until
                        # a whitespace that may never arrive.
                        emit_end = len(self._wrapping_buf)

            if emit_end <= self._wrapping_offset:
                return ""  # nothing word-safe to show yet

            chunk = self._wrapping_buf[self._wrapping_offset:emit_end]
            self._write_text(chunk)
            self._wrapping_offset = emit_end

            # Drop the emitted prefix; keep only what is still pending.
            if self._wrapping_offset == len(self._wrapping_buf):
                self._wrapping_buf = ""
                self._wrapping_offset = 0
            elif self._wrapping_offset > 0:
                self._wrapping_buf = self._wrapping_buf[self._wrapping_offset:]
                self._wrapping_offset = 0

            return chunk

    def pending_wrapped(self):
        """The portion of streamed text still held back (incomplete line)."""
        return self._wrapping_buf[self._wrapping_offset:]

    def finish_wrapped(self):
        """Flush any remaining wrapped text, ending the current stream."""
        with self.lock:
            if self._wrapping_offset >= len(self._wrapping_buf):
                self._wrapping_buf = ""
                self._wrapping_offset = 0
                return None

            # At stream end the whole text is known: emit it in word-safe
            # stages. Where a run cannot complete on its visual line, move it
            # to a fresh line explicitly instead of letting autowrap split it;
            # only truly oversize runs fall back to raw autowrap.
            flushed = []
            for _ in range(64):  # hard bound: one extra line per stage max
                if self._wrapping_offset >= len(self._wrapping_buf):
                    break
                col_start = self.col if not self._pending_wrap else 1
                emit_end = self._scan_wrapped(col_start, self._pending_wrap)
                if emit_end > self._wrapping_offset:
                    self._write_text(self._wrapping_buf[self._wrapping_offset:emit_end])
                    flushed.append(self._wrapping_buf[self._wrapping_offset:emit_end])
                    self._wrapping_offset = emit_end
                    continue
                # No safe cut: inspect the physical layout of what remains.
                split = self._first_splitting_run(col_start, self._pending_wrap)
                if split is None:
                    # Everything remaining displays without splitting a word:
                    # flush it all as-is (a run filling exactly to the edge is
                    # fine — nothing follows it to be wrapped).
                    emit_end = len(self._wrapping_buf)
                else:
                    _, run_w = split
                    if run_w <= self.width:
                        # The splitting run fits on a fresh line: start one.
                        self._write_text("\n")
                        flushed.append("\n")
                        continue
                    # Run longer than the full width: autowrap is the only
                    # option; emit everything remaining.
                    emit_end = len(self._wrapping_buf)
                self._write_text(self._wrapping_buf[self._wrapping_offset:emit_end])
                flushed.append(self._wrapping_buf[self._wrapping_offset:emit_end])
                self._wrapping_offset = emit_end

            # Ensure the stream ends on its own line.
            tail = "".join(flushed)
            if tail and not tail.endswith("\n"):
                self._write_text("\n")
                flushed.append("\n")

            chunk = "".join(flushed)
            self._wrapping_buf = ""
            self._wrapping_offset = 0
            return chunk

    def put(self, text, col, row):
        """Place text at absolute (col, row), 1-based; moves the cursor there."""
        with self.lock:
            self.write_raw(ESC + f"{row};{col}H")
            self.row, self.col = row, col
            self._pending_wrap = False
            self._write_text(text)

    def clear_line(self):
        """Erase the current line (cursor unchanged)."""
        with self.lock:
            self.write_raw(ESC + "2K")

    def clear_screen(self):
        """Erase the entire screen and move cursor to home position."""
        with self.lock:
            self.write_raw(ESC + "2J" + ESC + "H")
            # Reset device state model
            self.row = 1
            self.col = 1
            self._pending_wrap = False

    # ------------------------------------------------------------------ #
    # Colour (Funky-style: draw = foreground, clear = background).
    # ------------------------------------------------------------------ #

    def set_draw_colour(self, colour):
        r, g, b = colour
        with self.lock:
            self.write_raw(ESC + f"38;2;{r};{g};{b}m")

    def set_clear_colour(self, colour):
        r, g, b = colour
        with self.lock:
            self.write_raw(ESC + f"48;2;{r};{g};{b}m")

    def reset_colours(self):
        with self.lock:
            self.write_raw(ESC + "39;49m")

    # ------------------------------------------------------------------ #
    # Cursor visibility.
    # ------------------------------------------------------------------ #

    def show_cursor(self):
        self.write_raw(ESC + "?25h")

    def hide_cursor(self):
        self.write_raw(ESC + "?25l")

    # ------------------------------------------------------------------ #
    # Application mode (raw input + app display state).
    # ------------------------------------------------------------------ #

    def enter(self):
        """Enter application mode: raw keyboard input, hidden cursor,
        saved cursor position for later restoration.

        The terminal is left on its normal screen buffer (no alternate
        screen), so the app's output stays in scrollback after exit.
        No-op on non-tty streams. Idempotent; pair with exit()."""
        if self._app_mode or not self._is_tty():
            return
        self._original_termios = termios.tcgetattr(0)

        # Raw mode: no line buffering, no echo. ISIG left as-is, so
        # Ctrl-C still raises KeyboardInterrupt unless the app wants
        # it as data (see Key.CTRL_C in pyterm.keys).
        mode = list(self._original_termios)
        # No CR->LF input translation (ICRNL off, as in Funky's MAP_CR=false
        # default and tty.setraw): RETURN must arrive as 0x0d so the key
        # scanner can distinguish it from CTRL_J (0x0a).
        mode[0] &= ~termios.ICRNL
        mode[3] &= ~(termios.ICANON | termios.ECHO)
        mode[6][termios.VMIN] = 1
        mode[6][termios.VTIME] = 0
        termios.tcsetattr(0, termios.TCSADRAIN, mode)

        # Save cursor position so exit() can restore it.
        self.write_raw(ESC + "33s")
        self._app_mode = True

    def exit(self):
        """Exit application mode: restore original terminal attributes and
        saved cursor position. Idempotent; safe to call from finally blocks
        AND via atexit (restore_terminal_state delegates here)."""
        if not self._app_mode or not self._owns_device_state:
            return
        with self.lock:
            # Restore the full original termios state.
            try:
                termios.tcsetattr(0, termios.TCSADRAIN, self._original_termios)
            except termios.error:
                pass
            # Restore colours + scroll region and show the cursor so the
            # shell resumes cleanly. Only restore the saved cursor position
            # when the app hasn't opted out (it then positions the cursor
            # itself, e.g. after leaving conversation content on screen).
            self.write_raw(ESC + "r")
            self.write_raw(ESC + "0m")
            if self.restore_cursor:
                self.write_raw(ESC + "u")
            self.write_raw(ESC + "?25h")
        self._app_mode = False

    # ------------------------------------------------------------------ #
    # Terminal attribute restoration (exit).
    # ------------------------------------------------------------------ #

    def restore_terminal_state(self):
        """Restore every terminal attribute pyterm modified: cursor visible,
        full-screen scroll region, default SGR attributes.

        Registered via atexit on tty streams, so it runs on EVERY exit path —
        normal return, exceptions, sys.exit, Ctrl-C (KeyboardInterrupt). Also
        safe to call explicitly; idempotent. Autowrap (DECAWM) is left ON:
        we force it as a position-model precondition and the prior state is
        not queryable without a blocking read from stdin."""
        # Application-mode cleanup first (termios + cursor position); it is
        # idempotent, so calling it here AND from app code is safe.
        self.exit()
        if not self._owns_device_state:
            return
        with self.lock:
            # Full-screen scroll region; sync the state model too.
            self.write_raw(ESC + "r")
            self.scroll_top, self.scroll_bottom = 1, self.height
            self.row, self.col = 1, 1
            self._pending_wrap = False
            # Reset all SGR attributes (our truecolour fg/bg).
            self.write_raw(ESC + "0m")
            # Cursor visible last, so it lands in a clean state.
            self.write_raw(ESC + "?25h")

    def cleanup(self):
        """Clean up terminal state before application exit.

        Restores cursor visibility, removes scroll region restrictions,
        resets colours to defaults. Safe to call multiple times.
        
        This is a public API that should be called explicitly by applications
        when they want to ensure proper terminal cleanup, even though
        restore_terminal_state is also registered via atexit as a safety net."""
        self.restore_terminal_state()

    # ------------------------------------------------------------------ #
    # Scroll region (public primitives; DECSTBM).
    # ------------------------------------------------------------------ #

    def set_scroll_region(self, top, bottom):
        """Confine scrolling to rows top..bottom (1-based, inclusive)."""
        if not (1 <= top <= bottom <= self.height):
            raise ValueError(f"invalid scroll region {top}..{bottom} "
                             f"(screen is 1..{self.height})")
        with self.lock:
            saved_row, saved_col = self.row, self.col
            # DECSTBM jumps the cursor to home; restore afterwards.
            self.write_raw(ESC + f"{top};{bottom}r")
            self.row, self.col = 1, 1
            self.scroll_top, self.scroll_bottom = top, bottom
            self._pending_wrap = False
            self.write_raw(ESC + f"{saved_row};{saved_col}H")

    def reset_scroll_region(self):
        """Restore full-screen scrolling."""
        if self.scroll_top == 1 and self.scroll_bottom == self.height:
            return
        with self.lock:
            saved_row, saved_col = self.row, self.col
            self.write_raw(ESC + "r")
            self.row, self.col = 1, 1
            self.scroll_top, self.scroll_bottom = 1, self.height
            self._pending_wrap = False
            self.write_raw(ESC + f"{saved_row};{saved_col}H")

    # ------------------------------------------------------------------ #
    # Manual scrolling (SU/SD escape sequences).
    # ------------------------------------------------------------------ #

    def scroll_up(self, lines=1):
        """Scroll content up within the current scroll region."""
        with self.lock:
            self.write_raw(ESC + f"{lines}S")

    def scroll_down(self, lines=1):
        """Scroll content down within the current scroll region."""
        with self.lock:
            self.write_raw(ESC + f"{lines}T")

    # ------------------------------------------------------------------ #
    # Windows.
    # ------------------------------------------------------------------ #

    def window(self, top, bottom):
        """Create (or return) the window spanning rows top..bottom.

        A 1-row band (top == bottom) is a ticker: text scrolls past showing
        only the last line.
        """
        if not (1 <= top <= bottom <= self.height):
            raise ValueError(f"invalid window {top}..{bottom} "
                             f"(screen is 1..{self.height})")
        for win in self._windows:
            if win.top == top and win.bottom == bottom:
                return win
        from pyterm.window import Window   # local import: avoid cycle
        win = Window(self, top, bottom)
        self._windows.append(win)
        return win

    # ------------------------------------------------------------------ #
    # Internals: text writing with position tracking.
    # ------------------------------------------------------------------ #

    def _write_text(self, text):
        for ch in text:
            if ch == "\n":
                self._newline()
                continue
            w = char_width(ch)
            # Zero-width characters (combining marks, ZWJ/VS for emoji): they
            # attach to a previously written glyph and don't advance. The real
            # terminal shows them without moving the cursor; our model mirrors that.
            if w == 0:
                self.stream.write(ch)
                continue
            if self._pending_wrap:
                # Resolve deferred wrap explicitly instead of riding the physical
                # terminal's pending-wrap state: that state can be silently cleared
                # by an intervening CUP (Window.activate() runs between streamed
                # tokens), which would let this character overwrite the last cell
                # while our model believes it wrapped — desync. CR cancels any
                # pending flag and moves to col 1; LF then advances the line,
                # physically identical to what deferred wrap + this character
                # would have produced (incl. scrolling at the region bottom).
                self.stream.write("\r\n")
                self._advance_down()
            # Edge case for full-width characters at the right margin:
            # when writing a 2-cell char into cell `width-1` (col == width in our
            # 1-based model), the physical terminal wraps to the next row (and scrolls
            # if necessary) to place it, leaving the cursor at col 3 of that row.
            # Detect this and update the model identically instead of trusting CUP on
            # the next _reposition() to repair it (which would desync mid-stream).
            if w == 2 and self.col == self.width:
                if self.row < self.scroll_bottom:
                    self.row += 1
                    self.col = 3
                else:
                    self.col = self.width
                    self._pending_wrap = True
                # Still write the character to the stream (after any wrap/scroll).
                self.stream.write(ch)
                continue
            self.stream.write(ch)
            if self.col + w - 1 >= self.width:
                # Character reaches/exceeds the right edge; set pending-wrap.
                self._pending_wrap = True
                self.col = self.width - w + 1 if self.col + w - 1 > self.width else self.width
            else:
                self.col += w
        self.stream.flush()

    def _newline(self):
        # Model update: resolve pending wrap or advance one line; scrolling of
        # a region happens when the cursor cannot be displayed below the
        # bottom margin, so row clamps at scroll_bottom instead.
        if self._pending_wrap:
            self._advance_down()
        else:
            self.row += 1
            if self.row > self.scroll_bottom:
                self.row = self.scroll_bottom
            self.col = 1
        # Drive the real scroll with a line feed, then place the cursor where
        # the model says: LF column semantics differ between terminals, CUP
        # does not. The CUP never triggers additional scrolling (position is
        # within the region), so it cannot undo what the LF did.
        self.stream.write("\n")
        self._reposition()

    def _advance_down(self):
        self._pending_wrap = False
        self.col = 1
        if self.row < self.scroll_bottom:
            self.row += 1
        # else: pending-wrap resolution at the bottom margin scrolls the
        #       region (content shifts; cursor stays on the last row)

    def _reposition(self):
        """Force the real cursor to the model position (CUP)."""
        self.write_raw(ESC + f"{self.row};{self.col}H")


def _query_size(stream):
    """Query terminal size: ioctl(TIOCGWINSZ), env fallback, then defaults."""
    try:
        return os.get_terminal_size(stream.fileno())
    except Exception:
        pass
    w = int(os.environ.get("COLUMNS", 0) or 0)
    h = int(os.environ.get("LINES", 0) or 0)
    if w and h:
        return w, h
    return 80, 24
