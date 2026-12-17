"""
wide / narrow in CW retrace the same widths (Mark, 2026-12-16): down from
500 was 400 ... 100, 50, and back up 150, 250, 350, 450, 500.

    cd src; python3 ../tests/test_filter_steps.py .
"""
import sys, ast, textwrap
from types import SimpleNamespace
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

src = open("ubitx_cec_desktop.py").read()
tree = ast.parse(src)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
           and any(isinstance(f, ast.FunctionDef) and f.name == "_filter" for f in n.body))
ns = {}
exec(textwrap.dedent(ast.get_source_segment(src, next(
    f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == "_filter"))), ns)
consts = {n.targets[0].id: ast.literal_eval(n.value) for n in cls.body
          if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "").startswith("FILTER_")}

def app(width, mode="CWU"):
    a = SimpleNamespace(**consts)
    a.model = SimpleNamespace(locked=False, filter_hz=width, rx_vfo="a", mode_of=lambda v: mode)
    a.sdr = SimpleNamespace(set_filter=lambda w: setattr(a.model, "filter_hz", max(50, int(w))))
    return a

def walk(a, direction, n):
    seen = []
    for _ in range(n):
        ns["_filter"](a, direction); seen.append(a.model.filter_hz)
    return seen

@case("CW down from 500: 400, 300, 200, 100, 50, and no further")
def _():
    a = app(500)
    assert walk(a, -1, 6) == [400, 300, 200, 100, 50, 50], a.model.filter_hz

@case("CW back up from 50 retraces: 100, 200, 300, 400, 500, then 800")
def _():
    a = app(50)
    assert walk(a, +1, 6) == [100, 200, 300, 400, 500, 800], a.model.filter_hz

@case("an odd width (DEC's 250, a 450 from the SDR) steps onto the grid")
def _():
    assert walk(app(250), +1, 1) == [300] and walk(app(250), -1, 1) == [200]
    assert walk(app(450), +1, 1) == [500] and walk(app(450), -1, 1) == [400]

@case("above 500 still 300 a step, down stopping at 500")
def _():
    assert walk(app(1100), -1, 3) == [800, 500, 400]

@case("SSB unchanged: 300 a step")
def _():
    assert walk(app(2400, "USB"), -1, 2) == [2100, 1800]

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
