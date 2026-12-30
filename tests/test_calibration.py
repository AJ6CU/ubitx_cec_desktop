"""
The master calibration measured with the SDR (RC3 item 18): calibration.py,
run against a simulated radio and SDR -- a carrier off the dial by the
Si5351's crystal error, an SDR whose only output is a signal level through
an SSB passband the code doesn't know the position of.

    cd src; python3 ../tests/test_calibration.py .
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
except ImportError:
    C = None

class Sim:
    """The radio and the SDR. true_vco: the Si5351's real VCO at cal 0's
    assumed 875 MHz; lo/width: the SDR's USB passband above the tuned
    frequency (mirrored in LSB); skirt: Hz over which a filter edge falls."""
    def __init__(self, ppm=8.0, cal=0, dial=14_200_000, lo=150, width=500, skirt=60,
                 floor=-95.0, carrier=-40.0, noise=0.5, seed=1, keyed_ok=True,
                 write_ok=True, no_reading_after=None):
        self.true_vco = C.XTAL_VCO_HZ * (1 + ppm / 1e6)
        self.cal, self.dial = cal, dial
        self.lo, self.width, self.skirt = lo, width, skirt
        self.floor, self.carrier_db, self.noise = floor, carrier, noise
        self.rand = random.Random(seed)
        self.keyed = False; self.key_log = []; self.timers = []; self.now = 0
        self.sdrmode = None; self.tuned = None; self.keyed_ok = keyed_ok
        self.write_ok = write_ok; self.writes = []; self.result = None
        self.reads = 0; self.no_reading_after = no_reading_after
        self.longest_key = 0; self._key_at = None; self.progress_log = []
        self.radio_mode = "USB"; self.station = None; self.debug_log = []
    # the radio
    def carrier(self):
        return self.dial * self.true_vco / (C.XTAL_VCO_HZ + self.cal)
    def dial_hz(self): return self.dial
    def key(self, on):
        self.key_log.append(on)
        if on and not self.keyed: self._key_at = self.now
        if not on and self.keyed: self.longest_key = max(self.longest_key, self.now - self._key_at)
        self.keyed = on
    def write_cal(self, value, then):
        self.writes.append(value)
        if self.write_ok: self.cal = value
        self.after(3000, lambda: then(self.write_ok))
    # the SDR
    def sdr_mode(self, sideband): self.sdrmode = sideband
    def mode(self): return self.radio_mode
    def sdr_tune(self, hz): self.tuned = hz
    def read_level(self):
        self.reads += 1
        if self.no_reading_after is not None and self.reads > self.no_reading_after:
            return None
        n = self.rand.gauss(0, self.noise)
        sources = []
        if self.keyed and self.keyed_ok:
            sources.append((self.carrier(), self.carrier_db))
        if self.station is not None:                   # (Hz, dB): there keyed or not
            sources.append(self.station)
        spur = getattr(self, "keyed_spur", None)       # FIX (2026-12-28): (Hz, dB), the radio's, keyed only
        if spur is not None and self.keyed and self.keyed_ok:
            sources.append(spur)
        return max([self.floor + n] + [self._through(hz, db) + n for hz, db in sources])
    def _through(self, hz, db):
        rel = hz - self.tuned
        if self.sdrmode == "LSB": rel = -rel
        lo, hi = self.lo, self.lo + self.width
        # distance outside the passband, through a linear skirt
        d = max(lo - rel, rel - hi, 0.0)
        if d >= self.skirt: return self.floor
        return db - (db - self.floor) * d / self.skirt
    # the loop
    def after(self, ms, fn):
        self.seq = getattr(self, 'seq', 0) + 1
        self.timers.append((self.now + ms, self.seq, fn))
    def progress(self, text): self.progress_log.append(text)
    def debug(self, text): self.debug_log.append(text)
    def finish(self, result): self.result = result
    def run(self, cal_obj, limit=100000):
        cal_obj.start(); n = 0
        while self.timers and n < limit:
            self.timers.sort(); t, _, fn = self.timers.pop(0); self.now = max(self.now, t); fn(); n += 1
        return self.result

# --- the pieces -------------------------------------------------------------
@case("new_calibration: an exact correction for the firmware's VCOA")
def _():
    assert C, "no calibration module"
    true_vco = C.XTAL_VCO_HZ * (1 + 10e-6)
    for cal in (0, 3000, -12000):
        dial = 14_200_000
        carrier = dial * true_vco / (C.XTAL_VCO_HZ + cal)
        new = C.new_calibration(cal, dial, carrier)
        assert abs((C.XTAL_VCO_HZ + new) - true_vco) <= 1, (cal, new)

@case("new_calibration: a carrier high means a larger calibration")
def _():
    assert C, "no calibration module"
    assert C.new_calibration(0, 14_000_000, 14_000_010) > 0
    assert C.new_calibration(0, 14_000_000, 13_999_990) < 0

@case("sweep: finds the passband's middle from the USB and LSB sides")
def _():
    assert C, "no calibration module"
    for lo, width in ((150, 500), (300, 2400), (50, 2700)):
        s = Sim(ppm=0, lo=lo, width=width); s.keyed = True
        centers = []
        for side in ("USB", "LSB"):
            sw = C.CarrierSweep(s.dial, side); s.sdrmode = side
            while not sw.done:
                s.tuned = sw.next_hz(); sw.feed(s.read_level())
            assert sw.problem is None, (lo, width, sw.problem)
            centers.append(sw.center)
        carrier, offset = C.carrier_from(*centers)
        assert abs(carrier - s.dial) < 2, (lo, width, carrier - s.dial)
        assert abs(offset - (lo + width / 2)) < 5, (lo, width, offset)

@case("sweep: no carrier -- said, not guessed")
def _():
    assert C, "no calibration module"
    s = Sim(keyed_ok=False); s.keyed = True
    sw = C.CarrierSweep(s.dial, "USB")
    while not sw.done:
        s.tuned = sw.next_hz(); sw.feed(s.read_level())
    assert sw.problem.startswith("no carrier found"), sw.problem
    assert sw.reads <= C.SPAN_HZ // C.STEP_HZ + 2, sw.reads

# --- the whole calibration --------------------------------------------------
@case("calibration: 8 ppm off -> written, measured again, on the dial")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0, cal=0)
    r = s.run(C.MasterCalibration(s, 0))
    assert r and r["ok"], r
    assert abs(r["errors"][0] - 14_200_000 * 8e-6) < 3, r["errors"]
    assert abs(r["errors"][-1]) <= C.GOOD_HZ, r["errors"]
    assert s.writes and s.writes[-1] == r["new_cal"] and r["old_cal"] == 0, (s.writes, r)
    assert abs(s.carrier() - s.dial) <= 2, s.carrier() - s.dial

@case("calibration: works from an existing calibration, either direction")
def _():
    assert C, "no calibration module"
    for ppm, cal in ((-6.0, 4000), (3.0, -9000)):
        s = Sim(ppm=ppm, cal=cal, dial=7_150_000, lo=300, width=2400)
        r = s.run(C.MasterCalibration(s, cal))
        assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ, (ppm, cal, r)

@case("calibration: already on the dial -- nothing written")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=0.05)
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and s.writes == [] and r["new_cal"] == 0, (r, s.writes)

@case("calibration: the radio unkeyed at the end, and the PTT kept alive while keyed")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    s.run(C.MasterCalibration(s, 0))
    assert s.keyed is False and s.key_log[-1] is False, s.key_log[-3:]
    gaps = []
    t_last = None
    # every on is followed by another on, or an off, within the keepalive
    assert s.key_log.count(True) > s.key_log.count(False), s.key_log.count(True)
    assert s.longest_key < C.MAX_KEY_MS, s.longest_key

@case("calibration: no carrier -- stopped, unkeyed, nothing written")
def _():
    assert C, "no calibration module"
    s = Sim(keyed_ok=False)
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "no carrier" in r["problem"], r
    assert s.writes == [] and s.keyed is False

@case("calibration: the SDR stops answering -- stopped, unkeyed")
def _():
    assert C, "no calibration module"
    s = Sim(no_reading_after=10)
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "no signal reading" in r["problem"], r
    assert s.keyed is False

@case("calibration: 60 ppm either way is corrected; 3 kHz off is not written")
def _():
    assert C, "no calibration module"
    for ppm in (60.0, -60.0):           # 852 Hz at 14.2 MHz is a calibration error ...
        s = Sim(ppm=ppm)
        r = s.run(C.MasterCalibration(s, 0))
        assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ, (ppm, r)
    s = Sim(ppm=0, dial=14_200_000)
    s.true_vco = C.XTAL_VCO_HZ          # ... a dial 3 kHz from the carrier is not
    s.dial_hz = lambda: 14_203_000
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and s.writes == [], r

@case("calibration: the radio refusing the write is said")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0, write_ok=False)
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "did not take" in r["problem"], r

@case("calibration: stopped by the operator -- unkeyed at once, finished once")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    cal = C.MasterCalibration(s, 0)
    cal.start()
    for _ in range(5):
        s.timers.sort(); t, _, fn = s.timers.pop(0); s.now = t; fn()
    assert s.keyed
    cal.cancel()
    while s.timers:
        s.timers.sort(); t, _, fn = s.timers.pop(0); s.now = t; fn()
    assert s.keyed is False and s.result["problem"] == "stopped" and s.writes == []

@case("calibration: noisy readings still land within a few hertz")
def _():
    assert C, "no calibration module"
    worst = 0
    for seed in range(8):
        s = Sim(ppm=5.0, noise=1.5, seed=seed)
        r = s.run(C.MasterCalibration(s, 0))
        assert r["ok"], (seed, r)
        worst = max(worst, abs(s.carrier() - s.dial))
    assert worst <= 4, worst

@case("calibration: one round's time keyed is well under the limit")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0, lo=300, width=2700)       # a wide filter: the longest sweep
    s.run(C.MasterCalibration(s, 0))
    assert s.longest_key < 50_000, s.longest_key     # 2026-12-28: +8 readings for the edge fit
    s = Sim(ppm=70.0, lo=300, width=2700)      # and the furthest carrier looked for
    s.run(C.MasterCalibration(s, 0))
    assert s.longest_key < C.MAX_KEY_MS, s.longest_key

@case("a station near the dial, there keyed or not, is refused -- nothing written")
def _():
    assert C, "no calibration module"
    s = Sim(keyed_ok=False)
    s.station = (14_200_000 - 508, -45.0)          # the 40 m case, on 20 m here
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "unkeyed" in r["problem"] and s.writes == [], (r, s.writes)
    assert s.keyed is False

@case("the radio's carrier with a station elsewhere: still calibrated")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    s.station = (14_200_000 + 6000, -40.0)         # outside the sweeps
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ, r

@case("no carrier: the levels the SDR read are said")
def _():
    assert C, "no calibration module"
    s = Sim(keyed_ok=False)
    r = s.run(C.MasterCalibration(s, 0))
    assert "strongest" in r["problem"] and "noise" in r["problem"], r["problem"]

@case("every reading goes to the trace, and each round's result")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    s.run(C.MasterCalibration(s, 0))
    assert any("USB SDR" in t for t in s.debug_log) and any("LSB SDR" in t for t in s.debug_log)
    assert any(t.startswith("unkeyed") for t in s.debug_log)
    assert sum(t.startswith("round ") and ": carrier " in t for t in s.debug_log) == len(s.writes) + 1, s.debug_log[-3:]

@case("after the restart, a round waits for the radio to be back on the dial in USB")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    real_write = s.write_cal
    def write_and_wander(value, then):
        real_write(value, then)
        s.dial, s.radio_mode = 10_136_000, "CWL"      # booted on the flash VFOs ...
        def back():
            s.dial, s.radio_mode = 14_200_000, "USB"  # ... and put back by the app
        s.after(4500, back)
    s.write_cal = write_and_wander
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ, r

@case("after the restart, a radio that never comes back is said, not swept")
def _():
    assert C, "no calibration module"
    s = Sim(ppm=8.0)
    real_write = s.write_cal
    def write_and_stay(value, then):
        real_write(value, then)
        s.dial = 10_136_000
    s.write_cal = write_and_stay
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "didn't come back" in r["problem"], r
    assert s.keyed is False

class GainSim(Sim):
    """FIX (2026-12-27): an SDR whose gain the calibration may set: the
    carrier rises 0.4 dB and the noise 0.1 dB per percent above 50."""
    def __init__(self, gain=50.0, **kw):
        super().__init__(**kw); self.gain = gain; self.gains = []
    def sdr_gain(self): return self.gain
    def sdr_gain_range(self): return (0.0, 100.0)
    def set_sdr_gain(self, v): self.gain = float(v); self.gains.append(self.gain)
    def read_level(self):
        c, f = self.carrier_db, self.floor
        self.carrier_db, self.floor = c + 0.4 * (self.gain - 50.0), f + 0.1 * (self.gain - 50.0)
        try:
            return super().read_level()
        finally:
            self.carrier_db, self.floor = c, f

@case("levels: a carrier too weak at the SDR's gain -- the gain raised, then calibrated")
def _():
    s = GainSim(ppm=8.0, carrier=-87.0, gain=40.0)      # 8 dB over the noise: not found
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ + 1, r
    assert s.gain > 40.0 and s.keyed is False, (s.gain, s.gains)

@case("levels: a carrier far over the noise -- the gain turned down before measuring")
def _():
    s = GainSim(ppm=8.0, carrier=-20.0, gain=80.0)      # 87 dB over the noise
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and s.gain < 80.0, (r, s.gain)
    assert any(t.startswith("levels:") for t in s.debug_log), s.debug_log[:5]

@case("levels: an SDR whose gain can't be set is measured as it is")
def _():
    s = Sim(ppm=8.0)
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and not any(t.startswith("levels:") for t in s.debug_log)

@case("a weaker bump of the radio's before the carrier (Mark, 2026-12-28): the carrier still found")
def _():
    # The station's trace: a bump 600 Hz above the dial, 20 dB over the noise,
    # met first by the USB sweep, with the carrier itself 60 dB over it.
    s = Sim(ppm=0.5, carrier=-35.0)
    s.keyed_spur = (s.dial + 900, -75.0)          # a gap before the carrier, as in the trace
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ + 1 and abs(r["errors"][0]) < 20, r

@case("the path to the SDR changing between rounds (an RF-sensing T/R switch): stopped, said")
def _():
    s = Sim(ppm=8.0)
    real = s.write_cal
    def write_and_jump(value, then):
        s.carrier_db += 40.0               # the switch no longer switching over
        real(value, then)
    s.write_cal = write_and_jump
    r = s.run(C.MasterCalibration(s, 0))
    assert not r["ok"] and "changed by" in r["problem"] and "loose pickup" in r["problem"], r
    assert s.keyed is False

class QuantSim(Sim):
    """FIX (2026-12-28): SDRoxide's whole decibels."""
    def read_level(self):
        v = super().read_level()
        return None if v is None else float(round(v))

@case("edges fitted (Mark, 2026-12-28): whole-dB readings on a 0.1 dB/Hz skirt place the carrier to 2 Hz")
def _():
    # The station's SDR: about 47 dB over 470 Hz of skirt, read in whole dB.
    errs = []
    for k in range(40):
        s = QuantSim(ppm=0, lo=300, width=2400, skirt=470, floor=-67.0, carrier=-21.0,
                     noise=0.4, seed=k, dial=14_005_600)
        s.true_vco = C.XTAL_VCO_HZ * (1 + (k * 0.37) / 14.0056e6)
        s.keyed = True
        centers = []
        for side in ("USB", "LSB"):
            sw = C.CarrierSweep(s.dial, side); s.sdrmode = side
            while not sw.done:
                s.tuned = sw.next_hz(); sw.feed(s.read_level())
            assert sw.problem is None, sw.problem
            centers.append(sw.center)
        errs.append(C.carrier_from(*centers)[0] - s.carrier())
    worst = max(abs(e) for e in errs)
    assert worst < 2.5, f"worst {worst:.2f} Hz"
    sd = (sum(e * e for e in errs) / len(errs)) ** 0.5
    assert sd < 1.2, f"rms {sd:.2f} Hz"

class StepGainSim(Sim):
    """FIX (2026-12-28): the Airspy HF+'s coarse gains: asked for any value,
    it takes the nearest of a few. The station's: 15 read 46 dB over the noise,
    5 read 22."""
    STEPS = {5.0: -45.0, 15.0: -21.0, 25.0: -11.0, 38.0: -1.0}
    def __init__(self, gain=25.0, steps=None, **kw):
        super().__init__(floor=-67.0, **kw); self.gain = gain; self.gains = []
        if steps is not None:
            self.STEPS = steps
    def sdr_gain(self): return self.gain
    def sdr_gain_range(self): return (0.0, 100.0)
    def set_sdr_gain(self, v):
        self.gain = min(self.STEPS, key=lambda g: abs(g - float(v))); self.gains.append(self.gain)
    def read_level(self):
        c = self.carrier_db
        self.carrier_db = self.STEPS[self.gain]
        try:
            return super().read_level()
        finally:
            self.carrier_db = c

@case("levels: gain steps that straddle the window (Mark, 2026-12-28) -- the stronger kept, no flip-flop")
def _():
    # 2026-12-30: the same steps moved up, since the gain no longer goes under 25
    s = StepGainSim(ppm=3.0, gain=50.0, steps={25.0: -45.0, 38.0: -21.0, 50.0: -11.0, 63.0: -1.0})
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"], r
    assert s.gain == 38.0, (s.gain, s.gains)
    assert len(s.gains) <= 4, s.gains

@case("levels: the Airspy HF+'s gains (the station, 2026-12-30) -- not turned down under 25, where it measures wrongly")
def _():
    s = StepGainSim(ppm=3.0)                 # 25 reads 56 dB over the noise; 15 46
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r["errors"][-1]) <= C.GOOD_HZ + 1, r
    assert s.gain == 25.0 and all(g >= 25.0 for g in s.gains), (s.gain, s.gains)

@case("rounds: a large first correction gets one more round")
def _():
    s = Sim(ppm=60.0)                       # about 850 Hz off at 14.2 MHz
    real = s.write_cal
    def write_short(value, then):           # each correction lands only part way
        s.writes.append(value)
        s.cal = s.cal + int((value - s.cal) * 0.9)
        s.after(3000, lambda: then(True))
    s.write_cal = write_short
    r = s.run(C.MasterCalibration(s, 0))
    assert r["rounds"] == C.MAX_ROUNDS + 1, r

@case("not settled (Mark, 2026-12-28): the last round's error over GOOD_HZ is reported")
def _():
    s = Sim(ppm=4.0)
    def write_off(value, then):             # every write lands 5 Hz out, alternately each way
        s.writes.append(value)
        sign = 1 if len(s.writes) % 2 else -1
        s.cal = value + sign * int(5 / s.dial * C.XTAL_VCO_HZ)
        s.after(3000, lambda: then(True))
    s.write_cal = write_off
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and abs(r.get("unsettled_hz", 0)) > C.GOOD_HZ, r

@case("unkeyed, a dead reading (-127 against -95 noise; the station, 2026-12-29): read again, then said, not taken as gone")
def _():
    s = Sim(ppm=4.0)
    real = s.read_level
    # dead at the carrier only (2026-12-29, later: dead away too is the SDR's floor -- gone)
    s.read_level = lambda: -127.0 if (not s.keyed and abs(s.tuned - s.dial) < 2000) else real()
    r = s.run(C.MasterCalibration(s, 0))
    assert r.get("unchecked") is True, r
    assert any("couldn't be made" in t for t in s.debug_log)
    assert sum(t.startswith("unkeyed, SDR") for t in s.debug_log) >= 2 * r["rounds"], s.debug_log[-5:]
    s = Sim(ppm=4.0)
    r = s.run(C.MasterCalibration(s, 0))
    assert "unchecked" not in r, r

class JitterSim(Sim):
    """FIX (2026-12-29): each keying measures the carrier a few hertz off, as at
    the station (-5.5, +2.9, -5.9 Hz after corrections of +5.5 and -2.9)."""
    def __init__(self, jitter=4.0, **kw):
        super().__init__(**kw); self.jitter = jitter; self.j = 0.0; self.jr = random.Random(kw.get("seed", 1) + 7)
    def key(self, on):
        if on and not self.keyed:
            self.j = self.jr.uniform(-self.jitter, self.jitter)
        super().key(on)
    def carrier(self):
        return super().carrier() + self.j
    def true_error(self):
        return self.dial * self.true_vco / (C.XTAL_VCO_HZ + self.cal) - self.dial

@case("readings good to +-4 Hz (the station, 2026-12-29): the rounds averaged, the spread said, and the result within 3 Hz")
def _():
    worst = 0.0
    for seed in range(12):
        s = JitterSim(ppm=60.0, seed=seed)      # a fresh chip's ~850 Hz first
        r = s.run(C.MasterCalibration(s, 0))
        assert r["ok"], r
        assert r.get("averaged", 0) >= 2 and "spread_hz" in r, r
        worst = max(worst, abs(s.true_error()))
    assert worst <= 3.0, f"worst true error {worst:.1f} Hz"

@case("readings that agree: settled in as few rounds as before, nothing averaged away")
def _():
    s = Sim(ppm=8.0)
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and r["rounds"] <= 3 and "unsettled_hz" not in r, r

@case("unkeyed, nothing at all at the carrier or away from it (SDRoxide's floor at gain 15): gone, nothing said")
def _():
    s = Sim(ppm=4.0)
    real = s.read_level
    s.read_level = lambda: -127.0 if not s.keyed else real()
    r = s.run(C.MasterCalibration(s, 0))
    assert r["ok"] and "unchecked" not in r, r
    assert any("(away)" in t for t in s.debug_log) and any(": gone" in t for t in s.debug_log)

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
