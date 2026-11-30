"""
FIX (2026-11-30): the volume sent while the knob keeps moving -- at once,
then every VOLUME_SETTLE_MS, the last value always (Mark: a steady scroll
changed nothing until it stopped).

    cd src && python3 ../tests/test_volume_throttle.py
"""
import sys, types
sys.path.insert(0, ".")
gv = types.ModuleType("globalvars")
class Cfg:
    def __getattr__(self, n): return lambda *a, **k: 0
gv.config = Cfg(); sys.modules["globalvars"] = gv
import sdr_link

class Clock:
    """A Tk root's after(), run by hand: now advances, due callbacks fire."""
    def __init__(self): self.now, self.jobs, self.n = 0, {}, 0
    def after(self, ms, fn):
        self.n += 1; self.jobs[self.n] = (self.now + ms, fn); return self.n
    def after_cancel(self, i): self.jobs.pop(i, None)
    def advance(self, ms):
        end = self.now + ms
        while True:
            due = [(t, i) for i, (t, _) in self.jobs.items() if t <= end]
            if not due: break
            t, i = min(due); self.now = t; fn = self.jobs.pop(i)[1]; fn()
        self.now = end

def make():
    sent = []
    ctl = types.SimpleNamespace(set_level=lambda name, v: sent.append(v), volume_range=(0.0, 100.0))
    link = types.SimpleNamespace(root=Clock(), controller=ctl, volume_is_system_wide=False,
                                 profile=types.SimpleNamespace(volume_range=None),
                                 _pending_volume=None, _volume_timer=None,
                                 VOLUME_SETTLE_MS=sdr_link.SDR_Link.VOLUME_SETTLE_MS)
    for name in ("set_volume", "_volume_tick", "_apply_volume", "_level_range"):
        setattr(link, name, getattr(sdr_link.SDR_Link, name).__get__(link))
    return link, sent

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

@case("the first move is sent at once")
def _():
    link, sent = make()
    link.set_volume(40)
    assert sent == [40.0], sent

@case("a steady scroll is heard while it scrolls, not only after")
def _():
    link, sent = make()
    for k in range(20):                     # a step every 40 ms for 0.8 s
        link.set_volume(40 + k)
        link.root.advance(40)
    assert len(sent) >= 5, sent             # about every 150 ms
    link.root.advance(500)
    assert sent[-1] == 59.0, sent           # the last value, always

@case("a single move is sent once")
def _():
    link, sent = make()
    link.set_volume(30)
    link.root.advance(1000)
    assert sent == [30.0], sent

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
