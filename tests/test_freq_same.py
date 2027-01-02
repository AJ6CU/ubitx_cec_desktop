"""
A frequency write of the one the rig already has is not sent (app 0056):
the rig reports only a change, so it was retried and given up with warnings.

    cd src; python3 ../tests/test_freq_same.py .
"""
import ast, os, sys, textwrap, types
folder = sys.argv[1] if len(sys.argv) > 1 else "."
sys.path.insert(0, folder)
import radio_model
src = open(os.path.join(folder, "ubitx_link.py")).read()
cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "uBITX_Link")
found = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)
         and n.name in ("_request_frequency", "_send_frequency_intent")}
out = []
def case(name):
    def wrap(f):
        try: f(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def link():
    m = radio_model.RadioModel(); m.set_frequency("a", 14_100_000); m.set_frequency("b", 14_150_000)
    sent, timers = [], []
    l = types.SimpleNamespace(_model=m, _freq_intent=None, _freq_sent=None, _freq_follow_timer=None,
                              _freq_timer=None, _tx_write_state=None)
    l.set_frequency = lambda hz: sent.append(hz)
    l.root = types.SimpleNamespace(after=lambda ms, f: timers.append(f) or len(timers))
    l._frequency_write_timed_out = lambda: None
    ns = {"console": types.SimpleNamespace(debug=lambda *a, **k: None), "STEP_SETTLE_MS": 150,
          "FREQ_CONFIRM_TIMEOUT_MS": 700}
    for name, node in found.items():
        exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
        setattr(l, name, types.MethodType(ns[name], l))
    return l, m, sent, timers

@case("the frequency the rig already has: nothing sent, nothing waited for")
def _():
    l, m, sent, timers = link()
    l._request_frequency(14_100_000)
    assert sent == [] and l._freq_sent is None and timers == [], (sent, l._freq_sent, timers)

@case("another frequency: sent, and its answer waited for")
def _():
    l, m, sent, timers = link()
    l._request_frequency(14_100_500)
    assert sent == [14_100_500] and l._freq_sent == 14_100_500 and len(timers) == 1, (sent, timers)

@case("the primary VFO is the one compared (B active)")
def _():
    l, m, sent, timers = link()
    m.set_active("b")
    l._request_frequency(14_100_000)
    assert sent == [14_100_000], sent

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
