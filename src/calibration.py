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
# FIX (2026-12-28): THE EDGES FROM A LINE FITTED THROUGH THE SKIRT. The SDR's
# filter falls about 0.1 dB per Hz and SDRoxide reports whole decibels, so the
# halving alone placed an edge only to about +-5 Hz: at the station three rounds
# measured -7.5, -4.5, +4.5 Hz with corrections of 7.5 and 4.5 between them. Two
# more readings either side of each edge, and a straight line through every
# reading within EDGE_FIT_HZ of it (those clear of the noise and the top),
# averages the rounding out.
EDGE_FIT_HZ = 60
EDGE_FIT_EXTRA_HZ = (-40, -20, 20, 40)
EDGE_FIT_MARGIN_DB = 3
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
# FIX (2026-12-28): ONE MORE ROUND AFTER A LARGE FIRST CORRECTION. A fresh chip
# starts about 860 Hz off at 14 MHz; a correction that large lands a few hertz
# out, and three rounds then leave no room to settle.
BIG_FIRST_HZ = 100
# FIX (2026-12-29): THE ROUNDS AVERAGED, NOT CHASED. At the station, after the
# large first correction, three rounds read -5.5, +2.9, -5.9 Hz with corrections
# of +5.5 and -2.9 between them: each reading is good to about +-4 Hz, and
# correcting from the last one alone chases that. Each round within AVERAGE_HZ
# of the dial says where the calibration should be; the value written is their
# average, and at the end the spread between them is reported.
AVERAGE_HZ = 50
SETTLED_SPREAD_HZ = 5   # rounds this close together: settled, as far as can be measured
BACK_WAIT_MS = 10_000   # after a restart, for the radio to be back on the dial in USB
BACK_POLL_MS = 250

# FIX (2026-12-27): SETTING THE LEVELS FIRST (Mark: "it was a trial and error
# process"). Once the signal is found, the SDR's RF gain -- and for the SSB BFO
# the test tone's level -- are moved until the signal stands LEVEL_LOW_DB to
# LEVEL_HIGH_DB over the noise: enough to measure, not so much the SDR
# overloads. Where the SDR's gain can't be set (or its own AGC sets it), only
# the tone is moved.
LEVEL_LOW_DB = 25
LEVEL_HIGH_DB = 45
LEVEL_MAX_STEPS = 10
# FIX (2026-12-28): COARSE GAIN STEPS THAT STRADDLE THE WINDOW. The Airspy HF+
# has a few gains only: at the station 15 read 46 dB over the noise, 5 read 22,
# and the gain went back and forth between them until the steps ran out, ending
# on the weak one (the carrier then measured to +-7 Hz). Once a step has crossed
# the window from one side to the other, the stronger of the two is kept if it is
# within LEVEL_STRADDLE_DB of the top, else the weaker.
LEVEL_STRADDLE_DB = 15
LEVEL_AWAY_HZ = 3000        # the SDR this far up: the signal out of its passband, the noise read
GAIN_STEPS = 10             # one step of the SDR's gain: a tenth of its range
# FIX (2026-12-30): NOT BELOW A QUARTER OF THE GAIN'S RANGE. At the station the
# Airspy HF+ under SDRoxide measured wrongly at gain 15: the V4's SSB filter, flat
# from 600 to 2500 Hz at gain 25, read with a rounded top (only 1067 Hz wide at
# -6 dB, so refused) and its skirts at -127 exactly, the SDR's floor. Gain 15 was
# also where the -127 after unkeying came (see _check_gone). The levels check
# turned the gain down to 15 for a tone 46 dB over the noise, 1 dB too strong.
# The calibration now turns the gain down no further than this share of its
# range; a signal still too strong there is measured as it is (the master
# calibration) or the tone turned down (the SSB BFO). A gain the user had set
# lower is left alone, not raised.
GAIN_MIN_SHARE = 0.25
GAIN_RETRY_SHARE = 0.3      # no carrier at all: the gain raised this share of its range, once
TONE_LEVEL_START_DB = -26.0 # of full scale
TONE_LEVEL_MIN_DB = -50.0
TONE_LEVEL_MAX_DB = -8.0
TONE_STEP_DB = 6.0
# FIX (2026-12-28): THE SIGNAL PATH MUST STAY PUT. The same signal reading this
# much differently from one round to the next, with nothing changed but a small
# correction, means the path to the SDR changed -- at the station an RF-sensing
# T/R switch that switched over in one round and not the next (60 dB apart).
LEVEL_JUMP_DB = 20
DEAD_BELOW_DB = 20      # FIX (2026-12-29): see _check_gone
PATH_CHANGED = ("the signal reaching the SDR changed by {jump:.0f} dB from one round to "
                "the next, so the measurement can't be trusted. A T/R switch that senses "
                "RF may not switch over at this low power: calibrate with the SDR on a "
                "loose pickup near the dummy load instead (see Help)")


def new_calibration(cal, dial_hz, carrier_hz):
    """The calibration that puts a carrier measured at carrier_hz, with the
    dial at dial_hz, on the dial."""
    vco = XTAL_VCO_HZ + int(cal)
    return int(round(vco * float(carrier_hz) / float(dial_hz))) - XTAL_VCO_HZ


def fit_edge(readings, edge, threshold, floor, peak, window=EDGE_FIT_HZ):
    """FIX (2026-12-28): where a straight line through the readings near an
    edge crosses threshold; the edge given back if too few readings or the
    line says something odd."""
    pts = [(h, l) for h, l in readings if abs(h - edge) <= window
           and floor + EDGE_FIT_MARGIN_DB <= l <= peak - EDGE_FIT_MARGIN_DB]
    if len(pts) < 3:
        return edge
    mh = sum(h for h, _ in pts) / len(pts)
    ml = sum(l for _, l in pts) / len(pts)
    sxx = sum((h - mh) ** 2 for h, _ in pts)
    if sxx == 0:
        return edge
    a = sum((h - mh) * (l - ml) for h, l in pts) / sxx
    if a == 0:
        return edge
    x = mh + (threshold - ml) / a
    return x if abs(x - edge) <= window / 2.0 else edge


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
        self.readings = []              # (hz, level), every one
        self._extra = None              # FIX (2026-12-28): see EDGE_FIT_HZ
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
        self.readings.append((hz, level))
        if self._extra is not None:
            self._feed_extra()
        elif self.brackets:
            self._feed_fine(hz, level)
        else:
            self._feed_coarse(hz, level)

    def _feed_coarse(self, hz, level):
        # FIX (2026-12-28): THE WHOLE SPAN FIRST, THEN THE STRONGEST REGION. At the
        # station a strong carrier made a bump through the edge of the SDR's
        # filter 600 Hz before the carrier itself; the noise had been read on that
        # bump's rising side, the bump looked 13 dB over it, and was taken for the
        # carrier (+507 Hz, a 36 ppm calibration written). Now the noise is the
        # quietest quarter of the whole sweep, and the carrier the region round
        # the strongest reading.
        self.coarse.append((hz, level))
        if abs(hz - self.start) < self.span:
            self._next = hz + self.direction * self.step
            return
        pts = self.coarse
        levels = [l for _, l in pts]
        self.floor = sorted(levels)[len(levels) // 4]
        self.peak = max(levels)
        levels_said = (f"strongest {self.peak:.1f} dB, noise {self.floor:.1f} dB; "
                       f"it must stand {MIN_CONTRAST_DB} dB above the noise")
        if self.peak < self.floor + MIN_CONTRAST_DB:
            self._fail(f"no carrier found ({levels_said})")
            return
        threshold = (self.peak + self.floor) / 2.0
        top = levels.index(self.peak)
        first = last = top
        while first > 0 and levels[first - 1] >= threshold:
            first -= 1
        while last < len(levels) - 1 and levels[last + 1] >= threshold:
            last += 1
        if first == 0:
            self._fail("the carrier was already in the SDR's passband at the start")
            return
        if last == len(levels) - 1:
            self._fail(f"the carrier never left the SDR's passband ({levels_said})")
            return
        self.threshold = threshold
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
        if self.brackets and len(self.edges) == 2 and self._extra is None:
            self._extra = [int(round(e + d)) for e in self.edges for d in EDGE_FIT_EXTRA_HZ]
            self._next = self._extra.pop(0)
            return
        self._finish_edges()

    def _feed_extra(self):
        if self._extra:
            self._next = self._extra.pop(0)
            return
        self._finish_edges()

    def _finish_edges(self):
        self.edges = [fit_edge(self.readings, e, self.threshold, self.floor, self.peak)
                      for e in self.edges]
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
        self._levels_set = False        # FIX (2026-12-27): see LEVEL_LOW_DB
        self._gain_tried = False
        self._gain_ceiling = None       # FIX (2026-12-30): see QUICK_SUPPRESS_DB
        self.tone_db = None
        self.level_floor = None
        self._round_peak = None         # FIX (2026-12-28): see LEVEL_JUMP_DB
        self.errors = []
        self.ideals = []                # FIX (2026-12-29): see AVERAGE_HZ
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
            first = sweep is self._sweeps[0]
            if sweep.problem:
                # FIX (2026-12-27): NO CARRIER AT THIS GAIN: once, more gain and again.
                gain = self._gain_state()
                if (first and not self._gain_tried and "no carrier" in sweep.problem
                        and gain and gain[0] < gain[2]):
                    self._gain_tried = True
                    up = min(gain[2], gain[0] + (gain[2] - gain[1]) * GAIN_RETRY_SHARE)
                    self._debug(f"no carrier at SDR gain {gain[0]:.0f}: again at {up:.0f}")
                    self.io.set_sdr_gain(up)
                    self._resweep()
                    return
                self._unkey()
                self._finish(False, f"{sweep.problem} ({sweep.sideband} sweep)")
                return
            if first and not self._levels_set and self._gain_state():
                # FIX (2026-12-27): the carrier found: the SDR's gain set for it.
                self._levels_set = True
                center = sweep.center

                def levelled(contrast, changed):
                    if contrast is None:
                        self._unkey()
                        self._finish(False, "the SDR gave no signal reading")
                    elif changed:
                        self._resweep()
                    else:
                        self._results.append(center)
                        self._next_sweep()
                self._set_levels(center, center + LEVEL_AWAY_HZ, levelled)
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

    def _resweep(self):
        """The sweeps again from the start, keyed afresh (FIX 2026-12-27)."""
        self._unkey()

        def again():
            if self.cancelled:
                return
            self._key()
            self._sweeps = [CarrierSweep(self.dial, "USB"), CarrierSweep(self.dial, "LSB")]
            self._results = []
            self.io.after(KEY_SETTLE_MS, self._next_sweep)
        self.io.after(KEY_SETTLE_MS, again)

    # -- the levels (FIX 2026-12-27) ------------------------------------------
    def _gain_state(self):
        """(gain, lowest, highest) where the calibration may set the SDR's gain, else None."""
        get = getattr(self.io, "sdr_gain", None)
        if get is None:
            return None
        gain = get()
        if gain is None:
            return None
        lo, hi = self.io.sdr_gain_range()
        return float(gain), float(lo), float(hi)

    def _set_levels(self, at_hz, away_hz, then, tone=False, steps=0, changed=False):
        """
        The signal read with the SDR at at_hz, the noise at away_hz; the gain
        (and with tone, the tone's level) moved until the signal stands
        LEVEL_LOW_DB to LEVEL_HIGH_DB over the noise. then(contrast, changed);
        then(None, changed) if the SDR gave no reading.
        """
        if self.cancelled:
            return
        self.io.sdr_tune(int(round(at_hz)))

        def signal():
            if self.cancelled:
                return
            s1 = self.io.read_level()

            def signal2():
                if self.cancelled:
                    return
                s2 = self.io.read_level()
                self.io.sdr_tune(int(round(away_hz)))

                def noise():
                    if self.cancelled:
                        return
                    floor = self.io.read_level()
                    got = [x for x in (s1, s2) if x is not None]
                    self.io.sdr_tune(int(round(at_hz)))
                    if not got or floor is None:
                        then(None, changed)
                        return
                    self._judge_levels(sum(got) / len(got), floor, at_hz, away_hz,
                                       then, tone, steps, changed)
                self._wait(DWELL_MS, noise)
            self._wait(READ_GAP_MS, signal2)
        self._wait(DWELL_MS, signal)

    def _judge_levels(self, sig, floor, at_hz, away_hz, then, tone, steps, changed):
        contrast = sig - floor
        gain = self._gain_state()
        if steps == 0:
            self._level_tries = []
        self._level_tries.append((gain[0] if gain else None, self.tone_db, contrast, floor))
        self._debug(f"levels: signal {sig:.1f}, noise {floor:.1f} ({contrast:.0f} dB over it); "
                    f"tone {f'{self.tone_db:.0f} dBFS' if tone and self.tone_db is not None else '-'}, "
                    f"SDR gain {f'{gain[0]:.0f}' if gain else '-'}")
        can_tone = tone and self.tone_db is not None and hasattr(self.io, "tone_level")
        step = (gain[2] - gain[1]) / GAIN_STEPS if gain else 0
        move = None
        if steps < LEVEL_MAX_STEPS:
            if contrast > LEVEL_HIGH_DB:
                # too strong: FIX (2026-12-28) the SDR's gain down first, the tone
                # only once the gain is at its lowest. Turning the tone down left the
                # radio's leftover carrier (which doesn't follow it) 14 dB over the
                # tones at the station, and the tones' power under what an
                # RF-sensing T/R switch needs to switch over.
                low = gain[1] + (gain[2] - gain[1]) * GAIN_MIN_SHARE if gain else None
                if gain and gain[0] > low:
                    move = ("gain", max(low, gain[0] - step))
                elif can_tone and self.tone_db - TONE_STEP_DB >= TONE_LEVEL_MIN_DB:
                    move = ("tone", self.tone_db - TONE_STEP_DB)
            elif contrast < LEVEL_LOW_DB:
                # too weak: the gain up first (no more power), then the tone
                up = min(gain[2], gain[0] + step) if gain else None
                if up is not None and self._gain_ceiling is not None and up >= self._gain_ceiling:
                    up = None               # FIX (2026-12-30): not back up to where it overloaded
                if gain and gain[0] < gain[2] and up is not None:
                    move = ("gain", up)
                elif can_tone and self.tone_db + TONE_STEP_DB <= TONE_LEVEL_MAX_DB:
                    move = ("tone", self.tone_db + TONE_STEP_DB)
        if move is not None and move[0] == "gain":
            kept = self._straddled(contrast)
            if kept is not None:
                k_gain, _, contrast, floor = kept
                if k_gain != gain[0]:
                    self.io.set_sdr_gain(k_gain)
                    changed = True
                self._debug(f"levels: the gain's steps straddle {LEVEL_LOW_DB}-{LEVEL_HIGH_DB} dB: "
                            f"gain {k_gain:.0f} kept ({contrast:.0f} dB over the noise)")
                gain = (k_gain,) + tuple(gain[1:])
                move = None
        if move is None:
            self.level_floor = floor
            self.level_contrast = contrast
            self.last_levels = {"contrast_db": round(contrast, 1),
                                "tone_dbfs": self.tone_db if tone else None,
                                "sdr_gain": gain[0] if gain else None}
            then(contrast, changed)
            return
        if move[0] == "tone":
            self.tone_db = move[1]
            self.io.tone_level(self.tone_db)
        else:
            self.io.set_sdr_gain(move[1])
        self._wait(DWELL_MS, lambda: self._set_levels(at_hz, away_hz, then, tone,
                                                       steps + 1, True))

    def _straddled(self, contrast):
        """FIX (2026-12-28): see LEVEL_STRADDLE_DB. The try to keep, or None."""
        tries = getattr(self, "_level_tries", [])
        if len(tries) < 2:
            return None
        now = tries[-1]
        if contrast < LEVEL_LOW_DB:
            other = [t for t in tries[:-1] if t[2] > LEVEL_HIGH_DB and t[1] == now[1]]
        elif contrast > LEVEL_HIGH_DB:
            other = [t for t in tries[:-1] if t[2] < LEVEL_LOW_DB and t[1] == now[1]]
        else:
            return None
        if not other:
            return None
        other = other[-1]
        strong, weak = (now, other) if now[2] > other[2] else (other, now)
        return strong if strong[2] <= LEVEL_HIGH_DB + LEVEL_STRADDLE_DB else weak

    def _when_back(self, then, waited=0):
        """FIX (2026-12-27): then() once the radio is back on self.dial in USB after a restart."""
        if self.cancelled:
            return
        dial = int(self.io.dial_hz())
        mode = getattr(self.io, "mode", None)
        if dial == self.dial and (mode is None or mode() == "USB"):
            then()
            return
        if waited >= BACK_WAIT_MS:
            self._finish(False, f"the radio didn't come back to {self.dial} Hz in USB "
                                f"after the restart (it was on {dial} Hz)")
            return
        self.io.after(BACK_POLL_MS, lambda: self._when_back(then, waited + BACK_POLL_MS))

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

        def read(again=False):
            if self.cancelled:
                return
            level = self.io.read_level()
            self._debug(f"unkeyed, SDR {int(round(sweep.center))} Hz: {level} "
                        f"(keyed it was over {sweep.threshold:.1f})")
            # FIX (2026-12-29): A READING FAR UNDER THE NOISE ISN'T "GONE". At the
            # station the SDR read -127 just after unkeying, against noise of -64:
            # no reading at all, which would pass any station or spur. Read once
            # more; if it stays dead, said in the trace and the window.
            dead = level is not None and sweep.floor is not None and level < sweep.floor - DEAD_BELOW_DB
            if dead and not again:
                self.io.after(KEY_SETTLE_MS + DWELL_MS, lambda: read(True))
                return
            if dead:
                # FIX (2026-12-29, later): AND AWAY FROM IT. At the station the -127
                # came whenever the gain had ended at 15: SDRoxide's floor with nothing
                # in its filter at all. If the SDR reads the same away from the carrier,
                # nothing is there at all -- no station, no spur -- and that is gone.
                away_hz = int(round(sweep.center + LEVEL_AWAY_HZ))
                self.io.sdr_tune(away_hz)

                def away():
                    if self.cancelled:
                        return
                    there = self.io.read_level()
                    self._debug(f"unkeyed, SDR {away_hz} Hz (away): {there}")
                    if there is not None and there < sweep.floor - DEAD_BELOW_DB:
                        self._debug("unkeyed: nothing at all, at the carrier or away from it "
                                    "(the SDR's floor at this gain): gone")
                    else:
                        self._debug("unkeyed: the SDR's reading stayed far under its noise; "
                                    "the check that the signal was the radio's couldn't be made")
                        self.last["unchecked"] = True
                    self._measured()
                self.io.after(DWELL_MS, away)
                return
            if level is not None and level >= sweep.threshold:
                self._finish(False, "the signal found was still there with the radio "
                                    "unkeyed, so it isn't the radio's carrier (a station "
                                    "or a spur); nothing was written")
                return
            self._measured()
        self.io.after(KEY_SETTLE_MS + DWELL_MS, read)

    def _path_jumped(self, peak):
        """FIX (2026-12-28): True (and finished) if this round's peak is
        LEVEL_JUMP_DB or more from the last round's."""
        last, self._round_peak = self._round_peak, peak
        if last is not None and peak is not None and abs(peak - last) >= LEVEL_JUMP_DB:
            self._debug(f"round {self.rounds}: the peak read {peak:.1f}, last round {last:.1f}")
            self._unkey()
            self._finish(False, PATH_CHANGED.format(jump=abs(peak - last)))
            return True
        return False

    def _measured(self):
        if self._path_jumped(max(sw.peak for sw in self._sweeps if sw.peak is not None)):
            return
        carrier, offset = carrier_from(*self._results)
        error = carrier - self.dial
        self.errors.append(error)
        self._debug(f"round {self.rounds}: carrier {carrier:.1f} Hz, dial {self.dial} Hz, "
                    f"error {error:+.1f} Hz, filter offset {offset:.0f} Hz")
        self.last.update({"carrier_hz": carrier, "dial_hz": self.dial, "offset_hz": offset})
        ideal = new_calibration(self.cal, self.dial, carrier)
        if abs(error) <= AVERAGE_HZ:
            self.ideals.append(ideal)
        # within GOOD_HZ at once: nothing written, nothing to confirm. After a
        # correction, one reading alone is no proof (FIX 2026-12-29): a second round
        # has to agree with it.
        if abs(error) <= GOOD_HZ and self.rounds == 1:
            self._finish(True, None)
            return
        if abs(error) > MAX_ERROR_HZ:
            self._finish(False, f"the carrier was {error:+.0f} Hz from the dial -- "
                                f"too far for a calibration error")
            return
        rounds = MAX_ROUNDS + (1 if abs(self.errors[0]) > BIG_FIRST_HZ else 0)
        last_round = self.rounds >= rounds
        if len(self.ideals) >= 2:
            new = int(round(sum(self.ideals) / len(self.ideals)))
            hz = [(c - new) / float(XTAL_VCO_HZ) * self.dial for c in self.ideals]
            spread = (max(hz) - min(hz)) / 2.0
            self.last.update(averaged=len(self.ideals), spread_hz=spread, average_cal=new)
            self._debug(f"round {self.rounds}: {len(self.ideals)} rounds say {self.ideals}; "
                        f"their average {new}, spread +-{spread:.1f} Hz")
            # settled: the rounds agree, and the average is what's in the radio
            near = abs((new - self.cal) / float(XTAL_VCO_HZ) * self.dial) <= GOOD_HZ
            if near and spread <= SETTLED_SPREAD_HZ:
                self._finish(True, None)
                return
            if last_round:
                # FIX (2026-12-28/29): NOT SETTLED, SAID -- unless the rounds agree, in
                # which case their average is written as the last step
                if spread > SETTLED_SPREAD_HZ:
                    self.last["unsettled_hz"] = error
                if near:
                    self._finish(True, None)
                    return
                self._write_final(new)
                return
        elif last_round:
            # FIX (2026-12-28): NOT SETTLED, SAID. At the station the last round read
            # +4.5 Hz and the window said only that it was saved.
            self.last["unsettled_hz"] = error
            self._finish(True, None)
            return
        else:
            new = ideal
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

    def _write_final(self, new):
        """FIX (2026-12-29): the rounds' average written as the last step, not measured again."""
        if not CAL_LIMITS[0] <= new <= CAL_LIMITS[1]:
            self._finish(False, f"the new calibration {new} is outside the radio's limits")
            return
        self.io.progress(f"Writing the average, calibration {new}, and restarting the radio…")

        def back(ok=True):
            if not ok:
                self._finish(False, "the radio did not take the new calibration")
                return
            self.cal = new
            self._finish(True, None)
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
        if getattr(self, "bfo_set", None):          # FIX (2026-12-28): set by the app first
            result["bfo_set"] = self.bfo_set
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
# FIX (2026-12-27): 2000 first -- nearer the middle of a typical passband; Mark's radio's
# sat high (peak about 2400 Hz), and 1500 was already on its slope.
BFO_OFFSET_TONES = (2000, 1500, 2500, 1000, 3000)
BFO_TARGET_CENTER_HZ = 1500     # the middle of 300-2700 Hz
# FIX (2026-12-28): 40, not 25. The edges come from tones 100 Hz apart, and at the
# station they moved 25-50 Hz between rounds with nothing changed: rounds 4 and 5
# (+38, +12 Hz) were chasing that. 40 Hz off-centre can't be heard.
BFO_GOOD_HZ = 40                # close enough: nothing written
# FIX (2026-12-28): ONE EDGE SEEN AND NO WIDTH MEASURED YET: the middle placed
# from a typical SSB filter's width. At the station round 1 saw only the high
# edge (2133 Hz), moved the middle 1066 Hz to bring it 300 Hz inside the top
# tone, and overshot by 370; from 2500 Hz it would have landed within 15 Hz.
BFO_TYPICAL_WIDTH_HZ = 2500
BFO_EDGE_NEAR_DB = 2         # FIX (2026-12-29): see _analyse
BFO_EDGE_DB = 6
BFO_SLOPE = -1.0                # the middle moves down as the BFO goes up (until measured)
BFO_MAX_STEP_HZ = 2000          # never moved further than this in one round
BFO_EDGE_MARGIN_HZ = 300        # one edge out of reach: the other brought this far inside the tones
BFO_LOOK_WIDTH_HZ = 3200        # FIX (2027-01-01): the widest filter looked for when an edge is hidden
BFO_MAX_CHANGE_HZ = 3000        # never further than this from where it started
BFO_LIMITS = (11_048_000, 12_010_000)    # uBITX_Link.STORED_LIMITS["ssb_bfo"]
# FIX (2026-12-27): THE FIRMWARE'S OWN LIMITS. KD8CEC checks the SSB BFO at
# boot (ubitx_20.ino) and replaces one outside them with its default: on a
# uBITX V5/V6 (11.059 MHz filter) 11,048,000-11,060,000, else (12 MHz
# filter) 11,990,000-12,010,000. Which one is told by where the BFO starts.
BFO_FIRMWARE_LIMITS = ((11_048_000, 11_060_000), (11_990_000, 12_010_000))
BFO_FIRMWARE_DEFAULTS = (11_056_500, 11_996_500)    # INIT_USB_FREQ, by board
# What the firmware runs on when the stored value is outside its limits --
# a new or swapped processor's EEPROM is 0 or 0xFF (Mark: "we almost need to
# assume the BFO is wrong"). With no sensible value there's no telling the
# board: a V5/V6 is assumed, as most are and as the Pico build is.
BFO_FIRMWARE_SUBSTITUTES = (11_052_000, 11_997_000)

# FIX (2026-12-27): THE QUICK CHECK AND THE FILTER SEARCH. Before anything is
# measured, the SDR is opened wide (QUICK_WIDTH_HZ) on each side of the dial
# and a few tones played: in USB they must come out above the dial. If they
# come out below (the wrong sideband: the BFO on the far side of the filter),
# or nowhere at all, the BFO is stepped across the firmware's range,
# BFO_SEARCH_STEP_HZ at a time from its default, until they come out right;
# the usual rounds then centre it. Nothing found: the old value put back.
QUICK_TONES = (1000, 1500, 2000, 2500)
QUICK_WIDTH_HZ = 3000
QUICK_CONTRAST_DB = 12
QUICK_SIDE_DB = 6           # one side must beat the other by this much
# FIX (2026-12-28): a signal this much stronger above the dial than below it,
# with no tone playing and no tone heard over it: stopped and said, not searched
# round (every BFO would fail the same way).
QUICK_STEADY_DB = 15
# FIX (2026-12-30): THE SDR OVERLOADED. A crystal filter keeps the wrong sideband
# far weaker than the right one; at the station, with the Airspy HF+ one gain step
# up (38), the tones came out 46 dB over the noise above the dial and 29 below it
# (4 of 4 each side), against 18 and -2 at gain 25. The passband then read with a
# hump that wasn't there, and a BFO 200 Hz off was written. Tones heard on both
# sides with the wrong one less than this far under the right one: the SDR's gain
# turned down a step (not under GAIN_MIN_SHARE, never back up to where it
# overloaded) and the check made again; at the lowest, stopped and said.
QUICK_SUPPRESS_DB = 25
QUICK_OVERLOAD_TONES = 2    # the wrong side must have this many tones heard
OVERLOADED = ("the tones came out on both sides of the dial ({right:.0f} dB over the noise "
              "above it, {wrong:.0f} below it). The radio's crystal filter keeps the wrong "
              "sideband much weaker than that, so the SDR is probably overloaded: move its "
              "pickup further from the dummy load (or lower its gain), then run this again. "
              "Nothing was written")
BFO_SEARCH_STEP_HZ = 1500
BFO_SEARCH_MARGIN_HZ = 500  # candidates kept this far inside the firmware's limits
BFO_MAX_ROUNDS = 5
BFO_MIN_WIDTH_HZ = 1200         # narrower than this isn't an SSB crystal filter
BFO_MOVE_HZ = 500               # the follow check moves the tone this far
BFO_MOVE_DROP_DB = 10           # ... and the level where it was must fall this much
BFO_FOLLOW_CONTRAST_DB = 20     # the follow check judges only a tone this far above the noise
READ_GAP_MS = 150               # two readings per tone, this far apart
# FIX (2026-12-28): THE LOW TONES AGAINST THE CARRIER ALONE. With the SDR's
# window on a tone below about 600 Hz, the radio's leftover carrier on the dial
# is in the window too: at the station it read as much as the tones, and was
# taken for the passband. Those tones are read again with the tone off; a tone
# not BFO_CARRIER_CLEAR_DB over the carrier alone is left out.
BFO_CARRIER_GUARD_HZ = 600
BFO_TONE_SPAN_HZ = 2300         # the sweep for a tone: from 1100 Hz above it, this far down ...
BFO_TONE_CLEAR_HZ = 100         # ... but never tuned below the dial + this
BFO_CARRIER_CLEAR_DB = 6


def board_index(board):
    """FIX (2026-12-28): which of BFO_FIRMWARE_LIMITS a board version (CEC 2.0
    stores it at EEPROM 1064: 3, 4, 5 or 6) uses; None if not known."""
    try:
        board = int(board)
    except (TypeError, ValueError):
        return None
    return {3: 1, 4: 1, 5: 0, 6: 0}.get(board)


def bfo_limits(bfo):
    """The firmware's range for an SSB BFO near this one (BFO_FIRMWARE_LIMITS)."""
    return min(BFO_FIRMWARE_LIMITS, key=lambda r: abs(bfo - (r[0] + r[1]) / 2))


def bfo_default(bfo):
    return BFO_FIRMWARE_DEFAULTS[BFO_FIRMWARE_LIMITS.index(bfo_limits(bfo))]


def bfo_valid(bfo):
    """Inside what the firmware accepts, for either board."""
    return any(lo <= int(bfo) <= hi for lo, hi in BFO_FIRMWARE_LIMITS)


def search_candidates(limits, skip=None):
    """BFOs to try for the filter: the firmware's default first, then out
    from it each way in turn, BFO_SEARCH_STEP_HZ apart, inside the limits."""
    lo, hi = limits[0] + BFO_SEARCH_MARGIN_HZ, limits[1] - BFO_SEARCH_MARGIN_HZ
    default = BFO_FIRMWARE_DEFAULTS[BFO_FIRMWARE_LIMITS.index(tuple(limits))]
    out, k = [default], 1
    while True:
        more = [c for c in (default - k * BFO_SEARCH_STEP_HZ, default + k * BFO_SEARCH_STEP_HZ)
                if lo <= c <= hi]
        if not more and (default - k * BFO_SEARCH_STEP_HZ < lo and
                         default + k * BFO_SEARCH_STEP_HZ > hi):
            break
        out += more
        k += 1
    if skip is not None:
        out = [c for c in out if abs(c - skip) >= BFO_SEARCH_MARGIN_HZ]
    return out


def unset_candidates():
    """FIX (2026-12-28): for an unset BFO, where to look: each board's default
    first (V5/V6, then V3/V4), then the rest of the V5/V6 range, then the V3/V4
    default's neighbours."""
    v56, v34 = BFO_FIRMWARE_LIMITS
    d56, d34 = BFO_FIRMWARE_DEFAULTS
    rest56 = [c for c in search_candidates(v56) if c != d56]
    near34 = [c for c in search_candidates(v34) if c != d34][:2]
    return [d56, d34] + rest56 + near34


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

    def __init__(self, io, bfo, target=BFO_TARGET_CENTER_HZ, board=None):
        stored = int(bfo)
        # FIX (2026-12-28): THE BOARD, WHEN KNOWN (CEC 2.0 stores it): its own range
        # and default only -- no trying the other board's.
        self.board = board_index(board)
        if self.board is None:
            self.stored_valid = bfo_valid(stored)
            substitute = BFO_FIRMWARE_SUBSTITUTES[0]
        else:
            lo, hi = BFO_FIRMWARE_LIMITS[self.board]
            self.stored_valid = lo <= stored <= hi
            substitute = BFO_FIRMWARE_SUBSTITUTES[self.board]
        super().__init__(io, stored if self.stored_valid else substitute)
        self.old_cal = stored
        self.start_cal = self.cal       # the step limit counts from here (or from the search's find)
        self.searched = None            # the BFO the filter was found at, if searched
        self.target = target
        self.offset = None          # SDR tuned -> middle of its USB passband
        self.history = []           # (BFO, low edge, high edge) per round, None where not seen
        self.width = None           # the passband's width, once a round has seen both edges
        self._edges = {}            # FIX (2027-01-01): each edge seen, where it'd be at the starting BFO
        self.limits = bfo_limits(self.cal)

    def cancel(self):
        self.io.tone(None)
        super().cancel()

    def _finish(self, ok, problem):
        self.io.tone(None)
        self.last = dict(self.last, old_unset=not self.stored_valid, searched=self.searched,
                         levels=getattr(self, "last_levels", None))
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
        if self.tone_db is None and hasattr(self.io, "tone_level"):
            self.tone_db = TONE_LEVEL_START_DB
            self.io.tone_level(self.tone_db)
        if self.rounds == 1:
            # FIX (2026-12-27): the quick check first -- see QUICK_TONES
            self._key()
            self.io.after(KEY_SETTLE_MS, self._quick_first)
            return
        self.io.tone(BFO_OFFSET_TONES[0])
        self._key()
        self.io.after(KEY_SETTLE_MS, self._find_offset if self.offset is None
                      else self._sweep_tones)

    # -- the quick check and the search (FIX 2026-12-27) ---------------------
    def _quick_first(self, boosted=False):
        if not self.stored_valid:
            # FIX (2026-12-28): UNSET, SO WRITE A KNOWN VALUE BEFORE MEASURING. What the
            # radio runs on then depends on its board: the firmware's fallback is
            # 11,052,000 on a V5/V6, 11,997,000 on a V3/V4, and nothing tells which.
            # Measuring from an assumed value would put corrections on the wrong
            # one. So the search starts at once, at each board's default in turn.
            why = f"the stored SSB BFO ({self.old_cal}) isn't a usable value"
            self._debug(f"{why}: setting a known one first")
            self.io.progress("The SSB BFO isn't set: trying each board's default…")
            self.search_reason = why
            self._candidates = (unset_candidates() if self.board is None else
                                search_candidates(BFO_FIRMWARE_LIMITS[self.board]))
            self._search_next()
            return
        self._quick(lambda verdict: self._after_quick_first(verdict, boosted))

    def _quick(self, then):
        """Noise and QUICK_TONES with the SDR wide in USB, then in LSB, tuned to
        the dial; then((side, tones heard, best dB over the noise))."""
        readings = {"USB": {}, "LSB": {}}
        order = [(side, t) for side in ("USB", "LSB") for t in (None,) + QUICK_TONES]

        def step(i):
            if self.cancelled:
                return
            if self._clock >= MAX_KEY_MS:
                self._stop("the measurement took too long; the radio was unkeyed")
                return
            if i >= len(order):
                self.io.tone(None)
                then(self._quick_verdict(readings))
                return
            side, t = order[i]
            if t is None:
                self.io.sdr_mode(side, QUICK_WIDTH_HZ)
                self.io.sdr_tune(self.dial)
            self.io.tone(t)

            def read():
                if self.cancelled:
                    return
                readings[side][t] = self.io.read_level()
                step(i + 1)
            self._wait(DWELL_MS, read)
        step(0)

    def _quick_verdict(self, readings):
        # FIX (2026-12-28): EACH SIDE AGAINST ITS OWN NOISE (the reading with no
        # tone). With the lower of the two, the radio's leftover carrier -- 860 Hz
        # below the dial on a fresh chip with no master calibration -- counted as
        # tones heard below the dial (30 dB against 28 above it). A steady signal
        # in a side's window is no tone: only what the tones add counts.
        floors = {n: readings[n].get(None) for n in ("USB", "LSB")}

        def side(name):
            got = readings[name]
            floor = floors[name]
            levels = [got.get(t) for t in QUICK_TONES if got.get(t) is not None]
            if floor is None or not levels:
                return None, 0
            over = [l - floor for l in levels]
            return max(over), sum(o >= QUICK_CONTRAST_DB for o in over)
        usb, usb_n = side("USB")
        lsb, lsb_n = side("LSB")
        self._debug(f"quick check at SSB BFO {self.cal}: tones above the dial "
                    f"{'-' if usb is None else f'{usb:.0f}'} dB over the noise ({usb_n} of "
                    f"{len(QUICK_TONES)}), below it {'-' if lsb is None else f'{lsb:.0f}'} dB "
                    f"({lsb_n})")
        if (usb_n and lsb_n >= QUICK_OVERLOAD_TONES and usb >= lsb + QUICK_SIDE_DB
                and usb < lsb + QUICK_SUPPRESS_DB):
            return "overload", usb_n, (usb, lsb)
        if usb_n and (lsb is None or usb >= lsb + QUICK_SIDE_DB):
            return "usb", usb_n, usb
        if lsb_n and (usb is None or lsb >= usb + QUICK_SIDE_DB):
            return "lsb", lsb_n, lsb
        fu, fl = floors["USB"], floors["LSB"]
        if not usb_n and None not in (fu, fl) and fu >= fl + QUICK_STEADY_DB:
            return "steady", 0, fu - fl
        return "none", 0, None

    def _steady(self, verdict):
        """FIX (2026-12-28): see QUICK_STEADY_DB."""
        self._stop(f"a steady signal {verdict[2]:.0f} dB over the noise is on the SDR just "
                   f"above the dial with no tone playing, and the tones weren't heard over "
                   f"it. Move to a clear frequency (or check that nothing else is playing "
                   f"into the radio), then run this again. Nothing was written")

    def _overload_step(self, verdict, again):
        """FIX (2026-12-30): see QUICK_SUPPRESS_DB. The gain down a step and again(),
        or stopped where it can go no lower."""
        right, wrong = verdict[2]
        gain = self._gain_state()
        if gain:
            low = gain[1] + (gain[2] - gain[1]) * GAIN_MIN_SHARE
            if gain[0] > low:
                down = max(low, gain[0] - (gain[2] - gain[1]) / GAIN_STEPS)
                self._gain_ceiling = gain[0]
                self._debug(f"the SDR overloaded at gain {gain[0]:.0f} (the wrong sideband "
                            f"{wrong:.0f} dB over the noise, the right one {right:.0f}): "
                            f"the gain down to {down:.0f}, and again")
                self.io.set_sdr_gain(down)
                self._wait(DWELL_MS, again)
                return
        self._stop(OVERLOADED.format(right=right, wrong=wrong))

    def _after_quick_first(self, verdict, boosted):
        kind = verdict[0]
        if kind == "steady":
            self._steady(verdict)
            return
        if kind == "overload":
            self._overload_step(verdict, lambda: self._quick_first(boosted))
            return
        if kind == "usb":
            self._quick_heard = True
            self._measure_from_here()
            return
        if kind == "none" and not boosted:
            # Perhaps only too weak: once, the gain and the tone up, and again.
            gain = self._gain_state()
            raised = False
            if gain and gain[0] < gain[2]:
                self.io.set_sdr_gain(gain[2])
                raised = True
            if self.tone_db is not None and self.tone_db < TONE_LEVEL_MAX_DB - 6:
                self.tone_db = TONE_LEVEL_MAX_DB - 6
                self.io.tone_level(self.tone_db)
                raised = True
            if raised:
                self._debug("no tones heard: the SDR's gain and the tone up, and again")
                self._wait(DWELL_MS, lambda: self._quick_first(True))
                return
        why = ("the tones go out on the wrong sideband (below the dial in USB)" if kind == "lsb"
               else "no tones were heard on either side of the dial")
        if not self.stored_valid:
            why = f"the stored SSB BFO ({self.old_cal}) isn't a usable value, and {why}"
        self._debug(f"{why}: searching for the crystal filter")
        self.io.progress("The SSB BFO looks wrong or unset: searching for the crystal filter…")
        self.search_reason = why
        self._candidates = search_candidates(self.limits, skip=self.cal)
        self._search_next()

    def _search_next(self):
        self._unkey()
        self.io.tone(None)
        if not self._candidates:
            self._search_failed()
            return
        candidate = self._candidates.pop(0)
        self.io.progress(f"Searching for the crystal filter: trying SSB BFO {candidate}…")

        def back(ok=True):
            if not ok:
                self._finish(False, "the radio did not take the new BFO")
                return
            self.cal = candidate
            self._when_back(self._search_check)
        self.io.write_bfo(candidate, back)

    def _search_check(self):
        self.io.sdr_mode("USB")
        self._key()
        self.io.after(KEY_SETTLE_MS, lambda: self._quick(self._after_search_quick))

    def _after_search_quick(self, verdict):
        kind, heard, _ = verdict
        if kind == "steady":
            self._steady(verdict)
            return
        if kind == "overload":
            self._overload_step(verdict, lambda: self._quick(self._after_search_quick))
            return
        if kind == "usb" and heard >= 2:
            self._quick_heard = True
            self.searched = self.start_cal = self.cal
            self.limits = bfo_limits(self.cal)      # FIX (2026-12-28): a V3/V4's, if found there
            self._debug(f"the crystal filter found with SSB BFO {self.cal}")
            self._measure_from_here()
            return
        self._search_next()

    def _search_failed(self):
        back_to = (self.old_cal if self.stored_valid else
                   BFO_FIRMWARE_DEFAULTS[self.board or 0])
        lo, hi = self.limits
        if not self.stored_valid and self.board is None:
            lo, hi = BFO_FIRMWARE_LIMITS[0][0], f"{BFO_FIRMWARE_LIMITS[0][1]} (and a V3/V4's default)"
        board_note = (" (That range is a uBITX V5/V6's; a V3/V4 has a 12 MHz filter.)"
                      if self.board is None and lo == BFO_FIRMWARE_LIMITS[0][0] else "")
        problem = (f"{self.search_reason}, and no SSB BFO from {lo} to {hi} let the tones "
                   f"through in USB. Check the audio cable and the sound device chosen, and "
                   f"its output volume.{board_note} The SSB BFO was put back to {back_to}")
        self.io.progress(f"Nothing found: putting the SSB BFO back to {back_to}…")

        def back(ok=True):
            if ok:
                self.cal = back_to
            self._finish(False, problem)
        self.io.write_bfo(back_to, back)

    def _measure_from_here(self):
        """The SDR narrow again, the first tone on, and the usual measurement."""
        self.io.sdr_mode("USB")
        self.io.tone(BFO_OFFSET_TONES[0])
        self._wait(DWELL_MS, self._find_offset)

    def _find_offset(self, k=0):
        if self.cancelled:
            return
        if k >= len(BFO_OFFSET_TONES):
            if getattr(self, "_quick_heard", False):
                # FIX (2026-12-28): HEARD, BUT NOT WHERE EXPECTED. At the station, with
                # no master calibration, the radio was 860 Hz off and every tone fell
                # outside the sweep: the cable was blamed.
                self._stop("the test tones were heard, but not at the frequencies they "
                           "should be: the radio's frequency is likely off. Run the master "
                           "calibration first, then this. Nothing was written")
                return
            self._stop("none of the test tones came through: check the audio cable to "
                       "the radio and the audio device chosen")
            return
        tone = BFO_OFFSET_TONES[k]
        self.io.tone(tone)
        # FIX (2026-12-28): the sweep for a tone stops short of the dial, where the
        # radio's leftover carrier is -- the strongest region could be that.
        span = min(BFO_TONE_SPAN_HZ, tone + START_BEYOND_HZ - BFO_TONE_CLEAR_HZ)
        self._offset_probe(CarrierSweep(self.dial + tone, "USB", span=span), k, tone)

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
            if self._levels_set or not (self._gain_state() or self.tone_db is not None):
                self._check_follows(tone, self.level_floor if self._levels_set else sweep.floor)
                return
            # FIX (2026-12-27): the tone found: the tone's level and the SDR's gain set.
            self._levels_set = True

            def levelled(contrast, changed):
                if contrast is None:
                    self._stop("the SDR gave no signal reading")
                    return
                self._check_follows(tone, self.level_floor)
            self._set_levels(sweep.center, sweep.center + LEVEL_AWAY_HZ, levelled, tone=True)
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

    def _check_follows(self, tone, floor):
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
                    # FIX (2026-12-27): AND THE OTHER WAY, for the wrong sideband. At
                    # the station the radio sent LSB while set to USB (its SSB BFO on
                    # the far side of the crystal filter): the tone moved the
                    # opposite way to ours, every sweep then missed it, and the
                    # "passband" was a narrow peak at the first tone. Read where the
                    # tone would be if it had moved the other way.
                    self.io.sdr_tune(int(round(self.dial + 2 * tone - moved - self.offset)))

                    def mirrored():
                        if self.cancelled:
                            return
                        mirror = self.io.read_level()
                        self._judge_follow(tone, moved, floor, at, left, there, mirror)
                    self._wait(DWELL_MS, mirrored)
                self._wait(DWELL_MS, followed)
            self._wait(DWELL_MS, away)
        self._wait(DWELL_MS, on_tone)

    def _judge_follow(self, tone, moved, floor, at, left, there, mirror):
        self._debug(f"follow check: tone {tone} Hz read {at}; moved to {moved} Hz, "
                    f"where it was {left}, where it went {there}, "
                    f"the other way {mirror}")
        # FIX (2026-12-27): TOO WEAK TO TELL, said as such. At the station,
        # with the drive and the SDR's gain turned right down, the tone was
        # read at the noise (-36 against -36) and reported as another signal.
        # A weak tone and one stuck in place read alike (-36, -36, then the
        # noise): only a clear margin over the noise tells them apart.
        if at is not None and floor is not None and at < floor + BFO_FOLLOW_CONTRAST_DB:
            self._stop(f"the tone was too weak at the SDR to measure ({at} against "
                       f"noise {floor:.1f}), even with the tone and the SDR's gain turned "
                       f"up: turn up the output volume of the sound device that feeds the "
                       f"radio")
            return
        if None not in (at, left) and left > at - BFO_MOVE_DROP_DB:
            self._stop(f"a strong signal at {tone} Hz stayed put when the tone moved to "
                       f"{moved} Hz ({left} against {at}): something else is being "
                       f"transmitted -- another program playing into the radio's audio, "
                       f"or the SDR's audio fed back to it")
            return
        if None not in (there, mirror) and mirror > there + BFO_MOVE_DROP_DB:
            self._stop(f"the radio is sending the wrong sideband: in USB its tones "
                       f"go out below the dial ({tone} Hz tone moved to {moved} Hz "
                       f"went the other way, {mirror} against {there}). Its SSB BFO "
                       f"is on the wrong side of the crystal filter. Set the SSB BFO "
                       f"to the firmware's default, {bfo_default(self.cal)}, in the "
                       f"Settings Editor, restart the radio and run this again. "
                       f"Nothing was written")
            return
        self._sweep_tones()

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
                if tone >= BFO_CARRIER_GUARD_HZ:
                    self._debug(f"tone {tone} Hz: {level:.1f}")
                    points.append((tone, level))
                    self._sweep_tones(i + 1, points)
                    return
                self.io.tone(None)

                def alone():
                    if self.cancelled:
                        return
                    carrier = self.io.read_level()
                    if carrier is not None and level < carrier + BFO_CARRIER_CLEAR_DB:
                        self._debug(f"tone {tone} Hz: {level:.1f}, the carrier alone "
                                    f"{carrier:.1f}: left out")
                    else:
                        self._debug(f"tone {tone} Hz: {level:.1f} (the carrier alone {carrier})")
                        points.append((tone, level))
                    self._sweep_tones(i + 1, points)
                self._wait(DWELL_MS, alone)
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
        if not points:
            self._finish(False, "no tone stood clear of the radio's leftover carrier")
            return
        low, high, peak, threshold = passband_edges(points)
        floor = min(l for _, l in points)
        # FIX (2026-12-29): the noise measured when the levels were set, where
        # there is one: with the passband reaching past both ends of the tones the
        # weakest tone was still in it, and a good passband was called "barely
        # came through" (13 dB against 23.5 at the station).
        if self.level_floor is not None:
            floor = min(floor, self.level_floor)
        if self._path_jumped(peak):
            return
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
        estimated = False
        if (low is None) != (high is None) and self.width is None:
            # FIX (2027-01-01): ONE EDGE HIDDEN AND NO WIDTH MEASURED: MEASURE IT,
            # from two rounds if need be, before centring. On the V6 at the station
            # (a 2850 Hz filter) the low edge was below the lowest tone, the audio's
            # own roll-off made the 300 Hz tone look like it was on it, and the
            # middle was placed from the typical 2500 Hz: the BFO moved 100 Hz from
            # a value an earlier run had set from a measured width.
            #
            # Each edge seen is kept where it would be at the starting BFO; once a
            # low and a high have both been seen, in any rounds, their distance is
            # the width. Until then the passband is moved so the hidden edge comes
            # into view -- far enough for a filter up to BFO_LOOK_WIDTH_HZ wide,
            # even if that pushes the seen edge out: it has been kept.
            k = self._slope()
            seen_is_high = low is None
            here = high if seen_is_high else low
            self._edges["high" if seen_is_high else "low"] = here - k * (self.cal - self.start_cal)
            other = self._edges.get("low" if seen_is_high else "high")
            if other is not None:
                self.width = abs(self._edges["high"] - self._edges["low"])
                self._debug(f"round {self.rounds}: the width from the edges of two rounds, "
                            f"{self.width:.0f} Hz")
            else:
                look = ((BFO_TONES[0] + BFO_EDGE_MARGIN_HZ) - (high - BFO_LOOK_WIDTH_HZ)
                        if seen_is_high else
                        (BFO_TONES[-1] - BFO_EDGE_MARGIN_HZ) - (low + BFO_LOOK_WIDTH_HZ))
                look = int(max(-BFO_MAX_STEP_HZ, min(BFO_MAX_STEP_HZ, look)))
                if abs(look) >= 100 and self.rounds < BFO_MAX_ROUNDS:
                    self._debug(f"round {self.rounds}: the {'low' if seen_is_high else 'high'} "
                                f"edge beyond the tones, no width measured yet: the middle "
                                f"moved {look:+d} Hz to bring it into view")
                    self._step(look)
                    return
        elif low is not None and high is not None:
            # both seen: kept too, for a later round that sees only one
            k = self._slope()
            self._edges["low"] = low - k * (self.cal - self.start_cal)
            self._edges["high"] = high - k * (self.cal - self.start_cal)
        if (low is None) != (high is None) and self.width is None:
            # FIX (2026-12-29): ONE EDGE, NO WIDTH YET: the other edge estimated from
            # a typical width -- but never inside the tones the passband was seen
            # to reach. At the station round 2 had its high edge at 2800 Hz and the
            # low beyond the lowest tone kept (300 Hz, the 200 Hz one left out for
            # the carrier): from 2500 Hz that is centred, but 0037 then stepped
            # 400 Hz the wrong way to bring the low edge into view.
            if low is None:
                width = max(BFO_TYPICAL_WIDTH_HZ, high - points[0][0])
                low = high - width
            else:
                width = max(BFO_TYPICAL_WIDTH_HZ, points[-1][0] - low)
                high = low + width
            estimated = True
            self._debug(f"round {self.rounds}: one edge beyond the tones; from a typical "
                        f"{BFO_TYPICAL_WIDTH_HZ} Hz width (at least what was seen), "
                        f"{low:.0f}-{high:.0f} Hz")
        if (low is None) != (high is None) and self.width is not None:
            # FIX (2026-12-27): ONE EDGE BEYOND THE TONES, THE WIDTH ALREADY
            # MEASURED: the other edge places the middle. At the station the
            # last round had its low edge exactly 6 dB down at 200 Hz, and the
            # calibration gave up on a BFO already within 10 Hz.
            low = high - self.width if low is None else low
            high = low + self.width if high is None else high
            self._debug(f"round {self.rounds}: one edge beyond the tones; from the "
                        f"{self.width:.0f} Hz width measured before, {low:.0f}-{high:.0f} Hz")
        if low is None or high is None:
            # One edge beyond the tones: move toward it, then look again.
            # FIX (2026-12-27): BY AS MUCH AS KEEPS THE OTHER EDGE IN VIEW --
            # the edge seen is brought BFO_EDGE_MARGIN_HZ inside the tones. A
            # fixed 600 Hz step pushed a 2.7 kHz filter's seen edge out, and it
            # bounced between the two ends until the rounds ran out.
            # (FIX 2026-12-29: no longer reached -- one edge is now always completed
            # above, from the width measured or a typical one)
            if low is None:
                want = (BFO_TONES[-1] - BFO_EDGE_MARGIN_HZ) - high
            else:
                want = (BFO_TONES[0] + BFO_EDGE_MARGIN_HZ) - low
            want = int(max(-BFO_MAX_STEP_HZ, min(BFO_MAX_STEP_HZ, want)))
            if abs(want) < 100:
                self._finish(False, "the passband was wider than the tones can measure "
                                    f"({BFO_TONES[0]}-{BFO_TONES[-1]} Hz): not an SSB filter's shape")
                return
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
            if not estimated and (self.width is None or None not in self.history[-1][1:]):
                self.width = high - low
            error = center - self.target
            self.errors.append(error)
            self.last.update(center_hz=center, width_hz=high - low)
            self._debug(f"round {self.rounds}: passband {low:.0f}-{high:.0f} Hz, middle "
                        f"{center:.0f} Hz ({error:+.0f}), BFO {self.cal}")
            if abs(error) <= BFO_GOOD_HZ and not estimated:
                self._finish(True, None)
                return
            want = -error
            if estimated and abs(error) <= BFO_GOOD_HZ:
                # FIX (2026-12-29): CENTRED ONLY BY THE ESTIMATE, which is a lower
                # bound on the width: checked by bringing the edge seen
                # BFO_EDGE_MARGIN_HZ inside the end of the tones, so the hidden one
                # comes into view and both are measured next round. Already there:
                # wider than the tones, and as centred as can be told.
                hidden_low = self.history[-1][1] is None
                # FIX (2026-12-29): NO CHECK NEEDED when the last tone on the hidden side
                # is already within BFO_EDGE_NEAR_DB of the edge: the edge is just past
                # it, so the width seen is all but the whole. At the station the 200 Hz
                # tone sat exactly on the edge and the check cost two rounds.
                end = points[0][1] if hidden_low else points[-1][1]
                if end - threshold <= BFO_EDGE_NEAR_DB:
                    self._debug(f"round {self.rounds}: the {'lowest' if hidden_low else 'highest'} "
                                f"tone is within {BFO_EDGE_NEAR_DB} dB of the edge: centred")
                    self._finish(True, None)
                    return
                seen = self.history[-1][2] if hidden_low else self.history[-1][1]
                want = ((BFO_TONES[-1] - BFO_EDGE_MARGIN_HZ) - seen if hidden_low
                        else (BFO_TONES[0] + BFO_EDGE_MARGIN_HZ) - seen)
                if abs(want) < 100:
                    self._finish(True, None)
                    return
                self._debug(f"round {self.rounds}: centred by the estimate only; the middle "
                            f"moved {want:+.0f} Hz to bring the other edge into the tones")
        if self.rounds >= BFO_MAX_ROUNDS:
            self._finish(error is not None, None if error is not None else
                         "an edge of the passband stayed beyond the tones")
            return
        self._step(want)

    def _step(self, want):
        """The BFO moved so the passband's middle moves `want` Hz, then the next round."""
        step = max(-BFO_MAX_STEP_HZ, min(BFO_MAX_STEP_HZ, want / self._slope()))
        new = int(round(self.cal + step))
        lo_lim, hi_lim = self.limits
        if not (lo_lim <= new <= hi_lim) or abs(new - self.start_cal) > BFO_MAX_CHANGE_HZ:
            self._finish(False, f"the BFO would go to {new}, outside what is sensible "
                                f"(within {BFO_MAX_CHANGE_HZ} Hz of {self.start_cal}, and "
                                f"{lo_lim}-{hi_lim}, what the firmware accepts)")
            return
        self.io.progress(f"Writing SSB BFO {new} and restarting the radio…")

        def back(ok=True):
            if not ok:
                self._finish(False, "the radio did not take the new BFO")
                return
            self.cal = new
            self._round()
        self.io.write_bfo(new, back)
