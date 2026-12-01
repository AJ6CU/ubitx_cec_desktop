"""
FIX (2026-11-30): start-up said only what matters (Mark): no "could not
reach" while the SDR program is still starting; SDRangel's device looked at
again before "did not come up"; a rig port that isn't there says so.

    cd src && python3 ../tests/test_quiet_start.py
"""
import sys, types, io, contextlib, ast
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import console, sdr_link, rest_sdr

class Root:
    """after() kept, run by hand."""
    def __init__(self): self.jobs = []
    def after(self, ms, fn): self.jobs.append(fn); return len(self.jobs)
    def after_cancel(self, i): pass
    def run(self):
        while self.jobs:
            self.jobs.pop(0)()

def said(fn):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn()
    return buf.getvalue()

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def link(answer_after):
    """An SDR link whose connect() fails until the nth attempt."""
    tries = []
    def connect(quiet=False):
        tries.append(quiet)
        if len(tries) >= answer_after:
            return True
        if not quiet:
            console.warn("[sdr] could not reach SDRangel at 127.0.0.1:8091")
        return False
    me = types.SimpleNamespace(connected=False, root=Root(), connect=connect,
                               controller=types.SimpleNamespace(last_failure="unreachable"),
                               profile=types.SimpleNamespace(name="SDRangel"), tries=tries,
                               started_here=False)   # FIX (2026-12-01): read once connected
    me.connect_when_ready = lambda *a, **k: sdr_link.SDR_Link.connect_when_ready(me, *a, **k)
    return me

@case("a program still starting: nothing said, then connected")
def _():
    console.ON.clear()
    me = link(answer_after=3)
    text = said(lambda: (me.connect_when_ready(attempts=12), me.root.run()))
    assert text == "" and len(me.tries) == 3 and all(me.tries), (text, me.tries)

@case("a program that never answers: one line, when it gives up")
def _():
    console.ON.clear()
    me = link(answer_after=99)
    text = said(lambda: (me.connect_when_ready(attempts=4), me.root.run()))
    assert text.count("\n") == 1 and "giving up" in text, text

def rest(states):
    me = types.SimpleNamespace(is_connected=True, root=Root(), START_CHECKS=rest_sdr.RestSDR.START_CHECKS,
                               START_CHECK_MS=1)
    me.device_state = lambda: states.pop(0) if len(states) > 1 else states[0]
    me._report_start = lambda checks=None: rest_sdr.RestSDR._report_start(me, checks)
    return me

@case("SDRangel's device in error a moment, then running: nothing said")
def _():
    console.ON.clear()
    me = rest(["error", "error", "running"])
    assert said(lambda: (me._report_start(), me.root.run())) == ""

@case("... and still in error after the last look: said once")
def _():
    console.ON.clear()
    me = rest(["error"])
    text = said(lambda: (me._report_start(), me.root.run()))
    assert text.count("\n") == 1 and "did not come up" in text, text

src = open("ubitx_cec_desktop.py").read()
fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_port_failure")
ns = {}; exec(compile(ast.Module([fn], []), "x", "exec"), ns)

@case("a port that isn't there: asks about the adapter (Mac and Windows wording)")
def _():
    class SerialException(Exception): pass
    mac = SerialException(2, "could not open port /dev/cu.usbserial-0001: [Errno 2] No such file or directory")
    mac.errno = 2
    win = SerialException("could not open port 'COM3': FileNotFoundError(2, 'The system cannot find the file specified.', None, 2)")
    for port, err in (("/dev/cu.usbserial-0001", mac), ("COM3", win)):
        assert ns["_port_failure"](port, err) == f"{port} isn't there -- is the USB-to-TTL adapter plugged in?"

@case("any other failure keeps pyserial's message")
def _():
    busy = OSError(16, "Resource busy")
    assert ns["_port_failure"]("/dev/x", busy).startswith("/dev/x would not open -- ")

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
