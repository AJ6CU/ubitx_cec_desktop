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

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
