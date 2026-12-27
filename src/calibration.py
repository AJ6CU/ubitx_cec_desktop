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
BACK_WAIT_MS = 10_000   # after a restart, for the radio to be back on the dial in USB
BACK_POLL_MS = 250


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
            # FIX (2026-12-26): with the levels, so a weak carrier can be told from none
            levels_said = (f"strongest {max(levels):.1f} dB, noise {self.floor:.1f} dB; "
                           f"it must stand {MIN_CONTRAST_DB} dB above the noise")
            self._fail(f"no carrier found ({levels_said})" if not inside else
                       f"the carrier never left the SDR's passband ({levels_said})")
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
      debug(text)             optional: a line for the trace
      mode()                  optional: the radio's mode ("USB" ...), checked
                              before a round after a restart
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
        if self.rounds and not self._back_on_dial(0):
            return
        self._round_now()

    def _round_now(self):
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
            self._check_gone()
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
        hz = sweep.next_hz()
        level = self.io.read_level()
        self._debug(f"{sweep.sideband} SDR {hz} Hz: {level}")
        sweep.feed(level)
        self._probe(sweep)

    def _debug(self, text):
        """FIX (2026-12-26): every reading, for the trace (--debug rig)."""
        debug = getattr(self.io, "debug", None)
        if debug is not None:
            debug(text)

    def _back_on_dial(self, waited):
        """
        FIX (2026-12-26): AFTER THE RESTART, THE SAME DIAL AND USB. The radio boots
        on the VFOs in its flash and the app then puts back the ones it had; a
        round started before that lands sweeps round the wrong frequency. True
        to go on now; otherwise it looks again shortly, and gives up after
        BACK_WAIT_MS.
        """
        dial = int(self.io.dial_hz())
        mode = getattr(self.io, "mode", None)
        in_usb = mode is None or mode() == "USB"
        if dial == self.dial and in_usb:
            return True
        if waited >= BACK_WAIT_MS:
            self._finish(False, f"the radio didn't come back to {self.dial} Hz in USB "
                                f"after the restart (it was on {dial} Hz)")
            return False
        self.io.after(BACK_POLL_MS, lambda: self._round_when_back(waited + BACK_POLL_MS))
        return False

    def _round_when_back(self, waited):
        if self.cancelled:
            return
        if self._back_on_dial(waited):
            self._round_now()

    def _check_gone(self):
        """
        FIX (2026-12-26): IS IT THE RADIO'S? With the radio unkeyed, the SDR goes
        back to where the USB sweep found the carrier in the middle of its
        passband: the radio's carrier has gone; a station or a spur hasn't. At the
        station a 40 m signal was taken for the carrier (-508 Hz, -71 ppm) and the
        calibration written from it.
        """
        sweep = self._sweeps[0]
        self.io.sdr_mode(sweep.sideband)
        self.io.sdr_tune(int(round(sweep.center)))

        def read():
            if self.cancelled:
                return
            level = self.io.read_level()
            self._debug(f"unkeyed, SDR {int(round(sweep.center))} Hz: {level} "
                        f"(keyed it was over {sweep.threshold:.1f})")
            if level is not None and level >= sweep.threshold:
                self._finish(False, "the signal found was still there with the radio "
                                    "unkeyed, so it isn't the radio's carrier (a station "
                                    "or a spur); nothing was written")
                return
            self._measured()
        self.io.after(KEY_SETTLE_MS + DWELL_MS, read)

    def _measured(self):
        carrier, offset = carrier_from(*self._results)
        error = carrier - self.dial
        self.errors.append(error)
        self._debug(f"round {self.rounds}: carrier {carrier:.1f} Hz, dial {self.dial} Hz, "
                    f"error {error:+.1f} Hz, filter offset {offset:.0f} Hz")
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


# ---------------------------------------------------------------------------
# FIX (2026-12-26): THE SSB BFO (RC3 item 18), measured with test tones.
#
# The BFO places the radio's audio against its crystal filter: too low or too
# high and one end of the audio is cut while the other end lets through what
# should be suppressed. In USB, a tone at audio a comes out at dial + a
# whatever the BFO (the oscillators cancel it, as for the carrier) -- only
# HOW STRONG it comes out depends on where the BFO puts it in the filter. So
# the app plays tones from 200 to 3500 Hz into the radio's audio input, the
# SDR reads each one's strength, and the passband's edges are where the
# strength falls 6 dB below the best. The BFO is moved until the passband's
# middle is at BFO_TARGET_CENTER_HZ.
#
# WHICH WAY TO MOVE IT isn't assumed: round 1 moves it by the error the way
# the filter normally sits (BFO_SLOPE), and from round 2 the slope measured
# between rounds -- how far the middle moved for the BFO change -- is used.
#
# FIRST, WHERE THE SDR'S PASSBAND IS: a tone (1500 Hz, or the next of
# BFO_OFFSET_TONES the radio lets through) is found with the same sweep as the
# carrier, which gives the distance from the SDR's tuned frequency to the
# middle of its USB passband. Every tone is then read with the SDR placed so
# the tone sits in that middle.
# ---------------------------------------------------------------------------
BFO_TONES = tuple(range(200, 3501, 100))
BFO_OFFSET_TONES = (1500, 1000, 2000, 700, 2500)
BFO_TARGET_CENTER_HZ = 1500     # the middle of 300-2700 Hz
BFO_GOOD_HZ = 25                # close enough: nothing written
BFO_EDGE_DB = 6
BFO_SLOPE = -1.0                # the middle moves down as the BFO goes up (until measured)
BFO_MAX_STEP_HZ = 2000          # never moved further than this in one round
BFO_BLIND_STEP_HZ = 600         # one edge out of reach: moved this far toward it
BFO_MAX_CHANGE_HZ = 3000        # never further than this from where it started
BFO_LIMITS = (11_048_000, 12_010_000)    # uBITX_Link.STORED_LIMITS["ssb_bfo"]
BFO_MAX_ROUNDS = 5
BFO_MIN_WIDTH_HZ = 1200         # narrower than this isn't an SSB crystal filter
BFO_MOVE_HZ = 500               # the follow check moves the tone this far
BFO_MOVE_DROP_DB = 10           # ... and the level where it was must fall this much
READ_GAP_MS = 150               # two readings per tone, this far apart


def passband_edges(points, edge_db=BFO_EDGE_DB):
    """
    The edges of a measured passband: points are (audio Hz, level), in order
    of frequency. Returns (low, high, peak, threshold) -- where the level
    crosses the peak less edge_db, each side of the peak; None for an edge
    the points don't reach (the passband goes on past the end).
    """
    levels = [l for _, l in points]
    peak = max(levels)
    threshold = peak - edge_db
    top = levels.index(peak)
    low = high = None
    for i in range(top, 0, -1):
        if levels[i - 1] < threshold:
            low = interpolate(points[i - 1], points[i], threshold)
            break
    for i in range(top, len(points) - 1):
        if levels[i + 1] < threshold:
            high = interpolate(points[i + 1], points[i], threshold)
            break
    return low, high, peak, threshold


class BFOCalibration(MasterCalibration):
    """
    Tones, passband, BFO written, measured again -- until the passband's
    middle is within BFO_GOOD_HZ of the target.

    `io` as for MasterCalibration, plus:
      tone(hz)                the test tone into the radio: a frequency, or None
      write_bfo(value, then)  write the SSB BFO, restart, then(True) once back
    The keying, the keepalive, the time limit and waiting for the radio after
    a restart are MasterCalibration's.
    """

    def __init__(self, io, bfo, target=BFO_TARGET_CENTER_HZ):
        super().__init__(io, bfo)
        self.target = target
        self.offset = None          # SDR tuned -> middle of its USB passband
        self.history = []           # (BFO, low edge, high edge) per round, None where not seen

    def cancel(self):
        self.io.tone(None)
        super().cancel()

    def _finish(self, ok, problem):
        self.io.tone(None)
        super()._finish(ok, problem)

    def _stop(self, problem):
        self._unkey()
        self._finish(False, problem)

    # -- a round ---------------------------------------------------------
    def _round_now(self):
        self.rounds += 1
        self.dial = int(self.io.dial_hz())
        self.io.progress(f"Measuring the passband with test tones (round {self.rounds})…")
        self.io.sdr_mode("USB")
        self.io.tone(BFO_OFFSET_TONES[0])
        self._key()
        self.io.after(KEY_SETTLE_MS, self._find_offset if self.offset is None
                      else self._sweep_tones)

    def _find_offset(self, k=0):
        if self.cancelled:
            return
        if k >= len(BFO_OFFSET_TONES):
            self._stop("none of the test tones came through: check the audio cable to "
                       "the radio and the audio device chosen")
            return
        tone = BFO_OFFSET_TONES[k]
        self.io.tone(tone)
        self._offset_probe(CarrierSweep(self.dial + tone, "USB"), k, tone)

    def _offset_probe(self, sweep, k, tone):
        if self.cancelled:
            return
        if sweep.done:
            if sweep.problem:
                self._debug(f"tone {tone} Hz not found ({sweep.problem})")
                self._find_offset(k + 1)
                return
            self.offset = self.dial + tone - sweep.center
            self._debug(f"tone {tone} Hz found; the SDR's passband middle is "
                        f"{self.offset:.0f} Hz above its tuning")
            self._check_follows(tone, sweep.peak)
            return
        if self._clock >= MAX_KEY_MS:
            self._stop("the measurement took too long; the radio was unkeyed")
            return
        hz = sweep.next_hz()
        self.io.sdr_tune(hz)

        def read():
            if self.cancelled:
                return
            level = self.io.read_level()
            self._debug(f"tone {tone}: SDR {hz} Hz: {level}")
            sweep.feed(level)
            self._offset_probe(sweep, k, tone)
        self._wait(DWELL_MS, read)

    def _check_follows(self, tone, level_found):
        """
        FIX (2026-12-26): DOES THE SIGNAL FOUND MOVE WITH THE TONE? At the
        station a strong signal stayed at 1500 Hz while the tones swept, and the
        "passband" measured was the SDR's own filter round it (252 Hz wide).
        With the SDR on the tone, its level is read; the tone is moved
        BFO_MOVE_HZ with the SDR left where it was, and the level there must
        fall; then the SDR follows it, and the level is read there. All three
        readings go to the trace.
        """
        moved = tone - BFO_MOVE_HZ if tone - BFO_MOVE_HZ >= 700 else tone + BFO_MOVE_HZ
        self.io.sdr_tune(int(round(self.dial + tone - self.offset)))

        def on_tone():
            if self.cancelled:
                return
            at = self.io.read_level()
            self.io.tone(moved)

            def away():
                if self.cancelled:
                    return
                left = self.io.read_level()
                self.io.sdr_tune(int(round(self.dial + moved - self.offset)))

                def followed():
                    if self.cancelled:
                        return
                    there = self.io.read_level()
                    self._debug(f"follow check: tone {tone} Hz read {at}; moved to {moved} Hz, "
                                f"where it was {left}, where it went {there}")
                    if None not in (at, left) and left > at - BFO_MOVE_DROP_DB:
                        self._stop(f"a strong signal at {tone} Hz stayed put when the tone moved to "
                                   f"{moved} Hz ({left} against {at}): something else is being "
                                   f"transmitted -- another program playing into the radio's audio, "
                                   f"or the SDR's audio fed back to it")
                        return
                    self._sweep_tones()
                self._wait(DWELL_MS, followed)
            self._wait(DWELL_MS, away)
        self._wait(DWELL_MS, on_tone)

    def _sweep_tones(self, i=0, points=None):
        if self.cancelled:
            return
        points = [] if points is None else points
        if i >= len(BFO_TONES):
            self._unkey()
            self.io.tone(None)
            self._analyse(points)
            return
        if self._clock >= MAX_KEY_MS:
            self._stop("the measurement took too long; the radio was unkeyed")
            return
        tone = BFO_TONES[i]
        self.io.tone(tone)
        self.io.sdr_tune(int(round(self.dial + tone - self.offset)))

        def first():
            if self.cancelled:
                return
            l1 = self.io.read_level()

            def second():
                if self.cancelled:
                    return
                l2 = self.io.read_level()
                got = [l for l in (l1, l2) if l is not None]
                if not got:
                    self._stop("the SDR gave no signal reading")
                    return
                level = sum(got) / len(got)
                self._debug(f"tone {tone} Hz: {level:.1f}")
                points.append((tone, level))
                self._sweep_tones(i + 1, points)
            self._wait(READ_GAP_MS, second)
        self._wait(DWELL_MS, first)

    # -- what the passband says --------------------------------------------
    def _slope(self):
        """
        How far the passband moves per hertz of BFO: measured from the last two
        rounds, with different BFOs, that saw the same edge (the middle when
        both saw both edges), else BFO_SLOPE. An edge is enough -- after a
        step the wrong way with one edge beyond the tones, the other edge
        still shows which way the passband went.
        """
        if len(self.history) >= 2:
            (b1, lo1, hi1), (b2, lo2, hi2) = self.history[-2], self.history[-1]
            if b2 != b1:
                if None not in (lo1, hi1, lo2, hi2):
                    moved = (lo2 + hi2) / 2.0 - (lo1 + hi1) / 2.0
                elif lo1 is not None and lo2 is not None:
                    moved = lo2 - lo1
                elif hi1 is not None and hi2 is not None:
                    moved = hi2 - hi1
                else:
                    moved = None
                if moved is not None:
                    k = moved / (b2 - b1)
                    if 0.5 <= abs(k) <= 2.0:
                        return k
        return BFO_SLOPE

    def _analyse(self, points):
        low, high, peak, threshold = passband_edges(points)
        floor = min(l for _, l in points)
        self.last = {"low_hz": low, "high_hz": high, "target_hz": self.target,
                     "response": list(points)}
        if peak - floor < MIN_CONTRAST_DB:
            self._finish(False, f"the tones barely came through (best {peak:.1f} dB, "
                                f"weakest {floor:.1f} dB): check the audio level and cable")
            return
        if low is None and high is None:
            self._finish(False, "the passband was wider than the tones (200-3500 Hz): "
                                "not a crystal filter's shape")
            return
        self.history.append((self.cal, low, high))
        if low is None or high is None:
            # One edge beyond the tones: move toward it, then look again.
            want = BFO_BLIND_STEP_HZ if low is None else -BFO_BLIND_STEP_HZ
            self._debug(f"round {self.rounds}: {'low' if low is None else 'high'} edge beyond "
                        f"the tones; the middle moved {want:+d} Hz")
            error = None
        else:
            center = (low + high) / 2.0
            if high - low < BFO_MIN_WIDTH_HZ:
                self._finish(False, f"the passband measured was only {high - low:.0f} Hz wide "
                                    f"({low:.0f}-{high:.0f} Hz): that isn't the radio's SSB filter, "
                                    f"so nothing was written")
                return
            error = center - self.target
            self.errors.append(error)
            self.last.update(center_hz=center, width_hz=high - low)
            self._debug(f"round {self.rounds}: passband {low:.0f}-{high:.0f} Hz, middle "
                        f"{center:.0f} Hz ({error:+.0f}), BFO {self.cal}")
            if abs(error) <= BFO_GOOD_HZ:
                self._finish(True, None)
                return
            want = -error
        if self.rounds >= BFO_MAX_ROUNDS:
            self._finish(error is not None, None if error is not None else
                         "an edge of the passband stayed beyond the tones")
            return
        step = max(-BFO_MAX_STEP_HZ, min(BFO_MAX_STEP_HZ, want / self._slope()))
        new = int(round(self.cal + step))
        if not (BFO_LIMITS[0] <= new <= BFO_LIMITS[1]) or abs(new - self.old_cal) > BFO_MAX_CHANGE_HZ:
            self._finish(False, f"the BFO would go to {new}, outside what is sensible "
                                f"(within {BFO_MAX_CHANGE_HZ} Hz of {self.old_cal}, "
                                f"{BFO_LIMITS[0]}-{BFO_LIMITS[1]})")
            return
        self.io.progress(f"Writing SSB BFO {new} and restarting the radio…")

        def back(ok=True):
            if not ok:
                self._finish(False, "the radio did not take the new BFO")
                return
            self.cal = new
            self._round()
        self.io.write_bfo(new, back)
