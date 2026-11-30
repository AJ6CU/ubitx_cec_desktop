"""
FIX (2026-11-29): a level just set (RF gain, volume, squelch) is given time
to read back -- against an SDR that applies a change a moment late, as an
SDRplay RSP's gain does.

    cd src && python3 ../tests/test_level_settle.py
"""
import sys, types, io, contextlib, time
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import rigctl_sdr, sdr_programs
from rigctl_client import Reply

rigctl_sdr.RigctlSDR.LEVEL_SETTLE_SECONDS = 0.2

class FakeSdr:
    """RF and AF levels, applied `delay` seconds after they are set."""
    def __init__(self, delay):
        self.delay, self.levels, self.pending = delay, {"RF": 0.72, "AF": 0.5}, []
    def connect(self, h, p): return True
    def close(self): pass
    connected = True
    def _apply(self):
        now = time.monotonic()
        for item in [p for p in self.pending if p[0] <= now]:
            self.levels[item[1]] = item[2]; self.pending.remove(item)
    def query(self, c, lines=1):
        self._apply(); c = c.strip()
        if c == "f": return Reply(True, ["14030000"])
        if c == "m": return Reply(True, ["CW", "500"])
        if c.startswith("l ") and c[2:] in self.levels:
            return Reply(True, [f"{self.levels[c[2:]]:.6f}"])
        return Reply(False, code=-11)
    def command(self, c):
        parts = c.split()
        if parts[0] == "L" and parts[1] in self.levels:
            self.pending.append((time.monotonic() + self.delay, parts[1], float(parts[2])))
        return Reply(True)

class Root:
    def after(self, ms, fn): return 1
    def after_cancel(self, i): pass

def make(delay):
    prof = sdr_programs.profile_for("sdroxide")
    prof = types.SimpleNamespace(**{**vars(prof), "settle_seconds": 0, "known_missing": set()})
    sdr = rigctl_sdr.RigctlSDR(Root(), prof)
    sdr._client = FakeSdr(delay)
    seen = []
    sdr.on_rf_gain = lambda: seen.append(sdr.rf_gain)
    with contextlib.redirect_stdout(io.StringIO()):
        sdr.discover()
    return sdr, seen

def poll(sdr, n=1, wait=0.03):
    for _ in range(n):
        time.sleep(wait)
        with contextlib.redirect_stdout(io.StringIO()):
            sdr._poll()

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

@case("RF gain set, applied late: the old value read meanwhile doesn't move the knob back")
def _():
    sdr, seen = make(delay=0.1)
    assert rigctl_sdr.RF_GAIN in sdr.capabilities and sdr.rf_gain == 72, sdr.rf_gain
    sdr.set_rf_gain(44)
    poll(sdr, 2)                                   # still 72 in the SDR
    assert sdr.rf_gain == 44 and 72 not in seen, (sdr.rf_gain, seen)
    poll(sdr, 4)                                   # applied
    assert sdr.rf_gain == 44 and 72 not in seen, (sdr.rf_gain, seen)

@case("an SDR that applies at once: the read-back ends the wait, nothing changes")
def _():
    sdr, seen = make(delay=0)
    sdr.set_rf_gain(44)
    poll(sdr, 1)
    assert sdr.rf_gain == 44 and seen == [] and "rf_gain" not in sdr._settling, (sdr.rf_gain, seen, sdr._settling)

@case("a change in the SDR itself, long after: still followed")
def _():
    sdr, seen = make(delay=0)
    sdr.set_rf_gain(44)
    poll(sdr, 1)
    sdr._client.levels["RF"] = 0.30
    poll(sdr, 1)
    assert sdr.rf_gain == 30 and seen == [30], (sdr.rf_gain, seen)

@case("the volume likewise")
def _():
    sdr, _ = make(delay=0.1)
    if rigctl_sdr.VOLUME in sdr.capabilities:
        sdr.set_level("AF", 0.8)
        poll(sdr, 2)
        assert abs(sdr.volume - 0.8) < 1e-6, sdr.volume

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
