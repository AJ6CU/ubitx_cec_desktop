"""
FIX (2026-11-30): an SDRplay RSP's LNA over SDRangel's REST -- set as dB in
lnaGain (SDRangel picks a valid state), read back as the state in lnaIndex
and shown as dB from the band's row of the table (Mark's RSPdx).

    cd src && python3 ../tests/test_rsp_lna.py
"""
import sys, types
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import rest_sdr, sdr_controls

_, DEVICES = sdr_controls.load()
R = rest_sdr.RestSDR

def make():
    sent = []
    o = types.SimpleNamespace(_rf_spec=DEVICES["SDRplayV3"], rf_gain=None, rf_gain_auto=False,
                              capabilities={rest_sdr.RF_GAIN}, sent=sent)
    for name in ("_rf_steps_raw", "rf_gain_steps", "snap_rf_gain", "rf_gain_range",
                 "_take_rf_gain", "set_rf_gain"):
        setattr(o, name, getattr(R, name).__get__(o))
    o._patch_device = lambda d: (sent.append(d), True)[1]
    o._lost = lambda: None
    return o

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

@case("the entry loads with its table")
def _():
    spec = DEVICES["SDRplayV3"]
    assert spec["field"] == "lnaGain" and spec["read_field"] == "lnaIndex" and len(spec["table"]) == 7, spec

@case("20 m: state 7 reads as -24 dB, SDRangel's own figure")
def _():
    o = make()
    assert o._take_rf_gain({"lnaGain": 0, "lnaIndex": 7, "centerFrequency": 14_074_000})
    assert o.rf_gain == -24, o.rf_gain
    assert len(o.rf_gain_steps()) == 20 and -18.0 in o.rf_gain_steps(), o.rf_gain_steps()
    assert o.rf_gain_range() == (-60.0, 0.0), o.rf_gain_range()

@case("40 m: the band's own row -- 19 steps, no -18")
def _():
    o = make()
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 4, "centerFrequency": 7_040_000})
    assert o.rf_gain == -12 and len(o.rf_gain_steps()) == 19 and -18.0 not in o.rf_gain_steps(), (o.rf_gain, o.rf_gain_steps())

@case("set as dB in lnaGain, never as a state")
def _():
    o = make()
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 7, "centerFrequency": 14_074_000})
    assert o.set_rf_gain(-18) and o.sent == [{"lnaGain": -18}], o.sent
    assert all("lnaIndex" not in d for d in o.sent)

@case("a state the row does not have is not shown as a gain")
def _():
    o = make()
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 4, "centerFrequency": 7_040_000})
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 25, "centerFrequency": 7_040_000})
    assert o.rf_gain == -12, o.rf_gain

@case("the Airspy and the RTL-SDR as before")
def _():
    assert DEVICES["Airspy"]["steps"][-1] == 14 and DEVICES["RTLSDR"]["steps"][-1] == 496
    a = types.SimpleNamespace(_rf_spec=DEVICES["Airspy"], rf_gain=None, rf_gain_auto=False)
    a._rf_steps_raw = R._rf_steps_raw.__get__(a)
    assert R._take_rf_gain(a, {"lnaGain": 9, "lnaAGC": 0}) and a.rf_gain == 9, a.rf_gain

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
