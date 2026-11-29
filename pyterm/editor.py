"""Single-line text editor with basic key handling.

The Editor manages a text buffer and renders it to a pyterm Window.
Currently supports: printable characters, BACKSPACE, and RETURN (submission).
More keys (cursor movement, multi-line) will be added over time.

Keys come from pyterm.keys.KeyScanner as symbolic Key constants or plain
characters — the editor never deals with raw escape bytes itself.
"""

from pyterm.keys import Key


class Editor:
    """Single-line text editor with basic key handling."""

    def __init__(self, term, top_row, prompt="❯ ", submit_callback=None):
        """Initialize the editor.

        Args:
            term: Terminal instance from pyterm
            top_row: The row number (1-based) where this editor renders
                     (a 1-row band — see Terminal.window)
            prompt: The prompt string displayed before the input text
            submit_callback: Optional callback called when RETURN is pressed;
                            receives the submitted text as argument
        """
        self.term = term
        self.window = term.window(top_row, top_row)  # Single-row band
        self.prompt = prompt
        self.buffer = ""
        self.submitted_text = None
        self.submit_callback = submit_callback

    def handle_key(self, key):
        """Process one key.

        Args:
            key: Either a Key constant (Key.BACKSPACE, Key.RETURN, ...) or a
                 printable character string — as produced by KeyScanner.

        Returns:
            Tuple of (changed, submitted):
                changed: bool - the display should be updated
                submitted: bool - RETURN was pressed and text was submitted
        """
        changed = False
        submitted = False

        # BACKSPACE: remove last character
        if key == Key.BACKSPACE:
            if self.buffer:
                self.buffer = self.buffer[:-1]
                changed = True

        # RETURN: submit the current buffer
        elif key == Key.RETURN:
            submitted = True
            text, self.buffer = self.buffer, ""
            if self.submit_callback and text:
                self.submit_callback(text)
            self.submitted_text = text
            changed = True

        # Printable characters: add to buffer
        elif isinstance(key, str) and len(key) == 1 and key.isprintable():
            self.buffer += key
            changed = True

        return changed, submitted

    def get_text(self):
        """Get the current text in the editor (not yet submitted)."""
        return self.buffer

    def set_text(self, text):
        """Set the current text without submitting."""
        self.buffer = text

    def render(self):
        """Redraw the input line.

        The 1-row band uses the ticker model: if prompt+buffer overflow the
        width, content scrolls left within the band — the user always sees
        the end of their input and the cursor sits right after it.
        """
        with self.term.lock:
            # Park at the start of the band and clear stale pixels.
            self.window.row, self.window.col = self.window.top, 1
            self.window.activate()
            self.term.clear_line()
            # Write prompt + buffer; the position model tracks the cursor.
            self.term.print(self.prompt + self.buffer)
            self.window.row, self.window.col = self.term.row, self.term.col

    def focus(self):
        """Make the real terminal cursor visible (input mode)."""
        self.term.show_cursor()

    def blur(self):
        """Hide the real terminal cursor (AI-output mode)."""
        self.term.hide_cursor()

    def resize(self):
        """Handle terminal resize by re-rendering."""
        self.render()
