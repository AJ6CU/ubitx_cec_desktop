"""
DEC sets the receiver up (200 Hz, AGC off, CW peak on) only for SDRangel
-- RC3 item 2. SDRoxide and Brown decode before AGC and the peak filter.

    cd src; python3 ../tests/test_decode_setup.py .
"""
import sys, os, ast, tempfile, textwrap, importlib
from types import SimpleNamespace
sys.path.insert(0, '.')
tmp = tempfile.mkdtemp()
import app_paths
app_paths.config_path = lambda name: os.path.join(tmp, name)
import sdr_programs
importlib.reload(sdr_programs)

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

# _set_decoding lifted from sdr_link (which needs tkinter) onto a fake link.
src = open("sdr_link.py").read()
tree = ast.parse(src)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SDR_Link")
fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_set_decoding")
ns = {"console": SimpleNamespace(warn=lambda *a: None, debug=lambda *a: None), "FILTER": "filter"}
exec(textwrap.dedent(ast.get_source_segment(src, fn)), ns)
set_decoding = ns["_set_decoding"]
HZ = int(next(ast.literal_eval(n.value) for n in cls.body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "") == "DECODE_FILTER_HZ"))

class Controller:
    def __init__(self):
        self.filter_width, self.dsp, self.decoder = 500, {"agc": True, "cw": False}, False
    def set_decoder(self, on): self.decoder = on; return True
    def set_dsp(self, f, on): self.dsp[f] = on

def link(key):
    c = Controller()
    l = SimpleNamespace(profile=sdr_programs.profile_for(key), controller=c,
                        capabilities={"filter"}, DECODE_FILTER_HZ=HZ,
                        _decoding=False, _decode_saved=None, audio=0)
    l.set_filter = lambda w: setattr(c, "filter_width", w)
    l.dsp_on = lambda f: c.dsp[f]
    l._switched = lambda f: True
    l._audio_changed = lambda: setattr(l, "audio", l.audio + 1)
    return l, c

def key_named(name):
    return next(k for k, p in sdr_programs.PROFILES.items() if p.name == name)

@case("the shipped profiles: only SDRangel sets the receiver up")
def _():
    setup = {p.name for p in sdr_programs.PROFILES.values() if getattr(p, "decode_setup", None)}
    assert setup == {"SDRangel"}, setup

@case("SDRangel: DEC on narrows, AGC off, peak on; off puts them back")
def _():
    l, c = link(key_named("SDRangel"))
    set_decoding(l, True)
    assert c.decoder and (c.filter_width, c.dsp) == (200, {"agc": False, "cw": True}), (c.filter_width, c.dsp)
    set_decoding(l, False)
    assert not c.decoder and (c.filter_width, c.dsp) == (500, {"agc": True, "cw": False}), (c.filter_width, c.dsp)

for name in ("SDRoxide", "SDRoxide Brown"):
    @case(f"{name}: DEC starts the decoder and leaves the filter, AGC and peak alone")
    def _(name=name):
        l, c = link(key_named(name))
        set_decoding(l, True)
        assert c.decoder and l._decoding, (c.decoder, l._decoding)
        assert (c.filter_width, c.dsp) == (500, {"agc": True, "cw": False}), (c.filter_width, c.dsp)
        c.filter_width = 300                       # the operator changes it meanwhile
        set_decoding(l, False)
        assert not c.decoder and not l._decoding
        assert (c.filter_width, c.dsp) == (300, {"agc": True, "cw": False}), (c.filter_width, c.dsp)

@case("your own sdr_programs.json can turn it on for another program")
def _():
    k = key_named("SDRoxide Brown")
    p = sdr_programs.Profile(k, {"name": "x", "protocol": "rigctl", "decode_setup": True})
    assert p.decode_setup is True

@case("SDRangel's filter moves in 100 Hz steps: DEC asks for a width it can give (200)")
def _():
    assert HZ == 200, HZ

@case("the decoded-CW line stays on screen with DEC off (the window keeps its height)")
def _():
    app = open("ubitx_cec_desktop.py").read()
    body = app[app.index("    def _show_decode_strip(self):"):]
    body = body[:body.index("\n    def ", 10)]
    assert "grid_remove" not in body and ".grid(" not in body, "the strip still comes and goes"
    assert "self.decode_strip.grid(row=3" in app, "the strip is not placed at build"

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
