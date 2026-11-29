"""Keyboard sequence parsing: converts raw input bytes into symbolic keys.

Ported from Funky's terminal/keys.fky (used and reliable for years).
The stateful scanner handles escape sequences fragmented across reads.
"""

import unicodedata

# ── Key constants ─────────────────────────────────────────────────────────────


class Key:
    """Symbolic key constants."""

    ESCAPE = "@ESCAPE"
    RETURN = "@RETURN"
    BACKSPACE = "@BACKSPACE"
    TABULATOR = "@TABULATOR"

    CURSOR_UP = "@CURSOR_UP"
    CURSOR_DOWN = "@CURSOR_DOWN"
    CURSOR_RIGHT = "@CURSOR_RIGHT"
    CURSOR_LEFT = "@CURSOR_LEFT"

    HOME = "@HOME"
    END = "@END"
    PAGE_UP = "@PAGE_UP"
    PAGE_DOWN = "@PAGE_DOWN"
    INSERT = "@INSERT"
    DELETE = "@DELETE"

    F1 = "@F1"
    F2 = "@F2"
    F3 = "@F3"
    F4 = "@F4"
    F5 = "@F5"
    F6 = "@F6"
    F7 = "@F7"
    F8 = "@F8"
    F9 = "@F9"
    F10 = "@F10"
    F11 = "@F11"
    F12 = "@F12"

    SHIFT_TABULATOR = "@SHIFT_TABULATOR"
    SHIFT_CURSOR_UP = "@SHIFT_CURSOR_UP"
    SHIFT_CURSOR_DOWN = "@SHIFT_CURSOR_DOWN"
    SHIFT_CURSOR_RIGHT = "@SHIFT_CURSOR_RIGHT"
    SHIFT_CURSOR_LEFT = "@SHIFT_CURSOR_LEFT"
    SHIFT_HOME = "@SHIFT_HOME"
    SHIFT_END = "@SHIFT_END"
    SHIFT_PAGE_UP = "@SHIFT_PAGE_UP"
    SHIFT_PAGE_DOWN = "@SHIFT_PAGE_DOWN"
    SHIFT_INSERT = "@SHIFT_INSERT"
    SHIFT_DELETE = "@SHIFT_DELETE"

    SHIFT_F1 = "@SHIFT_F1"
    SHIFT_F2 = "@SHIFT_F2"
    SHIFT_F3 = "@SHIFT_F3"
    SHIFT_F4 = "@SHIFT_F4"
    SHIFT_F5 = "@SHIFT_F5"
    SHIFT_F6 = "@SHIFT_F6"
    SHIFT_F7 = "@SHIFT_F7"
    SHIFT_F8 = "@SHIFT_F8"
    SHIFT_F9 = "@SHIFT_F9"
    SHIFT_F10 = "@SHIFT_F10"
    SHIFT_F11 = "@SHIFT_F11"
    SHIFT_F12 = "@SHIFT_F12"

    ALT_SPACE = "@ALT_SPACE"
    ALT_RETURN = "@ALT_RETURN"
    ALT_BACKSPACE = "@ALT_BACKSPACE"
    ALT_CURSOR_UP = "@ALT_CURSOR_UP"
    ALT_CURSOR_DOWN = "@ALT_CURSOR_DOWN"
    ALT_CURSOR_RIGHT = "@ALT_CURSOR_RIGHT"
    ALT_CURSOR_LEFT = "@ALT_CURSOR_LEFT"
    ALT_HOME = "@ALT_HOME"
    ALT_END = "@ALT_END"
    ALT_PAGE_UP = "@ALT_PAGE_UP"
    ALT_PAGE_DOWN = "@ALT_PAGE_DOWN"
    ALT_INSERT = "@ALT_INSERT"
    ALT_DELETE = "@ALT_DELETE"

    ALT_A = "@ALT_A"
    ALT_B = "@ALT_B"
    ALT_C = "@ALT_C"
    ALT_D = "@ALT_D"
    ALT_E = "@ALT_E"
    ALT_F = "@ALT_F"
    ALT_G = "@ALT_G"
    ALT_H = "@ALT_H"
    ALT_I = "@ALT_I"
    ALT_J = "@ALT_J"
    ALT_K = "@ALT_K"
    ALT_L = "@ALT_L"
    ALT_M = "@ALT_M"
    ALT_N = "@ALT_N"
    ALT_O = "@ALT_O"
    ALT_P = "@ALT_P"
    ALT_Q = "@ALT_Q"
    ALT_R = "@ALT_R"
    ALT_S = "@ALT_S"
    ALT_T = "@ALT_T"
    ALT_U = "@ALT_U"
    ALT_V = "@ALT_V"
    ALT_W = "@ALT_W"
    ALT_X = "@ALT_X"
    ALT_Y = "@ALT_Y"
    ALT_Z = "@ALT_Z"

    ALT_F1 = "@ALT_F1"
    ALT_F2 = "@ALT_F2"
    ALT_F3 = "@ALT_F3"
    ALT_F4 = "@ALT_F4"
    ALT_F5 = "@ALT_F5"
    ALT_F6 = "@ALT_F6"
    ALT_F7 = "@ALT_F7"
    ALT_F8 = "@ALT_F8"
    ALT_F9 = "@ALT_F9"
    ALT_F10 = "@ALT_F10"
    ALT_F11 = "@ALT_F11"
    ALT_F12 = "@ALT_F12"

    CTRL_CURSOR_UP = "@CTRL_CURSOR_UP"
    CTRL_CURSOR_DOWN = "@CTRL_CURSOR_DOWN"
    CTRL_CURSOR_RIGHT = "@CTRL_CURSOR_RIGHT"
    CTRL_CURSOR_LEFT = "@CTRL_CURSOR_LEFT"
    CTRL_HOME = "@CTRL_HOME"
    CTRL_END = "@CTRL_END"
    CTRL_PAGE_UP = "@CTRL_PAGE_UP"
    CTRL_PAGE_DOWN = "@CTRL_PAGE_DOWN"
    CTRL_BACKSPACE = "@CTRL_BACKSPACE"
    CTRL_INSERT = "@CTRL_INSERT"
    CTRL_DELETE = "@CTRL_DELETE"

    CTRL_F1 = "@CTRL_F1"
    CTRL_F2 = "@CTRL_F2"
    CTRL_F3 = "@CTRL_F3"
    CTRL_F4 = "@CTRL_F4"
    CTRL_F5 = "@CTRL_F5"
    CTRL_F6 = "@CTRL_F6"
    CTRL_F7 = "@CTRL_F7"
    CTRL_F8 = "@CTRL_F8"
    CTRL_F9 = "@CTRL_F9"
    CTRL_F10 = "@CTRL_F10"
    CTRL_F11 = "@CTRL_F11"
    CTRL_F12 = "@CTRL_F12"

    CTRL_ALT_HOME = "@CTRL_ALT_HOME"
    CTRL_ALT_END = "@CTRL_ALT_END"

    CTRL_ALT_A = "@CTRL_ALT_A"
    CTRL_ALT_B = "@CTRL_ALT_B"
    CTRL_ALT_C = "@CTRL_ALT_C"
    CTRL_ALT_D = "@CTRL_ALT_D"
    CTRL_ALT_E = "@CTRL_ALT_E"
    CTRL_ALT_F = "@CTRL_ALT_F"
    CTRL_ALT_G = "@CTRL_ALT_G"
    CTRL_ALT_H = "@CTRL_ALT_H"
    CTRL_ALT_I = "@CTRL_ALT_I"
    CTRL_ALT_J = "@CTRL_ALT_J"
    CTRL_ALT_K = "@CTRL_ALT_K"
    CTRL_ALT_L = "@CTRL_ALT_L"
    CTRL_ALT_M = "@CTRL_ALT_M"
    CTRL_ALT_N = "@CTRL_ALT_N"
    CTRL_ALT_O = "@CTRL_ALT_O"
    CTRL_ALT_P = "@CTRL_ALT_P"
    CTRL_ALT_Q = "@CTRL_ALT_Q"
    CTRL_ALT_R = "@CTRL_ALT_R"
    CTRL_ALT_S = "@CTRL_ALT_S"
    CTRL_ALT_T = "@CTRL_ALT_T"
    CTRL_ALT_U = "@CTRL_ALT_U"
    CTRL_ALT_V = "@CTRL_ALT_V"
    CTRL_ALT_W = "@CTRL_ALT_W"
    CTRL_ALT_X = "@CTRL_ALT_X"
    CTRL_ALT_Y = "@CTRL_ALT_Y"
    CTRL_ALT_Z = "@CTRL_ALT_Z"

    SHIFT_CTRL_CURSOR_UP = "@SHIFT_CTRL_CURSOR_UP"
    SHIFT_CTRL_CURSOR_DOWN = "@SHIFT_CTRL_CURSOR_DOWN"
    SHIFT_CTRL_CURSOR_RIGHT = "@SHIFT_CTRL_CURSOR_RIGHT"
    SHIFT_CTRL_CURSOR_LEFT = "@SHIFT_CTRL_CURSOR_LEFT"
    SHIFT_CTRL_PAGE_UP = "@SHIFT_CTRL_PAGE_UP"
    SHIFT_CTRL_PAGE_DOWN = "@SHIFT_CTRL_PAGE_DOWN"
    SHIFT_CTRL_HOME = "@SHIFT_CTRL_HOME"
    SHIFT_CTRL_END = "@SHIFT_CTRL_END"

    CTRL_SPACE = "@CTRL_SPACE"
    CTRL_A = "@CTRL_A"
    CTRL_B = "@CTRL_B"
    CTRL_C = "@CTRL_C"
    CTRL_D = "@CTRL_D"
    CTRL_E = "@CTRL_E"
    CTRL_F = "@CTRL_F"
    CTRL_G = "@CTRL_G"
    CTRL_J = "@CTRL_J"
    CTRL_K = "@CTRL_K"
    CTRL_L = "@CTRL_L"
    CTRL_M = "@CTRL_M"
    CTRL_N = "@CTRL_N"
    CTRL_O = "@CTRL_O"
    CTRL_P = "@CTRL_P"
    CTRL_Q = "@CTRL_Q"
    CTRL_R = "@CTRL_R"
    CTRL_S = "@CTRL_S"
    CTRL_T = "@CTRL_T"
    CTRL_U = "@CTRL_U"
    CTRL_V = "@CTRL_V"
    CTRL_W = "@CTRL_W"
    CTRL_X = "@CTRL_X"
    CTRL_Y = "@CTRL_Y"
    CTRL_Z = "@CTRL_Z"

    NEW_WINDOW_SIZE = "@NEW_WINDOW_SIZE"
    MOUSE_CLICK = "@MOUSE_CLICK"
    MOUSE_RELEASE = "@MOUSE_RELEASE"


# ── Lookup tables (from Funky's keys.fky) ─────────────────────────────────────

CSI_TABLE = {
    "A": Key.CURSOR_UP,
    "B": Key.CURSOR_DOWN,
    "C": Key.CURSOR_RIGHT,
    "D": Key.CURSOR_LEFT,
    "F": Key.END,
    "4~": Key.END,  # for "screen" utility
    "H": Key.HOME,
    "1~": Key.HOME,  # for "screen" utility
    "2~": Key.INSERT,
    "3~": Key.DELETE,
    "5~": Key.PAGE_UP,
    "6~": Key.PAGE_DOWN,
    "15~": Key.F5,
    "17~": Key.F6,
    "18~": Key.F7,
    "19~": Key.F8,
    "20~": Key.F9,
    "21~": Key.F10,
    "23~": Key.F11,
    "24~": Key.F12,
    "Z": Key.SHIFT_TABULATOR,
    "1;2A": Key.SHIFT_CURSOR_UP,
    "1;2B": Key.SHIFT_CURSOR_DOWN,
    "1;2C": Key.SHIFT_CURSOR_RIGHT,
    "1;2D": Key.SHIFT_CURSOR_LEFT,
    "1;2F": Key.SHIFT_END,
    "1;2H": Key.SHIFT_HOME,
    "5;2~": Key.SHIFT_PAGE_UP,
    "6;2~": Key.SHIFT_PAGE_DOWN,
    "3;2~": Key.SHIFT_DELETE,
    "1;2P": Key.SHIFT_F1,
    "1;2Q": Key.SHIFT_F2,
    "1;2R": Key.SHIFT_F3,
    "1;2S": Key.SHIFT_F4,
    "15;2~": Key.SHIFT_F5,
    "17;2~": Key.SHIFT_F6,
    "18;2~": Key.SHIFT_F7,
    "19;2~": Key.SHIFT_F8,
    "20;2~": Key.SHIFT_F9,
    "21;2~": Key.SHIFT_F10,
    "23;2~": Key.SHIFT_F11,
    "24;2~": Key.SHIFT_F12,
    "1;3A": Key.ALT_CURSOR_UP,
    "1;3B": Key.ALT_CURSOR_DOWN,
    "1;3C": Key.ALT_CURSOR_RIGHT,
    "1;3D": Key.ALT_CURSOR_LEFT,
    "1;3F": Key.ALT_END,
    "1;3H": Key.ALT_HOME,
    "5;3~": Key.ALT_PAGE_UP,
    "6;3~": Key.ALT_PAGE_DOWN,
    "2;3~": Key.ALT_INSERT,
    "3;3~": Key.ALT_DELETE,
    "1;3P": Key.ALT_F1,
    "1;3Q": Key.ALT_F2,
    "1;3R": Key.ALT_F3,
    "1;3S": Key.ALT_F4,
    "15;3~": Key.ALT_F5,
    "17;3~": Key.ALT_F6,
    "18;3~": Key.ALT_F7,
    "19;3~": Key.ALT_F8,
    "20;3~": Key.ALT_F9,
    "21;3~": Key.ALT_F10,
    "23;3~": Key.ALT_F11,
    "24;3~": Key.ALT_F12,
    "1;5A": Key.CTRL_CURSOR_UP,
    "1;5B": Key.CTRL_CURSOR_DOWN,
    "1;5C": Key.CTRL_CURSOR_RIGHT,
    "1;5D": Key.CTRL_CURSOR_LEFT,
    "1;5F": Key.CTRL_END,
    "1;5H": Key.CTRL_HOME,
    "2;5~": Key.CTRL_INSERT,
    "1;6A": Key.SHIFT_CTRL_CURSOR_UP,
    "1;6B": Key.SHIFT_CTRL_CURSOR_DOWN,
    "1;6C": Key.SHIFT_CTRL_CURSOR_RIGHT,
    "1;6D": Key.SHIFT_CTRL_CURSOR_LEFT,
    "5;6~": Key.SHIFT_CTRL_PAGE_UP,
    "6;6~": Key.SHIFT_CTRL_PAGE_DOWN,
    "1;6F": Key.SHIFT_CTRL_END,
    "1;6H": Key.SHIFT_CTRL_HOME,
    "5;5~": Key.CTRL_PAGE_UP,
    "6;5~": Key.CTRL_PAGE_DOWN,
    "3;5~": Key.CTRL_DELETE,
    "1;7F": Key.CTRL_ALT_END,
    "1;7H": Key.CTRL_ALT_HOME,
    "1;5P": Key.CTRL_F1,
    "1;5Q": Key.CTRL_F2,
    "1;5R": Key.CTRL_F3,
    "1;5S": Key.CTRL_F4,
    "15;5~": Key.CTRL_F5,
    "17;5~": Key.CTRL_F6,
    "18;5~": Key.CTRL_F7,
    "19;5~": Key.CTRL_F8,
    "20;5~": Key.CTRL_F9,
    "21;5~": Key.CTRL_F10,
    "23;5~": Key.CTRL_F11,
    "24;5~": Key.CTRL_F12,
}


ESCAPE_SEQUENCES = [
    # Ordered list of (sequence, key) — first match wins (as in Funky).
    (" ", Key.ALT_SPACE),
    ("\r", Key.ALT_RETURN),
    ("\x01", Key.CTRL_ALT_A),
    ("\x02", Key.CTRL_ALT_B),
    ("\x03", Key.CTRL_ALT_C),
    ("\x04", Key.CTRL_ALT_D),
    ("\x05", Key.CTRL_ALT_E),
    ("\x06", Key.CTRL_ALT_F),
    ("\x07", Key.CTRL_ALT_G),
    ("\x08", Key.CTRL_ALT_H),
    ("\t", Key.CTRL_ALT_I),
    ("\n", Key.CTRL_ALT_J),
    ("\x0b", Key.CTRL_ALT_K),
    ("\x0c", Key.CTRL_ALT_L),
    ("\r", Key.CTRL_ALT_M),   # unreachable: shadowed by ALT_RETURN above (as in Funky)
    ("\x0e", Key.CTRL_ALT_N),
    ("\x0f", Key.CTRL_ALT_O),
    ("\x10", Key.CTRL_ALT_P),
    ("\x11", Key.CTRL_ALT_Q),
    ("\x12", Key.CTRL_ALT_R),
    ("\x13", Key.CTRL_ALT_S),
    ("\x14", Key.CTRL_ALT_T),
    ("\x15", Key.CTRL_ALT_U),
    ("\x16", Key.CTRL_ALT_V),
    ("\x17", Key.CTRL_ALT_W),
    ("\x18", Key.CTRL_ALT_X),
    ("\x19", Key.CTRL_ALT_Y),
    ("\x1a", Key.CTRL_ALT_Z),
    ("OA", Key.CURSOR_UP),
    ("OB", Key.CURSOR_DOWN),
    ("OC", Key.CURSOR_RIGHT),
    ("OD", Key.CURSOR_LEFT),
    ("OF", Key.END),
    ("OH", Key.HOME),
    ("OP", Key.F1),
    ("OQ", Key.F2),
    ("OR", Key.F3),
    ("OS", Key.F4),
    ("a", Key.ALT_A),
    ("b", Key.ALT_B),
    ("c", Key.ALT_C),
    ("d", Key.ALT_D),
    ("e", Key.ALT_E),
    ("f", Key.ALT_F),
    ("g", Key.ALT_G),
    ("h", Key.ALT_H),
    ("i", Key.ALT_I),
    ("j", Key.ALT_J),
    ("k", Key.ALT_K),
    ("l", Key.ALT_L),
    ("m", Key.ALT_M),
    ("n", Key.ALT_N),
    ("o", Key.ALT_O),
    ("p", Key.ALT_P),
    ("q", Key.ALT_Q),
    ("r", Key.ALT_R),
    ("s", Key.ALT_S),
    ("t", Key.ALT_T),
    ("u", Key.ALT_U),
    ("v", Key.ALT_V),
    ("w", Key.ALT_W),
    ("x", Key.ALT_X),
    ("y", Key.ALT_Y),
    ("z", Key.ALT_Z),
    ("\x7f", Key.ALT_BACKSPACE),
]


CTRL_KEYS = [
    Key.CTRL_SPACE,  # 0x00
    Key.CTRL_A,      # 0x01
    Key.CTRL_B,      # 0x02
    Key.CTRL_C,      # 0x03
    Key.CTRL_D,      # 0x04
    Key.CTRL_E,      # 0x05
    Key.CTRL_F,      # 0x06
    Key.CTRL_G,      # 0x07
    Key.CTRL_BACKSPACE,  # 0x08
    Key.TABULATOR,   # 0x09
    Key.CTRL_J,      # 0x0a
    Key.CTRL_K,      # 0x0b
    Key.CTRL_L,      # 0x0c
    Key.CTRL_M,      # 0x0d
    Key.CTRL_N,      # 0x0e
    Key.CTRL_O,      # 0x0f
    Key.CTRL_P,      # 0x10
    Key.CTRL_Q,      # 0x11
    Key.CTRL_R,      # 0x12
    Key.CTRL_S,      # 0x13
    Key.CTRL_T,      # 0x14
    Key.CTRL_U,      # 0x15
    Key.CTRL_V,      # 0x16
    Key.CTRL_W,      # 0x17
    Key.CTRL_X,      # 0x18
    Key.CTRL_Y,      # 0x19
    Key.CTRL_Z,      # 0x1a
]


# ── Stateful scanner class ────────────────────────────────────────────────────


class KeyScanner:
    """Converts raw terminal input bytes into symbolic keys.

    Maintains internal state to handle escape sequences fragmented across reads.
    The backspace character is configurable (default 0x7f/DEL).
    """

    def __init__(self, backspace_character='\x7f'):
        self.backspace_char = backspace_character
        self._esc_state = None  # None, 'csi', or 'escape_seq'
        self._buffer = []

    def feed(self, data):
        """Feed raw bytes or string; returns list of keys/characters.

        Args:
            data: bytes or str from terminal read()

        Returns:
            List of Key constants (strings) and/or printable characters
        """
        if isinstance(data, bytes):
            text = data.decode('utf-8', errors='replace')
        else:
            text = data

        keys = []

        for ch in text:
            # Handle escape sequences in progress
            if self._esc_state is not None:
                key = self._process_esc_char(ch)
                if key is not None:
                    keys.append(key)
                continue

            # Regular character processing
            key = self._process_regular_char(ch)
            if key is not None:
                keys.append(key)

        return keys

    def _process_regular_char(self, ch):
        """Process a non-escape character."""
        if ch == '\r':
            return Key.RETURN

        if ch == self.backspace_char:
            return Key.BACKSPACE

        # For terminals that switch BACKSPACE and CTRL_BACKSPACE
        # (0x7f when backspace_char is set to something else)
        if ch == '\x7f':
            return Key.CTRL_BACKSPACE

        if ch == '\x1b':
            self._esc_state = 'escape_seq'
            self._buffer = []
            return None

        # Control characters (0x00-0x1A) — Funky: chr <= '@26;' = decimal 26.
        code = ord(ch)
        if code <= 0x1a:
            if ch == self.backspace_char:
                return Key.BACKSPACE
            # Map to CTRL_KEYS list (indexed by code point).
            return CTRL_KEYS[code]

        # Skip unprintable
        if ch < ' ':
            return None

        # Skip zero-width characters (combining marks, etc.)
        if unicodedata.combining(ch):
            return None

        # Printable character
        return ch

    def _process_esc_char(self, ch):
        """Process a character within an escape sequence (buf excludes ESC).

        Returns None while more data is still needed; returns a Key constant
        when complete (None to drop an unrecognised sequence).
        """
        self._buffer.append(ch)
        buf = ''.join(self._buffer)

        # CSI sequences: ESC [ params final-byte — e.g. 1;5A, 8;24;80t.
        # Once '[' is seen we stay in CSI mode until the final byte.
        if buf[0] == '[' and len(buf) >= 2:
            if _is_csi_terminator(buf[-1]):
                self._esc_state = None
                return self._resolve_csi_sequence(buf[1:])
            return None  # still accumulating parameters

        # Simple sequences (ESC + char(s)): ALT keys, app-mode arrows OA..OS.
        for seq, key in ESCAPE_SEQUENCES:
            if buf == seq:
                self._esc_state = None
                return key

        # Longest simple pattern is 2 chars; beyond that nothing can match.
        if len(buf) < 2:
            return None  # may still become e.g. 'OA'
        self._esc_state = None
        return None  # unrecognised — drop

    def _resolve_csi_sequence(self, seq):
        """Resolve a complete CSI body (text between ESC[ and the final byte)."""
        # Window size change report: 8;<height>;<width>t
        if seq.startswith('8;') and seq.endswith('t'):
            parts = seq[2:-1].split(';')
            if len(parts) == 2:
                try:
                    height, width = int(parts[0]), int(parts[1])
                    return (Key.NEW_WINDOW_SIZE, width, height)
                except ValueError:
                    pass
        # Regular key lookup; unknown sequences are dropped silently.
        return CSI_TABLE.get(seq)


def _is_csi_terminator(ch):
    """Check if character terminates a CSI sequence."""
    return ch.isalpha() or ch == '~'


# ── Convenience function (stateless, for simple cases) ────────────────────────


def extract_keys(input_data, backspace_char='\x7f'):
    """One-shot extraction of keys from complete input (for testing).

    For interactive use with fragmented reads, use KeyScanner instead.
    """
    scanner = KeyScanner(backspace_char)
    return scanner.feed(input_data)
