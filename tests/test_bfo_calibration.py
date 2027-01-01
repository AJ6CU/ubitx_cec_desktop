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
                 noise=0.3, seed=2, audio_ok=True, write_ok=True, gain=50.0,
                 carrier_db=None, switch_dbfs=None):
        self.bfo, self.sign, self.width, self.skirt = bfo, sign, width, skirt
        # the filter's middle in IF terms, fixed by where the passband starts
        self.f_mid = bfo + sign * center0
        self.dial, self.sdr_lo, self.sdr_width = dial, sdr_lo, sdr_width
        self.tone_db, self.floor, self.noise = tone_db, floor, noise
        self.rand = random.Random(seed); self.audio_ok, self.write_ok = audio_ok, write_ok
        # FIX (2026-12-27): the SDR's gain (None: not settable), its width, the
        # tone's level -- a centre0 below 0 puts the filter on the far side of
        # the BFO: the wrong sideband, as Mark's radio was.
        self.gain, self.width_now, self.tone_lvl = gain, sdr_width, -26.0
        # FIX (2026-12-28): the radio's leftover carrier on the dial (keyed, dB at
        # gain 50), and an RF-sensing T/R switch: it switches over once a tone at
        # switch_dbfs or louder plays while keyed, until unkeyed; before that the
        # SDR hears the radio 60 dB stronger.
        self.carrier_db, self.switch_dbfs, self.switched = carrier_db, switch_dbfs, False
        self.keyed = False; self.tone_hz = None; self.tuned = None; self.sdrmode = None
        self.timers = []; self.now = 0; self.seq = 0; self.writes = []; self.result = None
        self.debug_log = []; self.tone_log = []; self.key_ms = 0; self._key_at = None
    # the radio
    def audio_middle(self):
        return self.sign * (self.f_mid - self.bfo)
    def _filter_db(self, if_hz):
        d = max(abs(if_hz - self.f_mid) - self.width / 2, 0)
        return -min(60.0, d * self.skirt)
    def _gain_db(self):
        return 0.4 * (self.gain - 50.0) if self.gain is not None else 0.0
    def tone_outs(self):
        """What goes out: (Hz from the dial, dB) -- the balanced modulator makes
        both sidebands; the filter picks. Above the dial is the right one."""
        if not (self.keyed and self.tone_hz and self.audio_ok):
            return []
        a = self.tone_hz
        base = self.tone_db + (self.tone_lvl + 26.0) + self._gain_db()
        # FIX (2027-01-01): the audio chain's own low-end roll-off (the sound
        # card and the mic amplifier's coupling), before the filter -- the V6 at
        # the station: 300 Hz 4 dB down, 500 Hz 2.5, 700 Hz 1, flat from 900
        hp = getattr(self, "audio_hp", None)
        if hp:
            corner, db_per_hz = hp
            base -= max(0.0, (corner - a) * db_per_hz)
        return [(a, base + self._filter_db(self.bfo + self.sign * a)),
                (-a, base + self._filter_db(self.bfo - self.sign * a))]
    def tone_level(self, db): self.tone_lvl = db
    def sdr_gain(self): return self.gain
    def sdr_gain_range(self): return (0.0, 100.0)
    def set_sdr_gain(self, v): self.gain = float(v)
    def dial_hz(self): return self.dial
    def mode(self): return "USB"
    def key(self, on):
        if on and not self.keyed: self._key_at = self.now
        if not on and self.keyed: self.key_ms = max(self.key_ms, self.now - self._key_at)
        if not on: self.switched = False
        self.keyed = on
    def tone(self, hz): self.tone_hz = hz; self.tone_log.append(hz)
    def write_bfo(self, value, then):
        self.writes.append(value)
        if self.write_ok: self.bfo = value
        self.after(3000, lambda: then(self.write_ok))
    # the SDR
    def sdr_mode(self, m, width=None): self.sdrmode = m; self.width_now = width or self.sdr_width
    def sdr_tune(self, hz): self.tuned = hz
    def _through_sdr(self, audio_hz, db):
        rel = self.dial + audio_hz - self.tuned
        lo, hi = self.sdr_lo, self.sdr_lo + self.width_now
        if self.sdrmode == "LSB":
            lo, hi = -hi, -lo
        d = max(lo - rel, rel - hi, 0.0)
        return db - min(80.0, d * 0.5)
    def read_level(self):
        n = self.rand.gauss(0, self.noise)
        levels = [self.floor + (0.1 * (self.gain - 50.0) if self.gain is not None else 0.0)]
        outs = list(self.tone_outs())
        if self.carrier_db is not None and self.keyed:
            outs.append((0, self.carrier_db + self._gain_db()))
        if self.switch_dbfs is not None and self.keyed:
            if self.tone_hz and self.audio_ok and self.tone_lvl >= self.switch_dbfs:
                self.switched = True
            if not self.switched:
                outs = [(rf, db + 60.0) for rf, db in outs]
        for rf, db in outs:
            levels.append(self._through_sdr(rf, db))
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
    # FIX (2026-12-27): it searches the filter first (it can't tell no audio from a
    # BFO far off), then says so and puts the BFO back
    assert not r["ok"] and "audio cable" in r["problem"], r
    assert s.keyed is False and s.tone_hz is None and s.writes[-1] == 11_057_125, s.writes
    assert r["new_cal"] == 11_057_125, r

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
    cal.start_cal = s.bfo - (C.BFO_MAX_CHANGE_HZ - 100)   # as if it had already wandered (the step is +400)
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
    # FIX (2026-12-28): the whole-span sweep and the carrier checks: under 60 s,
    # well inside MAX_KEY_MS (the tones are well under a watt, into a dummy load)
    assert s.key_ms < 60_000, s.key_ms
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
    # 2026-12-28: caught by the quick check now (a steady signal, each side against
    # its own noise), before the follow check would
    assert not r["ok"] and s.writes == [], r
    assert "stayed put" in r["problem"] or "steady signal" in r["problem"], r
    assert s.keyed is False and s.tone_hz is None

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

# Mark's radio: the filter's middle at about 11,057,337 (at 11,055,847 the
# passband ran about 200-2775 Hz), 2.6 kHz wide.
MARK_F_MID = 11_057_337

@case("the wrong sideband (Mark's radio, BFO 11,059,800): the filter searched for, then centred")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_059_800, center0=MARK_F_MID - 11_059_800, width=2600)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.audio_middle())
    assert r["searched"] and any("wrong sideband" in t for t in s.debug_log), r
    assert s.keyed is False and s.tone_hz is None

@case("an unset BFO (0xFFFFFFFF; the firmware runs on 11,052,000): found and centred")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_052_000, center0=MARK_F_MID - 11_052_000, width=2600)
    r = s.run(C.BFOCalibration(s, 0xFFFFFFFF))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.audio_middle())
    assert r["old_unset"] and r["old_cal"] == 0xFFFFFFFF and r["searched"], r

@case("the search candidates: the default first, then out each way, inside the limits")
def _():
    assert C, "no BFOCalibration"
    c = C.search_candidates((11_048_000, 11_060_000))
    assert c[:3] == [11_056_500, 11_055_000, 11_058_000] and min(c) >= 11_048_500 and max(c) <= 11_059_500, c
    assert 11_059_500 not in C.search_candidates((11_048_000, 11_060_000), skip=11_059_800)

@case("a weak tone: the SDR's gain raised until it can be measured")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, tone_db=-78.0)          # about 17 dB over the noise to start
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.gain > 50 and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.gain)
    assert any(t.startswith("levels:") for t in s.debug_log)

@case("a strong tone: the tone turned down (less power), not the measurement spoilt")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, tone_db=-20.0)          # 75 dB over the noise
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.tone_lvl < -26.0, (r, s.tone_lvl)
    assert r["levels"] and r["levels"]["contrast_db"] <= C.LEVEL_HIGH_DB + 1, r["levels"]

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

@case("the leftover carrier at the low tones (Mark, 2026-12-28): left out, not taken for the passband")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, carrier_db=-20.0)          # 10 dB over the tones
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.audio_middle())
    assert any("left out" in t for t in s.debug_log)

@case("too strong: the SDR's gain turned down first, the tone kept (an RF-sensing switch needs it)")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, tone_db=-45.0)              # 50 dB over the noise
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.tone_lvl == -26.0 and 25.0 <= s.gain < 50.0, (r, s.tone_lvl, s.gain)

@case("too strong even at a quarter of the gain's range (the station, 2026-12-30): the gain kept there, the tone turned down")
def _():
    assert C, "no BFOCalibration"
    # The Airspy HF+ measured wrongly at gain 15 (a flat filter read with a rounded
    # top, its skirts at -127); the old code turned the gain down to it for a tone
    # 46 dB over the noise.
    s = Sim(center0=1900, tone_db=-40.0)              # 55 dB over the noise at gain 50
    low = []
    real = s.set_sdr_gain
    def set_gain(v):
        low.append(float(v)); real(v)
    s.set_sdr_gain = set_gain
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (r, s.audio_middle())
    assert min(low) >= 25.0 and s.gain == 25.0, low
    assert s.tone_lvl < -26.0, s.tone_lvl

@case("a gain the user set under a quarter of the range is left alone, not raised or lowered")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1900, tone_db=-20.0, gain=10.0)   # strong even at gain 10
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.gain == 10.0 and s.tone_lvl < -26.0, (r, s.gain, s.tone_lvl)

class OverloadSim(Sim):
    """FIX (2026-12-30): an SDR that overloads at gain over_at or more: the tones'
    wrong sideband then reads only 17 dB under the right one (the station: 46
    against 29 with the Airspy HF+ at gain 38), where the filter keeps it far under."""
    def __init__(self, over_at=30.0, **kw):
        super().__init__(**kw); self.over_at = over_at; self.gains_set = []
    def set_sdr_gain(self, v):
        super().set_sdr_gain(v); self.gains_set.append(self.gain)
    def tone_outs(self):
        outs = super().tone_outs()
        if outs and self.gain is not None and self.gain >= self.over_at:
            (a, right), (b, wrong) = outs
            hump = right - 0.008 * abs(a - 1900)  # ... and its passband read with a hump (the station's)
            outs = [(a, hump), (b, max(wrong, right - 17.0))]
        return outs

@case("the SDR overloaded (the station, 2026-12-30: 46 dB above the dial, 29 below at gain 38): the gain down, then centred")
def _():
    assert C, "no BFOCalibration"
    s = OverloadSim(center0=1700, gain=38.0, tone_db=-50.0)   # 40 dB over the noise: in the window
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (r, s.audio_middle())
    assert s.gain < 30.0 and s.gains_set and min(s.gains_set) >= 25.0, s.gains_set
    assert all(g < 38.0 for g in s.gains_set), s.gains_set
    assert any("overloaded at gain 38" in t for t in s.debug_log), s.debug_log[:3]

@case("the SDR overloaded even at a quarter of its gain: stopped, said, nothing written")
def _():
    assert C, "no BFOCalibration"
    s = OverloadSim(center0=1700, gain=25.0, over_at=0.0)
    start = s.bfo
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "overloaded" in r["problem"] and "pickup" in r["problem"], r
    assert s.bfo == start and not s.writes and s.keyed is False and s.tone_hz is None, (s.writes, s.keyed)

@case("an SDR that doesn't overload: no overload said, the gain left alone by the quick check")
def _():
    assert C, "no BFOCalibration"
    s = OverloadSim(center0=1700, gain=38.0, over_at=1000.0, tone_db=-50.0)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and not any("overloaded" in t for t in s.debug_log), r

@case("an RF-sensing T/R switch not switching once the tone is quieter: stopped, said")
def _():
    assert C, "no BFOCalibration"
    # no gain to set, so the strong tone is turned down -- below what trips the switch
    s = Sim(center0=1900, tone_db=-20.0, gain=None, switch_dbfs=-35.0)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert not r["ok"] and "changed by" in r["problem"] and "loose pickup" in r["problem"], r
    assert s.keyed is False and s.tone_hz is None

@case("an unset BFO on a V3/V4 (12 MHz filter; its firmware runs on 11,997,000): found and centred there")
def _():
    assert C, "no BFOCalibration"
    f_mid = 11_996_500 + 1700                       # at its default the middle is 1700 Hz
    s = Sim(bfo=11_997_000, center0=f_mid - 11_997_000, width=2400)
    r = s.run(C.BFOCalibration(s, 0xFFFFFFFF))
    assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.audio_middle())
    assert 11_990_000 <= r["new_cal"] <= 12_010_000 and r["searched"] == 11_996_500, r
    assert s.writes[:2] == [11_056_500, 11_996_500], s.writes[:3]

@case("an unset BFO is never measured from an assumed value: a known one is written first")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_056_500, center0=1600)           # would even pass a quick check as it is
    r = s.run(C.BFOCalibration(s, 0xFFFFFFFF))
    assert s.writes and s.writes[0] == 11_056_500, s.writes
    assert r["ok"], r

@case("one edge seen in round 1 (Mark, 2026-12-28): FIX (2027-01-01) the width measured over two rounds, then centred")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=850, width=2450)                # 850 Hz middle: low edge below 200 Hz
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and r["rounds"] <= 3, (r["rounds"], s.writes)
    assert abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (s.writes, s.audio_middle())

@case("BFO_GOOD_HZ: a middle 35 Hz off is left alone (inside the 100 Hz tones' resolution)")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1535, width=2500)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and s.writes == [], (r, s.writes)

@case("quick check: the leftover carrier off the dial below it (no master cal) isn't taken for tones")
def _():
    assert C, "no BFOCalibration"
    s = Sim(center0=1500, width=2500)
    s.fixed = (-860, -20.0)                         # 10 dB over our tones, steady, below the dial
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and r["searched"] is None, r
    assert not any("wrong sideband" in t for t in s.debug_log), [t for t in s.debug_log if "quick" in t]
    assert any("quick check" in t and "(0)" in t for t in s.debug_log), [t for t in s.debug_log if "quick" in t]

@case("tones heard in the quick check but never placed: the master calibration blamed, not the cable")
def _():
    assert C, "no BFOCalibration"
    s = Sim()
    cal = C.BFOCalibration(s, s.bfo)
    cal._quick_heard = True
    cal._find_offset(len(C.BFO_OFFSET_TONES))
    assert "master calibration" in s.result["problem"] and "cable" not in s.result["problem"], s.result

@case("the board known (CEC 2.0, V4): an unset BFO searched on the 12 MHz filter only")
def _():
    assert C, "no BFOCalibration"
    f_mid = 11_996_500 + 1700
    s = Sim(bfo=11_997_000, center0=f_mid - 11_997_000, width=2400)
    r = s.run(C.BFOCalibration(s, 0xFFFFFFFF, board=4))
    assert r["ok"] and s.writes[0] == 11_996_500, (r, s.writes[:3])
    assert all(11_990_000 <= w <= 12_010_000 for w in s.writes), s.writes

@case("the board known (V6): a V3/V4's value stored is unset for it")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_052_000, center0=MARK_F_MID - 11_052_000, width=2600)
    r = s.run(C.BFOCalibration(s, 11_996_500, board=6))
    assert r["old_unset"] and s.writes[0] == 11_056_500, (r, s.writes[:3])
    assert all(11_048_000 <= w <= 11_060_000 for w in s.writes), s.writes

@case("the station, 2026-12-29: the lowest usable tone 300 Hz, the low edge just under it -- centred, not stepped the wrong way")
def _():
    assert C, "no BFOCalibration"
    tones = C.BFO_TONES
    C.BFO_TONES = tuple(range(300, 3501, 100))     # the 200 Hz one left out for the carrier
    try:
        # the station's skirts: about 0.05 dB per Hz (2100 Hz -18, 2500 Hz -35)
        s = Sim(bfo=11_056_500, center0=905, width=2300, skirt=0.05)
        r = s.run(C.BFOCalibration(s, s.bfo))
        assert r["ok"] and abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ + 10, (r, s.writes, s.audio_middle())
        assert r["rounds"] <= 4, (r["rounds"], s.writes)
    finally:
        C.BFO_TONES = tones

@case("a passband past both ends of the tones' strong part isn't 'barely came through' (the noise is the levels' noise)")
def _():
    assert C, "no BFOCalibration"
    tones = C.BFO_TONES
    C.BFO_TONES = tuple(range(300, 3501, 100))
    try:
        s = Sim(bfo=11_056_500, center0=1780, width=2750, skirt=0.02)   # soft skirts: the weakest tone only 10 dB down
        r = s.run(C.BFOCalibration(s, s.bfo))
        assert "barely came through" not in str(r.get("problem")), r
    finally:
        C.BFO_TONES = tones

@case("the lowest tone right on the edge (the station, 2026-12-29): FIX (2027-01-01) the edge looked for, centred in three rounds")
def _():
    assert C, "no BFOCalibration"
    s = Sim(bfo=11_056_500, center0=905, width=2350, skirt=0.05)
    r = s.run(C.BFOCalibration(s, s.bfo))
    assert r["ok"] and r["rounds"] <= 3, (r["rounds"], s.writes)
    assert abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, s.audio_middle()

@case("FIX (2027-01-01): the V6 at the station -- a 2850 Hz filter, the low edge out of the tones and the audio rolling off: not moved on a guessed width")
def _():
    assert C, "no BFOCalibration"
    tones = C.BFO_TONES
    C.BFO_TONES = tuple(range(300, 3501, 100))     # the 200 Hz one left out for the carrier
    try:
        # centred already (80-2930 Hz): the low edge is below the tones, and the
        # audio's own roll-off makes the 300 Hz tone look like it's on it
        s = Sim(bfo=11_055_783, center0=1505, width=2850, skirt=0.05)
        s.audio_hp = (900, 0.0067)
        r = s.run(C.BFOCalibration(s, s.bfo))
        assert r["ok"], r
        assert abs(s.audio_middle() - 1500) <= C.BFO_GOOD_HZ, (s.writes, s.audio_middle())
        # and the width it used was measured (6 dB points, past the nominal
        # 2850 on these skirts), not the typical 2500
        assert r.get("width_hz", 0) >= 2850, r.get("width_hz")
        assert any("width from the edges of two rounds" in t for t in s.debug_log), s.debug_log
    finally:
        C.BFO_TONES = tones

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
