#!/usr/bin/python3
"""
RigctlSDR -- drives any rigctl-speaking SDR: SDR++, Gqrx, a rigctld.

Replaces SDRPlusPlusController. One class for every program, told which one
it is talking to by a Profile (sdr_programs.py), and finding out at connect
what the version actually running can do -- see discover().

It POLLS, because rigctl cannot push: every POLL_MS it reads the frequency
and mode, and the signal strength where there is one, and reports what
changed through its callbacks. What it SETS it records at once, so the next
poll does not mistake its own change for one made in the SDR -- the
echo-suppression the SDR++ controller learned the hard way. And, for a
program that applies a change a moment AFTER accepting it (SDRoxide), the
old value read back meanwhile is not taken as the operator turning the SDR
-- see _stale and Profile.settle_seconds.

All conversation goes through RigctlClient, which keeps each command with its
own reply -- see rigctl_client.py for why that needs doing.
"""
import console
import os
import socket
import time

import globalvars as gv
from rigctl_client import RigctlClient, ConnectionLost
from sdr_programs import (FREQUENCY, MODE, FILTER, SIGNAL, VOLUME, SQUELCH, MUTE,
                          NB, NR, NOTCH, AGC, DECODER, RF_GAIN, RIT, SPLIT,
                          BANDWIDTH, CW_PEAK, SCAN_STATE)

POLL_MS = 200

# FIX (2026-11-06): VFO A AND B KEPT WITH THE RIG'S. Where the SDR has two
# VFOs over rigctl -- SDRoxide and Brown: "v"/"V" for which is active, and a
# VFO token before F/f ("F VFOB 14070000") for the other one's frequency,
# accepted even outside Hamlib's VFO mode -- the link keeps both, and which
# is active, as the rig has them. Found at connect: "v" names a VFO and
# "f VFOB" answers. Gqrx and SDR++ answer neither, and keep following the
# rig's receive frequency on their one VFO, as before.
VFO_AB = "vfo_ab"

# FIX (2026-11-08): HOW LONG A VFO SWITCH MAY TAKE TO SHOW. SDRoxide applies
# "V" late -- seen at the station: A to B and quickly back, and its poll still
# read B, with B's frequency, after the app had sent A. Its profile has no
# settle window (settle_seconds 0), so that late reading was taken for the
# operator's choice and pushed back onto the rig. After a switch, "v" and "f"
# are expected to read what was sent for this long, whatever the profile says.
VFO_SETTLE_SECONDS = 3.0

# UBITX_SDR_TRACE=1 in the environment: every command sent, and every change
# the poll reports as made in the SDR, printed -- for finding who moved what.
# FIX (2026-11-30): now one of console's topics -- UBITX_DEBUG=trace, or the
# old UBITX_SDR_TRACE=1.
TRACE = console.on("trace")

# FIX: THE SAMPLED SPAN over rigctl -- Hamlib's SPECTRUM_SPAN level, which
# SDRoxide Brown (#479) maps to its decimation: a width is asked for, the
# nearest the device can carry is applied, and "l SPECTRUM_SPAN" reads back
# what it got. Widths offered are the span read at connect times powers of
# two -- the device rate over each decimation -- within these bounds, and
# trimmed to what the SDR is found to allow (see _take_span).
MIN_SPAN_HZ = 48_000
MAX_SPAN_HZ = 20_000_000
# The SDR applies a new span a moment after accepting it, so the read-back is
# given at least this long to arrive before a different reading is believed --
# whatever the profile's settle_seconds, since a span believed early would be
# taken as the SDR's own limit.
SPAN_SETTLE_SECONDS = 2.0

# The listening aids rigctl can switch: the window's name for each, its
# capability, and Hamlib's function name for `u` / `U`. On or off only --
# rigctl has no way to reach their adjustments, so their pop-ups hold just
# the switch. Found at connect by reading each and sending the state back
# (SDRoxide answers all three; SDR++ none).
SWITCHES = (("nb", NB, "NB"), ("nr", NR, "NR"), ("notch", NOTCH, "ANF"),
            ("cw", CW_PEAK, "APF"))

# FIX: Hamlib names a program accepts a SET of only in CW -- SDRoxide Brown's
# APF (its CW peak filter, PR for #468): it answers `u APF` / `l APF` in any
# mode but refuses `U` / `L` outside CW, since the setting is kept per mode.
# So discovery takes a value it can READ as found, rather than sending it
# back, which in USB would be refused and leave the lamp greyed for the
# session. The window keeps them CW-only -- see CW_ONLY_FUNCTIONS.
CW_ONLY = frozenset({"APF"})
# The window's names for the same functions: greyed outside CW, saying why
# (SDR_Link.dsp_blocked).
CW_ONLY_FUNCTIONS = {"cw": "CW only -- it peaks the CW pitch"}

# The listening aids' ADJUSTMENTS rigctl can reach, as Hamlib levels -- one
# choice knob each. Found at connect like everything else (read, and the
# value sent back), and each can be turned off in the program's entry by its
# "flag" (default on) -- SDRoxide offers them only once its rigctl server
# has the levels (see SDROXIDE_UPGRADE.md).
#
#   AGC: the level IS the switch as well -- 0 is off, anything else on at
#   that speed -- so the AGC lamp and its knob both come from it. Hamlib's
#   RIG_AGC_*: FAST 2, SLOW 3, MEDIUM 5; SUPERFAST (1) reads as Fast, USER
#   and AUTO (4, 6) as Medium.
#   NR: the strength only, a float 0..1 -- Low, Med, High as thirds. The NR
#   switch is still the NR function above.
LEVEL_KNOBS = {
    "agc": {"level": "AGC", "knob": "speed", "caption": "AGC",
            "labels": ("Fast", "Medium", "Slow"), "values": (2, 5, 3),
            "flag": "rigctl_agc", "switch": True},
    "nr": {"level": "NR", "knob": "strength", "caption": "Strength",
           "labels": ("Low", "Med", "High"), "values": (1 / 3, 2 / 3, 1.0),
           "flag": "rigctl_nr_strength", "switch": False},
    # FIX: the CW peak filter's WIDTH -- SDRoxide Brown's APF level, 0.0 its
    # widest bell (200 Hz) to 1.0 its narrowest (20 Hz), linear in Hz. A
    # RANGE knob in whole Hz, not a choice: the width is continuous in
    # SDRoxide too (Mark, 2026-11-05). Its lift is set in SDRoxide's own APF
    # pop-up. The switch is the APF function above.
    "cw": {"level": "APF", "knob": "width", "caption": "Width", "kind": "range",
           "low": 20, "high": 200, "default": 100, "unit": "Hz",
           "to_level": lambda hz: (200 - hz) / 180,
           "from_level": lambda level: 200 - 180 * level,
           "flag": "rigctl_apf", "switch": False, "cap": CW_PEAK},
}
# How each Hamlib AGC value reads, where it is not one of ours.
AGC_READS_AS = {1: 2, 4: 5, 6: 5}


def _nearest(values, read):
    """The index of the value nearest a reading."""
    return min(range(len(values)), key=lambda i: abs(values[i] - read))


def _is_range(knob):
    """FIX: a knob with a span of whole values (APF's width), not a list of choices."""
    return knob.get("kind") == "range"


def _clamp(knob, value):
    """A range knob's value kept to its span."""
    return max(knob["low"], min(knob["high"], int(round(float(value)))))


def _knob_from_read(knob, read):
    """A level as read, as the knob's value: its position for a range knob,
    the nearest choice's index otherwise."""
    if _is_range(knob):
        return _clamp(knob, knob["from_level"](read))
    return _nearest(knob["values"], read)


def _percent(level):
    """FIX: a Hamlib 0..1 level as a whole percentage."""
    return int(round(max(0.0, min(1.0, float(level))) * 100))


def _mode_and_width(reply):
    """
    The mode and filter width from an "m" reply -- WHICHEVER SHAPE IT COMES IN.

    Gqrx and rigctld answer on two lines:

        USB
        2400

    SDRangel answers on one:

        USB 3000

    Read as two lines, SDRangel's becomes a mode called "USB 3000" and no
    width at all -- so the mode never matches anything and the filter is
    never known. The protocol does not say which shape to expect, so both
    are accepted.

    Returns:
        (mode, width) -- either may be None.
    """
    if not reply or not reply.ok or not reply.values:
        return None, None
    values = list(reply.values)
    if len(values) == 1 and " " in values[0].strip():
        values = values[0].split()
    mode = values[0].strip().upper() if values else None
    width = _number(values[1]) if len(values) > 1 else None
    return mode, (int(width) if width else None)

def _vfo_letter(text):
    """FIX (2026-11-06): "a" or "b" from a VFO name -- VFOA, Main, B... -- or None."""
    name = str(text or "").strip().upper()
    if name in ("VFOA", "MAIN", "A"):
        return "a"
    if name in ("VFOB", "SUB", "B"):
        return "b"
    return None


def _split_and_vfo(reply):
    """
    The "s" reply is 0 (off) ar 1 on) and VFO for TX

    sdroxide reports 2 lines


    Returns:
        (status, vfo) -- either may be None.
    """
    if not reply or not reply.ok or not reply.values:
        return None, None
    values = list(reply.values)
    if len(values) == 1 and " " in values[0].strip():
        values = values[0].split()
    # FIX: through _number, and the VFO only if there is a second line. A
    # bare int() raised on "RPRT -11", a decimal or a one-line reply, and in
    # discover() that made the whole connect fail.
    status = _number(values[0])
    vfo = values[1].strip() if len(values) > 1 else None
    return (None if status is None else bool(status)), vfo


def _spectrum_spans(reply):
    """
    FIX (2026-11-10): the spans in a \\dump_caps reply's "Spectrum spans:"
    line, narrowest first -- Hamlib prints them so, each as "%.0f ". None
    when there is no such line (an SDR that does not list them).
    """
    if not reply or not reply.values:
        return None
    for line in reply.values:
        if line.strip().lower().startswith("spectrum spans:"):
            spans = sorted({int(n) for n in (_number(w) for w in line.split(":", 1)[1].split())
                            if n is not None and n > 0})
            return spans or None
    return None


def _offset_hz(reply):
    """
    The RIT offset in a "j" reply, in whole Hz; None if it could not be read.

    FIX: replaces int() of the raw text, which raised on "RPRT -11" or a
    decimal -- and the poll catches only ConnectionLost, so one bad reply
    stopped it for good and nothing followed the SDR any more.
    """
    value = _number(reply.values[0]) if reply and reply.ok and reply.values else None
    # None, NOT 0, for a reply that could not be read: in SDRoxide a zero
    # offset means RIT OFF, so reading junk as 0 would turn RIT off in the
    # rig on one refused or garbled reply. The caller skips this poll.
    return int(value) if value is not None else None


def _number(text):
    """A float from a server's reply, or None."""
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


class RigctlSDR:
    """One rigctl-speaking SDR."""

    def __init__(self, root, profile):
        self.root = root
        self.profile = profile
        self._client = RigctlClient()
        self._poll_id = None

        self.capabilities = frozenset()
        self.frequency = None
        self.mode = None
        self.filter_width = None

        # FIX: False and 0, not None. rit_offset is subtracted from and added
        # to frequencies in set_frequency and the poll, so None raised
        # TypeError on every tune for any SDR without RIT (Gqrx, SDR++,
        # rigctld) -- and for SDRoxide too, if its "j" did not answer.
        self.rit = False             # Current setting for RIT. False is off, True is on
        self.rit_offset = 0          # 0 no Rit offset seen, otherwise +/- total RIT offset
        self.split = None            # True if available
        self.split_vfo = None        # Either VFOA or VFOB for TX Frequency
        self.active_vfo = None       # FIX (2026-11-06): "a" or "b", with VFO_AB
        self.other_vfo_hz = None     # the inactive VFO's frequency, as sent
        self.signal = None           # dBFS, where the SDR reports it
        self.volume = None           # its own audio level, in its own units
        self.muted = None            # its own mute, where it has one
        self.squelch = None          # its squelch threshold, in its own units
        self.dsp_on = {}             # {"nb": True, ...} -- the switches it has
        self.dsp_settings = {}       # {"agc": {"speed": 1}} -- the knobs, as indexes
        # FIX: functions settable only in CW, and why -- SDR_Link.dsp_blocked.
        self.cw_only = CW_ONLY_FUNCTIONS
        self._levels_found = set()   # the LEVEL_KNOBS functions it answered
        # FIX: the front-end gain, from Hamlib's RF level (0..1), as a whole
        # percentage of the SDR's own gain range -- rigctl says nothing of dB.
        self.rf_gain = None
        self.rf_gain_auto = False    # rigctl cannot tell; the SDR's AGC is its own
        self.rf_gain_unit = "%"
        # FIX (2026-11-29): an SDR's coarse gain steps -- see _learn_rf_step.
        self._rf_ask = self._rf_states = None
        self._rf_seen = set()        # FIX (2026-11-30): raw levels read -- see _rf_denominator
        self._rf_off = 0.0           # FIX (2026-11-30): the farthest a request was rounded

        # Called with the new value when it changes in the SDR itself.
        self.on_frequency = None
        self.on_mode = None
        self.on_filter = None
        # FIX: the RIT offset changed in the SDR itself ("j"), in Hz; 0 is
        # RIT off. Replaces the five model_* hooks: the transport reports what
        # the SDR did and is told what to set, and never reads the model.
        self.on_rit = None
        self.on_bandwidth = None     # FIX: the span changed in the SDR itself
        # FIX: the sampled span, in Hz, where the SDR has one (SPECTRUM_SPAN);
        # the narrowest and widest it was found to allow; and the width last
        # asked for, until its read-back settles.
        self.bandwidth = None
        self._span_min = self._span_max = None
        self._span_list = None          # FIX (2026-11-10): see discover
        self._span_asked = None
        self.on_split = None
        self.on_vfo = None           # FIX (2026-11-06): "a"/"b" chosen in the SDR
        self.on_swap = None          # FIX (2026-11-08): A and B exchanged in the SDR
        self.on_signal = None
        self.on_volume = None        # the level changed in the SDR itself
        self.on_mute = None          # its mute changed in the SDR itself
        self.on_squelch = None       # its squelch changed in the SDR itself
        self.on_disconnect = None
        self.on_dsp = None           # a switch changed in the SDR itself
        self.on_decoded = None       # decoded CW text, as it arrives
        self.on_rf_gain = None       # FIX: the RF gain changed in the SDR itself
        # FIX (2026-12-15): the SDR's own scanner started (True) or stopped
        # (False) -- see SCAN_STATE. `scanning` is its state as last read.
        self.on_scanning = None
        self.scanning = False
        self._decoder_socket = None  # listening for it, while DEC is on


        # What was just set, while the SDR may still report the old value:
        # {"frequency": (value, until)} -- see Profile.settle_seconds.
        self._settling = {}
        # A mode hop under way -- (mode, width, until) -- see _send_mode.
        self._hop = None

    @property
    def is_connected(self):
        return self._client.connected

    def default_filter_width(self, sdr_mode):
        """The configured default width for a mode: CW's, or SSB's for the rest."""
        try:
            if "CW" in str(sdr_mode).upper():
                return int(gv.config.get_sdr_cw_filter_default_hz())
            return int(gv.config.get_sdr_ssb_filter_default_hz())
        except Exception:
            return 500 if "CW" in str(sdr_mode).upper() else 2600

    # ------------------------------------------------------------------
    # Connecting, and finding out what it can do
    # ------------------------------------------------------------------
    def connect(self, host, port):
        """
        Connects, and finds out what this SDR can do.

        Returns False if it could not connect, or if what answered cannot
        report a frequency -- which is not a rigctl server this can use.
        """
        self.disconnect()
        if not self._client.connect(host, port):
            return False
        try:
            if not self.discover():
                self._client.close()
                return False
        except ConnectionLost:
            return False
        self._poll_id = self.root.after(POLL_MS, self._poll)
        return True

    def discover(self):
        """
        Finds out what this SDR can do. READS ONLY -- nothing here changes
        its setting, except where a value it just reported is sent straight
        back, which changes nothing.

        Returns False if it cannot even report a frequency.
        """
        client, known_missing = self._client, self.profile.known_missing
        # What the profile knows the program has, taken on trust.
        caps = set(self.profile.known_present)

        reply = client.query("f")
        if not (reply.ok and reply.values and _number(reply.values[0]) is not None):
            return False
        # The SDR's own frequency -- under RIT, the base. No offset to take
        # away: "f" never includes it (SDRoxide's "j" is reported apart).
        self.frequency = int(_number(reply.values[0]))
        caps.add(FREQUENCY)

        mode, width = _mode_and_width(client.query("m", lines=2))
        if mode:
            self.mode = mode
            caps.add(MODE)
            self.filter_width = width
            # FILTER: send back the mode and width it just reported. Nothing
            # changes, and it shows whether a width is accepted -- which in
            # some SDR++ versions it is not, through a parsing bug. Only where
            # the profile does not already know, and only with a real width
            # to send back.
            if (self.filter_width and FILTER not in known_missing
                    and FILTER not in caps):
                if client.command(f"M {self.mode} {self.filter_width}").ok:
                    caps.add(FILTER)

        # What it can read and set, if it says -- Gqrx and rigctld do.
        readable = writable = None
        if self.profile.self_describing:
            reply = client.query("l ?")
            if reply.ok and reply.values:
                readable = set(reply.values[0].upper().split())
            reply = client.query("L ?")
            if reply.ok and reply.values:
                writable = set(reply.values[0].upper().split())

        for cap, level in ((SIGNAL, "STRENGTH"), (VOLUME, "AF"), (SQUELCH, "SQL")):
            if cap in known_missing:
                continue
            # Read it -- from the list if there is one, else by trying.
            current = None
            if readable is None or level in readable:
                reply = client.query(f"l {level}")
                current = _number(reply.values[0]) if reply.ok and reply.values else None
            if current is None:
                continue
            if cap == SIGNAL:
                caps.add(SIGNAL)
                self.signal = current
                continue
            # Set it -- from the list, else by sending back what it reported.
            if writable is not None:
                settable = level in writable
            else:
                settable = client.command(f"L {level} {current}").ok
            if settable:
                caps.add(cap)
                if cap == VOLUME:
                    self.volume = current
                elif cap == SQUELCH:
                    self.squelch = current

        if MUTE not in known_missing:
            reply = client.query("u MUTE")
            state = reply.values[0].strip() if reply.ok and reply.values else None
            if state in ("0", "1") and client.command(f"U MUTE {state}").ok:
                caps.add(MUTE)
                self.muted = state == "1"

        # The listening aids' switches -- each read, and its state sent back.
        self.dsp_on = {}
        for function, cap, name in SWITCHES:
            if cap in known_missing:
                continue
            reply = client.query(f"u {name}")
            state = reply.values[0].strip() if reply.ok and reply.values else None
            # FIX: a CW-only function is found by reading it -- see CW_ONLY.
            if state in ("0", "1") and (name in CW_ONLY
                                        or client.command(f"U {name} {state}").ok):
                caps.add(cap)
                self.dsp_on[function] = state == "1"

        # The adjustments reachable as levels -- each read, and sent back.
        self.dsp_settings, self._levels_found = {}, set()
        for function, knob in LEVEL_KNOBS.items():
            if not getattr(self.profile, knob["flag"], True):
                continue
            if knob["switch"] and AGC in known_missing:
                continue
            if knob.get("cap") in known_missing:
                continue
            reply = client.query(f"l {knob['level']}")
            read = _number(reply.values[0]) if reply.ok and reply.values else None
            if read is None:
                continue
            # FIX: a CW-only level is found by reading it -- see CW_ONLY.
            if (knob["level"] not in CW_ONLY and not
                    client.command(f"L {knob['level']} {reply.values[0].strip()}").ok):
                continue
            self._levels_found.add(function)
            self._take_level(function, read)
            if knob["switch"]:
                caps.add(AGC)

        # Discover RIT
        if "rit" not in known_missing:
            reply = client.query("j")
            offset = _number(reply.values[0]) if reply.ok and reply.values else None
            if offset is not None:
                # FIX: the number _number read, not int() of the raw text
                # again -- that raised on a decimal reply ("120.000000").
                # Recorded, not reported: on connecting the rig leads, and
                # SDR_Link.follow() sends the SDR the rig's offset.
                self.rit_offset = int(offset)
                self.rit = self.rit_offset != 0
                caps.add(RIT)

        # FIX: the sampled span -- SPECTRUM_SPAN (Hamlib's spectrum-scope
        # level; SDRoxide Brown's decimation). Read only; a program without
        # it answers RPRT -11, and the Bandwidth slider stays greyed.
        if "bandwidth" not in known_missing:
            reply = client.query("l SPECTRUM_SPAN")
            span = _number(reply.values[0]) if reply.ok and reply.values else None
            if span is not None and span > 0:
                self.bandwidth = int(span)
                caps.add(BANDWIDTH)
                # FIX (2026-11-10): THE SPANS THE SDR CAN GIVE, where it lists
                # them -- Hamlib's "Spectrum spans:" line in \dump_caps
                # (SDRoxide Brown, brown-spectrum-spans). Then the slider
                # offers exactly those, and the guesses below (MAX_SPAN_HZ,
                # trimming on a refused width) are not needed. Asked in the
                # extended form, which ends with RPRT, so an SDR without the
                # line costs no wait.
                self._span_list = _spectrum_spans(client.query("+\\dump_caps", lines=20))
                # FIX (2026-11-10): SAID, once -- a query is not a command, so
                # the trace never showed it (Mark could not see it was asked).
                if self._span_list:
                    console.debug("sdr", "[sdr] spans from \\dump_caps: "
                          # FIX (2026-11-29): s / 1000, not s // 1000 -- an
                          # RSP at 2 MS/s offers 62500 Hz, logged as "62 kHz"
                          + ", ".join(f"{s / 1000:g} kHz" if s < 1_000_000
                                      else f"{s / 1e6:g} MHz" for s in self._span_list))
                else:
                    console.debug("sdr", "[sdr] no spans listed in \\dump_caps -- the span slider "
                          "steps by powers of two from the SDR's span")

        # FIX (2026-12-15): WHETHER ITS SCANNER IS RUNNING -- Brown's
        # read-only `u SCANNING` (PR #769): 1 while a MEM or RANGE scan runs,
        # holding on a busy channel included, else 0. READ ONLY, and NOT sent
        # back: `U SCANNING` is refused by design. A program without it
        # answers RPRT -11, and nothing changes. Not listed in `u ?`, so it is
        # asked by name.
        self.scanning = False
        if SCAN_STATE not in known_missing:
            reply = client.query("u SCANNING")
            state = reply.values[0].strip() if reply.ok and reply.values else None
            if state in ("0", "1"):
                caps.add(SCAN_STATE)
                self.scanning = state == "1"

        # FIX (2026-11-06): discover VFO A/B -- see VFO_AB.
        self.active_vfo = None
        reply = client.query("v")
        named = _vfo_letter(reply.values[0]) if reply.ok and reply.values else None
        if named is not None:
            other = client.query("f VFOB")
            if other.ok and other.values and _number(other.values[0]) is not None:
                self.active_vfo = named
                caps.add(VFO_AB)

        # Discover SPLIT
        if "split" not in known_missing:
            split_status, split_vfo = _split_and_vfo(self._client.query("s", lines=2))
            if split_status is not None:
                self.split = split_status
                self.split_vfo = split_vfo
                caps.add(SPLIT)

        # FIX: RF gain -- Hamlib's RF level, read and sent back like the rest.
        # SDRoxide's Gain slider, once its rigctl has the level (see
        # SDROXIDE_UPGRADE.md); a program without it just doesn't answer.
        # Unless turned off in the entry (rigctl_rf_gain), or the program
        # lists its levels and RF is not among them.
        self.rf_gain = None
        # FIX (2026-11-30): and if the program SHOULD have it but does not answer
        # yet, asked again every RF_RETRY_SECONDS -- see _try_rf_gain.
        self._rf_may_come = bool(self.profile.rigctl_rf_gain and RF_GAIN not in known_missing
                                 and (readable is None or "RF" in readable))
        self._rf_next_try = time.monotonic() + self.RF_RETRY_SECONDS
        if self._rf_may_come and self._try_rf_gain():
            caps.add(RF_GAIN)

        # A CW decoder whose text comes over UDP -- SDRoxide's "Decoded CW over
        # UDP", once released. Nothing to ask the program: its output is
        # switched on in its own settings, and the entry names the port.
        if self.profile.decoder_udp_port:
            caps.add(DECODER)

        self.capabilities = frozenset(caps)
        return True

    def _take_level(self, function, read):
        """
        Records a level as read: its knob, and for AGC its switch. True if
        either changed.
        """
        knob = LEVEL_KNOBS[function]
        before = (self.dsp_on.get(function), dict(self.dsp_settings.get(function, {})))
        if knob["switch"]:
            value = int(round(read))
            on = value != 0
            if on:
                value = AGC_READS_AS.get(value, value)
                self.dsp_settings.setdefault(function, {})[knob["knob"]] = \
                    _nearest(knob["values"], value)
            else:
                # Off: the knob keeps the speed it comes back on at.
                self.dsp_settings.setdefault(function, {}).setdefault(knob["knob"], 1)
            self.dsp_on[function] = on
        else:
            self.dsp_settings.setdefault(function, {})[knob["knob"]] = \
                _knob_from_read(knob, read)
        return before != (self.dsp_on.get(function), self.dsp_settings.get(function, {}))

    def _level_value(self, function, index=None):
        """The Hamlib value for a knob position -- the one held, by default."""
        knob = LEVEL_KNOBS[function]
        if index is None:
            index = self.dsp_settings.get(function, {}).get(knob["knob"],
                                                            knob.get("default", 1))
        if _is_range(knob):
            return f"{knob['to_level'](_clamp(knob, index)):.6f}"
        value = knob["values"][max(0, min(len(knob["values"]) - 1, int(index)))]
        return value if knob["switch"] else f"{value:.6f}"

    def disconnect(self):
        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        self._client.close()
        self._close_decoder_socket()
        self.capabilities = frozenset()
        # FIX: RIT forgotten with the connection, so the next SDR -- which
        # may have no RIT at all -- does not inherit an offset.
        self.rit, self.rit_offset = False, 0
        self.bandwidth = None
        self._span_min = self._span_max = self._span_asked = None
        self._rf_ask = self._rf_states = None    # FIX (2026-11-29)
        self._rf_seen = set()                     # FIX (2026-11-30)
        self._rf_off = 0.0
        self.dsp_on = {}
        self.dsp_settings, self._levels_found = {}, set()
        self._hop = None

    def start(self):
        """Starts the SDR's receiver, if the program has a way to."""
        return self._command(self.profile.start) if self.profile.start else True

    def stop(self):
        """Stops the SDR's receiver, if the program has a way to."""
        return self._command(self.profile.stop) if self.profile.stop else True

    # ------------------------------------------------------------------
    # Setting -- each records what it set, so the poll does not echo it
    # ------------------------------------------------------------------
    def set_frequency(self, hz, band=None):
        # FIX: `band` accepted and not used. SDR_Link asks to FRAME a band
        # wherever the transport has a sampled span; over rigctl only the
        # frequency can be set, not where the span sits -- the SDR places
        # that itself. Without the parameter, framing raised TypeError.
        # FIX (2026-11-08): THE VFO NAMED, where the SDR has two. SDRoxide
        # takes a bare "F" for the VFO its last published state calls active
        # -- and straight after "V" that is still the OLD one, because the
        # switch is applied later. So "V VFOB" then "F <B's frequency>" put
        # B's frequency on A; switching back showed it on A, and once the hold
        # was over it was pushed onto the rig's VFO A (Mark). Named, it lands
        # on the VFO meant whatever SDRoxide has caught up with.
        target = (f"F VFO{self.active_vfo.upper()} {int(hz)}"
                  if VFO_AB in self.capabilities and self.active_vfo else f"F {int(hz)}")
        if self._command(target):
            self.frequency = int(hz)
            # FIX (2026-11-08): just after a VFO switch the poll holds anyway
            # -- see set_vfo.
            if time.monotonic() < getattr(self, "_vfo_switch_until", 0):
                return True
            # FIX: what was SENT is what the SDR reads back. "f" is SDRoxide's
            # VFO -- the RIT base -- not base minus offset, so recording the
            # difference meant every read-back looked stale and a tune made
            # in the SDR was ignored for the whole settle window.
            self._set("frequency", self.frequency)
            return True
        return False

    def set_vfo(self, which):
        """
        FIX (2026-11-06): makes VFO `which` ("a" or "b") the SDR's active one.
        Its frequency then becomes what "f" reads -- recorded as expected, so
        the poll does not take the switch for a QSY.
        """
        if VFO_AB not in self.capabilities:
            return False
        if self._command(f"V VFO{which.upper()}"):
            self.active_vfo = which
            # A HOLD, by time alone: until it ends, "v" and "f" are not
            # reported at all. Not ended early by a matching read -- straight
            # after A->B->A, the SDR still reading A is only the SDR not
            # having moved yet, and B was still to come (seen in the test).
            self._vfo_switch_until = time.monotonic() + VFO_SETTLE_SECONDS
            self._vfo_check_after = True
            return True
        self._no_vfo_ab(f"V VFO{which.upper()}")
        return False

    def _no_vfo_ab(self, refused):
        """
        A program that answered "v" and "f VFOB" at connect but refuses to
        switch or set the other VFO has only one VFO in practice (Gqrx can
        name VFOA without having a B). VFO_AB is dropped, so it follows the
        rig's receive frequency on its one VFO, as before.
        """
        if VFO_AB in self.capabilities:
            self.capabilities = self.capabilities - {VFO_AB}   # a frozenset
            console.warn(f"[sdr] {refused!r} refused -- following the rig on one VFO")

    def set_vfo_frequency(self, which, hz):
        """FIX (2026-11-06): sets the frequency of VFO `which` without selecting it."""
        if VFO_AB not in self.capabilities:
            return False
        if self._command(f"F VFO{which.upper()} {int(hz)}"):
            self.other_vfo_hz = int(hz)
            return True
        self._no_vfo_ab(f"F VFO{which.upper()}")
        return False

    def bandwidth_choices(self):
        """
        The spans offered, narrowest first: the span read at connect times
        each power of two -- the device rate over each decimation -- within
        MIN_SPAN_HZ..MAX_SPAN_HZ and what the SDR has been found to allow.
        """
        if BANDWIDTH not in self.capabilities or not self._span_base:
            return []
        if getattr(self, "_span_list", None):          # FIX (2026-11-10)
            return list(self._span_list)
        low = max(MIN_SPAN_HZ, self._span_min or 0)
        high = min(MAX_SPAN_HZ, self._span_max or MAX_SPAN_HZ)
        widths = set()
        for k in range(-12, 13):
            w = self._span_base * 2 ** k if k >= 0 else self._span_base // 2 ** -k
            if low <= w <= high:
                widths.add(int(w))
        return sorted(widths)

    @property
    def _span_base(self):
        """The span the powers of two are taken from."""
        return self.bandwidth

    def set_bandwidth(self, hz):
        """
        Asks for a sampled span (SPECTRUM_SPAN). The SDR applies the nearest
        it can and the poll reads back what it got (_take_span).
        """
        if BANDWIDTH not in self.capabilities:
            return False
        hz = int(hz)
        # FIX: not sent again for the width already set or already on its
        # way -- the slider settles on the same step more than once as it is
        # dragged, and each repeat also re-sent the frequency (SDR_Link
        # re-places the view only after a width that was sent). False here
        # means "nothing sent", not a failure.
        if hz == self._span_asked or (self._span_asked is None and hz == self.bandwidth):
            return False
        if not self._command(f"L SPECTRUM_SPAN {hz}"):
            return False
        self._span_asked = hz
        self._settling["bandwidth"] = (
            hz, time.monotonic() + max(SPAN_SETTLE_SECONDS,
                                       self.profile.settle_seconds))
        return True

    def _new_rate_check(self, span):
        """
        FIX (2026-11-29): A SPAN NOT AMONG THE CHOICES means the SDR's sample
        rate changed while connected (Mark: Brown's RSPdx moved from 2 to
        6 MS/s, and the slider kept the 2 MS/s widths until a restart). The
        spans are read again from \\dump_caps, and the widest and narrowest
        learned for the old rate are forgotten. Not while a width asked for
        is still on its way -- the SDR's answer to it is _take_span's to judge.
        """
        if self._span_asked is not None:
            return
        # FIX (2026-12-01): A RATE CHANGE BY A FACTOR OF TWO kept the old list
        # (Mark: the Airspy Mini went from 6 to 3 MS/s in Brown and nothing
        # was printed). The new full span, 3 MHz, was already among the 6 MS/s
        # widths, so the not-among-the-choices check let it pass. When the SDR lists its
        # spans, any span change the app did not ask for reads \dump_caps
        # again, and a different list is a new rate. A decimation changed in
        # the SDR gives the same list, and nothing is said.
        if self._span_list and span != self.bandwidth:
            spans = _spectrum_spans(self._client.query("+\\dump_caps", lines=20))
            if spans and spans == self._span_list:
                return
            if spans:
                self._span_min = self._span_max = None
                self._span_list = spans
                self._say_new_rate()
                return
        choices = self.bandwidth_choices()
        if not choices or span in choices:
            return
        self._span_min = self._span_max = None
        self._span_list = _spectrum_spans(self._client.query("+\\dump_caps", lines=20))
        self._say_new_rate()

    def _say_new_rate(self):
        if self._span_list:
            console.debug("sdr", "[sdr] the SDR's rate changed; spans from \\dump_caps: "
                  + ", ".join(f"{s / 1000:g} kHz" if s < 1_000_000
                              else f"{s / 1e6:g} MHz" for s in self._span_list))
        else:
            console.debug("sdr", "[sdr] the SDR's rate changed; the span slider steps by "
                  "powers of two from its new span")

    def _take_span(self, span):
        """
        A span read in the poll and believed. If it is not what was asked
        for, the SDR could not go there: it is narrower than a wider request
        (its widest) or wider than a narrower one (its narrowest), and the
        choices are trimmed to match.
        """
        asked, self._span_asked = self._span_asked, None
        if asked is not None and span != asked:
            if span < asked:
                self._span_max = span
            else:
                self._span_min = span
        if span != self.bandwidth:
            self.bandwidth = span
            self._call(self.on_bandwidth, span)

    def set_rit(self, hz):
        """
        Sets the SDR's RIT offset, in Hz -- 0 is RIT off. SDRoxide's "J".

        Recorded like any other setting, so the poll does not report it back
        as a change made in the SDR.
        """
        if RIT not in self.capabilities:
            return False
        if self._command(f"J {int(hz)}"):
            self.rit_offset = int(hz)
            self.rit = self.rit_offset != 0
            self._set("rit", self.rit_offset)
            return True
        return False

    def set_split(self, on):
        """
        FIX (2026-11-10): split on or off in the SDR -- "S 1 VFOx", transmit on
        the VFO not receiving. Recorded like any setting, so the poll does not
        report it back as a change made in the SDR.
        """
        if SPLIT not in self.capabilities:
            return False
        tx = "VFOA" if self.active_vfo == "b" else "VFOB"
        if self._command(f"S {1 if on else 0} {tx}"):
            self.split, self.split_vfo = bool(on), tx
            self._set("split", bool(on))
            return True
        return False

    def set_mode(self, sdr_mode, width=0):
        """
        Sets the mode, with a filter width where the SDR accepts one.

        The mode and width are recorded only when the SDR says it took them.
        The controller this replaces recorded them before sending, so a
        refused mode was remembered as set and never tried again.
        """
        sdr_mode = str(sdr_mode).upper()
        width = int(width or self.filter_width or self.default_filter_width(sdr_mode))
        if FILTER in self.capabilities:
            ok = self._send_mode(sdr_mode, width)
        else:
            # No width, where one is refused. Width 0 is rigctl's "leave it
            # as it is"; a server that refuses that too gets the mode alone.
            ok = self._command(f"M {sdr_mode} 0") or self._command(f"M {sdr_mode}")
        if ok:
            self.mode = sdr_mode
            self._set("mode", sdr_mode)
            self._notch_off_in_cw(sdr_mode)
            if FILTER in self.capabilities:
                self.filter_width = width
                self._set("width", width)
            return True
        return False

    def set_filter_width(self, width):
        if FILTER not in self.capabilities or not self.mode:
            return False
        if self._send_mode(self.mode, int(width)):
            self.filter_width = int(width)
            self._set("width", self.filter_width)
            return True
        return False

    def set_level(self, level, value):
        """
        Sets a level -- "AF", "SQL" -- the SDR says it can set. The audio
        level is recorded on success, so the poll does not report it back.
        """
        if self._command(f"L {level} {value}"):
            if level == "AF":
                self.volume = float(value)
                self._set("volume", self.volume)
            elif level == "SQL":
                self.squelch = float(value)
                self._set("squelch", self.squelch)
            return True
        return False

    def get_level(self, level):
        """Reads a level, or None."""
        try:
            reply = self._client.query(f"l {level}")
        except ConnectionLost:
            self._lost()
            return None
        return _number(reply.values[0]) if reply.ok and reply.values else None

    # ------------------------------------------------------------------
    # FIX: RF gain, as a percentage of the SDR's range -- Hamlib's RF level
    # ------------------------------------------------------------------
    def rf_gain_range(self):
        return (0.0, 100.0)

    def rf_gain_steps(self):
        # Every 2 %: about as many knob clicks end to end as an RTL dongle's
        # 29 steps over SDRangel. Any whole percentage can still be set.
        # FIX (2026-11-29): or the SDR's own steps, once learned -- see
        # _learn_rf_step.
        states = getattr(self, "_rf_states", None)
        if not states:
            return [float(pct) for pct in range(0, 101, 2)]
        return sorted({float(round(k * 100 / states)) for k in range(states + 1)})

    # FIX (2026-11-30): AN SDR WHOSE GAIN COMES IN COARSE STEPS. Brown and
    # SDRoxide round the RF level to the stage's own steps -- an SDRplay RSP's
    # LNA states, a sixth to a nineteenth of the range apart -- so a 2 % click
    # was often rounded straight back and did nothing (Mark's RSPdx on 20 m:
    # "sometimes two clicks"). Now a request that comes back unmoved is sent again
    # twice as far, until the SDR moves; and the size of the step it moves
    # by is learned, so later clicks go one real step at a time.
    RF_RETRIES = 6
    # A rounded-back answer is only possible within half a step: the
    # coarsest ladder is an RSP1's on HF, a third of the range a step. A
    # bigger move that reads back unmoved is the SDR still applying it, not
    # rounding -- not asked again.
    RF_ROUNDING_REACH = 20

    # FIX (2026-11-30): THE STEPS FROM THE LEVELS THEMSELVES. Mark's Airspy
    # Mini in Brown has 21 gain steps; a 2 % click is under half of one, and
    # asking again twice as far waits out the settle window each time -- he
    # clicked faster than that, so it took two clicks a step and the step was
    # never learned. But Brown's raw levels are whole steps of the range:
    # 0.619048 is 13/21, 0.285714 is 6/21. Once the SDR is seen to round a
    # request, the smallest whole number of steps that fits every level read
    # is its count. Two different levels at least -- one alone (2/7 of the
    # way) cannot tell 7 steps from 21 -- and a count of 40 or under; finer
    # than that, 2 % clicks already cross a step.
    RF_MOST_STATES = 40

    #
    # FIX (2026-11-30): BUT THE LEVELS SEEN MAY ALL BE EVEN STEPS. An RSPdx
    # has 19 LNA states, levels in 18ths; 4/18 and 16/18 (both read from
    # Brown) fit 9ths too, and 9 steps would skip every other LNA state. Any
    # count is also fitted by its multiples, so it is taken only once a
    # request is seen rounded further than twice as many steps could round
    # it -- more than a quarter of one of its steps.
    def _rf_denominator(self):
        seen = [v for v in getattr(self, "_rf_seen", ()) if 1e-6 < v < 1 - 1e-6]
        if len(seen) < 2:
            return None
        for n in range(2, self.RF_MOST_STATES + 1):
            if all(abs(v * n - round(v * n)) < 3e-5 for v in seen):
                return n if getattr(self, "_rf_off", 0.0) > 1 / (4 * n) + 1e-4 else None
        return None

    def _learn_rf_step(self, read, raw=None):
        """
        A believed RF read-back, against what was last asked for. True if it
        was rounded straight back and asked for again -- then it is not
        reported, and the knob stays where the operator put it.
        """
        if raw is not None:
            if not hasattr(self, "_rf_seen"):
                self._rf_seen = set()
            self._rf_seen.add(round(raw, 6))
        ask = getattr(self, "_rf_ask", None)
        if ask is None:
            return False
        before, sent, tries = ask
        if read == sent:
            self._rf_ask = None
            return False
        # FIX (2026-11-30): rounded -- the count of steps from the levels, and
        # a request rounded straight back goes one whole step at once.
        if abs(read - sent) <= self.RF_ROUNDING_REACH:
            if raw is not None:
                self._rf_off = max(getattr(self, "_rf_off", 0.0), abs(sent / 100 - raw))
            states = self._rf_denominator()
            if states:
                self._rf_states = states
                if read == before and sent != before and raw is not None:
                    k = round(raw * states) + (1 if sent > before else -1)
                    pct = round(k * 100 / states)
                    if 0 <= k <= states and self._command(f"L RF {k / states:.6f}"):
                        self._rf_ask = (before, pct, tries + 1)
                        self.rf_gain = pct
                        self._set("rf_gain", pct)
                        return True
                self._rf_ask = None
                return False
        if (read == before and sent != before and tries < self.RF_RETRIES
                and abs(sent - before) <= self.RF_ROUNDING_REACH):
            further = int(max(0, min(100, before + 2 * (sent - before))))
            if further != sent and self._command(f"L RF {further / 100:.2f}"):
                self._rf_ask = (before, further, tries + 1)
                self.rf_gain = further
                self._set("rf_gain", further)
                return True
        if read != before and tries > 0:
            # It moved only once asked further: one of its steps. The levels
            # are whole steps of the range, so the step names how many --
            # from the raw 0..1 levels, as whole percentages blur it.
            last = getattr(self, "_rf_raw", None)
            moved = abs(raw - last) if raw is not None and last is not None else abs(read - before) / 100
            if moved >= 0.03:
                states = int(round(1 / moved))
                self._rf_states = max(states, getattr(self, "_rf_states", None) or 0)
        self._rf_ask = None
        return False

    def snap_rf_gain(self, pct):
        return float(max(0, min(100, round(float(pct)))))

    def set_rf_gain(self, pct):
        """Sets the RF gain, in percent of the SDR's range."""
        if RF_GAIN not in self.capabilities:
            return False
        pct = int(self.snap_rf_gain(pct))
        before = self.rf_gain
        if self._command(f"L RF {pct / 100:.2f}"):
            self.rf_gain = pct
            self._set("rf_gain", pct)
            # FIX (2026-11-29): remembered, so a rounded-back answer can be
            # told from a move -- see _learn_rf_step.
            self._rf_ask = (before, pct, 0) if before is not None else None
            return True
        return False

    def set_mute(self, muted):
        if self._command(f"U MUTE {1 if muted else 0}"):
            self.muted = bool(muted)
            self._set("mute", self.muted)
            return True
        return False

    # ------------------------------------------------------------------
    # The CW decoder's text, over UDP
    # ------------------------------------------------------------------
    # How many datagrams one poll reads at most, so a flood cannot stall it.
    DECODER_READS_PER_POLL = 20

    def set_decoder(self, on):
        """
        Starts or stops LISTENING for the decoded CW the program sends to
        127.0.0.1:<decoder_udp_port>. Unlike SDRangel's, its decoder is not
        switched from here: it runs whenever the program is in CW, and sends
        once its UDP output is on in its own settings (SDRoxide: Settings >
        Servers > Decoded CW over UDP, to 127.0.0.1 and this port).
        """
        if DECODER not in self.capabilities:
            return False
        if not on:
            self._close_decoder_socket()
            return True
        if self._decoder_socket is not None:
            return True
        port = int(self.profile.decoder_udp_port)
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", port))
            sock.setblocking(False)
        except OSError as err:
            console.warn(f"[sdr] cannot listen for {self.profile.name}'s decoded CW on "
                  f"127.0.0.1:{port} -- {err} (is something else using the port?)")
            return False
        self._decoder_socket = sock
        console.debug("sdr", f"[sdr] listening for {self.profile.name}'s decoded CW on 127.0.0.1:{port}")
        return True

    def _close_decoder_socket(self):
        if self._decoder_socket is not None:
            try:
                self._decoder_socket.close()
            except OSError:
                pass
            self._decoder_socket = None

    def _read_decoder(self):
        """Whatever decoded text has arrived since the last poll, to on_decoded."""
        if self._decoder_socket is None:
            return
        text = []
        for _ in range(self.DECODER_READS_PER_POLL):
            try:
                data = self._decoder_socket.recv(4096)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                self._close_decoder_socket()
                break
            text.append(data.decode("utf-8", errors="replace"))
        if text:
            self._call(self.on_decoded, "".join(text), quiet=True)

    # ------------------------------------------------------------------
    # The listening aids -- switches only
    # ------------------------------------------------------------------
    def set_dsp(self, function, on):
        """Switches NB, NR, the notch or AGC on or off -- where the SDR has it."""
        knob = LEVEL_KNOBS.get(function)
        if knob and knob["switch"] and function in self._levels_found:
            value = self._level_value(function) if on else 0
            if self._command(f"L {knob['level']} {value}"):
                self.dsp_on[function] = bool(on)
                self._set(function, bool(on))
                return True
            return False
        for name_here, cap, name in SWITCHES:
            if name_here == function and cap in self.capabilities:
                if self._command(f"U {name} {1 if on else 0}"):
                    self.dsp_on[function] = bool(on)
                    self._set(function, bool(on))
                    return True
        return False

    # The knobs -- one per function, where the SDR answers its level.
    def dsp_knob_names(self, function):
        """Its one knob where the SDR has the level, else none -- a switch only."""
        return [LEVEL_KNOBS[function]["knob"]] if function in self._levels_found else []

    def _knob(self, function, name):
        knob = LEVEL_KNOBS.get(function)
        return knob if knob and function in self._levels_found and name == knob["knob"] else None

    def dsp_info(self, function, name):
        knob = self._knob(function, name)
        if knob is None:
            return None
        if _is_range(knob):
            return {"caption": knob["caption"], "kind": "range", "low": knob["low"],
                    "high": knob["high"], "labels": None, "short": None,
                    "unit": knob.get("unit", "")}
        return {"caption": knob["caption"], "kind": "choice", "low": 0,
                "high": len(knob["labels"]) - 1, "labels": knob["labels"],
                "short": knob["labels"], "unit": ""}

    def dsp_range(self, function, name):
        knob = self._knob(function, name)
        if knob and _is_range(knob):
            return (knob["low"], knob["high"])
        return (0, len(knob["labels"]) - 1) if knob else (0, 0)

    def dsp_adjustable(self, function, name):
        return self._knob(function, name) is not None

    def dsp_setting_text(self, function, name, value):
        knob = self._knob(function, name)
        if knob is None:
            return str(value)
        if _is_range(knob):
            return f"{_clamp(knob, value)} {knob.get('unit', '')}".strip()
        index = int(round(float(value)))
        return knob["labels"][index] if 0 <= index < len(knob["labels"]) else str(value)

    def set_dsp_setting(self, function, name, value):
        """
        Sets a knob. AGC's speed is sent only while AGC is on -- sending it
        would turn AGC on -- and otherwise kept for when it is.
        """
        knob = self._knob(function, name)
        if knob is None:
            return False
        if _is_range(knob):
            index = _clamp(knob, value)
        else:
            index = max(0, min(len(knob["labels"]) - 1, int(round(float(value)))))
        if knob["switch"] and not self.dsp_on.get(function):
            self.dsp_settings.setdefault(function, {})[name] = index
            return True
        if self._command(f"L {knob['level']} {self._level_value(function, index)}"):
            self.dsp_settings.setdefault(function, {})[name] = index
            self._set(f"{function}.{name}", index)
            return True
        return False

    def _send_mode(self, sdr_mode, width):
        """
        `M <mode> <width>` -- through another mode first where the program
        takes a width only WITH a change of mode.

        FIX (SDRoxide, 2026-09-28): its rigctl server treats an `M` naming
        the mode it already REPORTS as a success that changes nothing --
        deliberately, so WSJT-X re-sending the mode it read does not restart
        a decoder (crates/sdroxide-rigctld/src/proto.rs, set_mode) -- and the
        width goes with it. It takes any width, presets or not, with a change
        of mode. So a new width in the same mode goes by way of another mode.

        TWO STEPS, NOT TWO COMMANDS AT ONCE: the other mode now; the mode
        wanted only once it REPORTS the other one (see _poll). Sent together,
        the second arrived before SDRoxide's state had moved -- still naming
        the mode it reported -- and was dropped as a no-op, leaving it in
        the other mode: the CWL that sometimes ended in LSB. Remove with
        "width_needs_mode_change" once SDRoxide takes a width in the same
        mode.
        """
        if (self.profile.width_needs_mode_change and sdr_mode == self.mode
                and width != self.filter_width):
            hop = self._hop_mode(sdr_mode)
            if hop and self._hop is None:
                if not self._command(f"M {hop} {width}"):
                    return False
                # Until it is back in this mode WITH this width, every mode
                # and width it reports is the hop, or from before it.
                #
                # FIX: and so is every SWITCH it reports. SDRoxide keeps NB,
                # NR, notch and more PER MODE, so the hop loads the other
                # mode's -- the notch lamp flickered, and came back on or off
                # as SDRoxide saved it on the way through. The switches as
                # they were are kept, and sent back once the hop is over.
                self._hop = {"mode": sdr_mode, "width": width, "via": hop,
                             "back": False, "switches": dict(self.dsp_on),
                             "levels": {f: dict(k) for f, k in self.dsp_settings.items()},
                             "squelch": self.squelch if SQUELCH in self.capabilities else None,
                             "until": time.monotonic() + self._hop_window(),
                             "retries": self.HOP_RETRIES}
                return True
            if hop and self._hop is not None:
                # A hop already under way: it goes back to this width instead.
                self._hop["mode"], self._hop["width"] = sdr_mode, width
                return True
        # A real change of mode ends any hop under way -- its way back would
        # undo this.
        self._hop = None
        return self._command(f"M {sdr_mode} {width}")

    def _follow_hop(self, mode, width):
        """
        One poll's worth of a hop: (mode, width, still hopping). While it is
        under way the mode and width read are the hop's -- None, so nothing
        is reported, and nothing reaches the rig.
        """
        hop, now = self._hop, time.monotonic()
        if not hop["back"]:
            # Out: once it reports the other mode -- or has had its time --
            # the mode wanted, with the width. From the other mode that is a
            # change of mode, so the width goes with it.
            if mode == hop["via"] or now > hop["until"]:
                self._command(f"M {hop['mode']} {hop['width']}")
                hop["back"], hop["until"] = True, now + self._hop_window()
            return None, None, True
        if mode == hop["mode"] and width == hop["width"]:
            done = True
        elif now > hop["until"] and hop["retries"] > 0:
            # Not back in time: the mode wanted again, rather than what is
            # read being believed -- believing it sent the other mode to the
            # rig.
            console.warn(f"[sdr] {self.profile.name} not back from a filter change "
                  f"(reads {mode} {width}) -- sending {hop['mode']} {hop['width']} again")
            self._command(f"M {hop['mode']} {hop['width']}")
            hop["until"], hop["retries"] = now + self._hop_window(), hop["retries"] - 1
            return None, None, True
        elif now > hop["until"]:
            console.warn(f"[sdr] {self.profile.name} did not come back from a filter change "
                  f"-- it reads {mode} {width}")
            done = True
        else:
            return None, None, True
        self._hop = None
        # Back: the switches as they were before the hop -- SDRoxide keeps
        # them per mode, so the hop loaded the other mode's.
        # The knobs and squelch too, which it also keeps per mode. Knobs
        # first, so AGC comes back on at its own speed.
        for function, knobs in hop.get("levels", {}).items():
            for name, index in knobs.items():
                if not LEVEL_KNOBS[function]["switch"]:
                    self.set_dsp_setting(function, name, index)
                else:
                    self.dsp_settings.setdefault(function, {})[name] = index
        for function, on in hop["switches"].items():
            self.set_dsp(function, on)
        if hop.get("squelch") is not None:
            self.set_level("SQL", hop["squelch"])
        return mode, width, False

    # How many times a hop that has not come back is sent its mode again
    # before what the SDR reports is believed.
    HOP_RETRIES = 2

    def _hop_window(self):
        return max(self.profile.settle_seconds, 1.0)

    def _hop_mode(self, sdr_mode):
        """Another of the program's modes, of the same kind where there is one -- USB for LSB."""
        modes = [m for m in dict.fromkeys(self.profile.to_sdr.values()) if m != sdr_mode]
        is_cw = sdr_mode.startswith("CW")
        same_kind = [m for m in modes if m.startswith("CW") == is_cw]
        return (same_kind or modes or [None])[0]

    def _notch_off_in_cw(self, sdr_mode):
        """
        FIX: the notch goes off on entering CW, as SDRangel's does -- it
        would take out the one steady tone there is. The window then keeps
        it off (SDR_Link.OFF_IN_CW).
        """
        if str(sdr_mode).upper().startswith("CW") and self.dsp_on.get("notch"):
            if self.set_dsp("notch", False):
                self._call(self.on_dsp, "notch", quiet=True)

    # FIX (2026-11-29): how long a level just set is given to read back --
    # an SDRplay RSP's gain took longer than one poll to apply, and the old
    # value read in between moved the knob back (Mark's RSPdx, in SDRoxide
    # and Brown). A read-back of what was set ends it at once, so an SDR
    # that applies at once (an RTL dongle) feels no different. Whatever the
    # profile's settle time.
    LEVEL_SETTLE_SECONDS = 1.5

    def _set(self, name, value):
        """Records a value just set, for the settle window -- where there is one."""
        settle = self.profile.settle_seconds
        if name in ("rf_gain", "volume", "squelch"):        # FIX (2026-11-29)
            settle = max(settle, self.LEVEL_SETTLE_SECONDS)
        if settle > 0:
            self._settling[name] = (value, time.monotonic() + settle)

    def _stale(self, name, read):
        """
        True if a read-back is the SDR's OLD value, still reported after a
        change it accepted -- within the settle window, and not yet what was
        set. Once it reads what was set, or the window ends, it is believed.
        """
        pending = self._settling.get(name)
        if pending is None:
            return False
        value, until = pending
        if read == value or time.monotonic() > until:
            del self._settling[name]
            return False
        return True

    def _command(self, text):
        try:
            ok = self._client.command(text).ok
            if TRACE:
                console.debug("trace", f"[sdr] -> {text}  {'ok' if ok else 'REFUSED'}")
            return ok
        except ConnectionLost:
            self._lost()
            return False

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    # FIX (2026-11-30): RF GAIN THAT ARRIVES LATE. Mark switched from SDRangel
    # to Brown mid-session: the app connected as soon as Brown's rigctl
    # answered, before Brown had the RTL-SDR running, so "l RF" failed, the
    # knob said "not available with SDRoxide Brown" -- and nothing asked
    # again; a reconnect brought it. Now, while a program that should have it
    # doesn't, it is asked every RF_RETRY_SECONDS, and the knob comes on when
    # it answers.
    RF_RETRY_SECONDS = 5.0

    def _try_rf_gain(self):
        """Reads the RF level and sends it back; True, and taken, if both work."""
        reply = self._client.query("l RF")
        read = _number(reply.values[0]) if reply.ok and reply.values else None
        if read is None or not self._client.command(f"L RF {reply.values[0].strip()}").ok:
            return False
        self.rf_gain = _percent(read)
        self._rf_raw = float(read)                  # FIX (2026-11-29)
        self._rf_seen = {round(float(read), 6)}     # FIX (2026-11-30)
        return True

    def _poll(self):
        """Reads what the SDR is doing, and reports what changed."""
        self._poll_id = None
        if not self.is_connected:
            return
        try:
            # FIX (2026-12-15): WHETHER A SCAN IS RUNNING, BEFORE ANYTHING
            # ELSE -- see SCAN_STATE. A scan starting is reported at once, so
            # the frequency read below is already known as the scan's step. A
            # scan ending is reported at the END of this poll, after the
            # frequency and mode are read, so the link catches up with where
            # the scan stopped, not where it was one poll ago.
            scan_ended = False
            if SCAN_STATE in self.capabilities:
                reply = self._client.query("u SCANNING")
                state = reply.values[0].strip() if reply.ok and reply.values else None
                if state in ("0", "1") and (state == "1") != self.scanning:
                    self.scanning = state == "1"
                    if self.scanning:
                        self._call(self.on_scanning, True)
                    else:
                        scan_ended = True
            # FIX (2026-11-06): WHICH VFO FIRST. A VFO chosen in the SDR changes
            # what "f" reads; reported first, the link knows the new frequency
            # is the other VFO's, not a QSY on this one.
            holding = False
            switched = False
            if VFO_AB in self.capabilities:
                reply = self._client.query("v")
                named = _vfo_letter(reply.values[0]) if reply.ok and reply.values else None
                holding = time.monotonic() < getattr(self, "_vfo_switch_until", 0)
                if holding or named is None:
                    pass                   # a switch still showing -- see set_vfo
                elif getattr(self, "_vfo_check_after", False):
                    # FIX (2026-11-08): the hold over, the SDR should be where
                    # it was sent. If not, the command was lost or applied out
                    # of order: sent again -- the rig leads -- not reported as
                    # the operator's choice, which would toggle the rig.
                    self._vfo_check_after = False
                    if named != self.active_vfo:
                        console.debug("sdr", f"[sdr] the SDR is on VFO {named.upper()}, not "
                              f"{self.active_vfo.upper()} as sent -- sending it again")
                        self.set_vfo(self.active_vfo)
                        holding = True
                elif named != self.active_vfo:
                    self.active_vfo = named
                    # FIX (2026-11-10): A SWITCH IS NOT AN EXCHANGE. Read under
                    # the new VFO's name, the active frequency is the old
                    # other one and the other the old active -- exactly what
                    # the exchange check below looks for -- so every A/B made
                    # in Brown was also reported as A<->B, and the rig
                    # exchanged (Mark, E/A3: A got B's frequency, RIT lost).
                    # The two remembered values change places with the names.
                    if self.other_vfo_hz:
                        self.frequency, self.other_vfo_hz = self.other_vfo_hz, self.frequency
                    switched = True
                    self._call(self.on_vfo, named)
            # FIX (2026-11-08): AN EXCHANGE IN THE SDR. Brown's A<->B swaps
            # the two VFOs' contents, leaving the same one active -- seen
            # alone, the active frequency moving looks like a retune. So the
            # other VFO is read too: both now holding each other's old
            # frequency is an exchange, reported as one.
            if (VFO_AB in self.capabilities and not holding and not switched
                    and self.active_vfo and self.other_vfo_hz):
                other = "b" if self.active_vfo == "a" else "a"
                o_reply = self._client.query(f"f VFO{other.upper()}")
                a_reply = self._client.query(f"f VFO{self.active_vfo.upper()}")
                o_hz = _number(o_reply.values[0]) if o_reply.ok and o_reply.values else None
                a_hz = _number(a_reply.values[0]) if a_reply.ok and a_reply.values else None
                if (o_hz is not None and a_hz is not None and self.frequency
                        and int(a_hz) == int(self.other_vfo_hz) and int(o_hz) == int(self.frequency)
                        and int(a_hz) != int(o_hz)):
                    self.frequency, self.other_vfo_hz = int(a_hz), int(o_hz)
                    self._call(self.on_swap)
            reply = self._client.query("f")
            hz = _number(reply.values[0]) if reply.ok and reply.values else None
            # FIX: _stale FIRST, as for volume and the RF gain. Compared
            # first, reading back what was set never reached _stale, so its
            # window never ended early -- and a change made in the SDR within
            # settle_seconds of anything sent was taken for the old value and
            # ignored until the window ran out. Mode, width, RIT and the DSP
            # switches below had the same order.
            if (hz is not None and not holding
                    and not self._stale("frequency", int(hz))
                    and int(hz) != self.frequency):
                self.frequency = int(hz)
                # FIX: the SDR's own frequency, "f", with no offset. A change
                # of it is a QSY -- a click on the spectrum, its dial -- and a
                # QSY clears RIT (SDR_Link._from_sdr_frequency), so where the
                # operator went is f itself. The offset was subtracted here
                # before, which put the rig two offsets away from the SDR.
                self._call(self.on_frequency, self.frequency)

            mode, width = _mode_and_width(self._client.query("m", lines=2))
            hopping = self._hop is not None
            if hopping:
                mode, width, hopping = self._follow_hop(mode, width)
            if mode and not self._stale("mode", mode) and mode != self.mode:
                self.mode = mode
                self._call(self.on_mode, mode)
                self._notch_off_in_cw(mode)
            if (width and not self._stale("width", width)
                    and width != self.filter_width):
                self.filter_width = width
                self._call(self.on_filter, self.filter_width)
            if scan_ended:
                self._call(self.on_scanning, False)     # FIX (2026-12-15)

            # Its own audio level and mute, so the application's controls
            # follow a change made in the SDR -- as frequency and filter do.
            if VOLUME in self.capabilities and not hopping:
                reply = self._client.query("l AF")
                level = _number(reply.values[0]) if reply.ok and reply.values else None
                # FIX: _stale before the comparison, so reading back what was
                # set ends its settle window (as for the RF gain).
                if (level is not None and not self._stale("volume", level)
                        and level != self.volume):
                    self.volume = level
                    self._call(self.on_volume, level)
            if SQUELCH in self.capabilities and not hopping:
                reply = self._client.query("l SQL")
                level = _number(reply.values[0]) if reply.ok and reply.values else None
                if (level is not None and not self._stale("squelch", level)
                        and level != self.squelch):
                    self.squelch = level
                    self._call(self.on_squelch, level)
            # FIX: the RF gain, so the knob follows SDRoxide's Gain slider.
            # FIX: RIT, reported like the other settings -- what the SDR's
            # "j" says, when it changes in the SDR itself. 0 is RIT off: that
            # is how SDRoxide shows it. What happens next is the link's
            # business: it asks the RIG, and the SDR is told the rig's answer.
            # This replaces a four-state machine that read the model and
            # toggled the rig from inside the poll.
            if RIT in self.capabilities and not hopping:
                offset = _offset_hz(self._client.query("j"))
                if (offset is not None and not self._stale("rit", offset)
                        and offset != self.rit_offset):
                    self.rit_offset = offset
                    self.rit = offset != 0
                    self._call(self.on_rit, offset)

            # FIX: the sampled span, so the slider follows a change made in
            # the SDR and a request learns what it actually got.
            if BANDWIDTH in self.capabilities and not hopping:
                reply = self._client.query("l SPECTRUM_SPAN")
                span = _number(reply.values[0]) if reply.ok and reply.values else None
                if (span is not None and span > 0
                        and not self._stale("bandwidth", int(span))):
                    self._new_rate_check(int(span))
                    self._take_span(int(span))

            # FIX (2026-11-10): SPLIT TURNED ON OR OFF IN THE SDR is reported
            # (Mark, E/B1: Brown's Split was not seen). Brown's "s" answers
            # Split and the TX VFO; the TX VFO is always the other one there.
            if SPLIT in self.capabilities and not hopping and not holding:
                status, tx_vfo = _split_and_vfo(self._client.query("s", lines=2))
                if (status is not None and not self._stale("split", status)
                        and status != self.split):
                    self.split, self.split_vfo = status, tx_vfo
                    self._call(self.on_split, status)


            # FIX (2026-11-30): RF gain not there at connect, asked again.
            if (RF_GAIN not in self.capabilities and getattr(self, "_rf_may_come", False)
                    and not hopping and time.monotonic() >= self._rf_next_try):
                self._rf_next_try = time.monotonic() + self.RF_RETRY_SECONDS
                if self._try_rf_gain():
                    self.capabilities = frozenset(self.capabilities | {RF_GAIN})
                    console.debug("sdr", "[sdr] the SDR's RF gain answers now -- the knob is on")
                    self._call(self.on_rf_gain)
            if RF_GAIN in self.capabilities and not hopping:
                reply = self._client.query("l RF")
                read = _number(reply.values[0]) if reply.ok and reply.values else None
                if read is not None:
                    pct = _percent(read)
                    # _stale first: reading back what was set ends its window.
                    if not self._stale("rf_gain", pct):
                        # FIX (2026-11-29): rounded straight back and asked
                        # again further -- not reported, so the knob stays.
                        if not self._learn_rf_step(pct, float(read)):
                            self._rf_raw = float(read)
                            if pct != self.rf_gain:
                                self.rf_gain = pct
                                self._call(self.on_rf_gain)
            if MUTE in self.capabilities and not hopping:
                reply = self._client.query("u MUTE")
                state = reply.values[0].strip() if reply.ok and reply.values else None
                if (state in ("0", "1") and not self._stale("mute", state == "1")
                        and (state == "1") != self.muted):
                    self.muted = state == "1"
                    self._call(self.on_mute, self.muted)

            # The listening aids' switches, so the lamps follow a change
            # made in the SDR itself -- not during a hop, when they are the
            # other mode's.
            for function, cap, name in SWITCHES:
                if cap not in self.capabilities or hopping:
                    continue
                reply = self._client.query(f"u {name}")
                state = reply.values[0].strip() if reply.ok and reply.values else None
                if state not in ("0", "1"):
                    continue
                on = state == "1"
                if not self._stale(function, on) and on != self.dsp_on.get(function):
                    self.dsp_on[function] = on
                    self._call(self.on_dsp, function)

            # The levels' knobs -- and AGC's switch -- likewise.
            for function in self._levels_found:
                if hopping:
                    break
                knob = LEVEL_KNOBS[function]
                reply = self._client.query(f"l {knob['level']}")
                read = _number(reply.values[0]) if reply.ok and reply.values else None
                if read is None:
                    continue
                if knob["switch"] and self._stale(function, int(round(read)) != 0):
                    continue
                if not knob["switch"] and self._stale(
                        f"{function}.{knob['knob']}", _knob_from_read(knob, read)):
                    continue
                if knob["switch"] and int(round(read)) != 0 and self._stale(
                        f"{function}.{knob['knob']}",
                        _nearest(knob["values"], AGC_READS_AS.get(int(round(read)), int(round(read))))):
                    continue
                if self._take_level(function, read):
                    self._call(self.on_dsp, function)

            self._read_decoder()

            if SIGNAL in self.capabilities:
                reply = self._client.query("l STRENGTH")
                level = _number(reply.values[0]) if reply.ok and reply.values else None
                if level is not None:
                    self.signal = level
                    self._call(self.on_signal, level, quiet=True)
        except ConnectionLost:
            self._lost()
            return
        self._poll_id = self.root.after(POLL_MS, self._poll)

    def _lost(self):
        self.disconnect()
        self._call(self.on_disconnect)

    @staticmethod
    def _call(callback, *args, quiet=False):
        if TRACE and args and not quiet:
            console.debug("trace", f"[sdr] <- changed in the SDR: {args[0]!r}")
        if callable(callback):
            try:
                f = callback(*args)
                if f is not None:
                    return f
            except Exception as err:
                console.warn(f"[sdr] a callback failed: {err}")
        return
