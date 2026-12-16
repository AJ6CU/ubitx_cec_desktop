"""
Band memory (RC3 item 8): picking a band goes back to where you were on it.

BandMemory itself, then the app's _on_band / _note_band_spot / _band_memory /
_save_band_memory, lifted out of ubitx_cec_desktop.py with ast and run on a
fake window (the module needs tkinter and a serial port to import).

    cd src; python3 ../tests/test_band_memory.py .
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
    import band_memory
except ImportError:
    band_memory = None
import radio_model
BANDS = radio_model.RadioModel.BANDS

# --- BandMemory --------------------------------------------------------------
@case("a spot is remembered per band, and a band never visited has none")
def _():
    assert band_memory, "no band_memory"
    m = band_memory.BandMemory(BANDS)
    assert m.note(14_074_000, "USB") is True
    assert m.spot("20 m") == (14_074_000, "USB")
    assert m.spot("40 m") is None

@case("outside a band, or in an odd mode, nothing is noted")
def _():
    assert band_memory, "no band_memory"
    m = band_memory.BandMemory(BANDS)
    assert m.note(15_000_000, "USB") is False          # WWV, between bands
    assert m.note(7_074_000, "DFT") is False
    assert m.spot("40 m") is None and not m.changed

@case("the latest spot wins; the same spot again is not a change")
def _():
    assert band_memory, "no band_memory"
    m = band_memory.BandMemory(BANDS)
    m.note(7_030_000, "CWL"); m.stored()
    assert m.note(7_030_000, "CWL") is False and not m.changed
    m.note(7_074_000, "USB")
    assert m.spot("40 m") == (7_074_000, "USB") and m.changed

@case("kept and read back from the settings; junk and out-of-band entries dropped")
def _():
    assert band_memory, "no band_memory"
    m = band_memory.BandMemory(BANDS)
    m.note(14_025_000, "CWU"); m.note(7_200_000, "LSB")
    saved = m.stored()
    saved.update({"10 m": {"hz": 14_000_000, "mode": "USB"}, "15 m": {"hz": "x"}, "17 m": None})
    again = band_memory.BandMemory(BANDS, saved)
    assert again.spot("20 m") == (14_025_000, "CWU")
    assert again.spot("40 m") == (7_200_000, "LSB")
    assert again.spot("10 m") is None and again.spot("15 m") is None and again.spot("17 m") is None

# --- the app's methods, on a fake window --------------------------------------
def lift(names):
    src = open("ubitx_cec_desktop.py").read()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "UbitxCecDesktop")
    found = {}
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            found[node.name] = textwrap.dedent(ast.get_source_segment(src, node))
    return found

gv = types.SimpleNamespace(config=types.SimpleNamespace(config_data={}, saved=0))
gv.config.saveConfig = lambda: setattr(gv.config, "saved", gv.config.saved + 1)
console = types.SimpleNamespace(debug=lambda *a, **k: None)

def window(freq=14_074_000, mode="USB", stored=None):
    methods = lift({"_on_band", "_note_band_spot", "_band_memory", "_save_band_memory"})
    ns = {"BandMemory": getattr(band_memory, "BandMemory", None), "gv": gv, "console": console}
    W = type("W", (), {"PREFERENCES_KEY": "Preferences"})
    for name, code in methods.items():
        exec(code, ns); setattr(W, name, ns[name])
    gv.config.config_data = {"Preferences": {"band_memory": stored}} if stored else {}
    gv.config.saved = 0
    w = W.__new__(W)
    model = radio_model.RadioModel.__new__(radio_model.RadioModel)
    w.model = types.SimpleNamespace(BANDS=BANDS, locked=False, transmitting=False, rx_vfo="a",
                                    rit_offset=0, hz=freq, mode=mode, active="a")
    w.model.frequency = lambda v: w.model.hz
    w.model.mode_of = lambda v: w.model.mode
    w.model.band_name = lambda which=None: next((n for n, lo, hi in BANDS if lo <= w.model.hz <= hi), None)
    w.asked = []
    # set_mode_everywhere since 2026-12-16 (both VFOs in split); set_mode would be a bug
    w.connection = types.SimpleNamespace(set_role_frequency=lambda r, hz: w.asked.append(("f", hz)),
                                         set_mode_everywhere=lambda m: w.asked.append(("m", m)))
    w.sdr = types.SimpleNamespace(frame_band=lambda a, b: None)
    w.mode_picker = types.SimpleNamespace(set=lambda m: None)
    w.picked = None
    w.band_picker = types.SimpleNamespace(get=lambda: w.picked, set=lambda v: None)
    w.rig_state = "connected"
    w.scanner = types.SimpleNamespace(running=False)
    w.OFF_BAND = "--"
    return w

def go(w, band, hz=None, mode=None):
    """Pick a band; the rig then reports where it went (as it would)."""
    w.asked.clear(); w.picked = band
    w._on_band()
    for kind, value in w.asked:
        if kind == "f": w.model.hz = value
        if kind == "m": w.model.mode = value
    w._note_band_spot()
    return list(w.asked)

@case("app: 20 m -> 40 m -> 20 m comes back to the 20 m spot and mode")
def _():
    w = window(14_025_000, "CWU")
    w._note_band_spot()
    assert go(w, "40 m") == [("f", 7_000_000), ("m", "CWL")]    # never visited: the edge
    w.model.hz = 7_074_000; w.model.mode = "USB"; w._note_band_spot()   # tuned there
    assert go(w, "20 m") == [("f", 14_025_000), ("m", "CWU")], w.asked
    assert go(w, "40 m") == [("f", 7_074_000), ("m", "USB")], w.asked

@case("app: picking the band you're on goes to its lower edge")
def _():
    w = window(14_074_000, "USB"); w._note_band_spot()
    assert go(w, "20 m") == [("f", 14_000_000), ("m", "USB")], w.asked

@case("app: not noted while the app's scan runs, transmitting, or not connected")
def _():
    for setup in ({"scan": True}, {"tx": True}, {"state": "silent"}):
        w = window(14_074_000, "USB"); w._note_band_spot()
        w.scanner.running = setup.get("scan", False)
        w.model.transmitting = setup.get("tx", False)
        w.rig_state = setup.get("state", "connected")
        w.model.hz = 14_200_000; w._note_band_spot()
        w.scanner.running = False; w.model.transmitting = False; w.rig_state = "connected"
        go(w, "40 m")
        assert go(w, "20 m")[0] == ("f", 14_074_000), (setup, w.asked)

@case("app: not noted before the rig has reported a frequency (the model's seed)")
def _():
    w = window(14_025_000, "CWU"); w._note_band_spot()       # a real 20 m spot
    w.model.hz, w.model.mode = 14_000_000, "USB"            # a restart: the seed
    w.model.frequency_heard = False
    w._note_band_spot()
    w.model.frequency_heard = True
    w.model.hz, w.model.mode = 7_100_000, "LSB"; w._note_band_spot()
    assert go(w, "20 m") == [("f", 14_025_000), ("m", "CWU")], w.asked

@case("model: frequency_heard starts False and is set by a reported frequency")
def _():
    m = radio_model.RadioModel()
    assert m.frequency_heard is False
    m.set_frequency("a", 7_074_000)
    assert m.frequency_heard is True

@case("app: with RIT on, the dial where RIT was switched on is remembered")
def _():
    w = window(14_074_300, "USB"); w.model.rit_offset = 300
    w._note_band_spot(); w.model.rit_offset = 0
    go(w, "40 m")
    assert go(w, "20 m")[0] == ("f", 14_074_000), w.asked

@case("app: saved with the preferences on a band pick, and read back at start")
def _():
    w = window(14_025_000, "CWU"); w._note_band_spot()
    go(w, "40 m")
    saved = gv.config.config_data["Preferences"]["band_memory"]
    assert saved["20 m"] == {"hz": 14_025_000, "mode": "CWU"}, saved
    w2 = window(7_100_000, "LSB", stored=saved)
    assert go(w2, "20 m") == [("f", 14_025_000), ("m", "CWU")], w2.asked

@case("app: the dial turning does not write the settings file")
def _():
    w = window(14_074_000, "USB")
    for hz in range(14_074_000, 14_075_000, 100):
        w.model.hz = hz; w._note_band_spot()
    assert gv.config.saved == 0, gv.config.saved

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
