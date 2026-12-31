"""
VFO A and B kept by the app (RC3 item 17): saved at exit, put back once the
radio has answered at connect, and kept across a restart the app asks for.

vfo_memory itself, then the link's restore_vfos and the app's _note_vfos /
_save_vfos / _ask_vfo_restore / _restore_vfos / _vfos_back /
_restart_rig_keeping_vfos / _vfos_after_reboot, lifted out with ast and run
on fakes (the modules need tkinter and a serial port to import).

    cd src; python3 ../tests/test_vfo_memory.py .
"""
import sys, ast, types, textwrap
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

try:
    import vfo_memory
except ImportError:
    vfo_memory = None
import radio_model

def lift(path, cls_name, names):
    src = open(path).read()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    found = {}
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            found[node.name] = textwrap.dedent(ast.get_source_segment(src, node))
    return found

def consts(path, names):
    ns = {}
    for line in open(path):
        for n in names:
            if line.startswith(n + " ="):
                exec(line, ns)
    return ns

def model(a=(7_074_000, "USB"), b=(14_200_000, "USB"), active="a"):
    m = radio_model.RadioModel()
    m.set_frequency("a", a[0]); m.set_frequency("b", b[0])
    m.mode_a, m.mode_b = a[1], b[1]
    m.active = active
    return m

# --- vfo_memory ---------------------------------------------------------------
@case("snapshot: both VFOs, frequency and mode")
def _():
    assert vfo_memory, "no vfo_memory"
    m = model((7_074_000, "USB"), (14_025_000, "CWU"))
    assert vfo_memory.snapshot(m) == {"a": {"hz": 7_074_000, "mode": "USB"},
                                      "b": {"hz": 14_025_000, "mode": "CWU"}}

@case("snapshot: nothing before the radio has reported a frequency (the seeds)")
def _():
    assert vfo_memory, "no vfo_memory"
    assert vfo_memory.snapshot(radio_model.RadioModel()) is None

@case("snapshot: with RIT on, its VFO is kept at the base")
def _():
    assert vfo_memory, "no vfo_memory"
    m = model((7_074_300, "USB"))
    m.rit, m.rit_vfo, m.rit_base_hz = True, "a", 7_074_000
    assert vfo_memory.snapshot(m)["a"]["hz"] == 7_074_000
    assert vfo_memory.snapshot(m)["b"]["hz"] == 14_200_000

@case("parse: bad entries dropped, nothing usable is None")
def _():
    assert vfo_memory, "no vfo_memory"
    p = vfo_memory.parse({"a": {"hz": "7074000", "mode": "usb"}, "b": {"hz": 99, "mode": "USB"}})
    assert p == {"a": {"hz": 7_074_000, "mode": "USB"}}, p
    assert vfo_memory.parse({"a": {"hz": 7_074_000, "mode": "FM"}}) is None
    assert vfo_memory.parse("junk") is None and vfo_memory.parse(None) is None

@case("differing: only what the radio does not already hold")
def _():
    assert vfo_memory, "no vfo_memory"
    m = model((7_074_000, "USB"), (14_200_000, "USB"))
    kept = {"a": {"hz": 7_074_000, "mode": "USB"}, "b": {"hz": 14_200_000, "mode": "CWU"}}
    assert vfo_memory.differing(kept, m) == {"b": (14_200_000, "CWU")}
    assert vfo_memory.differing(None, m) == {}

# --- the link's restore_vfos --------------------------------------------------
def link(m, busy=None):
    code = lift("ubitx_link.py", "uBITX_Link", {"restore_vfos"})["restore_vfos"]
    ns = {}; exec(code, ns)
    L = type("L", (), {"restore_vfos": ns["restore_vfos"]})
    l = L(); l._model = m; l._tx_write_state = busy; l._tx_write_then = None; l.sent = []
    l.tune_to = lambda hz, mode=None: l.sent.append(("tune", hz, mode))
    l.set_mode_everywhere = lambda mode: l.sent.append(("mode", mode))
    l._begin_borrowed_write = lambda hz, mode=None: l.sent.append(("borrow", hz, mode))
    return l

@case("link: the other VFO first through the borrow, the active one after")
def _():
    l = link(model(active="a"))
    assert l.restore_vfos({"a": (3_573_000, "USB"), "b": (14_025_000, "CWU")}) is True
    assert l.sent == [("borrow", 14_025_000, "CWU")], l.sent
    l._tx_write_then()                       # the slot handed back
    assert l.sent[1] == ("tune", 3_573_000, "USB"), l.sent

@case("link: with B active, A is the one borrowed")
def _():
    l = link(model(active="b"))
    l.restore_vfos({"a": (3_573_000, "LSB"), "b": (14_025_000, "CWU")})
    assert l.sent == [("borrow", 3_573_000, "LSB")], l.sent
    l._tx_write_then()
    assert l.sent[1] == ("tune", 14_025_000, "CWU"), l.sent

@case("link: only the active VFO differs -- no borrow")
def _():
    l = link(model())
    assert l.restore_vfos({"a": (3_573_000, "USB")}) is True
    assert l.sent == [("tune", 3_573_000, "USB")], l.sent

@case("link: a borrow already running -- only the active VFO, nothing queued behind it")
def _():
    l = link(model(), busy="awaiting-borrow")
    l.restore_vfos({"a": (3_573_000, "USB"), "b": (14_025_000, "CWU")})
    assert l.sent == [("tune", 3_573_000, "USB")], l.sent
    l2 = link(model(), busy="awaiting-borrow")
    assert l2.restore_vfos({"b": (14_025_000, "CWU")}) is False and l2.sent == []

@case("link: the active VFO already on the frequency -- only its mode is sent")
def _():
    l = link(model((7_150_000, "USB")))
    l.restore_vfos({"a": (7_150_000, "CWL")})
    assert l.sent == [("mode", "CWL")], l.sent

@case("link: the other VFO first, then only the active one's mode")
def _():
    l = link(model((7_150_000, "USB")))
    l.restore_vfos({"a": (7_150_000, "CWL"), "b": (14_025_000, "CWU")})
    l._tx_write_then()
    assert l.sent == [("borrow", 14_025_000, "CWU"), ("mode", "CWL")], l.sent

# --- the app ------------------------------------------------------------------
APP = "ubitx_cec_desktop.py"
NAMES = {"_vfos_kept", "_note_vfos", "_save_vfos", "_ask_vfo_restore", "_restore_vfos",
         "_vfos_back", "_restart_rig_keeping_vfos", "_vfos_after_reboot"}
C = consts(APP, ["VFO_RESTORE_DELAY_MS", "VFO_RESTORE_SETTLE_MS", "VFO_RESTART_REPORTS",
                 "VFO_RESTART_POLL_MS", "VFO_RESTART_WAIT_MAX_MS"])
gv = types.SimpleNamespace(config=types.SimpleNamespace(config_data={}, saved=0))
gv.config.saveConfig = lambda: setattr(gv.config, "saved", gv.config.saved + 1)
console = types.SimpleNamespace(debug=lambda *a, **k: None, warn=lambda *a, **k: None)

def app(m, stored=None):
    methods = lift(APP, "UbitxCecDesktop", NAMES)
    assert set(methods) == NAMES, f"missing {NAMES - set(methods)}"
    ns = {"vfo_memory": vfo_memory, "gv": gv, "console": console, **C}
    W = type("W", (), {"PREFERENCES_KEY": "Preferences"})
    for name, code in methods.items():
        exec(code, ns); setattr(W, name, ns[name])
    gv.config.config_data = {"Preferences": {"vfos": stored}} if stored else {}
    gv.config.saved = 0
    w = W(); w.model = m; w.rig_state = "connected"
    w.scanner = types.SimpleNamespace(running=False)
    w.timers = []
    w.after = lambda ms, fn: w.timers.append((ms, fn))
    w.restored, w.restarts = [], 0
    def restore(wanted):
        w.restored.append(dict(wanted))
        for which, (hz, mode) in wanted.items():      # the radio does it
            m.set_frequency(which, hz); setattr(m, f"mode_{which}", mode)
        return True
    def restart():
        w.restarts += 1
    w.connection = types.SimpleNamespace(restore_vfos=restore, restart_rig=restart,
                                         _tx_write_state=None)
    # FIX (2026-12-30): the knob step goes first; test_knob_step.py covers it.
    w._put_back_knob_step = lambda: None
    return w

def run_timers(w, limit=200):
    n = 0
    while w.timers and n < limit:
        ms, fn = w.timers.pop(0); fn(); n += 1

KEPT = {"a": {"hz": 3_573_000, "mode": "USB"}, "b": {"hz": 14_025_000, "mode": "CWU"}}

@case("app: at connect, the kept VFOs are put back once the radio has answered")
def _():
    m = model((7_150_000, "LSB"), (14_200_000, "USB"))     # what the radio booted with
    w = app(m, KEPT)
    w._ask_vfo_restore(); w._ask_vfo_restore()             # asked twice: once
    assert len(w.timers) == 1 and w.timers[0][0] == C["VFO_RESTORE_DELAY_MS"]
    run_timers(w)
    assert w.restored == [{"a": (3_573_000, "USB"), "b": (14_025_000, "CWU")}], w.restored
    assert w._vfos_restored is True

@case("app: the radio's boot VFOs are not noted before they have been put back")
def _():
    m = model((7_150_000, "LSB"))
    w = app(m, KEPT)
    w._vfos_restored = False
    w._note_vfos()
    assert getattr(w, "_vfo_now", None) is None
    w._save_vfos()
    assert gv.config.config_data["Preferences"]["vfos"] == KEPT and gv.config.saved == 0

@case("app: nothing kept (first run) -- nothing sent, noting starts")
def _():
    w = app(model())
    w._ask_vfo_restore(); run_timers(w)
    assert w.restored == [] and w._vfos_restored is True
    assert w._vfo_now["a"] == {"hz": 7_074_000, "mode": "USB"}

@case("app: the radio already there -- nothing sent")
def _():
    w = app(model((3_573_000, "USB"), (14_025_000, "CWU")), KEPT)
    w._ask_vfo_restore(); run_timers(w)
    assert w.restored == []

@case("app: not put back while transmitting, locked or scanning")
def _():
    for what in ("transmitting", "locked", "scan"):
        m = model((7_150_000, "LSB"))
        w = app(m, KEPT)
        if what == "scan": w.scanner.running = True
        else: setattr(m, what, True)
        w._ask_vfo_restore(); run_timers(w)
        assert w.restored == [], what

@case("app: noted as you tune, saved at exit, and read back next time")
def _():
    m = model((7_150_000, "LSB"))
    w = app(m, KEPT)
    w._ask_vfo_restore(); run_timers(w)
    m.set_frequency("a", 3_575_500); m.mode_a = "LSB"; w._note_vfos()
    w._save_vfos()
    saved = gv.config.config_data["Preferences"]["vfos"]
    assert saved["a"] == {"hz": 3_575_500, "mode": "LSB"} and saved["b"] == KEPT["b"], saved
    m2 = model((7_150_000, "LSB"))
    w2 = app(m2, saved)
    w2._ask_vfo_restore(); run_timers(w2)
    assert w2.restored[0]["a"] == (3_575_500, "LSB"), w2.restored

@case("app: not noted mid-borrow, transmitting, or while the scan runs")
def _():
    m = model()
    w = app(m)
    w._ask_vfo_restore(); run_timers(w)
    before = dict(w._vfo_now)
    for setup in ("borrow", "tx", "scan"):
        m.set_frequency("a", 21_074_000)
        if setup == "borrow": w.connection._tx_write_state = "awaiting-return"
        if setup == "tx": m.transmitting = True
        if setup == "scan": w.scanner.running = True
        w._note_vfos()
        assert w._vfo_now == before, setup
        w.connection._tx_write_state = None; m.transmitting = False; w.scanner.running = False
        m.set_frequency("a", 7_074_000)

@case("app: a restart while connected puts the VFOs back after the radio has booted")
def _():
    m = model((3_573_000, "USB"), (14_025_000, "CWU"))
    w = app(m)
    w._ask_vfo_restore(); run_timers(w)
    w._restart_rig_keeping_vfos()
    assert w.restarts == 1 and w._vfos_restored is False
    # the radio boots on what its flash held, reporting as it goes
    m.set_frequency("a", 7_150_000); m.mode_a = "LSB"
    m.set_frequency("b", 14_200_000); m.mode_b = "USB"
    w._note_vfos()                                 # boot values are not noted
    assert w._vfo_now["a"]["hz"] == 3_573_000
    m.reports += C["VFO_RESTART_REPORTS"]
    run_timers(w)
    assert w.restored[-1] == {"a": (3_573_000, "USB"), "b": (14_025_000, "CWU")}, w.restored
    assert w._vfos_restored is True

@case("app: a restart whose radio never reports still ends, after the wait")
def _():
    w = app(model())
    w._ask_vfo_restore(); run_timers(w)
    w._restart_rig_keeping_vfos()
    run_timers(w, limit=1000)
    assert w._vfos_restored is True and w.timers == []

@case("app: the Restart rig buttons and the CW restart keep the VFOs")
def _():
    src = open(APP).read()
    assert "lambda: self.connection.restart_rig()" not in src
    assert src.count("self._restart_rig_keeping_vfos()") >= 4

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
