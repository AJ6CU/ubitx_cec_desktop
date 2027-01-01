"""
The calibration with the SDR in the app (RC3 item 18): the SDR link held off
the radio while the calibration tunes it, and the window's glue -- when it
may start, the write-and-restart, what it says at the end. Lifted with ast
and run on fakes (the modules need tkinter and a serial port to import).

    cd src; python3 ../tests/test_calibration_app.py .
"""
import sys, ast, textwrap
from types import SimpleNamespace
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def lift(path, cls_name, names, ns):
    src = open(path).read()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    found = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names}
    missing = set(names) - set(found)
    assert not missing, f"missing {missing}"
    for name, node in found.items():
        exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
    return {n: ns[n] for n in names}

def consts(path, names):
    ns = {}
    for line in open(path):
        for n in names:
            if line.startswith(n + " ="):
                exec(line, ns)
    return ns

quiet = SimpleNamespace(warn=lambda *a, **k: None, debug=lambda *a, **k: None)

# --- the SDR link -------------------------------------------------------------
SDR_NAMES = ("begin_calibration", "calibration_mode", "calibration_tune",
             "calibration_level", "end_calibration", "_from_sdr_frequency",
             "_from_sdr_mode", "_from_sdr_vfo", "_from_sdr_split", "follow",
             "calibration_gain", "calibration_gain_range", "set_calibration_gain")

def sdr(caps=("signal", "filter"), level=-40.0, gain=None):
    ns = {"console": quiet, "SIGNAL": "signal", "FILTER": "filter"}
    try:
        fns = lift("sdr_link.py", "SDR_Link", SDR_NAMES, ns)
    except AssertionError as e:
        raise AssertionError(str(e))
    L = type("L", (), dict(fns, CALIBRATION_FILTER_HZ=500, NO_READING_DBFS=-190.0))
    l = L()
    l.connected = True
    l.capabilities = set(caps)
    l.calls = []
    l.profile = SimpleNamespace(to_sdr={"USB": "USB", "LSB": "LSB"})
    l.controller = SimpleNamespace(
        filter_width=2400,
        set_mode=lambda m, w=0: l.calls.append(("mode", m, w)),
        set_frequency=lambda hz, band=None: l.calls.append(("freq", hz)),
        get_level=lambda name: level)
    l.set_filter = lambda w: l.calls.append(("filter", w))
    # FIX (2026-12-27): the gain the calibration may set
    l.has_rf_gain, l.rf_gain_auto = gain is not None, False
    l.controller.rf_gain = gain
    def set_rf_gain(v):
        l.controller.rf_gain = v; l.calls.append(("gain", v))
    l.controller.set_rf_gain = set_rf_gain
    l.rf_gain_range = lambda: (0.0, 100.0)
    l._quiet_on_transmit = lambda: l.calls.append(("quiet",))
    l._restore_tx_gain = lambda: None
    l.followed = []
    return l

@case("sdr: begin refuses an SDR without a signal level, or not connected")
def _():
    assert sdr(caps=("filter",)).begin_calibration() is False
    l = sdr(); l.connected = False
    assert l.begin_calibration() is False

@case("sdr: narrow in USB/LSB where it takes a width; tune; read")
def _():
    l = sdr()
    assert l.begin_calibration() is True
    l.calibration_mode("LSB"); l.calibration_tune(14_199_000.4)
    assert l.calls == [("mode", "LSB", 500), ("freq", 14_199_000)], l.calls
    assert l.calibration_level() == -40.0
    l2 = sdr(caps=("signal",)); l2.begin_calibration(); l2.calibration_mode("USB")
    assert l2.calls == [("mode", "USB", 0)], l2.calls

@case("sdr: no real reading (-200) is None")
def _():
    l = sdr(level=-200.0); l.begin_calibration()
    assert l.calibration_level() is None

@case("sdr: while calibrating, nothing from the SDR reaches the radio")
def _():
    l = sdr(); l.begin_calibration()
    l._model = SimpleNamespace()              # anything touched would raise
    for fn, args in ((l._from_sdr_frequency, (14_100_000,)), (l._from_sdr_mode, ("USB",)),
                     (l._from_sdr_vfo, ("b",)), (l._from_sdr_split, (True,))):
        assert fn(*args) is None

@case("sdr: while calibrating, follow only quiets the gain on transmit")
def _():
    l = sdr(); l.begin_calibration()
    l._model = SimpleNamespace()              # follow would read the model past the guard
    l.follow()
    assert l.calls == [("quiet",)], l.calls

@case("sdr: end gives the SDR back -- the radio's state sent again, the width restored")
def _():
    l = sdr(); l.begin_calibration()
    l._sent_hz, l._sent_mode = 14_199_000, "LSB"
    l.follow = lambda: l.calls.append(("follow", l._sent_hz, l._sent_mode))
    l.end_calibration()
    assert l.calls == [("follow", None, None), ("filter", 2400)], l.calls
    l.end_calibration()                       # twice: nothing more
    assert len(l.calls) == 2

# --- the window's glue ----------------------------------------------------------
APP = "ubitx_cec_desktop.py"
C = consts(APP, ["CAL_READ_WAIT_MS", "CAL_WRITE_WAIT_MS", "CAL_RESTART_WAIT_MS",
                 "CAL_POLL_MS", "CAL_MODE_SETTLE_MS", "CAL_LIVE_WAIT_MS"])
APP_NAMES = ("_calibration_problem", "_write_calibration", "_calibration_read",
             "_calibration_text", "_bfo_text", "_calibration_bfo_first", "_calibration_other_board",
             "_write_calibration_stored", "_write_calibration_live", "_calibration_store_live",
             "_cal_words", "_cal_hz")

def app(**model):
    import calibration as calibration_module
    ns = dict(C, console=quiet, SIGNAL="signal", calibration=calibration_module)
    fns = lift(APP, "UbitxCecDesktop", APP_NAMES, ns)
    W = type("W", (), {k: v for k, v in fns.items()
                       if k not in ("_calibration_text", "_bfo_text", "_cal_hz")})
    W._calibration_text = staticmethod(fns["_calibration_text"])
    W._cal_hz = staticmethod(fns["_cal_hz"])
    W._bfo_text = staticmethod(fns["_bfo_text"])
    ns["UbitxCecDesktop"] = W
    w = W()
    base = dict(transmitting=False, split=False, rit=False, locked=False, band="20 m",
                eeprom_settings={}, settings_pending={})
    base.update(model)
    band = base.pop("band")
    w.model = SimpleNamespace(**base)
    w.model.band_name = lambda which=None: band
    w.rig_state = "connected"
    w.timers = []
    w.after = lambda ms, fn: w.timers.append(fn)
    w.sdr = SimpleNamespace(connected=True, capabilities={"signal"},
                            profile=SimpleNamespace(name="SDR++"))
    w.digital = SimpleNamespace(_ptt_on=False)
    w.scanner = SimpleNamespace(running=False)
    w.restarts = 0
    w.stored = []
    def set_stored(name, value):
        w.stored.append((name, value))
        if getattr(w, "acks", True):
            w.model.settings_pending[name] = value
    w.connection = SimpleNamespace(set_stored=set_stored,
                                   read_settings=lambda names: w.timers.append(
                                       lambda: w.model.eeprom_settings.update(master_cal=-1234)))
    def restart():
        w.restarts += 1
        w._vfos_restored = True
    w._restart_rig_keeping_vfos = restart
    return w

def run(w, limit=500):
    n = 0
    while w.timers and n < limit:
        w.timers.pop(0)(); n += 1

@case("app: may start only with the radio and an SDR with a signal level, idle and in band")
def _():
    assert app()._calibration_problem() is None
    for change, words in ((lambda w: setattr(w, "rig_state", "silent"), "radio isn't connected"),
                          (lambda w: setattr(w.sdr, "connected", False), "No SDR"),
                          (lambda w: setattr(w.sdr, "capabilities", set()), "signal level"),
                          (lambda w: setattr(w.model, "transmitting", True), "transmitting"),
                          (lambda w: setattr(w.digital, "_ptt_on", True), "transmitting"),
                          (lambda w: setattr(w.model, "split", True), "split"),
                          (lambda w: setattr(w.model, "rit", True), "RIT"),
                          (lambda w: setattr(w.model, "locked", True), "locked"),
                          (lambda w: setattr(w.scanner, "running", True), "scan"),
                          (lambda w: setattr(w.model, "band_name", lambda which=None: None), "ham band")):
        w = app(); change(w)
        problem = w._calibration_problem()
        assert problem and words in problem, (words, problem)

@case("app: the write is acknowledged, the radio restarted, then(True) once it is back")
def _():
    w = app(); done = []
    w._write_calibration(5678, lambda ok: done.append(ok))
    run(w)
    assert w.stored == [("master_cal", 5678)] and w.restarts == 1 and done == [True], (w.stored, w.restarts, done)
    assert w.model.eeprom_settings["master_cal"] == 5678

@case("app: a write never acknowledged is then(False), with no restart")
def _():
    w = app(); w.acks = False; done = []
    w._write_calibration(5678, lambda ok: done.append(ok))
    run(w)
    assert done == [False] and w.restarts == 0, (done, w.restarts)

@case("app: a value the link refuses is then(False)")
def _():
    w = app(); done = []
    def refuse(name, value): raise ValueError("outside")
    w.connection.set_stored = refuse
    w._write_calibration(9_999_999, lambda ok: done.append(ok))
    run(w)
    assert done == [False]

@case("app: the calibration read when it isn't known; None if it never comes")
def _():
    w = app(); got = []
    w._calibration_read(got.append); run(w)
    assert got == [-1234], got
    w = app(eeprom_settings={"master_cal": 42}); got = []
    w._calibration_read(got.append)
    assert got == [42]
    w = app(); got = []
    w.connection.read_settings = lambda names: None
    w._calibration_read(got.append); run(w)
    assert got == [None], got

@case("app: what the window says at the end")
def _():
    t = app()._calibration_text
    text = t({"ok": True, "old_cal": 0, "new_cal": 7100, "errors": [113.6, 0.8], "dial_hz": 14_200_000})
    assert "+114 Hz" in text and "+8.00 ppm" in text and "0 → 7100" in text, text
    text = t({"ok": True, "old_cal": 5, "new_cal": 5, "errors": [1.0], "dial_hz": 14_200_000})
    assert "nothing was changed" in text, text
    text = t({"ok": False, "problem": "no carrier found (USB sweep)", "old_cal": 5, "new_cal": 5,
              "errors": []})
    assert "Stopped: no carrier" in text and "dummy load" in text, text
    assert "antenna connector goes to the T/R switch" in text, text

@case("app: the button is in Other Settings, and closing the app stops a calibration")
def _():
    src = open(APP).read()
    assert '("Calibrate with SDR…", self._calibrate_dialog)' in src
    close = src[src.index("    def close_down(self):"):src.index("    # -- The SDR ---")]
    assert "self._calibration.cancel()" in close
    assert close.index("self._calibration.cancel()") < close.index("self._close_rig()")

@case("app: the calibration window opens in front of a main window kept on top")
def _():
    src = open(APP).read()
    body = src[src.index("    def _calibrate_dialog(self):"):src.index("    def _eeprom_backup(self):")]
    assert 'win.attributes("-topmost", True)' in body and "win.lift()" in body

@case("sdr: begin puts back a gain the quiet-on-transmit took down")
def _():
    l = sdr()
    l._restore_tx_gain = lambda: l.calls.append(("restore",))
    l.begin_calibration()
    assert l.calls[0] == ("restore",) and l._tx_seen is False, l.calls

@case("app: the SSB BFO is written and read under its own name")
def _():
    w = app(); done = []
    w._write_calibration(11_057_450, lambda ok: done.append(ok), "ssb_bfo")
    run(w)
    assert w.stored == [("ssb_bfo", 11_057_450)] and done == [True] and w.restarts == 1, (w.stored, done)
    assert w.model.eeprom_settings["ssb_bfo"] == 11_057_450
    w = app(eeprom_settings={"ssb_bfo": 11_057_125}); got = []
    w._calibration_read(got.append, "ssb_bfo")
    assert got == [11_057_125], got

@case("app: what the window says after the SSB BFO")
def _():
    t = app()._calibration_text
    text = t({"kind": "bfo", "ok": True, "old_cal": 11_057_125, "new_cal": 11_057_525,
              "low_hz": 290.0, "high_hz": 2712.0, "target_hz": 1500})
    assert "290–2712 Hz" in text and "middle 1501 Hz" in text and "11057125 → 11057525" in text, text
    text = t({"kind": "bfo", "ok": True, "old_cal": 5, "new_cal": 5, "low_hz": 300.0, "high_hz": 2700.0})
    assert "nothing was changed" in text, text
    text = t({"kind": "bfo", "ok": False, "problem": "none of the test tones came through",
              "old_cal": 5, "new_cal": 5})
    assert "Stopped: none of the test tones" in text, text

@case("app: the window offers both kinds, and the sound device for the tones")
def _():
    src = open(APP).read()
    body = src[src.index("    def _calibrate_dialog(self):"):src.index("    def _eeprom_backup(self):")]
    assert "sCTkSegmentedButton(kind_line" in body and "tone_player.output_devices()" in body
    assert "gv.config.set_Radio_Audio_Output" in body
    assert "self._calibration_start(dialog, state[\"kind\"])" in body
    start = src[src.index("    def _calibration_start(self"):src.index("    def _close_tone_player(self):")]
    assert "tone_player.TonePlayer(device)" in start and "calibration.BFOCalibration(io, value, board=board)" in start
    done = src[src.index("    def _calibration_done(self"):src.index("    @staticmethod\n    def _calibration_text")]
    assert "self._close_tone_player()" in done

@case("sdr: the calibration's gain is put back to the operator's at the end")
def _():
    l = sdr(gain=60.0)
    assert l.begin_calibration()
    assert l.calibration_gain() == 60.0 and l.calibration_gain_range() == (0.0, 100.0)
    l.set_calibration_gain(85.0)
    l.follow = lambda: None
    l.end_calibration()
    assert l.controller.rf_gain == 60.0 and ("gain", 60.0) in l.calls, l.calls

@case("sdr: no gain to set (none, or the hardware's AGC on): None, and nothing sent")
def _():
    l = sdr(gain=None)
    assert l.begin_calibration() and l.calibration_gain() is None
    l2 = sdr(gain=40.0); l2.rf_gain_auto = True
    assert l2.calibration_gain() is None
    l2.set_calibration_gain(90.0)
    assert ("gain", 90.0) not in l2.calls

@case("sdr: the quick check's wide window, the narrow one otherwise")
def _():
    l = sdr(); l.begin_calibration()
    l.calibration_mode("USB", 3000); l.calibration_mode("LSB")
    assert ("mode", "USB", 3000) in l.calls and ("mode", "LSB", 500) in l.calls, l.calls

@case("the window: a CW BFO copy after a good SSB BFO, read before it's written")
def _():
    body = open(APP).read()
    i = body.index("def copy_to_cw():"); j = body.index("def start_or_stop", i) if "def start_or_stop" in body[i:] else i + 4000
    part = body[i:i + 2500]
    assert '_calibration_read(got, "cw_bfo")' in part and '_write_calibration(value, back, "cw_bfo")' in part, part[:400]
    assert part.index('_calibration_read(got, "cw_bfo")') > part.index("def got(current)")
    assert 'r.get("kind") == "bfo" and r.get("ok")' in body and "cw_copy.pack(" in body

@case("the words: any SDR with a TCXO, and the loose pickup")
def _():
    body = open(APP).read()
    assert "RTL-SDR Blog V3, V4 or" in body and "loose end" in body
    assert "One with a TCXO (RSPdx, Airspy HF+) is" not in body

@case("app: a master calibration on a fresh chip sets the SSB BFO to the firmware's default first")
def _():
    w = app(eeprom_settings={"ssb_bfo": 0xFFFFFFFF})
    started, said = [], []
    cal = SimpleNamespace(start=lambda: started.append(True))
    w._calibration = cal
    w._calibration_bfo_first({"status": said.append}, lambda text: said.append(("gave up", text)))
    run(w)
    assert w.stored == [("ssb_bfo", 11_056_500)] and w.restarts == 1 and started == [True], (w.stored, started)
    assert cal.bfo_set == 11_056_500 and any("isn't set" in str(t) for t in said), said
    text = w._calibration_text({"kind": "master", "ok": True, "old_cal": -1, "new_cal": -54579,
                                "errors": [-870.0, 0.5], "dial_hz": 14005600, "bfo_set": 11_056_500})
    assert "Run the SSB BFO calibration next" in text, text

@case("app: a sensible SSB BFO is left alone")
def _():
    w = app(eeprom_settings={"ssb_bfo": 11_055_743})
    started = []
    w._calibration = SimpleNamespace(start=lambda: started.append(True))
    w._calibration_bfo_first({"status": lambda t: None}, lambda t: None)
    run(w)
    assert w.stored == [] and w.restarts == 0 and started == [True], (w.stored, started)

@case("app: the SSB BFO not read: the master calibration stops and says so, nothing measured")
def _():
    w = app()
    w.connection.read_settings = lambda names: None      # never answers
    w.sdr.end_calibration = lambda: None
    started, gave_up = [], []
    w._calibration = SimpleNamespace(start=lambda: started.append(True))
    w._calibration_bfo_first({"status": lambda t: None}, gave_up.append)
    run(w)
    assert started == [] and gave_up and "SSB BFO" in gave_up[0], (started, gave_up)
    assert w._calibration is None and w.stored == []

@case("app: an erased SSB BFO read back (decoded as None) is unset, not unanswered: set to the default")
def _():
    # The station (2026-12-28): the reply came, decoded to None, and read as "didn't send".
    w = app()
    w.connection.read_settings = lambda names: w.timers.append(
        lambda: w.model.eeprom_settings.update(ssb_bfo=None))
    started, gave_up = [], []
    cal = SimpleNamespace(start=lambda: started.append(True))
    w._calibration = cal
    w._calibration_bfo_first({"status": lambda t: None}, gave_up.append)
    run(w)
    assert gave_up == [] and w.stored == [("ssb_bfo", 11_056_500)] and started == [True], (gave_up, w.stored)

class FakeMaster:
    def __init__(self, io, cal):
        self.io, self.cal, self.started = io, cal, False
    def start(self):
        self.started = True
    def _finish(self, ok, problem):
        self.finished = (ok, problem)

def board_app():
    import calibration as calmod
    w = app()
    w._calibration_io = lambda dialog: "io"
    w.done = []
    w._calibration_done = lambda dialog, result: w.done.append(result)
    real = calmod.MasterCalibration
    calmod.MasterCalibration = FakeMaster
    return w, lambda: setattr(calmod, "MasterCalibration", real)

NO_CARRIER = "no carrier found (strongest -50.0 dB, noise -59.0 dB; it must stand 12 dB above the noise) (USB sweep)"

@case("app: no carrier with the V5/V6's default BFO: the V3/V4's (11,996,500) set and measured again")
def _():
    w, undo = board_app()
    try:
        w._calibration = SimpleNamespace(kind="master")
        said = []
        taken = w._calibration_other_board({"status": said.append},
                                           {"ok": False, "problem": NO_CARRIER, "old_cal": -1,
                                            "bfo_set": 11_056_500})
        run(w)
        assert taken is True and w.stored == [("ssb_bfo", 11_996_500)], (taken, w.stored)
        again = w._calibration
        assert isinstance(again, FakeMaster) and again.started and again.bfo_set == 11_996_500, again
        assert any("V3/V4" in t for t in said), said
    finally:
        undo()

@case("app: no carrier with either board's default: the V5/V6's put back, and the window says why")
def _():
    w, undo = board_app()
    try:
        w._calibration = SimpleNamespace(kind="master", other_board=True)
        result = {"ok": False, "problem": NO_CARRIER, "old_cal": -1, "bfo_set": 11_996_500}
        assert w._calibration_other_board({"status": lambda t: None}, result) is True
        run(w)
        assert w.stored == [("ssb_bfo", 11_056_500)] and w.done, (w.stored, w.done)
        assert "either board" in w.done[0]["problem"] and "check the connections" in w.done[0]["problem"]
    finally:
        undo()

@case("app: a finished or other calibration isn't touched")
def _():
    w, undo = board_app()
    try:
        w._calibration = SimpleNamespace(kind="master")
        assert w._calibration_other_board({"status": lambda t: None},
                                          {"ok": True, "problem": None, "bfo_set": 11_056_500}) is False
        w._calibration = SimpleNamespace(kind="bfo")
        assert w._calibration_other_board({"status": lambda t: None},
                                          {"ok": False, "problem": NO_CARRIER, "bfo_set": 11_056_500}) is False
        assert w.stored == []
    finally:
        undo()

def with_new(w, names):
    """FIX (2026-12-28): methods added in 0037, lifted onto an app()."""
    import types, calibration as calmod
    ns = dict(C, console=quiet, calibration=calmod)
    for name, fn in lift(APP, "UbitxCecDesktop", names, ns).items():
        setattr(w, name, types.MethodType(fn, w))
    return w

@case("app: the board version read on CEC 2.0 only, from EEPROM 1064")
def _():
    w = with_new(app(firmware="+v2.00"), ("_calibration_board",))
    asked = []
    def read(names):
        asked.append(names)
        w.timers.append(lambda: w.model.eeprom_settings.update(board_version=[4]))
    w.connection.read_settings = read
    got = []
    w._calibration_board(got.append); run(w)
    assert got == [4] and asked == [("board_version",)], (got, asked)
    w = with_new(app(firmware="+v1.210"), ("_calibration_board",))
    w.connection.read_settings = lambda names: asked.append(("1.21", names))
    got = []
    w._calibration_board(got.append); run(w)
    assert got == [None] and asked == [("board_version",)], (got, asked)
    w = with_new(app(firmware="+v2.00", eeprom_settings={"board_version": [0xFF]}),
                 ("_calibration_board",))
    got = []
    w._calibration_board(got.append)
    assert got == [None], got
    src = open("ubitx_link.py").read()
    assert '"board_version": [0x28, 0x04, 1, 0x59, 0, 1]' in src

@case("app: the SSB BFO calibration refused with the master calibration unset (Mark, 2026-12-28)")
def _():
    for stored, ok in ((-1, False), (0, False), (0xFFFFFFFF, False), (-54709, True)):
        w = with_new(app(eeprom_settings={"master_cal": stored}), ("_calibration_master_check",))
        got = []
        w._calibration_master_check("bfo", got.append)
        assert (got == [None]) == ok, (stored, got)
        if not ok:
            assert "Run the master calibration first" in got[0], got
    w = with_new(app(eeprom_settings={"master_cal": -1}), ("_calibration_master_check",))
    got = []
    w._calibration_master_check("master", got.append)
    assert got == [None], got
    src = open(APP).read()
    start = src[src.index("    def _calibration_start(self"):src.index("    def _calibration_board(self")]
    assert "self._calibration_master_check(" in start and "self._calibration_board(" in start

@case("app: the board known (a V4): the master calibration's first BFO is its own, no other board tried")
def _():
    w = app(eeprom_settings={"ssb_bfo": 0xFFFFFFFF})
    started = []
    cal = SimpleNamespace(start=lambda: started.append(True), board=1)
    w._calibration = cal
    w._calibration_bfo_first({"status": lambda t: None}, lambda t: None)
    run(w)
    assert w.stored == [("ssb_bfo", 11_996_500)] and started == [True], w.stored
    w, undo = board_app()
    try:
        w._calibration = SimpleNamespace(kind="master", board=0)
        assert w._calibration_other_board({"status": lambda t: None},
                                          {"ok": False, "problem": NO_CARRIER, "old_cal": -1,
                                           "bfo_set": 11_056_500}) is False
        assert w.stored == []
    finally:
        undo()

@case("app: a master calibration not settled says so")
def _():
    text = app()._calibration_text({"ok": True, "old_cal": -53959, "new_cal": -54709,
                                    "errors": [-7.5, -4.5, 4.5], "dial_hz": 14005600,
                                    "unsettled_hz": 4.5})
    assert "Not settled" in text and "+4.5 Hz" in text, text

@case("app: a check that couldn't be made after unkeying is said")
def _():
    text = app()._calibration_text({"ok": True, "old_cal": -52905, "new_cal": -54127,
                                    "errors": [-19.6, -1.6], "dial_hz": 14005600, "unchecked": True})
    assert "couldn't confirm" in text, text

@case("app: an averaged master calibration says how well the rounds agree")
def _():
    text = app()._calibration_text({"ok": True, "old_cal": -1, "new_cal": -54605,
                                    "errors": [-868.4, -5.5, 2.9, -5.9], "dial_hz": 14005600,
                                    "averaged": 3, "spread_hz": 4.4})
    assert "agree to ±4.4 Hz" in text and "-54605" in text, text

@case("the words: the radio itself warmed up first (Mark, 2026-12-29)")
def _():
    assert "Let the radio itself warm up for 30 minutes" in open(APP).read()
    assert "Let the radio warm up first" in open("help/index.html").read()

def live_app(answers=True, **model):
    """FIX (2026-12-29): a connection with the live calibration commands; the
    firmware's "vw" answers (or none, for older firmware)."""
    w = app(**model)
    w.model.cal_live_ack = None
    w.sent = []
    codes = {"master_cal": 23, "ssb_bfo": 24, "cw_bfo": 25}
    def set_live(setting, value):
        code = codes[setting]; w.sent.append((setting, value))
        if answers:
            w.timers.append(lambda: setattr(w.model, "cal_live_ack", code))
        return code
    def store():
        w.sent.append(("store",))
        if answers:
            w.timers.append(lambda: setattr(w.model, "cal_live_ack", 26))
        return 26
    w.connection.LIVE_COMMANDS = codes
    w.connection.set_calibration_live = set_live
    w.connection.store_calibration_live = store
    return w

@case("app: live calibration -- set at once, no restart, no EEPROM write; stored at once outside a calibration")
def _():
    w = live_app(); w._calibration = None; done = []
    w._write_calibration(5678, done.append)
    run(w)
    assert done == [True] and w.restarts == 0 and w.stored == [], (done, w.restarts, w.stored)
    assert w.sent == [("master_cal", 5678), ("store",)], w.sent
    assert w.model.eeprom_settings["master_cal"] == 5678 and w._cal_live is True

@case("app: live calibration during a run -- each value set live, stored once at the end")
def _():
    w = live_app(); w._calibration = SimpleNamespace(kind="master"); done = []
    w._write_calibration(5678, done.append); run(w)
    w._write_calibration(5690, done.append); run(w)
    assert done == [True, True] and w.sent == [("master_cal", 5678), ("master_cal", 5690)], w.sent
    assert "master_cal" not in w.model.eeprom_settings and w.restarts == 0
    stored = []
    w._calibration_store_live(stored.append); run(w)
    assert stored == [True] and w.sent[-1] == ("store",) and w.model.eeprom_settings["master_cal"] == 5690

@case("app: older firmware (no answer to the live command) -- written and restarted, and not asked again")
def _():
    w = live_app(answers=False); w._calibration = None; done = []
    w._write_calibration(5678, done.append); run(w)
    assert done == [True] and w.restarts == 1 and w.stored == [("master_cal", 5678)], (done, w.restarts, w.stored)
    assert w._cal_live is False
    w._write_calibration(5690, done.append); run(w)
    assert w.sent == [("master_cal", 5678)], w.sent          # not tried live a second time

@case("app: the window says when the value kept isn't the average itself (Mark, 2026-12-29)")
def _():
    t = app()._calibration_text
    text = t({"ok": True, "old_cal": 8750, "new_cal": 40083, "errors": [497.0, 4.5, -1.6],
              "dial_hz": 14005600, "averaged": 2, "spread_hz": 0.8, "average_cal": 40034})
    assert "within 0.8 Hz of their average" in text and "average is saved" not in text, text
    text = t({"ok": True, "old_cal": -53427, "new_cal": -54694, "errors": [-20.0, 0.5],
              "dial_hz": 14005600, "averaged": 2, "spread_hz": 0.7, "average_cal": -54694})
    assert "their average is saved" in text, text

@case("link: the live commands' bytes (LSB first, the calibration signed) and the vw answer")
def _():
    ns = {"console": quiet}
    fns = lift("ubitx_link.py", "uBITX_Link", ("set_calibration_live", "store_calibration_live"), ns)
    sent = []
    L = type("L", (), dict(fns, LIVE_COMMANDS={"master_cal": "TS_CMD_SETCAL", "ssb_bfo": "TS_CMD_SETSSBBFO",
                                               "cw_bfo": "TS_CMD_SETCWBFO"}))
    l = L(); l._model = SimpleNamespace(cal_live_ack=5)
    l.toRadioCommandDict = {"TS_CMD_SETCAL": 23, "TS_CMD_SETSSBBFO": 24, "TS_CMD_SETCWBFO": 25, "TS_CMD_STORECAL": 26}
    l.sendCommandToMCU = sent.append
    assert l.set_calibration_live("master_cal", -54694) == 23 and l._model.cal_live_ack is None
    assert sent[-1] == bytes([23]) + (-54694 & 0xFFFFFFFF).to_bytes(4, "little"), sent[-1]
    assert l.set_calibration_live("ssb_bfo", 11055917) == 24
    assert sent[-1] == bytes([24]) + (11055917).to_bytes(4, "little")
    assert l.store_calibration_live() == 26 and sent[-1] == bytes([26, 0, 0, 0, 0])
    src = open("ubitx_link.py").read()
    assert 'case "vw":' in src and "def vw_UX_ACK_Calibration" in src

@case("app: 'and restarting the radio' only where it does (live firmware doesn't)")
def _():
    w = app()
    msg = "Writing CW BFO 11055917 (it was 11057277) and restarting the radio…"
    w._cal_live = True
    assert w._cal_words(msg) == "Writing CW BFO 11055917 (it was 11057277)…", w._cal_words(msg)
    assert w._cal_words("Writing the average, calibration 5, and restarting the radio…") == \
        "Writing the average, calibration 5…"
    w._cal_live = False
    assert w._cal_words(msg) == msg
    w._cal_live = None
    assert "if its firmware needs it" in w._cal_words(msg)
    src = open(APP).read()
    assert src.count("self._cal_words(") >= 4 and "app._cal_words(text)" in src

@case("FIX (2027-01-01): an error under 10 Hz to 0.1 Hz -- no more \"-0 Hz\"")
def _():
    t = app()._calibration_text
    base = {"kind": "master", "ok": True, "old_cal": -54694, "new_cal": -54694,
            "dial_hz": 14146950}
    assert "was -0.3 Hz from the dial" in t(dict(base, errors=[-0.2637])), t(dict(base, errors=[-0.2637]))
    assert "was 0 Hz from the dial" in t(dict(base, errors=[0.02]))
    assert "was -460 Hz from the dial" in t(dict(base, errors=[-460.4]))

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
