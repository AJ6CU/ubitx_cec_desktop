"""
The scan's hold message names the signal as the S-meter does (RC3 item 7):
"S9+3 dB", not "S12".

    cd src; python3 ../tests/test_s_reading.py .
"""
import sys, re
sys.path.insert(0, '.')
import radio_model

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

s = getattr(radio_model, "s_reading", None)

@case("S0 to S9 read as S-units")
def _():
    assert s, "no s_reading"
    for v, t in ((0, "S0"), (4.6, "S5"), (9, "S9"), (-1, "S0")):
        assert s(v) == t, (v, s(v))

@case("over S9 reads S9+N dB -- never S10 or more")
def _():
    assert s, "no s_reading"
    for v, t in ((12, "S9+3 dB"), (27, "S9+18 dB"), (9.4, "S9"), (9.6, "S9+1 dB")):
        assert s(v) == t, (v, s(v))

@case("no reading is empty")
def _():
    assert s, "no s_reading"
    assert s(None) == ""

@case("the hold message uses it")
def _():
    src = open("ubitx_cec_desktop.py").read()
    assert 'signal S{level' not in src, "still prints S{level}"
    assert re.search(r"scan holding -- signal \{s_reading\(level\)\}", src)

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
