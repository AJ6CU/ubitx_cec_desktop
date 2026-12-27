"""
While the rig transmits, the SDR's RF gain drops to the bottom of its range
and comes back on receive, so leakage past the T/R switch doesn't overload it.

    cd src; python3 ../tests/test_quiet_on_tx.py .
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

src = open("sdr_link.py").read()
tree = ast.parse(src)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SDR_Link")
fns = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}

class Cfg:
    quiet = "True"
    def get_SDR_Quiet_On_TX(self): return self.quiet
cfg = Cfg()
ns = {"console": SimpleNamespace(warn=lambda *a: None, debug=lambda *a: None),
      "gv": SimpleNamespace(config=cfg)}
for name in ("_quiet_on_tx_wanted", "_quiet_on_transmit", "_restore_tx_gain"):
    assert name in fns, f"sdr_link has no {name}"
    exec(textwrap.dedent(ast.get_source_segment(src, fns[name])), ns)

class Controller:
    def __init__(self, gain=40, rng=(0, 100)):
        self.rf_gain, self.rng, self.calls = gain, rng, []
    def set_rf_gain(self, g): self.rf_gain = g; self.calls.append(g)
    def rf_gain_range(self): return self.rng

class Link:
    def __init__(self, gain=40, rf=True, auto=False, rng=(0, 100)):
        self.controller = Controller(gain, rng)
        self._model = SimpleNamespace(transmitting=False)
        self.connected, self.has_rf_gain, self.rf_gain_auto = True, rf, auto
    def rf_gain_range(self): return self.controller.rng
    def tx(self, on):
        self._model.transmitting = on
        self._quiet_on_transmit()
for name in ("_quiet_on_tx_wanted", "_quiet_on_transmit", "_restore_tx_gain"):
    setattr(Link, name, ns[name])

@case("transmit lowers the gain to the bottom of the range; receive puts it back")
def _():
    l = Link(40); l.tx(True)
    assert l.controller.rf_gain == 0, l.controller.rf_gain
    l.tx(False)
    assert l.controller.rf_gain == 40, l.controller.rf_gain

@case("SDRangel-style range in dB: drops to its own minimum")
def _():
    l = Link(30, rng=(-10, 50)); l.tx(True)
    assert l.controller.rf_gain == -10
    l.tx(False); assert l.controller.rf_gain == 30

@case("staying in transmit sends the change only once")
def _():
    l = Link(40)
    for _ in range(5): l.tx(True)
    for _ in range(5): l.tx(False)
    assert l.controller.calls == [0, 40], l.controller.calls

@case("no RF gain control (SDR++, Gqrx): nothing is sent")
def _():
    l = Link(40, rf=False); l.tx(True); l.tx(False)
    assert l.controller.calls == []

@case("auto gain on: left alone")
def _():
    l = Link(40, auto=True); l.tx(True); l.tx(False)
    assert l.controller.calls == []

@case("gain unknown or already at minimum: left alone")
def _():
    l = Link(None); l.tx(True); l.tx(False)
    assert l.controller.calls == []
    l = Link(0); l.tx(True); l.tx(False)
    assert l.controller.calls == []

@case("setting off: left alone")
def _():
    cfg.quiet = "False"
    try:
        l = Link(40); l.tx(True); l.tx(False)
        assert l.controller.calls == []
    finally:
        cfg.quiet = "True"

@case("shutdown while transmitting restores the gain")
def _():
    l = Link(40); l.tx(True)
    l._restore_tx_gain()
    assert l.controller.rf_gain == 40
    l.tx(False)
    assert l.controller.calls == [0, 40], l.controller.calls

@case("SDR lost while transmitting: nothing restored to a dead link")
def _():
    l = Link(40); l.tx(True)
    l.connected = False; l._tx_saved_gain = None
    l.tx(False)
    assert l.controller.calls == [0]

@case("follow() and shutdown() call the new methods")
def _():
    seg = lambda n: ast.get_source_segment(src, fns[n])
    assert "_quiet_on_transmit()" in seg("follow")
    assert "_restore_tx_gain()" in seg("shutdown")
    assert "_tx_saved_gain = None" in seg("_lost")

@case("not during the calibration: the gain is kept while it measures the carrier")
def _():
    l = Link(40); l._calibrating = True
    l.tx(True)
    assert l.controller.rf_gain == 40 and l.controller.calls == [], l.controller.calls
    l.tx(False)
    assert l.controller.rf_gain == 40

print("\n".join(out))
sys.exit(1 if any(o.startswith("FAIL") for o in out) else 0)
