"""
A fresh chip's reports (Mark, 2026-12-28): a new Pico's blank EEPROM made the
radio report VFO B's mode as '/'. Its handler raised, the exception left the
serial reader, and nothing the radio sent was heard again -- every write
"not acknowledged", every read "no reply" -- and the CW panel's note for the
failed band-table write raised a KeyError of its own.

    cd src; python3 ../tests/test_fresh_chip.py .
"""
import sys, re, textwrap
from types import SimpleNamespace
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def method(path, name):
    """The source of a def (at any depth), dedented."""
    src = open(path).read()
    m = re.search(rf"^([ \t]*)def {name}\(", src, re.M)
    assert m, f"no {name} in {path}"
    indent = m.group(1)
    lines = src[m.start():].split("\n")
    body = [lines[0]]
    for ln in lines[1:]:
        if ln.strip() and not ln.startswith(indent + " ") and not ln.startswith(indent + "\t"):
            break
        body.append(ln)
    return textwrap.dedent("\n".join(body))

warned = []
console = SimpleNamespace(warn=lambda *a, **k: warned.append(" ".join(map(str, a))),
                          debug=lambda *a, **k: None)
MODES = ("DFT", "ERR", "LSB", "USB", "CWL", "CWU")

def handlers():
    ns = {"MODES": MODES, "console": console}
    for n in ("_mode_value", "_extract_value", "cc_UX_Set_Primary_Mode",
              "ca_UX_Set_VFO_A_Mode", "cb_UX_Set_VFO_B_Mode"):
        exec(method("ubitx_link.py", n), ns)
    H = type("H", (), {n: ns[n] for n in ("_mode_value", "_extract_value", "cc_UX_Set_Primary_Mode",
                                          "ca_UX_Set_VFO_A_Mode", "cb_UX_Set_VFO_B_Mode")})
    h = H(); h.modes = {}
    h._model = SimpleNamespace(set_mode=lambda which, mode: h.modes.__setitem__(which, mode))
    return h

def report(cmd, value):
    return list(f"pm.{cmd}.val={value}") + ["\xff"] * 3

@case("a mode that isn't one ('/' from a fresh chip): said, left as it was, no exception")
def _():
    h = handlers(); warned.clear()
    h.cb_UX_Set_VFO_B_Mode(report("cb", "/"))
    h.ca_UX_Set_VFO_A_Mode(report("ca", ""))
    h.cc_UX_Set_Primary_Mode(report("cc", "9"))
    assert h.modes == {}, h.modes
    assert len(warned) == 3 and "VFO B" in warned[0] and "'/'" in warned[0], warned

@case("real modes still set")
def _():
    h = handlers()
    h.cb_UX_Set_VFO_B_Mode(report("cb", "3")); h.ca_UX_Set_VFO_A_Mode(report("ca", "2"))
    assert h.modes == {"b": "USB", "a": "LSB"}, h.modes

@case("the reader goes on after a report it can't handle")
def _():
    src = open("ubitx_link.py").read()
    i = src.index("self._note_repeat(frame[3] + frame[4])")
    part = src[i:i + 900]
    assert re.search(r"try:\s+self\._process_radio_command\(frame\)\s+except Exception", part), part[:300]

@case("the CW panel's note names any setting, the band table's pieces included")
def _():
    ns = {}
    exec(method("ubitx_cec_desktop.py", "_setting_name"), ns)
    f = ns["_setting_name"]
    names = {"ssb_bfo": "SSB BFO"}
    assert f(names, "band_ranges_2") == "band table" and f(names, "band_head") == "band table"
    assert f(names, "ssb_bfo") == "SSB BFO" and f(names, "if_shift") == "if shift"
    body = open("ubitx_cec_desktop.py").read()
    assert "names[m.cw_write_failed]" not in body

# --- long writes in pieces (the firmware's 20-byte command buffer) -------------
def link():
    ns = {"console": console, "STEP_SETTLE_MS": 0, "CHANNEL_WRITE_TIMEOUT_MS": 100,
          "CHANNEL_READ_RETRIES": 2}
    names = ("_queue_stored", "_write_pieces", "_send_cw_write", "_on_cw_written",
             "_cw_write_timed_out", "_after_band_write")
    for n in names:
        exec(method("ubitx_link.py", n), ns)
    src = open("ubitx_link.py").read()
    maxd = int(re.search(r"WRITE_MAX_DATA = (\d+)", src).group(1))
    L = type("L", (), dict({n: ns[n] for n in names}, WRITE_MAX_DATA=maxd, BAND_READS=()))
    l = L(); l.sent = []; l.timers = []
    l.root = SimpleNamespace(after=lambda ms, fn: l.timers.append(fn) or len(l.timers),
                             after_cancel=lambda t: None)
    l.sendCommandToMCU = lambda b: l.sent.append(list(b))
    l._model = SimpleNamespace(cw_write_failed=None, eeprom_settings={}, settings_pending={},
                               cw_pending={}, changed=lambda: None, bands_writing=True)
    l.read_settings = lambda keys: None
    return l

def run(l):
    while l.timers:
        fn = l.timers.pop(0)
        if getattr(fn, "__name__", "") != "_cw_write_timed_out":
            fn()

def write_cmd(address, data):
    lsb, msb = address & 0xFF, address >> 8
    return [0x20, lsb, msb, len(data), (lsb + msb + len(data)) % 256] + list(data)

@case("a 20-byte band-table write goes as pieces of 9 or fewer, each its own address and checksum")
def _():
    l = link()
    pieces = l._write_pieces("band_ranges_1", "v", 262, write_cmd(262, range(20)))
    assert [len(p[3]) - 5 for p in pieces] == [9, 9, 2], pieces
    assert [p[2] for p in pieces] == [262, 271, 280]
    for name, value, at, cmd, kind in pieces:
        assert cmd[1] == at & 0xFF and cmd[2] == at >> 8 and cmd[4] == (cmd[1] + cmd[2] + cmd[3]) % 256
        assert 11 + cmd[3] <= 20, "the firmware's 20-byte buffer"
    assert pieces[-1][0] == "band_ranges_1" and pieces[-1][4] == "stored" and pieces[0][4] == "piece"
    assert sum((p[3][5:] for p in pieces), []) == list(range(20))
    assert len(l._write_pieces("ssb_bfo", 1, 8, write_cmd(8, [1, 2, 3, 4]))) == 1

@case("a piece stays under the old firmware's checksum limit where it can (low + high + length < 256)")
def _():
    l = link()
    pieces = l._write_pieces("x", "v", 0x0F8, write_cmd(0x0F8, range(12)))
    assert pieces[0][3][3] == 7 and pieces[0][3][1] + pieces[0][3][2] + pieces[0][3][3] < 256, pieces
    assert sum((p[3][5:] for p in pieces), []) == list(range(12))

@case("through the queue: each piece confirmed by its address; the setting recorded at the last")
def _():
    l = link()
    l._queue_stored("band_ranges_1", list(range(20)), 262, write_cmd(262, range(20)))
    for at in (262, 271):
        assert l._on_cw_written(at) is True
        assert "band_ranges_1" not in l._model.eeprom_settings
        run(l)
    assert l._on_cw_written(280) is True
    assert l._model.eeprom_settings["band_ranges_1"] == list(range(20))
    assert [c[1] + 256 * c[2] for c in l.sent] == [262, 271, 280], l.sent

@case("a piece given up on: the rest of that setting dropped, the setting said to have failed")
def _():
    l = link()
    l._queue_stored("callsign", ("AJ6CU", False), 0x30C, write_cmd(0x30C, range(14)))
    l._queue_stored("ssb_bfo", 11055743, 8, write_cmd(8, [1, 2, 3, 4]))
    l._cw_write_attempts = 9                      # past the retries
    l._cw_write_timed_out()
    assert l._model.cw_write_failed == "callsign", l._model.cw_write_failed
    assert [w[0] for w in l._cw_writes] == ["ssb_bfo"], l._cw_writes

@case("the serial port gone (the Pico unplugged): said once, the reader stops")
def _():
    src = open("ubitx_link.py").read()
    i = src.index("        def _reader(self):")
    part = src[i:i + 1200]
    assert re.search(r"try:\s+self\._read_pass\(\)\s+except \(OSError, serial\.SerialException\)", part), part[:500]

@case("an empty callsign (a fresh chip has none) is a report, not 'no value'")
def _():
    src = open("ubitx_link.py").read()
    line = next(l for l in src.split("\n") if "len(self._extract_value(buffer, 10, len(buffer) - 3)) < 1" in l)
    assert 'command != "sc"' in line, line

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
