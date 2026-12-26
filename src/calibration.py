"""
FIX (2026-12-25): THE MASTER CALIBRATION, MEASURED WITH THE SDR (RC3 item 18).

The Settings Editor's wizard calibrates by ear, against WWV, through the
uBITX's own receiver. With an SDR the radio's own transmitted signal can be
measured instead -- into a dummy load, with the SDR hearing it through the
T/R switch's leakage.

WHAT IS TRANSMITTED: USB with no audio. Only the leftover carrier comes out
-- tens of dB below full power, so nothing on the radio needs turning down --
and in USB it sits exactly on the dial: the firmware's oscillators cancel the
BFO and the IF adjustment (setFrequency: CLK2 - CLK1 + BFO = f). The only
thing that moves it is the Si5351's crystal error, which scales every clock
alike, and that is what the master calibration corrects.

HOW IT IS FOUND WITH NOTHING BUT A SIGNAL LEVEL. The app gets one number
from the SDR -- STRENGTH -- not a spectrum. So the SDR's own SSB passband is
the probe: tuned in steps, the carrier comes into the passband and goes out
of it again, and the middle of the two edges is where the carrier sits in
the middle of the passband. Where that middle is depends on the SDR program's
filter, which isn't known -- but in LSB it is the mirror image of USB, so
the average of the USB and LSB results is the carrier itself, with the
filter's offset cancelled. Each edge is found coarsely, then by halving,
and placed between its last two readings at the level halfway between the
noise and the carrier.

THE SDR IS THE REFERENCE. A TCXO SDR (RSPdx, Airspy HF+) is good to a few
hertz on HF; that is the accuracy of the result.

The calibration itself is the firmware's: VCOA = 25 MHz x 35 + calibration
(ubitx_si5351.ino). A carrier at c with the dial at f means the true VCO is
the assumed one times c/f.

No rig, SDR or window here: MasterCalibration drives an `io` object the app
provides (see its docstring), so all of it runs in the tests.
"""

XTAL_VCO_HZ = 25_000_000 * 35       # SI5351BX_XTAL * SI5351BX_MSA
CAL_LIMITS = (-500_000, 500_000)    # uBITX_Link.STORED_LIMITS["master_cal"]

MAX_ERROR_HZ = 1000     # further off than this is not looked for (70 ppm at 14 MHz)
STEP_HZ = 100           # the coarse step through the passband
FINE_HZ = 4             # an edge is halved down to this
# Starts beyond the furthest carrier looked for, on the side where it can't
# be in the passband, and goes past the nearest by the widest SSB filter.
START_BEYOND_HZ = MAX_ERROR_HZ + 100
SPAN_HZ = START_BEYOND_HZ + MAX_ERROR_HZ + 3200
FLOOR_READS = 3         # readings that make the noise floor
MIN_CONTRAST_DB = 12    # the carrier must stand this far above the noise

DWELL_MS = 300          # after a retune, before the reading
KEEPALIVE_MS = 2000     # PTT repeated: the firmware drops it after 5 s
KEY_SETTLE_MS = 600     # keyed, before the first reading
MAX_KEY_MS = 90_000     # never keyed longer than this in one go
GOOD_HZ = 2             # close enough: nothing written
MAX_ROUNDS = 3          # measure, write, measure again ...


def new_calibration(cal, dial_hz, carrier_hz):
    """The calibration that puts a carrier measured at carrier_hz, with the
    dial at dial_hz, on the dial."""
    vco = XTAL_VCO_HZ + int(cal)
    return int(round(vco * float(carrier_hz) / float(dial_hz))) - XTAL_VCO_HZ


def interpolate(out_pt, in_pt, threshold):
    """Where the level crosses threshold between a reading outside the
    passband and one inside it."""
    (h_o, l_o), (h_i, l_i) = out_pt, in_pt
    if l_i == l_o:
        return (h_o + h_i) / 2.0
    t = (threshold - l_o) / (l_i - l_o)
    t = min(1.0, max(0.0, t))
    return h_o + t * (h_i - h_o)


class CarrierSweep:
    """
    One sweep with the SDR in one sideband. next_hz() is where to tune the
    SDR; feed(level) gives the reading there. When done, `center` is the
    tuned frequency with the carrier in the middle of the passband -- below
    the carrier in USB, above it in LSB -- or `problem` says why not.

    In USB the passband is above the tuned frequency, so the carrier is in
    it when the SDR is tuned below it: the sweep starts above the dial and
    steps down. In LSB, the other way round.
    """

    def __init__(self, expected_hz, sideband, step=STEP_HZ, fine=FINE_HZ, span=SPAN_HZ):
        self.sideband = sideband
        self.direction = -1 if sideband == "USB" else 1
        self.step, self.fine, self.span = step, fine, span
        self.start = int(expected_hz) - self.direction * START_BEYOND_HZ
        self.coarse = []                # (hz, level) in sweep order
        self.floor = self.peak = self.threshold = None
        self.brackets = []              # [out_pt, in_pt] per edge
        self.edges = []
        self.center = None
        self.problem = None
        self.reads = 0
        self._next = self.start

    @property
    def done(self):
        return self._next is None

    def next_hz(self):
        return self._next

    def _fail(self, problem):
        self.problem = problem
        self._next = None

    def feed(self, level):
        hz = self._next
        if hz is None:
            return
        self.reads += 1
        if level is None:
            self._fail("the SDR gave no signal reading")
            return
        level = float(level)
        if self.brackets:
            self._feed_fine(hz, level)
        else:
            self._feed_coarse(hz, level)

    def _feed_coarse(self, hz, level):
        self.coarse.append((hz, level))
        levels = [l for _, l in self.coarse]
        if len(levels) < FLOOR_READS:
            self._next = hz + self.direction * self.step
            return
        if self.floor is None:
            self.floor = sorted(levels[:FLOOR_READS])[FLOOR_READS // 2]
        inside = [l for l in levels if l >= self.floor + MIN_CONTRAST_DB]
        if inside:
            self.peak = max(levels)
            threshold = (self.peak + self.floor) / 2.0
            if level < threshold and levels.index(self.peak) < len(levels) - 1:
                self._start_fine(threshold)
                return
        if abs(hz - self.start) >= self.span:
            self._fail("no carrier found" if not inside else
                       "the carrier never left the SDR's passband")
            return
        self._next = hz + self.direction * self.step

    def _start_fine(self, threshold):
        self.threshold = threshold
        pts = self.coarse
        first = next(i for i, (_, l) in enumerate(pts) if l >= threshold)
        last = max(i for i, (_, l) in enumerate(pts) if l >= threshold)
        if first == 0:
            self._fail("the carrier was already in the SDR's passband at the start")
            return
        self.brackets = [[pts[first - 1], pts[first]], [pts[last + 1], pts[last]]]
        self._fine_next()

    def _fine_next(self):
        while self.brackets and len(self.edges) < 2:
            out_pt, in_pt = self.brackets[len(self.edges)]
            if abs(out_pt[0] - in_pt[0]) <= self.fine:
                self.edges.append(interpolate(out_pt, in_pt, self.threshold))
                continue
            self._next = int(round((out_pt[0] + in_pt[0]) / 2.0))
            return
        self.center = sum(self.edges) / 2.0
        self._next = None

    def _feed_fine(self, hz, level):
        bracket = self.brackets[len(self.edges)]
        bracket[1 if level >= self.threshold else 0] = (hz, level)
        self._fine_next()


def carrier_from(usb_center, lsb_center):
    """The carrier, with the SDR filter's offset cancelled; and that offset
    (from the tuned frequency to the middle of the passband)."""
    return (usb_center + lsb_center) / 2.0, (lsb_center - usb_center) / 2.0


class MasterCalibration:
    """
    Measure, write, measure again, until the carrier is on the dial.

    `io` gives, all on the main loop:
      after(ms, fn)           schedule
      dial_hz()               the radio's receive (= transmit, no split) dial
      key(on)                 PTT on or off (repeated while on)
      sdr_mode(sideband)      the SDR to "USB" or "LSB", narrow where it can
      sdr_tune(hz)            the SDR's frequency
      read_level()            the SDR's signal, in dB of any kind; None if none
      write_cal(value, then)  write the calibration to the radio, restart it,
                              then() once it is back; then(False) if it failed
      progress(text)          for the window
      finish(result)          once, with a dict: ok, problem, old_cal,
                              new_cal, errors (Hz per round), carrier_hz,
                              dial_hz, offset_hz
    """

    def __init__(self, io, cal):
        self.io = io
        self.old_cal = self.cal = int(cal)
        self.errors = []
        self.rounds = 0
        self.cancelled = False
        self._keyed = False
        self._key_started = None
        self._clock = 0
        self._finished = False
        self.last = {}

    # -- the round ---------------------------------------------------------
    def start(self):
        self._round()

    def cancel(self):
        self.cancelled = True
        self._unkey()
        self._finish(False, "stopped")

    def _round(self):
        if self.cancelled:
            return
        self.rounds += 1
        self.dial = int(self.io.dial_hz())
        self.io.progress(f"Measuring the carrier (round {self.rounds})…")
        self._key()
        self._sweeps = [CarrierSweep(self.dial, "USB"), CarrierSweep(self.dial, "LSB")]
        self._results = []
        self.io.after(KEY_SETTLE_MS, self._next_sweep)

    def _next_sweep(self):
        if self.cancelled:
            return
        if len(self._results) == len(self._sweeps):
            self._unkey()
            self._measured()
            return
        sweep = self._sweeps[len(self._results)]
        self.io.sdr_mode(sweep.sideband)
        self._probe(sweep)

    def _probe(self, sweep):
        if self.cancelled:
            return
        if sweep.done:
            if sweep.problem:
                self._unkey()
                self._finish(False, f"{sweep.problem} ({sweep.sideband} sweep)")
                return
            self._results.append(sweep.center)
            self._next_sweep()
            return
        if self._clock >= MAX_KEY_MS:
            self._unkey()
            self._finish(False, "the measurement took too long; the radio was unkeyed")
            return
        self.io.sdr_tune(sweep.next_hz())
        self._wait(DWELL_MS, lambda: self._read(sweep))

    def _read(self, sweep):
        if self.cancelled:
            return
        sweep.feed(self.io.read_level())
        self._probe(sweep)

    def _measured(self):
        carrier, offset = carrier_from(*self._results)
        error = carrier - self.dial
        self.errors.append(error)
        self.last = {"carrier_hz": carrier, "dial_hz": self.dial, "offset_hz": offset}
        if abs(error) <= GOOD_HZ:
            self._finish(True, None)
            return
        if abs(error) > MAX_ERROR_HZ:
            self._finish(False, f"the carrier was {error:+.0f} Hz from the dial -- "
                                f"too far for a calibration error")
            return
        if self.rounds >= MAX_ROUNDS:
            self._finish(True, None)
            return
        new = new_calibration(self.cal, self.dial, carrier)
        if not CAL_LIMITS[0] <= new <= CAL_LIMITS[1]:
            self._finish(False, f"the new calibration {new} is outside the radio's limits")
            return
        self.io.progress(f"Writing calibration {new} and restarting the radio…")

        def back(ok=True):
            if not ok:
                self._finish(False, "the radio did not take the new calibration")
                return
            self.cal = new
            self._round()
        self.io.write_cal(new, back)

    # -- keying, with the PTT kept alive and the time counted ----------------
    def _wait(self, ms, fn):
        self._clock += ms if self._keyed else 0
        self.io.after(ms, fn)

    def _key(self):
        self._keyed = True
        self._clock = 0
        self.io.key(True)
        self._keepalive()

    def _keepalive(self):
        if not self._keyed:
            return
        def again():
            if self._keyed:
                self.io.key(True)
                self._keepalive()
        self.io.after(KEEPALIVE_MS, again)

    def _unkey(self):
        if self._keyed:
            self._keyed = False
            self.io.key(False)

    def _finish(self, ok, problem):
        if self._finished:
            return
        self._finished = True
        result = {"ok": ok, "problem": problem, "old_cal": self.old_cal,
                  "new_cal": self.cal, "errors": list(self.errors),
                  "rounds": self.rounds}
        result.update(self.last)
        self.io.finish(result)
