"""
A scan running in the SDR, and the rig's late confirmations (docs/PANO.md).

Fix 1: two tunes in the SDR faster than the rig answers -- the rig's late
report of the first is not sent back to the SDR.
Fix 2: Brown's read-only `u SCANNING` (its PR #769) -- found at connect, read
first in every poll; while it reads 1 the scan's steps are left alone, and
where the scan stops is asked of the rig.

    cd src; python3 ../tests/test_scan_follow.py .
"""
import sys, types, io, contextlib
sys.path.insert(0, '.')
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import importlib.util
for name in ("sdr_launcher", "system_audio", "rest_sdr"):
    if importlib.util.find_spec(name) is None:
        stub = types.ModuleType(name); stub.RestSDR = object; sys.modules[name] = stub
import rigctl_sdr, sdr_programs, sdr_link
from rigctl_client import Reply

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

SCAN = getattr(sdr_programs, "SCAN_STATE", None)

# --- the transport, against a fake Brown ----------------------------------
class FakeBrown:
    connected = True
    def __init__(self, has_scanning=True):
        self.has, self.scanning, self.f, self.mode, self.sent = has_scanning, False, 7074000, "USB", []
        self.asked = []
    def connect(self, h, p): return True
    def close(self): pass
    def query(self, c, lines=1):
        c = c.strip(); self.asked.append(c)
        if c == "f": return Reply(True, [str(self.f)])
        if c == "m": return Reply(True, [self.mode, "2400"])
        if c == "u SCANNING" and self.has: return Reply(True, ["1" if self.scanning else "0"])
        return Reply(False, code=-11)
    def command(self, c):
        self.sent.append(c)
        if c.startswith("U SCANNING"): return Reply(False, code=-11)
        return Reply(True)

class Root:
    def after(self, ms, fn): return 1
    def after_cancel(self, i): pass

def transport(has=True):
    prof = sdr_programs.profile_for("sdroxide")
    prof = types.SimpleNamespace(**{**vars(prof), "settle_seconds": 0, "known_missing": set()})
    sdr = rigctl_sdr.RigctlSDR(Root(), prof)
    sdr._client = FakeBrown(has)
    events = []
    sdr.on_frequency = lambda hz: events.append(("f", hz))
    sdr.on_mode = lambda m: events.append(("m", m))
    sdr.on_filter = lambda w: None
    sdr.on_scanning = lambda on: events.append(("scan", on))
    sdr.discover()
    return sdr, events

def poll(sdr):
    with contextlib.redirect_stdout(io.StringIO()):
        sdr._poll()

@case("transport: `u SCANNING` found at connect, read only -- never sent back")
def _():
    assert SCAN, "no SCAN_STATE"
    sdr, _ = transport()
    assert SCAN in sdr.capabilities, sdr.capabilities
    assert sdr.scanning is False
    assert not any(s.startswith("U SCANNING") for s in sdr._client.sent), sdr._client.sent

@case("transport: a program without it -- not offered, and the poll does not ask")
def _():
    sdr, _ = transport(has=False)
    assert SCAN is None or SCAN not in sdr.capabilities
    sdr._client.asked.clear(); poll(sdr)
    assert "u SCANNING" not in sdr._client.asked, sdr._client.asked

@case("transport: a scan starting is reported BEFORE the step's frequency")
def _():
    assert SCAN, "no SCAN_STATE"
    sdr, ev = transport()
    sdr._client.scanning, sdr._client.f = True, 7080000
    poll(sdr)
    assert ev[:2] == [("scan", True), ("f", 7080000)], ev

@case("transport: a scan ending is reported AFTER the frequency and mode it stopped on")
def _():
    assert SCAN, "no SCAN_STATE"
    sdr, ev = transport()
    sdr._client.scanning = True; poll(sdr); ev.clear()
    sdr._client.scanning, sdr._client.f, sdr._client.mode = False, 3573000, "LSB"
    poll(sdr)
    assert ev == [("f", 3573000), ("m", "LSB"), ("scan", False)], ev

# --- the link ----------------------------------------------------------------
class Clock:
    t = 1000.0
    def __call__(self): return self.t
clock = Clock()
sdr_link.monotonic = clock

class FakeController:
    def __init__(self, scan=False):
        self.capabilities = frozenset({SCAN} if (scan and SCAN) else set())
        self.calls, self.filter_width = [], 2400
        self.scanning, self.frequency, self.mode = False, None, None
    def set_frequency(self, hz, band=None): self.calls.append(("F", hz)); return True
    def set_mode(self, *a): self.calls.append(("M",) + a)
    def default_filter_width(self, m): return 2400

def link(scan=False):
    model = types.SimpleNamespace(vfo_a=7074000, rx_vfo="a", rit_offset=0, rit=False,
                                  transmitting=False, split=False, mode="USB")
    model.role_frequency = lambda r: model.vfo_a
    model.mode_of = lambda w: model.mode
    model.default_sideband = lambda hz: "USB"
    asked = []
    rig = types.SimpleNamespace(set_role_frequency=lambda r, hz: asked.append(("rx", hz)),
                                set_mode_everywhere=lambda m: asked.append(("mode", m)))
    l = sdr_link.SDR_Link.__new__(sdr_link.SDR_Link)
    l.controller = FakeController(scan); l._model = model; l._rig = rig
    l.root = types.SimpleNamespace(after=lambda ms, f: None)
    l.profile = types.SimpleNamespace(name="Brown", to_sdr={"USB": "USB", "LSB": "LSB"},
                                      from_sdr={"USB": "USB", "LSB": "LSB"})
    for a in ("_sent_hz", "_sent_mode", "_sent_vfo", "_sent_other_hz", "_vfo_pending",
              "_qsy", "_rig_mode_asked", "_rit_rx_asked"):
        setattr(l, a, None)
    l._asked_hz, l._rig_mode_asked_at, l._decoding = [], 0.0, False
    l._follow_rit = lambda: None
    l._framing_for = lambda hz: None
    type(l).connected = property(lambda self: True)
    l.follow()                              # connected: the SDR is sent the rig's
    l.controller.calls.clear()
    clock.t += sdr_link.VFO_RIT_QUIET_SECONDS + 1   # past the connect's VFO "switch"
    return l, model, asked

def rig_reports(l, model, hz):
    """The rig says it is on hz -- its own report, as uBITX_Link writes the model."""
    model.vfo_a = hz
    l.follow()

@case("race: two quick clicks, slow rig -- the late report of the first is not sent back")
def _():
    l, model, asked = link()
    l._from_sdr_frequency(7080000); clock.t += 0.1
    l._from_sdr_frequency(7090000); clock.t += 0.3
    rig_reports(l, model, 7080000); clock.t += 0.3     # late, for the first click
    rig_reports(l, model, 7090000)
    assert asked == [("rx", 7080000), ("rx", 7090000)], asked
    assert ("F", 7080000) not in l.controller.calls, f"bounced back: {l.controller.calls}"
    assert l.controller.calls == [], l.controller.calls

@case("race: a rig that never reaches the latest is followed once the window ends")
def _():
    l, model, asked = link()
    l._from_sdr_frequency(7080000); l._from_sdr_frequency(7090000)
    clock.t += sdr_link.ASKED_WINDOW_SECONDS + 0.5
    rig_reports(l, model, 7080000)                       # it stopped there (refused the second)
    assert l.controller.calls == [("F", 7080000)], l.controller.calls

@case("race: a real move at the rig, inside the window, is followed at once")
def _():
    l, model, asked = link()
    l._from_sdr_frequency(7080000); l._from_sdr_frequency(7090000)
    rig_reports(l, model, 7100000)                       # the knob, not a request
    assert l.controller.calls == [("F", 7100000)], l.controller.calls

@case("race: once the latest is confirmed, the earlier one is a real move again")
def _():
    l, model, asked = link()
    l._from_sdr_frequency(7080000); l._from_sdr_frequency(7090000)
    rig_reports(l, model, 7090000)                       # latest confirmed: list cleared
    rig_reports(l, model, 7080000)                       # the operator went back with the knob
    assert l.controller.calls == [("F", 7080000)], l.controller.calls

@case("scan: steps in the SDR are not asked of the rig, and nothing is sent back")
def _():
    assert SCAN, "no SCAN_STATE"
    l, model, asked = link(scan=True)
    c = l.controller
    c.scanning = True; l._from_sdr_scanning(True)
    for hz, mode in ((7080000, "USB"), (3573000, "LSB"), (14074000, "USB")):
        c.frequency, c.mode = hz, mode
        l._from_sdr_frequency(hz); l._from_sdr_mode(mode)
        l.follow()                                       # a meter reading, say
    assert asked == [], f"the rig was moved: {asked}"
    assert c.calls == [], f"sent to the SDR during its scan: {c.calls}"

@case("scan: where it stops is asked of the rig, mode first")
def _():
    assert SCAN, "no SCAN_STATE"
    l, model, asked = link(scan=True)
    c = l.controller
    c.scanning = True; l._from_sdr_scanning(True)
    c.frequency, c.mode = 3573000, "LSB"
    l._from_sdr_frequency(3573000); l._from_sdr_mode("LSB")
    c.scanning = False; l._from_sdr_scanning(False)
    assert asked == [("mode", "LSB"), ("rx", 3573000)], asked

@case("scan: the rig tuned during a scan still reaches the SDR (the operator took over)")
def _():
    assert SCAN, "no SCAN_STATE"
    l, model, asked = link(scan=True)
    l.controller.scanning = True; l._from_sdr_scanning(True)
    rig_reports(l, model, 7100000)
    assert l.controller.calls == [("F", 7100000)], l.controller.calls

@case("scan: a program without `u SCANNING` is followed as before")
def _():
    l, model, asked = link(scan=False)
    l.controller.scanning = True                         # it cannot say so
    l._from_sdr_frequency(7080000)
    assert asked == [("rx", 7080000)], asked

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
