"""
Message boxes come up in front of a main window kept on top: "on top" is
taken off the main window while the box is up and put back after (Mark,
2026-12-16: Delete set's question opened behind the window -- a "hang").

    cd src; python3 ../tests/test_dialogs_on_top.py .
"""
import sys
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

class Root:
    def __init__(self, top): self.top = top
    def attributes(self, name, value=None):
        assert name == "-topmost"
        if value is None: return int(self.top)
        self.top = bool(value)
    def _root(self): return self

class Dialog:                         # a Toplevel whose root is the app
    def __init__(self, root): self.root = root
    def _root(self): return self.root

seen = []
class Box:
    @staticmethod
    def askyesno(title, message, master=None, **kw):
        seen.append(master._root().top); return True
    @staticmethod
    def showinfo(title, message, master=None):
        seen.append(master._root().top); raise RuntimeError("closed")

try:
    from dialogs_on_top import over_top
except ImportError:
    over_top = None

@case("kept on top: off while the box is up, back on after")
def _():
    assert over_top, "no dialogs_on_top"
    root = Root(True); seen.clear()
    assert over_top(Box).askyesno("Delete", "Sure?", master=root) is True
    assert seen == [False] and root.top is True, (seen, root.top)

@case("a box over a dialog: the app's main window is the one let down")
def _():
    root = Root(True); seen.clear()
    over_top(Box).askyesno("x", "y", master=Dialog(root))
    assert seen == [False] and root.top is True, (seen, root.top)

@case("put back even when the box raises")
def _():
    root = Root(True)
    try: over_top(Box).showinfo("x", "y", master=root)
    except RuntimeError: pass
    assert root.top is True

@case("not kept on top: left alone")
def _():
    root = Root(False); seen.clear()
    over_top(Box).askyesno("x", "y", master=root)
    assert seen == [False] and root.top is False

@case("the app's message boxes all go through it")
def _():
    app = open("ubitx_cec_desktop.py").read()
    assert "sCTkMessagebox = over_top(sCTkMessagebox)" in app

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
