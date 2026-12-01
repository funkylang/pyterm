"""EditWindow: a multi-line editable text area for pyterm.

Layout contract:
  - The bottom row is fixed (e.g. just above a status bar).
  - Height is variable: the band grows from one row up to max_height,
    anchored at its bottom edge.
  - Text word-wraps at the editor width; unbreakable words are hard-wrapped.

Rendering model (flicker-free):
  EditWindow keeps a cache of what is currently drawn in each row of its
  band. render() diffs that against the current layout and writes ONLY the
  changed rows, batched into a single stream flush so the terminal can
  paint them in one frame. Unchanged rows are never re-emitted.
  Terminal stays ignorant of screen contents — this cache is the content
  model for the band, and lives here where it belongs.

Data model:
  - lines: the document as a list of logical lines.
  - cursor_line / cursor_col: the insertion point in LOGICAL coordinates
    (line index; character offset within that line), independent of how
    wrapping currently splits the text on screen.

NOTE: scrolling for content taller than max_height is not implemented yet —
the band shows the bottom of the document until then.
"""

from pyterm.keys import Key
from pyterm.terminal import char_width, display_width


class EditWindow:

    def __init__(self, term, bottom, max_height):
        # The band may extend up to the top screen row (row 1), so the maximum
        # number of rows it can use is `bottom` (rows 1..bottom).
        if not (1 <= max_height <= bottom):
            raise ValueError(f"max_height {max_height} must be <= the band's "
                             f"bottom row ({bottom}) to fit on screen")
        self.term = term
        self.bottom = bottom              # fixed bottom row of the band (1-based)
        self.max_height = max_height      # rows the band may grow to
        self.lines = [""]                 # logical document lines
        self.cursor_line = 0              # 0-based logical line index
        self.cursor_col = 0               # 0-based char offset in that line
        self._rendered = {}               # row -> last emitted text (content cache)

    # ------------------------------------------------------------------ #
    # Geometry and layout.
    # ------------------------------------------------------------------ #

    @property
    def width(self):
        """Editor column budget: terminal width minus one right-margin cell."""
        return self.term.width - 1

    def _measure_fit(self, line, start, width):
        """How much of line[start:] fits in `width` cells.

        Returns (end, word_break):
          end        exclusive index of the longest fitting span;
          word_break last whitespace index inside that span + 1 (preferred
                     break point), or None when no whitespace was found.
        """
        w = 0
        i = start
        n = len(line)
        word_break = None
        while i < n:
            cw = char_width(line[i])
            if w + cw > width:
                break
            w += cw
            if line[i].isspace():
                word_break = i + 1
            i += 1
        return i, word_break

    def _wrap_line_map(self, line):
        """Word-wrap `line` into visual rows with character-range maps.

        Returns (text, char_start, char_end) per row; char_start/char_end are
        indices in the original `line` and partition [0, len(line)) so any
        logical cursor position maps to exactly one visual row.
        """
        width = self.width
        if not line or display_width(line) <= width:
            return [(line, 0, len(line))]
        rows = []
        pos = 0
        n = len(line)
        while pos < n:
            # A visual row begins where its (trimmed) text starts.
            hard_end, word_break = self._measure_fit(line, pos, width)
            if word_break is not None and word_break > pos:
                end = word_break
            else:
                # No breakable whitespace in the fitted span: a word longer
                # than the full width — hard-cut at the fitted end.
                end = hard_end
            rows.append((line[pos:end].rstrip(), pos, end))
            pos = end
        return rows or [("", 0, 0)]

    def _visual_rows(self):
        """Every visual row of the whole document, top to bottom.

        Returns (text, src_line_idx) pairs with no clipping — the canonical
        geometry used by both layout() and cursor mapping.
        """
        rows = []
        for idx, line in enumerate(self.lines):
            for text, _cs, _ce in self._wrap_line_map(line):
                rows.append((text, idx))
        return rows

    def layout(self):
        """Current visual state as (row, text) pairs.

        Rows run from the band's top to bottom; the top depends on how many
        wrapped rows there are (the band is anchored at its bottom edge).
        """
        all_rows = self._visual_rows()
        if len(all_rows) > self.max_height:
            # Scrolling/clipping around the cursor lands here later; for now
            # show the tail (the band's anchor).
            all_rows = all_rows[len(all_rows) - self.max_height:]
        top = self.bottom - len(all_rows) + 1
        return list(zip(range(top, self.bottom + 1),
                        [t for t, _ in all_rows]))

    def _cursor_visual(self):
        """(visual_row, visual_col) of the cursor within the full document.

        The column is derived from wrapping the prefix before the cursor and
        taking its end — exactly what the terminal would show.
        """
        visual_row = 0
        for idx, line in enumerate(self.lines):
            if idx > self.cursor_line:
                break
            if idx == self.cursor_line:
                rows_in_prefix = self._wrap_line_map(line[:self.cursor_col])
                visual_row += max(0, len(rows_in_prefix) - 1)
                row_text = rows_in_prefix[-1][0] if rows_in_prefix else ""
                return visual_row, display_width(row_text)
            visual_row += len(self._wrap_line_map(line))
        return visual_row, 0

    def cursor_position(self):
        """(row, col) of the cursor in screen coordinates."""
        visual_row, visual_col = self._cursor_visual()
        layout = self.layout()
        all_count = len(self._visual_rows())
        # The clipped band shows only its last max_height rows; shift into it.
        first_shown = max(0, all_count - self.max_height)
        doc_row = min(max(0, visual_row), max(0, all_count - 1))
        top = self.bottom - len(layout) + 1
        return top + (doc_row - first_shown), visual_col + 1

    # ------------------------------------------------------------------ #
    # Rendering.
    # ------------------------------------------------------------------ #

    def render(self):
        """Update the band with minimal writes: changed rows only, one flush."""
        term = self.term
        layout = self.layout()
        new_rows = {row: text for row, text in layout}
        old_rows = self._rendered
        width = term.width

        changed = [r for r, t in layout if old_rows.get(r) != t]
        removed = [r for r in old_rows if r not in new_rows]
        # NB: no early-return here — a cursor-only move has zero row diffs but
        # still needs the CUP write below or the hardware cursor goes stale.

        chunks = []
        for row in sorted(changed):
            text = new_rows[row]
            pad = max(0, width - display_width(text))
            chunks.append(f"\x1b[{row};1H")
            chunks.append(text + " " * pad)
        for row in sorted(removed):
            # Rows the band no longer uses (it shrank): blank them.
            chunks.append(f"\x1b[{row};1H")
            chunks.append(" " * width)

        # Position the cursor at its visual location as part of the batch so
        # it lands in the same frame as the text update.
        crow, ccol = self.cursor_position()
        chunks.append(f"\x1b[{crow};{ccol}H")

        # One batched write: the whole update reaches the terminal in a single
        # flush, so rows land together (no flicker).
        term.write_raw("".join(chunks))
        # Sync the position model with where our writes actually ended.
        term.row, term.col = crow, ccol
        term._pending_wrap = False

        self._rendered = new_rows

    def focus(self):
        """Show the real terminal cursor (interactive input mode)."""
        self.term.show_cursor()

    def blur(self):
        """Hide the real terminal cursor."""
        self.term.hide_cursor()

    def resize(self):
        """Re-render after a terminal size change.

        Layout and wrapping read the live terminal width, so a single
        re-render recomputes every visual row for the new geometry. The
        content cache is kept: render()'s diff then re-emits rows whose text
        changed with the new width AND blanks rows the band no longer uses.
        """
        self.render()

    # ------------------------------------------------------------------ #
    # Text access.
    # ------------------------------------------------------------------ #

    def get_text(self):
        return "\n".join(self.lines)

    def set_text(self, text):
        self.lines = text.split("\n")
        self.cursor_line = len(self.lines) - 1
        self.cursor_col = len(self.lines[-1])

    # ------------------------------------------------------------------ #
    # Editing: insertion and deletion.
    # ------------------------------------------------------------------ #

    def insert_text(self, text):
        """Insert text at the cursor; embedded newlines split into new lines."""
        line = self.lines[self.cursor_line]
        left = line[:self.cursor_col]
        right = line[self.cursor_col:]
        segments = text.split("\n")

        parts = list(self.lines[:self.cursor_line])
        parts.append(left + segments[0])
        for seg in segments[1:-1]:
            parts.append(seg)
        if len(segments) > 1:
            parts.append(segments[-1] + right)
        else:
            parts[-1] = parts[-1] + right
        parts.extend(self.lines[self.cursor_line + 1:])
        self.lines = parts

        # Advance cursor past the inserted text. When newlines are present the
        # insertion spans multiple logical lines, so the line index must move
        # down by the number of new segments created; the column lands after
        # the last segment — before `right`, which pre-existed the insertion.
        if len(segments) > 1:
            self.cursor_line += (len(segments) - 1)
            self.cursor_col = len(segments[-1])
        else:
            self.cursor_col += len(text)

    def delete_before_cursor(self):
        """BACKSPACE: remove the character before the cursor; at a line start,
        join with the previous line."""
        if self.cursor_line > 0 and self.cursor_col == 0:
            prev = self.lines[self.cursor_line - 1]
            self.lines[self.cursor_line - 1] = prev + self.lines[self.cursor_line]
            del self.lines[self.cursor_line]
            self.cursor_line -= 1
            self.cursor_col = len(prev)
        elif self.cursor_col > 0:
            line = self.lines[self.cursor_line]
            self.lines[self.cursor_line] = \
                line[:self.cursor_col - 1] + line[self.cursor_col:]
            self.cursor_col -= 1

    def delete_after_cursor(self):
        """DELETE / CTRL_D: remove the character at the cursor; at end of a
        line, join with the next one."""
        line = self.lines[self.cursor_line]
        if self.cursor_col < len(line):
            self.lines[self.cursor_line] = \
                line[:self.cursor_col] + line[self.cursor_col + 1:]
        elif self.cursor_line < len(self.lines) - 1:
            self.lines[self.cursor_line] = \
                line + self.lines[self.cursor_line + 1]
            del self.lines[self.cursor_line + 1]

    # ------------------------------------------------------------------ #
    # Cursor movement.
    #
    # Left/right walk logical characters (across line boundaries). Up/down
    # move one VISUAL row while preserving the visual column: compute the
    # cursor's document-visual position, shift it by one row, then re-map
    # that position back to logical coordinates.
    # ------------------------------------------------------------------ #

    def move_cursor_left(self):
        if self.cursor_col > 0:
            self.cursor_col -= 1
        elif self.cursor_line > 0:
            self.cursor_line -= 1
            self.cursor_col = len(self.lines[self.cursor_line])

    def move_cursor_right(self):
        line = self.lines[self.cursor_line]
        if self.cursor_col < len(line):
            self.cursor_col += 1
        elif self.cursor_line < len(self.lines) - 1:
            self.cursor_line += 1
            self.cursor_col = 0

    def _logical_from_visual(self, target_row, target_col):
        """Map a document-visual (row, col) to logical (line_idx, char_offset).

        Walks the per-row character maps; on the target row, finds the offset
        inside that row's characters whose display width reaches target_col.
        """
        ranges = []
        for idx, line in enumerate(self.lines):
            for _t, cs, ce in self._wrap_line_map(line):
                ranges.append((idx, cs, ce))
        if not ranges:
            return 0, 0

        if target_row >= len(ranges):
            # Past the end of the document: park at the very last character.
            idx, _cs, ce = ranges[-1]
            return idx, ce

        idx, cs, ce = ranges[min(target_row, len(ranges) - 1)]
        segment = self.lines[idx][cs:ce]
        col = 0
        vis = 0
        for ch in segment:
            cw = char_width(ch)
            if vis + cw > target_col:
                # Target sits mid-character or on a gap: stop before it.
                break
            vis += cw
            col += 1
            if vis >= target_col:
                break
        return idx, cs + col

    def move_cursor_up(self):
        row, col = self._cursor_visual()
        if row == 0:
            # Already at the top of the document.
            self.cursor_line, self.cursor_col = 0, 0
            return
        self.cursor_line, self.cursor_col = self._logical_from_visual(row - 1, col)

    def move_cursor_down(self):
        row, col = self._cursor_visual()
        all_count = len(self._visual_rows())
        if row >= all_count - 1:
            # Already at the bottom of the document.
            self.cursor_line = len(self.lines) - 1
            self.cursor_col = len(self.lines[self.cursor_line])
            return
        self.cursor_line, self.cursor_col = self._logical_from_visual(row + 1, col)

    def move_cursor_home(self):
        """Line start (plain HOME; document-level jumps come with ALT later)."""
        self.cursor_col = 0

    def move_cursor_end(self):
        self.cursor_col = len(self.lines[self.cursor_line])

    # ------------------------------------------------------------------ #
    # Key handling.
    # ------------------------------------------------------------------ #

    def handle_key(self, key):
        """Process one key. Returns True if a re-render is needed."""
        # Printable characters and newline: insert text.
        if isinstance(key, str) and len(key) == 1 and key.isprintable():
            self.insert_text(key)
            return True

        if key == Key.RETURN:
            # A multi-line editor: RETURN inserts a newline (not submit).
            # An app that wants submit-on-RETURN intercepts it before handle_key.
            self.insert_text("\n")
            return True

        before = (self.cursor_line, self.cursor_col, tuple(self.lines))

        if key in (Key.BACKSPACE, Key.CTRL_BACKSPACE):
            self.delete_before_cursor()
        elif key in (Key.DELETE, Key.CTRL_D):
            self.delete_after_cursor()
        elif key == Key.CURSOR_LEFT:
            self.move_cursor_left()
        elif key == Key.CURSOR_RIGHT:
            self.move_cursor_right()
        elif key == Key.CURSOR_UP:
            self.move_cursor_up()
        elif key == Key.CURSOR_DOWN:
            self.move_cursor_down()
        elif key == Key.HOME:
            self.move_cursor_home()
        elif key == Key.END:
            self.move_cursor_end()
        else:
            # RETURN and everything else is ignored here (caller decides).
            return False

        after = (self.cursor_line, self.cursor_col, tuple(self.lines))
        return before != after
