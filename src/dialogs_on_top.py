#!/usr/bin/python3
"""
dialogs_on_top -- the app's message boxes, in front of a window kept on top.

FIX (2026-12-16): DELETE SET "HUNG" (Mark). With Setup's "Keep on top" on,
the main window is topmost; sCTkMessagebox makes its box topmost too, but on
the Mac it still opened BEHIND the main window. The box takes the input
(grab) and waits, so the app looked frozen with nothing on screen to answer.
The same happened to the CHIRP import's message.

over_top(sCTkMessagebox) gives the same methods (askyesno, showinfo, ...).
Each call takes "on top" off the app's main window while the box is up and
puts it back after, whatever the answer. With "Keep on top" off nothing
changes.
"""


class over_top:
    def __init__(self, messagebox):
        self._box = messagebox

    def __getattr__(self, name):
        real = getattr(self._box, name)
        if not callable(real):
            return real

        def call(*args, **kwargs):
            master = kwargs.get("master") or kwargs.get("parent")
            root, was = None, False
            try:
                root = master._root() if master is not None else None
                was = bool(root.attributes("-topmost")) if root is not None else False
                if was:
                    root.attributes("-topmost", False)
            except Exception:
                root, was = None, False
            try:
                return real(*args, **kwargs)
            finally:
                if was:
                    try:
                        root.attributes("-topmost", True)
                    except Exception:
                        pass
        return call
