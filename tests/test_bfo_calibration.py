"""
The SSB BFO calibration with test tones (RC3 item 18): calibration.py's
BFOCalibration against a simulated radio -- a crystal filter the BFO places
the audio against -- and an SDR that gives only a signal level through a
USB passband whose position the code finds for itself.

    cd src; python3 ../tests/test_bfo_calibration.py .
"""
import sys, random
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

try:
    import calibration as C
    C.BFOCalibration
except (ImportError, AttributeError):
    C = None

class Sim:
    """center0: the audio middle of the passband at the starting BFO;
    sign: +1 if the IF is BFO + audio (the middle moves down as the BFO goes
    up), -1 the other way; width: the filter's width; skirt: dB per Hz."""
    def __init__(self, bfo=11_057_125, center0=1900, width=2400, sign=+1, skirt=0.15,
                 dial=14_200_000, sdr_lo=150, sdr_width=500, tone_db=-30.0, floor=-95.0,
                 noise=0.3, seed=2, audio_ok=True, write_ok=True, inverted=False):
        self.bfo, self.sign, self.width, self.skirt = bfo, sign, width, skirt
        # the filter's middle in IF terms, fixed by where the passband starts
        self.f_mid = bfo + sign * center0
        self.dial, self.sdr_lo, self.sdr_width = dial, sdr_lo, sdr_width
        self.tone_db, self.floor, self.noise = tone_db, floor, noise
        self.rand = random.Random(seed); self.audio_ok, self.write_ok = audio_ok, write_ok
        self.inverted = inverted       # the radio sends LSB in USB: the tone goes out below the dial
        self.keyed = False; self.tone_hz = None; self.tuned = None; self.sdrmode = None
        self.timers = []; self.now = 0; self.seq = 0; self.writes = []; self.result = None
        self.debug_log = []; self.tone_log = []; self.key_ms = 0; self._key_at = None
    # the radio
    def audio_middle(self):
        return self.sign * (self.f_mid - self.bfo)
    def tone_out_db(self):
        if not (self.keyed and self.tone_hz and self.audio_ok):
            return None
        if_hz = self.bfo + self.sign * self.tone_hz
        d = max(abs(if_hz - self.f_mid) - self.width / 2, 0)
        return self.tone_db - min(60.0, d * self.skirt)
    def dial_hz(self): return self.dial
    def mode(self): return "USB"
    def key(self, on):
        if on and not self.keyed: self._key_at = self.now
        if not on and self.keyed: self.key_ms = max(self.key_ms, self.now - self._key_at)
        self.keyed = on
    def tone(self, hz): self.tone_hz = hz; self.tone_log.append(hz)
    def write_bfo(self, value, then):
        self.writes.append(value)
        if self.write_ok: self.bfo = value
        self.after(3000, lambda: then(self.write_ok))
    # the SDR
    def sdr_mode(self, m): self.sdrmode = m
    def sdr_tune(self, hz): self.tuned = hz
    def _through_sdr(self, audio_hz, db):
        rel = self.dial + audio_hz - self.tuned
        lo, hi = self.sdr_lo, self.sdr_lo + self.sdr_width
        d = max(lo - rel, rel - hi, 0.0)
        return db - min(80.0, d * 0.5)
    def read_level(self):
        n = self.rand.gauss(0, self.noise)
        levels = [self.floor]
        db = self.tone_out_db()
        if db is not None:
            levels.append(self._through_sdr(-self.tone_hz if self.inverted else self.tone_hz, db))
        fixed = getattr(self, "fixed", None)          # another tone going out, (audio Hz, dB)
        if fixed is not None and self.keyed:
            levels.append(self._through_sdr(*fixed))
        return max(levels) + n
    # the loop
    def after(self, ms, fn):
        self.seq += 1; self.timers.append((self.now + ms, self.seq, fn))
    def progress(self, text): pass
    def debug(self, text): self.debug_log.append(text)
    def finish(self, r): self.result = r
    def run(self, cal, limit=200000):
        cal.start(); n = 0
        while self.timers and n < limit:
            self.timers.sort(); t, _, fn = self.timers.pop(0); self.now = max(self.now, t); fn(); n += 1
        return self.result

@case("passband_edges: the -6 dB points each side of the peak; None past the end")
def _():
    assert C, "no BFOCalibration"
    pts = [(a, -30.0 if 700 <= a <= 2700 else -60.0) for a in range(200, 3501, 100)]
    low, high, peak, thr = C.passband_edges(pts)
    assert 600 < low < 700 and 2700 < high < 2800 and peak == -30.0, (low, high)
    pts = [(a, -30.0 if a <= 2700 else -60.0) for a in range(200, 3501, 100)]
    assert C.passband_edges(pts)[0] is None

@case("BFO 400 Hz low: written once, the passband then centred on 1500 Hz")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r and r["ok"], r
    assert abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, s.audio_middle()
    assert abs(r["center_hz"] - 1500) <= C.BFO_GOOD_HZ, r
    assert r["new_cal"] == s.bfo and r["old_cal"] == 11_057_125 and s.writes, (r, s.writes)

@case("either way round: a filter that moves the other way is learned from round 2")
def _():
    assert C, "no BFOCalibration"
    for center0 in (1200, 1900, 2400):
        s = Sim(center0=center0, sign=-1)
        r = s.run(C.BFOCalibration(s, s.bfo))
        assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (center0, r, s.audio_middle())

@case("already centred: nothing written")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1510)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.writes == [] and r["new_cal"] == r["old_cal"], (r, s.writes)

@case("far off, one edge beyond the tones: stepped toward it, then centred")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=2600, width=2400)          # the high edge at 3800, past the tones
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (r, s.audio_middle())

@case("no audio reaching the radio: stopped, unkeyed, tone off, nothing written")
def _():
    assert C, "no BFOCalibration"
    s = Sim(audio_ok=False)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "tones came through" in r["problem"], r
    assert s.keyed is False and s.tone_hz is None and s.writes == []

@case("the radio refusing the BFO is said")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, write_ok=False)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "did not take" in r["problem"], r

@case("never moved further than BFO_MAX_CHANGE_HZ from where it started")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    s.bfo = 11_057_125; cal = C.BFOCalibration(s, s.bfo)
    cal.old_cal = s.bfo - (C.BFO_MAX_CHANGE_HZ - 100)   # as if it had already wandered (the step is +400)
    r = s.run(cal)
    assert not r["ok"] and "outside what is sensible" in r["problem"] and s.writes == [], r

@case("stopped by the operator: unkeyed and tone off at once")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    cal = C.BFOCalibration(s, s.bfo); cal.start()
    for _ in range(8):
        s.timers.sort(); t, _, fn = s.timers.pop(0); s.now = t; fn()
    cal.cancel()
    assert s.keyed is False and s.tone_hz is None and s.result["problem"] == "stopped"

@case("each round keyed well under the limit; every tone in the trace")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    s.run(C.BFOCalibration(s, s.bfo))
    assert s.key_ms < 40_000, s.key_ms
    assert sum(t.startswith("tone ") and t.endswith(("dB", "")) for t in s.debug_log) >= len(C.BFO_TONES)
    assert any(t.startswith("round 1: passband") for t in s.debug_log), s.debug_log[-3:]

@case("the master calibration is unchanged by all this")
def _():
    assert C, "no BFOCalibration"
    import importlib
    assert issubclass(C.BFOCalibration, C.MasterCalibration)
    assert C.MasterCalibration._round_now is not C.BFOCalibration._round_now

@case("whole-dB, noisy readings (as SDRoxide gives them): still centred within 25 Hz")
def _():
    assert C, "no BFOCalibration"
    worst = 0
    for seed in range(4):
        for center0, sign in ((1900, 1), (1150, 1), (1800, -1)):
            s = Sim(center0=center0, sign=sign, noise=1.0, seed=seed)
            raw = s.read_level
            s.read_level = lambda raw=raw: float(round(raw()))
            r = s.run(C.BFOCalibration(s, s.bfo))
            assert r["ok"], (seed, center0, sign, r["problem"])
            worst = max(worst, abs(s.audio_middle() - 1500))
    assert worst <= C.BFO_GOOD_HZ + 10, worst

@case("a strong tone that doesn't follow ours (the station's 1500 Hz): refused, nothing written")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    s.fixed = (1500, 0.0)                          # 30 dB over our tones, always at 1500 Hz
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "stayed put" in r["problem"] and s.writes == [], r
    assert s.keyed is False and s.tone_hz is None
    assert any(t.startswith("follow check") for t in s.debug_log)

@case("a tone stuck at its first frequency: refused (it doesn't follow)")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    real = s.tone
    def stuck(hz):
        if s.tone_hz is None or hz is None:
            real(hz)
    s.tone = stuck
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and s.writes == [], r

@case("a passband narrower than an SSB filter is refused")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1500, width=300)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "only" in r["problem"] and "wide" in r["problem"] and s.writes == [], r

@case("the wrong sideband (Mark's radio, BFO 11,059,800): said plainly, nothing written")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_059_800, center0=1500, inverted=True)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "wrong sideband" in r["problem"], r
    assert "11056500" in r["problem"] and s.writes == [] and s.keyed is False and s.tone_hz is None, r

@case("one edge beyond, the width already measured: finished from the other edge")
def _():
    assert C, "no BFOCalibration"
    # Mark's round 5: low edge exactly 6 dB down at 200 Hz, high edge 2775
    pts = [(200, 2.0), (300, 3.0), (400, 3.0), (500, 4.0), (600, 5.0), (700, 6.0), (800, 6.0),
           (900, 6.5)] + [(a, 7.0) for a in range(1000, 1700, 100)] + [(1700, 8.0), (1800, 8.0),
           (1900, 8.0)] + [(a, 7.0) for a in range(2000, 2700, 100)] + [(2700, 5.0), (2800, 1.0),
           (2900, -3.0), (3000, -7.0), (3100, -11.0), (3200, -14.0), (3300, -17.5), (3400, -20.5),
           (3500, -23.0)]
    s = Sim(bfo=11_055_847)
    cal = C.BFOCalibration(s, s.bfo)
    cal.rounds = 5; cal.width = 2558          # round 4: 267-2825 Hz
    cal._analyse(pts)
    assert s.result and s.result["ok"] and s.writes == [], s.result
    assert abs(s.result["center_hz"] - 1500) <= C.BFO_GOOD_HZ, s.result

@case("a wide filter reaching below the lowest tone: centred, not given up on")
def _():
    assert C, "no BFOCalibration"
    for center0 in (1400, 1550, 1100):
        s = Sim(bfo=11_056_500, center0=center0, width=2700)
        r = s.run(C.BFOCalibration(s, s.bfo))
        assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (center0, r, s.audio_middle())

@case("the firmware's own BFO limits: a V6 BFO is never taken past 11,060,000")
def _():
    assert C, "no BFOCalibration"
    assert C.bfo_limits(11_057_125) == (11_048_000, 11_060_000)
    assert C.bfo_limits(11_997_000) == (11_990_000, 12_010_000)
    s = Sim(bfo=11_059_800, center0=1900)       # the fix would be +400 -> 11,060,200
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "11060000" in r["problem"] and s.writes == [], r

@case("the first tone is 2000 Hz, near the middle of a typical passband")
def _():
    assert C, "no BFOCalibration"
    assert C.BFO_OFFSET_TONES[0] == 2000

@case("a tone too weak to measure is said to be weak, not blamed on another signal")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900)
    cal = C.BFOCalibration(s, s.bfo)
    cal._judge_follow(2000, 1500, -49.0, -36.0, -36.0, -49.0, -49.0)   # Mark's: -36 against -36
    assert s.result and not s.result["ok"] and "too weak" in s.result["problem"], s.result
    assert "stayed put" not in s.result["problem"] and s.writes == []

@case("every tone found but weak (the drive and the SDR's gain turned right down): said so")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, tone_db=-80.0)          # about 15 dB over the noise
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "too weak" in r["problem"] and s.writes == [], r
    assert s.keyed is False and s.tone_hz is None

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
