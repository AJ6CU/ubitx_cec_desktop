"""
FIX (2026-11-29): the RF gain over rigctl, against an SDR that rounds the
level to coarse steps -- as SDRoxide Brown does with an SDRplay RSP's LNA
states (Mark's RSPdx: 90 read back as 83, 80 as 83).

    cd src && python3 ../tests/test_rf_steps.py
"""
import sys, types, io, contextlib
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import time
import rigctl_sdr, sdr_programs
from rigctl_client import Reply

rigctl_sdr.RigctlSDR.LEVEL_SETTLE_SECONDS = 0.05      # the window, shortened

class FakeRsp:
    """RF level rounded to the nearest of `states` steps, applied at once."""
    def __init__(self, states=6, level=5 / 6):
        self.states, self.level, self.sent = states, level, []
    def connect(self, h, p): return True
    def close(self): pass
    connected = True
    def query(self, c, lines=1):
        c = c.strip()
        if c == "f": return Reply(True, ["14030000"])
        if c == "m": return Reply(True, ["CW", "500"])
        if c == "l RF": return Reply(True, [f"{self.level:.6f}"])
        return Reply(False, code=-11)
    def command(self, c):
        self.sent.append(c); parts = c.split()
        if parts[:2] == ["L", "RF"]:
            self.level = round(float(parts[2]) * self.states) / self.states
        return Reply(True)

class Root:
    def after(self, ms, fn): return 1
    def after_cancel(self, i): pass

def make(states=6, level=5 / 6, coarse=True):
    prof = sdr_programs.profile_for("sdroxide")
    prof = types.SimpleNamespace(**{**vars(prof), "settle_seconds": 0, "known_missing": set()})
    sdr = rigctl_sdr.RigctlSDR(Root(), prof)
    sdr._client = FakeRsp(states, level) if coarse else FakeRsp(100, level)
    seen = []
    sdr.on_rf_gain = lambda: seen.append(sdr.rf_gain)
    with contextlib.redirect_stdout(io.StringIO()):
        sdr.discover()
    return sdr, seen

def poll(sdr, n=1, wait=0.06):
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

@case("a small step up is asked again further until the SDR moves")
def _():
    sdr, seen = make()
    assert rigctl_sdr.RF_GAIN in sdr.capabilities and sdr.rf_gain == 83, sdr.rf_gain
    sdr.set_rf_gain(85)                       # rounded back to 5/6
    poll(sdr, 6)
    assert sdr.rf_gain == 100 and seen[-1] == 100, (sdr.rf_gain, seen, sdr._client.sent)

@case("a small step down likewise")
def _():
    sdr, seen = make()
    sdr.set_rf_gain(81)
    poll(sdr, 6)
    assert sdr.rf_gain == 67 and seen[-1] == 67, (sdr.rf_gain, seen, sdr._client.sent)

@case("the step is learned, so the next click goes one real step")
def _():
    sdr, _ = make()
    sdr.set_rf_gain(81)
    poll(sdr, 6)
    assert sdr._rf_states == 6, sdr._rf_states
    steps = sdr.rf_gain_steps()
    assert steps == [0.0, 17.0, 33.0, 50.0, 67.0, 83.0, 100.0], steps

@case("rounded back is not reported while it is asked again (no bounce)")
def _():
    sdr, seen = make()
    sdr.set_rf_gain(85)
    poll(sdr, 1)
    assert 83 not in seen, seen

@case("an SDR that takes every percent learns nothing and keeps 2 % steps")
def _():
    sdr, seen = make(coarse=False, level=0.5)
    sdr.set_rf_gain(52)
    poll(sdr, 3)
    assert sdr.rf_gain == 52 and sdr._rf_states is None, (sdr.rf_gain, sdr._rf_states)
    assert sdr.rf_gain_steps() == [float(p) for p in range(0, 101, 2)]

@case("disconnect forgets the learned step")
def _():
    sdr, _ = make()
    sdr.set_rf_gain(81); poll(sdr, 6)
    sdr.disconnect()
    assert sdr._rf_states is None and sdr._rf_ask is None

@case("eighteen states: learned from the raw levels, not the rounded percentages")
def _():
    sdr, seen = make(states=18, level=15 / 18)
    sdr.set_rf_gain(85)
    poll(sdr, 6)
    assert sdr._rf_states == 18 and sdr.rf_gain == 89, (sdr._rf_states, sdr.rf_gain, sdr._client.sent)

@case("a big move read back unmoved is the SDR still applying it: not asked again")
def _():
    sdr, seen = make()
    sdr._client.command = (lambda c, f=sdr._client: (f.sent.append(c), Reply(True))[1])  # never applies
    sdr._client.sent.clear()
    sdr.set_rf_gain(44)
    poll(sdr, 4)
    sends = [c for c in sdr._client.sent if c.startswith("L RF")]
    assert sends == ["L RF 0.44"], sends

@case("a level just set is not undone by the old value read before it applies")
def _():
    sdr, seen = make(coarse=False, level=0.72)
    sdr._client.command = (lambda c, f=sdr._client: (f.sent.append(c), Reply(True))[1])  # slow
    sdr.set_rf_gain(44)
    poll(sdr, 1, wait=0)
    assert sdr.rf_gain == 44 and seen == [], (sdr.rf_gain, seen)

# FIX (2026-11-30): Mark's Airspy Mini in Brown, 21 gain steps (0.619048 is
# 13/21). A 2 % click is under half a step; he clicked faster than the
# settle window, so it took two clicks a step and the step was never learned.

def click(sdr, down=True):
    """One knob click, as sdr_link makes it: to the next step of the grid."""
    shown = sdr.rf_gain
    steps = sdr.rf_gain_steps()
    if down:
        sdr.set_rf_gain(max(st for st in steps if st < shown - 1e-6))
    else:
        sdr.set_rf_gain(min(st for st in steps if st > shown + 1e-6))

@case("21 steps, quick clicks: learned from the levels, one step a click")
def _():
    sdr, seen = make(states=21, level=13 / 21)
    sdr.set_rf_gain(30)                     # Mark's L RF 0.3: lands on 6/21
    poll(sdr, 3)
    assert abs(sdr._client.level - 6 / 21) < 1e-9 and sdr.rf_gain == 29, (sdr.rf_gain, sdr._client.level)
    assert sdr._rf_states == 21, sdr._rf_states
    for k in (5, 4, 3):                     # quick clicks, a poll between
        click(sdr)
        poll(sdr, 1, wait=0)
        assert abs(sdr._client.level - k / 21) < 1e-9, (k, sdr._client.level * 21, sdr._client.sent)

@case("one level alone (2/7 of the way) is not taken for 7 steps")
def _():
    sdr, _ = make(states=21, level=6 / 21)
    assert sdr._rf_denominator() is None, sdr._rf_denominator()
    sdr._rf_seen.add(round(5 / 21, 6))
    sdr._rf_off = 0.30 - 6 / 21              # Mark's L RF 0.3, rounded to 6/21
    assert sdr._rf_denominator() == 21, sdr._rf_denominator()

@case("an RSPdx's 18ths seen only as 9ths are not taken for 9 steps")
def _():
    sdr, _ = make(states=18, level=16 / 18)
    sdr._rf_seen.add(round(4 / 18, 6))      # 4/18 and 16/18: 9ths fit too
    click(sdr)
    poll(sdr, 8)
    assert sdr._rf_states != 9, sdr._rf_states
    assert abs(sdr._client.level - 15 / 18) < 1e-9, (sdr._client.level * 18, sdr._client.sent)
    click(sdr)
    poll(sdr, 4)
    assert sdr._rf_states == 18 and abs(sdr._client.level - 14 / 18) < 1e-9, (sdr._rf_states, sdr._client.level * 18)

# FIX (2026-11-30): Mark switched from SDRangel to Brown mid-session; the
# app connected before Brown had the RTL-SDR running, so "l RF" failed and
# RF gain stayed "not available" until a reconnect.

@case("RF gain that answers only after connect is taken when it does")
def _():
    rigctl_sdr.RigctlSDR.RF_RETRY_SECONDS = 0.05
    class NotYet(FakeRsp):
        ready = False
        def query(self, c, lines=1):
            if c.strip() == "l RF" and not self.ready:
                return Reply(False, code=-11)
            return FakeRsp.query(self, c, lines)
    prof = sdr_programs.profile_for("sdroxide")
    prof = types.SimpleNamespace(**{**vars(prof), "settle_seconds": 0, "known_missing": set()})
    sdr = rigctl_sdr.RigctlSDR(Root(), prof)
    sdr._client = NotYet(6, 5 / 6)
    seen = []
    sdr.on_rf_gain = lambda: seen.append(sdr.rf_gain)
    with contextlib.redirect_stdout(io.StringIO()):
        sdr.discover()
    assert rigctl_sdr.RF_GAIN not in sdr.capabilities
    poll(sdr, 2)
    assert rigctl_sdr.RF_GAIN not in sdr.capabilities          # still not answering
    sdr._client.ready = True
    poll(sdr, 2)
    assert rigctl_sdr.RF_GAIN in sdr.capabilities and sdr.rf_gain == 83 and seen, (sdr.capabilities, sdr.rf_gain, seen)

@case("a program set to have no RF gain is not asked again")
def _():
    prof = sdr_programs.profile_for("sdroxide")
    prof = types.SimpleNamespace(**{**vars(prof), "settle_seconds": 0, "known_missing": set(), "rigctl_rf_gain": False})
    sdr = rigctl_sdr.RigctlSDR(Root(), prof)
    sdr._client = FakeRsp(6, 5 / 6)
    with contextlib.redirect_stdout(io.StringIO()):
        sdr.discover()
    sdr._client.sent.clear()
    poll(sdr, 3)
    assert rigctl_sdr.RF_GAIN not in sdr.capabilities and not any("RF" in c for c in sdr._client.sent), sdr._client.sent

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
