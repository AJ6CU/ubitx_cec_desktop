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

def make(model="RSPdx"):
    sent = []
    o = types.SimpleNamespace(_rf_spec=DEVICES["SDRplayV3"], rf_gain=None, rf_gain_auto=False,
                              capabilities={rest_sdr.RF_GAIN}, sent=sent, _rf_model=model)
    for name in ("_rf_row", "_rf_steps_raw", "rf_gain_steps", "snap_rf_gain", "rf_gain_range",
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
    a._rf_row = R._rf_row.__get__(a)
    a._rf_steps_raw = R._rf_steps_raw.__get__(a)
    assert R._take_rf_gain(a, {"lnaGain": 9, "lnaAGC": 0}) and a.rf_gain == 9, a.rf_gain

# FIX (2026-12-01): the model's own table -- SDRangel's device report names it.

@case("an RSP1A on 40 m: its own 7 states, state 3 is -18 dB")
def _():
    o = make("RSP1A")
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 3, "centerFrequency": 7_074_000})
    assert o.rf_gain == -18 and o.rf_gain_steps() == [-61.0, -42.0, -37.0, -18.0, -12.0, -6.0, 0.0], (o.rf_gain, o.rf_gain_steps())

@case("an RSP1B: its own table -- 10 states at 50-60 MHz, where the RSP1A has 7")
def _():
    a, b = make("RSP1A"), make("RSP1B")
    for o in (a, b):
        o._take_rf_gain({"lnaGain": 0, "lnaIndex": 0, "centerFrequency": 52_000_000})
    assert len(a.rf_gain_steps()) == 7 and len(b.rf_gain_steps()) == 10, (a.rf_gain_steps(), b.rf_gain_steps())

@case("an RSPdx-R2 uses the RSPdx's table")
def _():
    o = make("RSPdx-R2")
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 7, "centerFrequency": 14_074_000})
    assert o.rf_gain == -24, o.rf_gain

@case("a model not listed: the default's table")
def _():
    o = make(None)
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 7, "centerFrequency": 14_074_000})
    assert o.rf_gain == -24, o.rf_gain

@case("an RSP1's states out of order (0, -24, -19, -43): state 2 is -19, not sorted")
def _():
    o = make("RSP1")
    o._take_rf_gain({"lnaGain": 0, "lnaIndex": 2, "centerFrequency": 7_074_000})
    assert o.rf_gain == -19, o.rf_gain

@case("the model from SDRangel's device report")
def _():
    client = types.SimpleNamespace(get=lambda path: {"deviceHwType": "SDRplayV3",
                                                     "sdrPlayV3Report": {"deviceType": "RSP1A", "frequencies": []}}
                                   if path == "/deviceset/0/device/report" else None)
    assert R._device_model(None, client, 0) == "RSP1A"
    assert R._device_model(None, types.SimpleNamespace(get=lambda p: None), 0) is None

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
