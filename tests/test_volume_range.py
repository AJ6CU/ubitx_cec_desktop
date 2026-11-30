"""
FIX (2026-11-30): SDRangel's volume -- the channel's own range, and the
bottom of it silent (Mark: the RSPdx in the WDSP receiver was still heard
with the app's volume at 0).

    cd src && python3 ../tests/test_volume_range.py
"""
import sys, types
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import rest_sdr, sdr_link

R = rest_sdr.RestSDR

def make(channel):
    sent = []
    o = types.SimpleNamespace(_channel_type=channel, capabilities={rest_sdr.VOLUME},
                              profile=types.SimpleNamespace(volume_range=(-10.0, 40.0)),
                              volume=None, sent=sent)
    o.volume_range = R.volume_range.fget(o)
    o._patch_channel = lambda d: (sent.append(d), True)[1]
    o._lost = lambda: None
    return o

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

@case("the WDSP receiver's own range, -20 to +20 dB")
def _():
    assert make("WDSPRx").volume_range == (-20.0, 20.0)
    assert make("SSBDemod").volume_range == (-10.0, 40.0)

@case("the bottom of the range is silence")
def _():
    for channel, bottom in (("WDSPRx", -20.0), ("SSBDemod", -10.0)):
        o = make(channel)
        assert R.set_level(o, "AF", bottom) and o.sent[-1] == {"volume": 0.0}, (channel, o.sent)

@case("above the bottom, dB as before")
def _():
    o = make("WDSPRx")
    R.set_level(o, "AF", 0.0)
    R.set_level(o, "AF", -19.0)
    assert o.sent[0] == {"volume": 1.0} and abs(o.sent[1]["volume"] - 10 ** -1.9) < 1e-12, o.sent

@case("the app's slider spreads over the controller's range, and silence reads as 0")
def _():
    ctl = types.SimpleNamespace(volume_range=(-20.0, 20.0), volume=0.0)
    link = types.SimpleNamespace(controller=ctl, profile=types.SimpleNamespace(volume_range=(-10.0, 40.0)),
                                 volume_is_system_wide=False)
    link._level_range = sdr_link.SDR_Link._level_range.__get__(link)
    assert link._level_range() == (-20.0, 20.0)
    assert sdr_link.SDR_Link.get_volume(link) == 50
    ctl.volume = round(rest_sdr._volume_to_db(0.0), 1)      # silence read back
    assert sdr_link.SDR_Link.get_volume(link) == 0, sdr_link.SDR_Link.get_volume(link)

@case("a controller without a range of its own: the profile's")
def _():
    link = types.SimpleNamespace(controller=types.SimpleNamespace(),
                                 profile=types.SimpleNamespace(volume_range=(0.0, 1.0)))
    assert sdr_link.SDR_Link._level_range(link) == (0.0, 1.0)

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
