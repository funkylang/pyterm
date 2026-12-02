"""Word-wrapping text editor with soft line breaks.

The document is a list of visual lines. A logical paragraph that exceeds
the right margin is wrapped into several visual lines: one head line plus
continuation lines. The cursor moves in visual coordinates, so a wrapped
paragraph behaves as one continuous stream of characters.

Data model (after Funky's TEDI soft-break mode, simplified to indent zero):

  - A soft break is implicit and equals exactly one space: joining a line
    with its continuation inserts that one space. When a wrap point falls
    inside a run of several spaces, the leftover spaces are stored as
    leading spaces of the continuation's text, so to_text() round-trips
    every document losslessly:

      to_text(wrap_text(to_text(lines))) == to_text(lines)

  - The cursor is 0-based (cursor_x visual column, cursor_y visual line).
    cursor_x may point at a character or one cell past the visible text;
    that trailing position is where soft-break navigation happens.

Design note: every edit operation works on the affected paragraph's
logical text (breaks rejoined) and rewraps it with wrap_text(); the cursor
is then restored from its logical offset in that text. This keeps the
soft-break invariants intact without surgical range tracking.

This editor deliberately does NOT port TEDI's selection, undo/redo,
folding, completion or smart indentation; it is a composer for chat-style
input: type, delete, move, split and send.
"""

from pyterm.keys import Key
from pyterm.terminal import char_width


class Line:
    """One visual line of the document."""

    def __init__(self, text="", is_continuation=False):
        self.text = text
        self.is_continuation_line = is_continuation


def width_of(text):
    """Display width in cells, honouring double-wide characters."""
    return sum(char_width(c) for c in text)


# --------------------------------------------------------------------------- #
# Pure layout functions. These operate on plain line lists with no cursor
# state, so they can be tested and reused independently of the editor.
# --------------------------------------------------------------------------- #

def to_text(lines):
    """Losslessly rejoin visual lines into logical text (TEDI: remove_all_soft_breaks).

    A soft break contributes exactly one space; continuation text carries
    any further leading whitespace preserved at the wrap point. None slots
    yield an empty line each. Real newlines separate logical lines.
    """
    parts = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line is None:
            parts.append("")
        else:
            text = line.text
            while (i + 1 < n and lines[i + 1] is not None
                   and lines[i + 1].is_continuation_line):
                text += " " + lines[i + 1].text
                i += 1
            parts.append(text)
        i += 1
    return "\n".join(parts)


def break_into_lines(text, width):
    """Split text into segments of at most `width` cells (TEDI: break_into_lines).

    Wrapping is greedy and falls only on a space that begins a run (its
    predecessor is not a space); that single space is consumed by the soft
    break. The candidate is remembered as the scan goes on; the cut happens
    on the next character once the running width exceeds the limit, and
    every character since the candidate belongs to the next segment — so
    each segment carries exactly as much text as fits. The remainder of a
    space run stays as leading spaces of the next segment, which keeps the
    round-trip property exact:

      " ".join(break_into_lines(s, w)) == s   (for non-empty segments)

    A deliberate match with TEDI, not an extension: an unbreakable word
    longer than `width` is NOT cut here — it overflows as one segment.
    Breaking long tokens mid-word is a rendering concern handled by the
    display layer (pyterm's word-safe wrapping), which keeps this data
    model lossless and independent of how wide the screen currently is.
    """
    segments = []
    start = 0            # index where the current segment begins
    pos = 0              # running width of the current segment
    candidate = -1       # run-leading space pending as the cut point
    candidate_pos = 0    # width up to and including that space
    for i, ch in enumerate(text):
        w = char_width(ch)
        pos += w
        # A run-leading space becomes the pending cut point; the decision is
        # deferred (TEDI: `next`) so the overflow is only seen afterwards.
        if ch == " " and (i == 0 or text[i - 1] != " "):
            candidate = i
            candidate_pos = pos
            continue
        if candidate >= 0 and pos > width:
            # Soft break at the remembered space; it is consumed.
            segments.append(text[start:candidate])
            start = candidate + 1
            candidate = -1
            pos -= candidate_pos      # only text after the break counts now
    segments.append(text[start:])
    return segments


def wrap_text(text, width):
    """Break text into a list of visual lines (TEDI: break_all_lines)."""
    segments = break_into_lines(text, width)
    return [Line(seg, is_continuation=(idx > 0))
            for idx, seg in enumerate(segments)]


def get_par_y(y, lines):
    """Index of the paragraph head for visual line y (TEDI: get_par_y)."""
    while y > 0 and (lines[y] is not None
                     and lines[y].is_continuation_line):
        y -= 1
    return y


def find_last_line_of_paragraph(lines, y):
    """Last visual index of the paragraph that contains line y.

    Resolves the paragraph head for y (walking back over continuations),
    then walks forward through all of that head's continuation lines to
    find where the paragraph ends. This is the span every edit operation
    needs when it rewraps a whole paragraph.
    """
    height = len(lines)
    if height == 0:
        return -1
    par_y = get_par_y(y, lines)
    last = par_y
    while (last + 1 < height and lines[last + 1] is not None
           and lines[last + 1].is_continuation_line):
        last += 1
    return last


def position_in_text(text, x):
    """Character index for visual column x (TEDI: get_position).

    `x` is a 0-based visual column measured from the start of `text`;
    returns the index of the character that covers that column. For wide
    characters every cell they occupy maps back to them. A column beyond
    the text clamps to its length, i.e. the append position.
    """
    col = 0            # visual column reached so far
    for idx, ch in enumerate(text):
        w = char_width(ch)
        if col + w > x:
            return idx
        col += w
    return len(text)


# --------------------------------------------------------------------------- #
# The editor itself: document plus visual cursor and the key operations an
# input box needs.
# --------------------------------------------------------------------------- #

class WordWrapEditor:
    """Multi-line word-wrapping editor with seamless soft-break navigation."""

    def __init__(self, max_width=80):
        self.lines = [Line("", is_continuation=False)]
        self.cursor_x = 0      # visual column (0-based)
        self.cursor_y = 0      # visual line index (0-based)
        self.max_width = max_width

    # -- public state queries -------------------------------------------------

    @property
    def text(self):
        """The full logical content, soft breaks rejoined as single spaces."""
        return to_text(self.lines)

    def set_max_width(self, width):
        """Change the wrap width and reflow every paragraph (on resize).

        The data model is lossless, so reflowing is a plain re-wrap of each
        paragraph's logical text at the new width. The cursor keeps its
        logical position: it is relocated by the text that preceded it.
        """
        if width <= 0:
            raise ValueError("width must be positive")
        # Remember where the cursor sits, logically, before the reflow.
        par_y = get_par_y(self.cursor_y, self.lines)
        head_number = sum(1 for y in range(par_y)
                          if self.lines[y] is not None
                          and not self.lines[y].is_continuation_line)
        prefix = self._paragraph_prefix()

        # Reflow every paragraph at the new width.
        old_lines = self.lines
        self.max_width = width
        rebuilt_lines = []
        y = 0
        while y < len(old_lines):
            line = old_lines[y]
            if line is None:
                rebuilt_lines.append(None)
                y += 1
                continue
            last_y = find_last_line_of_paragraph(old_lines, y)
            par_text = "".join(
                (line.text if i == y else " " + old_lines[i].text)
                for i in range(y, last_y + 1))
            rebuilt_lines.extend(wrap_text(par_text, width))
            y = last_y + 1

        self.lines = rebuilt_lines

        # Find the rebuilt paragraph with the same head number.
        idx = 0
        seen_heads = 0
        n = len(rebuilt_lines)
        while idx < n:
            line = rebuilt_lines[idx]
            if line is None or line.is_continuation_line:
                idx += 1
                continue
            if seen_heads == head_number:
                break
            idx += 1   # skip this paragraph's lines
            while (idx < n and rebuilt_lines[idx] is not None
                   and rebuilt_lines[idx].is_continuation_line):
                idx += 1
            seen_heads += 1
        par_head = idx

        # Walk the paragraph cells until the prefix width is covered.
        target = width_of(prefix)
        while True:
            if idx >= n or (idx > par_head
                            and not rebuilt_lines[idx].is_continuation_line):
                break   # past this paragraph's lines
            line = rebuilt_lines[idx]
            if line is None:
                break
            w = width_of(line.text)
            if target <= w or idx == n - 1:
                self.cursor_x = min(target, w)
                self.cursor_y = idx
                return
            target -= w + 1   # the implicit soft-break space follows
            idx += 1

        # Fallback: the paragraph head's start.
        self.cursor_y = par_head if par_head < n else max(0, n - 1)
        self.cursor_x = 0

    def visual_line(self, y=None):
        """Line object at visual index y (the cursor line if omitted)."""
        y = self.cursor_y if y is None else y
        if 0 <= y < len(self.lines) and self.lines[y] is not None:
            return self.lines[y]
        return Line("", is_continuation=False)

    # -- key handling ----------------------------------------------------------

    def handle_key(self, key):
        """Process one key; returns True when document or cursor changed.

        Args:
            key: a pyterm.keys.Key constant or a printable character string
                 (KeyScanner output).
        """
        if key == Key.RETURN:
            return self.insert_newline()
        if key == Key.BACKSPACE:
            return self.delete_left()
        if key in (Key.DELETE, Key.CTRL_D):
            return self.delete_right()
        if key == Key.CTRL_BACKSPACE:
            return self.delete_to_line_start()
        if key == Key.CTRL_DELETE:
            return self.delete_to_line_end()
        if key == Key.CTRL_K:
            return self.delete_line()
        if key in (Key.CURSOR_LEFT, Key.SHIFT_CURSOR_LEFT):
            return self.move_left()
        if key in (Key.CURSOR_RIGHT, Key.SHIFT_CURSOR_RIGHT):
            return self.move_right()
        if key in (Key.CURSOR_UP, Key.SHIFT_CURSOR_UP):
            return self.cursor_up()
        if key in (Key.CURSOR_DOWN, Key.SHIFT_CURSOR_DOWN):
            return self.cursor_down()
        if key == Key.HOME:
            self.cursor_x = 0
            return True
        if key == Key.END:
            self.cursor_x = len(self.visual_line().text)
            return True
        # A printable single character inserts itself; Key constants are
        # multi-character strings ("@F1") and must never be typed as text.
        if isinstance(key, str) and len(key) == 1 \
                and key.isprintable() and key != "\n":
            return self.insert_char(key)
        return False

    # -- cursor movement --------------------------------------------------------

    def move_right(self):
        """Advance one cell; past the visible text of a wrapped line the
        next press steps onto the continuation below (soft-break jump)."""
        line = self.visual_line()
        text_width = width_of(line.text)
        below = self.lines[self.cursor_y + 1] \
            if self.cursor_y + 1 < len(self.lines) else None
        # Pressing again on the soft break jumps down to the continuation.
        if (self.cursor_x == text_width and below is not None
                and below.is_continuation_line):
            self.cursor_y += 1
            self.cursor_x = 0
            return True
        # Otherwise the cursor floats one cell further right.
        self.cursor_x += 1
        return True

    def move_left(self):
        """Retreat one cell; the head of a continuation line steps back onto
        the soft break above it."""
        line = self.visual_line()
        # The incoming break sits at column `text_width` of the line above;
        # moving left from a continuation head lands there.
        if (line.is_continuation_line and self.cursor_x == 0
                and self.cursor_y > 0):
            prev = self.lines[self.cursor_y - 1]
            self.cursor_y -= 1
            self.cursor_x = width_of(prev.text)
            return True
        # Anywhere else: move one cell left, never before column zero.
        if self.cursor_x > 0:
            self.cursor_x -= 1
            return True
        return False

    def cursor_up(self):
        """Move to the visual line above, keeping a sensible column."""
        if self.cursor_y == 0:
            return False
        self.cursor_y -= 1
        self.cursor_x = min(self.cursor_x, len(self.visual_line().text))
        return True

    def cursor_down(self):
        """Move to the visual line below, keeping a sensible column."""
        if self.cursor_y + 1 >= len(self.lines):
            return False
        self.cursor_y += 1
        self.cursor_x = min(self.cursor_x, len(self.visual_line().text))
        return True

    # -- editing -----------------------------------------------------------------

    def insert_char(self, ch):
        """Insert a character at the cursor; wrap when the margin is hit.

        The character is spliced into the paragraph's logical text and that
        paragraph is rewrapped at the right margin. Returns True on success.
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        joined = self._paragraph_text(par_y)
        offset = self._logical_cursor_offset()
        new_text = joined[:offset] + ch + joined[offset:]
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        rebuilt = wrap_text(new_text, self.max_width)
        # Only the lines after the head are continuations of this paragraph.
        for ln in rebuilt:
            ln.is_continuation_line = ln is not rebuilt[0]
        self.lines[par_y:last_y + 1] = rebuilt
        # The cursor lands one cell past the inserted character.
        self._restore_cursor(par_y, offset + width_of(ch))
        return True

    def insert_newline(self):
        """Split the paragraph at the cursor (TEDI: split_line).

        A new logical paragraph starts from the cursor position; any leading
        space of the right-hand part is consumed by the hard break. When the
        cursor already sits on an existing soft break, that line is simply
        promoted to a head instead. Returns True when anything changed.
        """
        line = self.visual_line()
        below = self.lines[self.cursor_y + 1] \
            if self.cursor_y + 1 < len(self.lines) else None
        on_break = (self.cursor_x == width_of(line.text) and below is not None
                    and below.is_continuation_line)

        # On the soft break below: promote the continuation line to a head.
        if on_break:
            below.is_continuation_line = False
            self.cursor_y += 1
            self.cursor_x = 0
            return True

        # At the first column of a continuation line: same promotion, since
        # that incoming break is where the split would happen anyway.
        if line.is_continuation_line and self.cursor_x == 0:
            line.is_continuation_line = False
            return True

        # Within the paragraph (or floating past an empty one): split its
        # logical text at the cursor offset. An empty left part yields one
        # empty head, so pressing RETURN on a blank buffer simply grows it.
        par_y = get_par_y(self.cursor_y, self.lines)
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        joined = self._paragraph_text(par_y)
        offset = self._logical_cursor_offset()
        left, right = joined[:offset], joined[offset:]
        if right.startswith(" "):
            right = right[1:]
        head_lines = wrap_text(left.rstrip(), self.max_width)
        tail_lines = wrap_text(right, self.max_width) if right else \
            [Line("", is_continuation=False)]
        for ln in tail_lines:
            if ln is not tail_lines[0]:
                ln.is_continuation_line = True
        # The split keeps the head's first line as the paragraph head;
        # everything below starts a fresh paragraph.
        self.lines[par_y:last_y + 1] = head_lines + tail_lines
        self.cursor_y = par_y + len(head_lines)
        self.cursor_x = 0
        return True

    def delete_left(self):
        """Delete the character before the cursor (TEDI: delete_left).

        In soft-break terms: the character to delete is always the last one
        of the paragraph's logical text before the cursor, whether that is
        a normal character or an implicit break space. Deleting a break
        space merges two visual lines and rewraps the paragraph.
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        joined = self._paragraph_text(par_y)
        offset = self._logical_cursor_offset()
        if offset == 0:
            # On a paragraph head's first column: nothing to delete.
            return False
        new_text = joined[:offset - 1] + joined[offset:]
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        rebuilt = wrap_text(new_text, self.max_width)
        for ln in rebuilt:
            ln.is_continuation_line = ln is not rebuilt[0]
        self.lines[par_y:last_y + 1] = rebuilt
        self._restore_cursor(par_y, min(offset - 1, len(new_text)))
        return True

    def delete_right(self):
        """Delete the character under the cursor (TEDI: delete_right).

        The character to delete is the first one of the paragraph's logical
        text at or after the cursor; for a cursor on an implicit break that
        is the break space itself, which merges two visual lines.
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        joined = self._paragraph_text(par_y)
        offset = self._logical_cursor_offset()
        if offset >= len(joined):
            # Nothing after the cursor in this paragraph; when it floats
            # past the visible text just pull it back one cell.
            if offset > width_of(self.visual_line().text):
                self.cursor_x -= 1
                return True
            return False
        new_text = joined[:offset] + joined[offset + 1:]
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        rebuilt = wrap_text(new_text, self.max_width)
        for ln in rebuilt:
            ln.is_continuation_line = ln is not rebuilt[0]
        self.lines[par_y:last_y + 1] = rebuilt
        self._restore_cursor(par_y, min(offset, len(new_text)))
        return True

    # -- logical-line deletion (TEDI ctrl bindings) -------------------------

    def delete_to_line_start(self):
        """Kill from the start of the current logical line to the cursor.

        If the cursor already sits at the line's first character, the kill
        extends across the preceding hard break: the previous paragraph is
        joined with this one. The cursor lands at the leftmost character of
        what remains (TEDI: delete_to_line_start, ctrl-backspace).
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        offset = self._logical_cursor_offset()
        last_y = find_last_line_of_paragraph(self.lines, par_y)

        if offset > 0:
            # Cut the paragraph's own prefix before the cursor.
            joined = self._paragraph_text(par_y)
            rebuilt = wrap_text(joined[offset:], self.max_width)
            for ln in rebuilt:
                ln.is_continuation_line = ln is not rebuilt[0]
            self.lines[par_y:last_y + 1] = rebuilt
            self._restore_cursor(par_y, 0)
            return True

        # On the paragraph's first character: join with the paragraph above.
        if par_y == 0:
            return False
        prev_y = get_par_y(par_y - 1, self.lines)
        combined = (self._paragraph_text(prev_y)
                    + self._paragraph_text(par_y))
        rebuilt = wrap_text(combined, self.max_width)
        for ln in rebuilt:
            ln.is_continuation_line = ln is not rebuilt[0]
        self.lines[prev_y:last_y + 1] = rebuilt
        # TEDI parks the cursor at the leftmost character.
        self._restore_cursor(prev_y, 0)
        return True

    def delete_to_line_end(self):
        """Kill from the cursor to the end of the current logical line; the
        cursor does not move. On the line's first character the whole
        paragraph is removed and the one below moves up (TEDI:
        delete_to_line_end, ctrl-delete)."""
        par_y = get_par_y(self.cursor_y, self.lines)
        offset = self._logical_cursor_offset()
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        joined = self._paragraph_text(par_y)

        if offset >= len(joined):
            # Nothing to the right within this paragraph. When the cursor
            # floats past the visible text, pull it back one cell.
            if offset > width_of(self.visual_line().text):
                self.cursor_x -= 1
                return True
            return False

        if offset == 0:
            # Kill the entire paragraph; the next line becomes the cursor's.
            del self.lines[par_y:last_y + 1]
            if not self.lines:
                self.lines = [Line("", is_continuation=False)]
            self.cursor_y = min(par_y, len(self.lines) - 1)
            line = self.lines[self.cursor_y]
            self.cursor_x = min(self.cursor_x,
                                width_of(line.text)) if line else 0
            return True

        rebuilt = wrap_text(joined[:offset], self.max_width)
        for ln in rebuilt:
            ln.is_continuation_line = ln is not rebuilt[0]
        self.lines[par_y:last_y + 1] = rebuilt
        # The cursor keeps its logical offset; re-resolve it on the cut text.
        self._restore_cursor(par_y, min(offset, len(joined[:offset])))
        return True

    def delete_line(self):
        """Remove the whole logical line under the cursor (TEDI: delete_line,
        ctrl-k). The visual index it occupied now belongs to the next
        paragraph; the buffer keeps at least one empty line."""
        par_y = get_par_y(self.cursor_y, self.lines)
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        del self.lines[par_y:last_y + 1]
        if not self.lines:
            self.lines = [Line("", is_continuation=False)]
            self.cursor_y, self.cursor_x = 0, 0
            return True
        # TEDI keeps (x, y): same coordinates, one line up in content.
        self.cursor_y = min(par_y, len(self.lines) - 1)
        line = self.lines[self.cursor_y]
        self.cursor_x = min(self.cursor_x,
                            width_of(line.text)) if line else 0
        return True

    # -- internal helpers ----------------------------------------------------------

    def _paragraph_prefix(self):
        """Logical text before the cursor within its paragraph (chars, not cells).

        Joins the whole lines above the cursor line and the prefix of the
        cursor line itself; soft breaks join as exactly one space each.
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        parts = [self.lines[y].text for y in range(par_y, self.cursor_y)]
        line = self.lines[self.cursor_y]
        # A floating cursor clamps to the visible text of its line.
        x = min(self.cursor_x, width_of(line.text))
        parts.append(line.text[:position_in_text(line.text, x)])
        result = ""
        for part in parts:
            if part:
                result += (" " if result else "") + part
        return result

    def _paragraph_text(self, par_y):
        """Logical text of the paragraph starting at visual index par_y."""
        last_y = find_last_line_of_paragraph(self.lines, par_y)
        parts = [self.lines[par_y].text]
        for y in range(par_y + 1, last_y + 1):
            if self.lines[y] is not None:
                parts.append(" " + self.lines[y].text)
        return "".join(parts)

    def _logical_cursor_offset(self):
        """Offset of the cursor inside its paragraph's joined text.

        Counts every full line between the paragraph head and the cursor
        (its width plus the implicit soft-break space), then only as many
        cells of the cursor line as exist (a floating cursor clamps to the
        end of its visible text).
        """
        par_y = get_par_y(self.cursor_y, self.lines)
        offset = 0
        for y in range(par_y, self.cursor_y + 1):
            w = width_of(self.lines[y].text)
            if y == self.cursor_y:
                offset += min(self.cursor_x, w)
            else:
                offset += w + 1   # the implicit soft-break space
        return offset

    def _restore_cursor(self, par_y, target_offset):
        """Place the cursor at logical `target_offset` (in cells) within the
        paragraph whose head is at visual index par_y.

        Walks that one paragraph only: its head line plus each continuation
        below it, subtracting each line's width and the implicit break space
        until the offset falls on a line. Never crosses into another
        paragraph or past the end of the document.
        """
        n = len(self.lines)
        y = 0
        while True:
            idx = par_y + y
            if idx >= n or self.lines[idx] is None:
                break
            line = self.lines[idx]
            # The rebuilt paragraph starts at par_y; once we meet another
            # head below it we are outside our paragraph and must stop.
            if y > 0 and not line.is_continuation_line:
                break
            w = width_of(line.text)
            if target_offset <= w or idx == n - 1:
                self.cursor_x = min(target_offset, w)
                self.cursor_y = idx
                return
            target_offset -= w + 1   # the implicit soft-break space follows
            y += 1
        # The paragraph wrapped away entirely: land on its head.
        self.cursor_y = par_y if par_y < n else max(0, n - 1)
        self.cursor_x = 0
