"""
"rit +N Hz" keeps up with the digits while the dial turns (RC3 item 5):
the note is worked out from the number shown, not the one confirmed.

    cd src; python3 ../tests/test_rit_note.py .
"""
import sys, re
sys.path.insert(0, '.')
import radio_model

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def model(split=False):
    m = radio_model.RadioModel()
    m.set_frequency("a", 7_030_000); m.set_frequency("b", 7_031_000)
    m.split = split
    m.rit, m.rit_base_hz = True, 7_030_000
    m.set_frequency("a", 7_030_200)                    # confirmed: +200
    return m

@case("confirmed only: the note gives the confirmed offset")
def _():
    m = model()
    assert "rit +200 Hz" in m.role_note("rx"), m.role_note("rx")

@case("a pending dial value: the note gives ITS offset")
def _():
    m = model()
    n = m.role_note("rx", shown_hz=7_030_500)
    assert "rit +500 Hz" in n, n
    assert "tx stays at" in n, n

@case("in split too, measured from where receive started")
def _():
    m = model(split=True)
    n = m.role_note("rx", shown_hz=7_029_900)
    assert "rit -100 Hz" in n and "from" in n, n

@case("the RX panel redraws the note when it draws a pending value")
def _():
    src = open("ubitx_cec_desktop.py").read()
    body = src[src.index("    def show_pending(self, displayed_hz):"):]
    body = body[:body.index("\n    def ", 10)]
    assert re.search(r'role_note\("rx",\s*shown_hz=self\._target\)', body), "show_pending leaves the note"

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
