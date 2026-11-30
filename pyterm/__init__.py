"""pyterm — a simple, modern Python terminal library for konsole and
gnome-terminal (and their derivatives).

Truecolour, full VT escapes, UTF-8. See concepts/pyterm.txt for the design.
"""

from pyterm.colors import *  # noqa: F401,F403
from pyterm.colors import __all__ as _colour_names
from pyterm.terminal import Terminal, char_width, display_width
from pyterm.window import Window
from pyterm.keys import Key, KeyScanner
from pyterm.editor import Editor
from pyterm.edit_window import EditWindow

__all__ = ["Terminal", "Window", "EditWindow", "Key", "KeyScanner", "Editor",
           "char_width", "display_width"] + list(_colour_names)
