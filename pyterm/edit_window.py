"""EditWindow: a multi-line editable text area widget for pyterm.

The widget owns a WordWrapEditor (its document and cursor model, with soft-
break word wrapping) plus its own screen band. It is self-contained enough
to be dropped into any application:

  - Constructor arguments: the terminal, an anchor row, a maximum height,
    and the growth direction ("up" or "down").
      grow="up":   the anchor row is the band's fixed BOTTOM edge; the band
                   grows upwards from it (the classic composer placement).
      grow="down": the anchor row is the band's fixed TOP edge; the band
                   grows downwards from it.
  - The band holds one visual line of the document per screen row, up to
    max_height rows. When the wrapped document exceeds max_height rows,
    the view scrolls (scroll_offset) so the cursor line stays visible:
    typing at the bottom edge scrolls up, backspacing across the top edge
    scrolls down.
  - Rendering is flicker-free: a cache of emitted row text lets render()
    write only changed rows and blank rows the band no longer uses, all in
    one flushed stream. A no-op render emits nothing.
  - handle_key() updates the document AND redraws the band: the widget
    updates its own display; applications just pass keys through.

Coordinate conventions match WordWrapEditor: visual lines are 0-based; the
cursor is (cursor_x visual column, cursor_y visual line index). Screen rows
are 1-based terminal rows.
"""

from pyterm.keys import Key
from pyterm.terminal import display_width
from pyterm.word_wrap_editor import Line, WordWrapEditor, width_of, wrap_text


class EditWindow:

    def __init__(self, term, anchor_row, max_height, grow="up"):
        if grow not in ("up", "down"):
            raise ValueError(f"grow must be 'up' or 'down' (got {grow!r})")
        self.term = term
        self.grow_up = (grow == "up")
        if self.grow_up:
            # The band may extend up to the top screen row (row 1).
            limit = anchor_row
            edge_name = "bottom"
        else:
            # The band may extend to the terminal's bottom row.
            limit = term.height - anchor_row + 1
            edge_name = "top"
        if not (1 <= max_height <= limit):
            raise ValueError(f"max_height {max_height} cannot fit: with "
                             f"grow={'up' if self.grow_up else 'down'} and "
                             f"anchor row {anchor_row}, the band may use at "
                             f"most {limit} rows (the fixed {edge_name} edge)")
        # Fixed edge of the band (1-based terminal row).
        self.bottom = anchor_row if self.grow_up else None
        self.top = None if self.grow_up else anchor_row
        self.max_height = max_height

        # Document + visual cursor: one model, shared with nothing else.
        self.editor = WordWrapEditor(max_width=self.width)
        self.scroll_offset = 0   # visual line at the top of the band
        self._rendered = {}      # row -> last emitted text (content cache)

    # ------------------------------------------------------------------ #
    # Geometry and layout.
    # ------------------------------------------------------------------ #

    @property
    def width(self):
        """Editor column budget: terminal width minus one right-margin cell."""
        return self.term.width - 1

    def _band_first_row(self, count):
        """Screen row of the band's first row for a band of `count` rows."""
        if self.grow_up:
            return self.bottom - count + 1
        return self.top

    def layout(self):
        """Current visual state as (row, text) pairs.

        Rows run through the visible slice of the wrapped document in band
        order; the band's fixed edge stays put while it grows/shrinks and
        scrolls.
        """
        visible = self.editor.lines[
            self.scroll_offset:self.scroll_offset + self.max_height]
        first_row = self._band_first_row(len(visible))
        return [(first_row + i, line.text if line is not None else "")
                for i, line in enumerate(visible)]

    def cursor_position(self):
        """(row, col) of the cursor in screen coordinates."""
        visible_count = len(self.editor.lines[self.scroll_offset:])
        count = min(visible_count, self.max_height)
        first_row = self._band_first_row(count)
        band_index = max(0, min(self.editor.cursor_y - self.scroll_offset,
                                max(count - 1, 0)))
        return first_row + band_index, self.editor.cursor_x + 1

    def _clamp_scroll(self):
        """Keep the cursor line inside the visible band window."""
        n = len(self.editor.lines)
        if self.scroll_offset > max(0, n - self.max_height):
            self.scroll_offset = max(0, n - self.max_height)
        if self.editor.cursor_y < self.scroll_offset:
            # Typed/deleted our way back above the window: follow up.
            self.scroll_offset = self.editor.cursor_y
        elif self.editor.cursor_y >= self.scroll_offset + self.max_height:
            # Reached or passed the window's bottom edge: scroll so the
            # cursor line becomes the band's last row.
            self.scroll_offset = self.editor.cursor_y - self.max_height + 1

    # ------------------------------------------------------------------ #
    # Rendering.
    # ------------------------------------------------------------------ #

    def render(self):
        """Update the band with minimal writes: changed rows only, one flush.

        The hardware cursor is only re-positioned when it actually moved
        (tracked through the terminal's position model), so a no-op render
        emits nothing at all.
        """
        term = self.term
        layout = self.layout()
        new_rows = {row: text for row, text in layout}
        old_rows = self._rendered
        width = term.width

        changed = [r for r, t in layout if old_rows.get(r) != t]
        removed = [r for r in old_rows if r not in new_rows]
        crow, ccol = self.cursor_position()
        cursor_moved = (term.row, term.col) != (crow, ccol)

        self._rendered = new_rows
        if not changed and not removed and not cursor_moved:
            return   # nothing to write; the cache alone is updated

        chunks = []
        for row in sorted(changed):
            text = new_rows[row]
            pad = max(0, width - display_width(text))
            chunks.append(f"\x1b[{row};1H")
            chunks.append(text + " " * pad)
        for row in sorted(removed):
            # Rows the band no longer uses (it shrank/shifted): blank them.
            chunks.append(f"\x1b[{row};1H")
            chunks.append(" " * width)
        if cursor_moved:
            chunks.append(f"\x1b[{crow};{ccol}H")

        # One batched write: the whole update reaches the terminal in a
        # single flush, so rows land together (no flicker).
        term.write_raw("".join(chunks))
        # Sync the position model with where our writes actually ended.
        if cursor_moved:
            term.row, term.col = crow, ccol
        else:
            # Text landed in the last written row; the cursor sits at its end.
            if changed:
                term.row, term.col = max(changed), width
            elif removed:
                term.row, term.col = sorted(removed)[-1], width
            term._pending_wrap = False

    def focus(self):
        """Show the real terminal cursor (interactive input mode)."""
        self.term.show_cursor()

    def blur(self):
        """Hide the real terminal cursor."""
        self.term.hide_cursor()

    def resize(self):
        """Re-flow the document for a terminal size change and re-render.

        Wrapping is stored (WordWrapEditor), so the editor must re-wrap at
        the new width; the widget then redraws for the new geometry.
        """
        self.editor.set_max_width(self.width)
        self._clamp_scroll()
        self.render()

    # ------------------------------------------------------------------ #
    # Text access.
    # ------------------------------------------------------------------ #

    def get_text(self):
        """Logical content: soft breaks rejoined as single spaces."""
        return self.editor.text

    def set_text(self, text):
        """Replace the document; the cursor lands at its end."""
        lines = []
        for segment in text.split("\n"):
            lines.extend(wrap_text(segment, self.editor.max_width))
        if not lines:
            lines = [Line("", is_continuation=False)]
        self.editor.lines = lines
        last = lines[-1]
        self.editor.cursor_y = len(lines) - 1
        self.editor.cursor_x = width_of(last.text) if last else 0
        self._clamp_scroll()

    # ------------------------------------------------------------------ #
    # Key handling (the widget updates its own display).
    # ------------------------------------------------------------------ #

    def handle_key(self, key):
        """Process one key and redraw the band.

        Returns True when document or cursor changed. RETURN inserts a
        newline natively; an app that wants submit-on-RETURN intercepts it
        before calling handle_key.
        """
        changed = self.editor.handle_key(key)
        if changed:
            self._clamp_scroll()
            self.render()
        return changed
