"""
FIX (2026-11-30): the console -- quiet by default, detail by topic
(UBITX_DEBUG / --debug), the old switches kept, and a flood of one warning
cut short.

    cd src && python3 ../tests/test_console.py
"""
import sys, io, contextlib
sys.path.insert(0, ".")
import console

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def said(fn):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn()
    return buf.getvalue()

@case("nothing asked for: no topics")
def _():
    assert console.chosen({}, []) == set()

@case("UBITX_DEBUG names topics")
def _():
    assert console.chosen({"UBITX_DEBUG": "rig, SDR"}, []) == {"rig", "sdr"}

@case("--debug, either form, adds to them")
def _():
    assert console.chosen({"UBITX_DEBUG": "rig"}, ["--debug", "timing"]) == {"rig", "timing"}
    assert console.chosen({}, ["--debug=app,trace"]) == {"app", "trace"}
    assert console.chosen({}, ["--debug"]) == set(console.TOPICS)

@case("all is every topic")
def _():
    assert console.chosen({"UBITX_DEBUG": "all"}, []) == set(console.TOPICS)

@case("the old switches still work")
def _():
    assert console.chosen({"UBITX_SDR_TRACE": "1", "UBITX_RIG_TIMING": "1"}, []) == {"trace", "timing"}

@case("a name not known is said, and left out")
def _():
    text = said(lambda: console.chosen({"UBITX_DEBUG": "rig,radio"}, []))
    assert "radio" in text and console.chosen({"UBITX_DEBUG": "rig,radio"}, []) == {"rig"}

@case("detail only for its topic; warnings always")
def _():
    console.ON.clear()
    assert said(lambda: console.debug("rig", "x")) == ""
    assert said(lambda: console.warn("w")) == "w\n"
    console.ON.add("rig")
    assert said(lambda: console.debug("rig", "x")) == "x\n"
    assert said(lambda: console.debug("sdr", "y")) == ""
    console.ON.clear()

@case("a flood: the first three in full, one line for the rest, then again after a while")
def _():
    console._bursts.clear()
    text = said(lambda: [console.warn_burst("k", "SUMMARY", f"bad {i}") for i in range(20)])
    lines = text.splitlines()
    assert lines[:3] == ["bad 0", "bad 1", "bad 2"] and len(lines) == 4 and "SUMMARY" in lines[3], lines
    console._bursts["k"][0] -= 10              # the burst long over
    assert said(lambda: console.warn_burst("k", "SUMMARY", "bad again")) == "bad again\n"

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
