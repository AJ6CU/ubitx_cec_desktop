#!/usr/bin/python3
"""
What this application knows about each SDR program, read from a file.

WHY A FILE. None of this is logic: a program's port, where it is installed,
what it calls its modes, what it cannot do. It is a description of somebody
else's software, it goes stale when that software changes, and adding a
program should not mean editing Python. So it lives in sdr_programs.json,
beside this module, and an operator's own entries live in

    ~/.ubitx_cec_desktop/sdr_programs.json

MERGED SETTING BY SETTING, not file over file. The theme file works the other
way -- the first one found wins completely -- and Theming.md explains what
that costs: a copy made last year hides every block added since. Here, a
user entry for a program the shipped file lists changes just the settings it
names; a user entry for a new program adds it, described in full; and
programs and settings added later still arrive. (Until 2026-09-29 it was
entry by entry, which silently ignored a partial entry -- see load().)

ONE ENTRY PER WAY OF DRIVING A PROGRAM. A program with two interfaces gets
two entries, same install paths, different protocols. (SDRangel had two, REST
and rigctl; the rigctl one was removed -- see RETIRED below.) `protocol`
NAMES the transport that drives it -- it does not describe it. How a protocol works is code, because SDRangel's
REST is not a variation on rigctl: it addresses device sets and channels by
index, needs a discovery step to find the right demodulator, and can push
changes rather than be polled. A file that tried to express that would be a
programming language with no debugger.

A MALFORMED ENTRY IS REFUSED, LOUDLY, AND BY NAME -- the same argument the
theme file makes for raising on a missing key. The rest of the file still
loads: one bad entry of somebody's own should not take the working programs
with it.
"""
import console
import json
import os
import sys

from app_paths import config_path

# What an SDR can be asked to do. The interface greys out what is missing.
FREQUENCY = "frequency"
MODE = "mode"
FILTER = "filter"        # a filter width alongside the mode
SIGNAL = "signal"        # signal strength, for the S-meter and the scanner
VOLUME = "volume"        # its own audio level
SQUELCH = "squelch"
MUTE = "mute"

AGC = "agc"              # the demodulator's AGC, on or off -- a receiver's AGC switch
NR = "nr"                # the demodulator's noise reduction, on or off
NOTCH = "notch"          # an automatic notch (SDRangel WDSP's ANF), on or off
NB = "nb"                # a noise blanker, on or off
CW_PEAK = "cw_peak"      # a CW peaking filter, on or off
# A squelch with a SWITCH of its own and a threshold in percent (SDRangel's
# WDSP receiver) -- not SQUELCH, which is a threshold in the SDR's own units
# with fully open as its "off" (Gqrx).
SQUELCH_SWITCH = "squelch_switch"
RF_GAIN = "rf_gain"      # the SDR hardware's front-end gain, in dB
# The width of the band the SDR samples -- what its spectrum and waterfall
# show. SDRangel: the device's decimation.
BANDWIDTH = "bandwidth"
# A CW decoder whose text reaches the application -- SDRangel's Morse
# Decoder feature, over UDP.
DECODER = "decoder"

# RIT
RIT = "rit"

# SPLIT
SPLIT = "split"

# FIX (2026-12-15): THE SDR SAYS WHEN ITS OWN SCANNER IS RUNNING -- Brown's
# read-only `u SCANNING` (its PR #769). While it reads 1 the link leaves the
# scan's steps alone -- see SDR_Link._from_sdr_scanning.
SCAN_STATE = "scan_state"

CAPABILITIES = {FREQUENCY, MODE, FILTER, SIGNAL, VOLUME, SQUELCH, MUTE, AGC, NR,
                NOTCH, NB, CW_PEAK, SQUELCH_SWITCH, RF_GAIN, BANDWIDTH, DECODER, RIT, SPLIT,
                SCAN_STATE}

# What a signal reading can be measured in -- see Profile.signal_unit.
SIGNAL_UNITS = ("dBFS", "S9dB")

# A "CW" from an SDR with no sideband of its own: the application has to
# choose one -- see SDR_Link._from_sdr_mode. Written "cw" in the file.
CW_EITHER = object()
AMBIGUOUS = {"cw": CW_EITHER}

RIG_MODES = ("LSB", "USB", "CWL", "CWU")

SHIPPED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "sdr_programs.json")
# The operator's own, in the application's folder -- see app_paths.
USER_FILE = config_path("sdr_programs.json")


class Profile:
    """What is known about one way of driving one SDR program."""

    def __init__(self, key, entry):
        self.key = key
        self.name = entry.get("name", key)
        self.protocol = entry.get("protocol", "rigctl")
        self.default_port = int(entry.get("port", 0))

        # rig mode -> the program's name for it, and back again. Modes left
        # out of the reverse map -- AM, FM -- are ones the rig cannot use and
        # are not passed on.
        self.to_sdr = dict(entry.get("modes", {}))
        self.from_sdr = {}
        for rig_mode, sdr_mode in self.to_sdr.items():
            self.from_sdr.setdefault(sdr_mode, rig_mode)
        for sdr_mode, meaning in entry.get("ambiguous_modes", {}).items():
            self.from_sdr[sdr_mode] = AMBIGUOUS.get(str(meaning).lower(), CW_EITHER)

        self.start = entry.get("start")
        self.stop = entry.get("stop")
        self.self_describing = bool(entry.get("self_describing", False))
        self.known_missing = frozenset(entry.get("known_missing", ()))
        self.known_present = frozenset(entry.get("known_present", ()))
        # FIX: how long, in seconds, the program may go on reporting its OLD
        # frequency, mode, level or mute after accepting a change -- SDRoxide
        # replies "RPRT 0" at once and applies the change a moment later. For
        # that long, a read-back that differs from what was set is taken as
        # stale, not as the operator turning the SDR. 0: no such lag.
        self.settle_seconds = float(entry.get("settle_seconds", 0) or 0)
        # FIX: a program that takes a filter width only WITH a change of
        # mode (SDRoxide's rigctl server, 2026-09-28): a new width in the same
        # mode is sent by way of another mode -- see RigctlSDR._send_mode.
        self.width_needs_mode_change = bool(entry.get("width_needs_mode_change", False))
        # Over rigctl, the AGC lamp and its speed knob from Hamlib's AGC level,
        # and a strength knob for NR from its NR level -- each tried at connect,
        # unless turned off here. Default on: a program without the level just
        # does not answer, and the lamp stays as it was. See SDROXIDE_UPGRADE.md.
        self.rigctl_agc = bool(entry.get("rigctl_agc", True))
        self.rigctl_nr_strength = bool(entry.get("rigctl_nr_strength", True))
        # FIX: over rigctl, the RF GAIN knob from Hamlib's RF level, as a
        # percentage of the SDR's own gain range. Tried at connect like the
        # others; default on.
        self.rigctl_rf_gain = bool(entry.get("rigctl_rf_gain", True))
        # The UDP port the program sends its decoded CW to, on this machine --
        # the DEC lamp listens there. None: no decoder (the default). SDRoxide
        # sends there only once its "Decoded CW over UDP" is released and
        # switched on; see SDROXIDE_UPGRADE.md.
        # FIX (2026-12-16): whether turning DEC on also SETS THE RECEIVER
        # for it (250 Hz, AGC off, CW peak on -- SDR_Link._set_decoding).
        # Only SDRangel: its Morse Decoder hears the channel's audio, after
        # AGC and the filter. SDRoxide and Brown decode from a tap before
        # AGC and the peak filter, so there it changed nothing the decoder
        # heard -- and, with AGC off, the operator's audio clipped (RC3
        # item 2). Default: on for a REST program, off otherwise.
        self.decode_setup = bool(entry.get("decode_setup", self.protocol == "rest"))
        port = entry.get("decoder_udp_port")
        self.decoder_udp_port = int(port) if port else None
        # FIX: what the signal reading is measured in. "dBFS" (the default):
        # below the loudest signal the SDR can digitise -- Gqrx, SDRangel;
        # where S9 falls is a guess (SDR_Link.S9_DBFS). "S9dB": Hamlib's own
        # meaning of STRENGTH, decibels above (or below) S9 -- SDRoxide,
        # rigctld -- already calibrated, S9 being -73 dBm on HF.
        self.signal_unit = entry.get("signal_unit", "dBFS")
        if self.signal_unit not in SIGNAL_UNITS:
            console.warn(f"[sdr] {self.name}: signal_unit {self.signal_unit!r} is not one of "
                  f"{', '.join(SIGNAL_UNITS)} -- taken as dBFS")
            self.signal_unit = "dBFS"

        self.volume_range = tuple(entry["volume_range"]) if entry.get("volume_range") else None
        self.squelch_range = tuple(entry["squelch_range"]) if entry.get("squelch_range") else None
        self.squelch_unit = entry.get("squelch_unit", "")

        # For starting it -- see sdr_launcher.py.
        self.process_names = tuple(entry.get("process_names", ()))
        # What the operating system calls the application, for asking it to
        # quit politely -- see sdr_launcher.stop().
        self.app_name = entry.get("app_name", "")
        # FIX (2026-11-19): macOS: THE APPLICATION'S BUNDLE ID
        # (CFBundleIdentifier). SDRoxide and SDRoxide Brown both run an
        # executable called "sdroxide", so neither the process name nor --
        # until Brown's #753 -- the application's name could tell them apart.
        # Their bundle ids differ, so starting ("open -b"), finding the
        # running one, and asking it to quit ("tell application id") go by
        # this when it is given. See sdr_launcher.
        self.bundle_id = entry.get("bundle_id") or ""
        # macOS: start it as an APPLICATION ("open -a Gqrx") rather than by
        # running its binary. A binary started directly is not a registered
        # application, so "tell application ... to quit" has nothing to talk
        # to -- the polite quit fails silently and the kill that follows
        # leaves Gqrx's settings half-written.
        self.launch_as_application = bool(entry.get("launch_as_application", False))
        # Never SIGTERM or kill this one. Gqrx corrupts its configuration
        # when it does not shut down its own way -- losing which SDR device
        # was in use. Better to leave a window open than to damage it.
        self.never_force_quit = bool(entry.get("never_force_quit", False))
        self.paths = {system: tuple(paths)
                      for system, paths in entry.get("paths", {}).items()}
        self.arguments = {system: tuple(args)
                          for system, args in entry.get("arguments", {}).items()}
        # rigctld has to be told which radio and where, so it cannot be
        # started from a guess: the operator gives the whole command line.
        self.needs_command_line = bool(entry.get("needs_command_line", False))

    def launch_paths(self, system=None):
        """Where this program might be on a platform, in the order to try."""
        return self.paths.get(system or _system(), ())

    def launch_arguments(self, system=None):
        return self.arguments.get(system or _system(), ())


def _system():
    if sys.platform.startswith("win"):
        return "win32"
    return "darwin" if sys.platform == "darwin" else "linux"


def _complain(where, key, problem):
    console.warn(f"[sdr] {where}: the '{key}' entry {problem}; ignoring it")


def _check(key, entry, where):
    """
    Whether an entry can be used, saying by name what is wrong with it.

    Refused rather than patched: a program described half-correctly connects
    and then behaves oddly, which is harder to work out than one that never
    appears.
    """
    if not isinstance(entry, dict):
        _complain(where, key, "is not a block of settings")
        return False
    if not entry.get("protocol"):
        _complain(where, key, "does not say which protocol drives it")
        return False
    modes = entry.get("modes")
    if not isinstance(modes, dict) or not modes:
        _complain(where, key, "has no mode names")
        return False
    missing = [m for m in RIG_MODES if m not in modes]
    if missing:
        _complain(where, key, f"has no name for {', '.join(missing)}")
        return False
    for field in ("known_missing", "known_present"):
        unknown = set(entry.get(field, ())) - CAPABILITIES
        if unknown:
            _complain(where, key, f"lists {field} this does not know: "
                                  f"{', '.join(sorted(unknown))}")
            return False
    if not entry.get("port"):
        _complain(where, key, "does not say which port it listens on")
        return False
    return True


def _read_raw(path, where):
    """One file's entries as written, unchecked -- or nothing if it cannot be read."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        # FIX (2026-11-10): AN EMPTY FILE IS AN EMPTY FILE -- nothing set,
        # not an error (Mark: a 0-byte ~/.ubitx_cec_desktop/sdr_programs.json
        # was reported as unreadable at every start).
        if not text.strip():
            return {}
        data = json.loads(text)
    except Exception as err:
        console.warn(f"[sdr] {where} ({path}) could not be read: {err}")
        return {}
    if not isinstance(data, dict):
        console.warn(f"[sdr] {where} ({path}) is not a block of programs")
        return {}
    return {key: entry for key, entry in data.items() if not key.startswith("_")}


def load():
    """
    Every program this can drive: the shipped ones, with the operator's own
    merged over them.

    FIX (2026-09-29): merged SETTING BY SETTING within a program the shipped
    file already has, so the operator's file need only hold what they change
    -- `{"sdroxide": {"decoder_udp_port": 9999}}`. It was merged a whole entry
    at a time, so an entry like that replaced SDRoxide's entire description,
    was refused for having no protocol, and was ignored. A program the shipped
    file does not have still has to be described in full.
    """
    shipped = _read_raw(SHIPPED_FILE, "the programs file")
    yours = _read_raw(USER_FILE, "your programs file")
    entries = {}
    for key in list(shipped) + [k for k in yours if k not in shipped]:
        entry, where = shipped.get(key), "the programs file"
        if key in yours:
            where = "your programs file"
            if isinstance(entry, dict) and isinstance(yours[key], dict):
                entry = {**entry, **yours[key]}
            else:
                entry = yours[key]
        if _check(key, entry, where):
            entries[key] = entry
    return {key: Profile(key, entry) for key, entry in entries.items()}


PROFILES = load()

# "No SDR at all" is a profile too, so every caller has a name to show and a
# set of capabilities to read -- both empty -- rather than special cases for
# an SDR that is not there.
NONE = Profile("none", {"name": "no SDR", "protocol": "none", "port": 1,
                        "modes": {m: m for m in RIG_MODES},
                        "known_missing": sorted(CAPABILITIES)})
PROFILES["none"] = NONE


# Entries that no longer exist, and what a setting naming one now means.
# Without this a saved "sdrangel-rigctl" would fall through to SDR++ below --
# the wrong program, silently.
# FIX (2026-12-04): "rigctld" (a plain Hamlib rigctld) is no longer offered --
# it was never tested against a real one. A saved setting naming it means no
# SDR, so the operator picks one, rather than SDR++ by surprise.
RETIRED = {"sdrangel-rigctl": "sdrangel", "rigctld": "none"}


def profile_for(setting):
    """
    The profile the "SDR Software" setting names.

    An unknown name gives SDR++ where there is one, since that is what this
    has always driven -- but "none", which the operator chooses to say there
    is no SDR, gives NONE rather than falling back to one.
    """
    key = str(setting or "").strip().lower()
    if key in ("", "none"):
        return NONE
    if key in RETIRED and key not in PROFILES:   # FIX: retired entry -- see RETIRED
        console.warn(f"[sdr] '{key}' is no longer offered; using '{RETIRED[key]}'")
        key = RETIRED[key]
    return PROFILES.get(key) or PROFILES.get("sdr++") or NONE


def shipped_setting(key, name):
    """One setting as the shipped file gives it for a program, or None."""
    entry = _read_raw(SHIPPED_FILE, "the programs file").get(key)
    return entry.get(name) if isinstance(entry, dict) else None


def set_user_setting(key, name, value):
    """
    FIX: writes ONE setting for one program into the operator's own file --
    the Setup page's CW decode port, the first setting changed from the
    window rather than by hand. None removes it, so the shipped value applies
    again; an entry left empty is removed too.

    Everything else in the file is kept as it was, comments ("_" keys)
    included. A file that cannot be read is NOT overwritten: that would lose
    whatever the operator wrote in it.

    The programs are read again afterwards, so profile_for() answers with the
    new value. Returns the program's new Profile, or None if nothing was
    written.
    """
    data = {}
    if os.path.exists(USER_FILE):
        try:
            with open(USER_FILE, "r", encoding="utf-8") as handle:
                text = handle.read()
            # FIX (2026-11-10): empty is nothing written yet -- written over,
            # not refused as unreadable (it held nothing to lose).
            data = json.loads(text) if text.strip() else {}
        except Exception as err:
            console.warn(f"[sdr] your programs file ({USER_FILE}) could not be read, so it "
                  f"was not changed: {err}")
            return None
        if not isinstance(data, dict):
            console.warn(f"[sdr] your programs file ({USER_FILE}) is not a block of "
                  f"programs, so it was not changed")
            return None
    entry = data.get(key)
    if not isinstance(entry, dict):
        entry = {}
    if value is None:
        entry.pop(name, None)
    else:
        entry[name] = value
    if entry:
        data[key] = entry
    else:
        data.pop(key, None)
    try:
        os.makedirs(os.path.dirname(USER_FILE) or ".", exist_ok=True)
        temporary = USER_FILE + ".new"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=4)
            handle.write("\n")
        os.replace(temporary, USER_FILE)
    except OSError as err:
        console.warn(f"[sdr] could not write your programs file ({USER_FILE}): {err}")
        return None
    # Read again, IN PLACE: other modules hold this dict.
    fresh = load()
    PROFILES.clear()
    PROFILES.update(fresh)
    PROFILES["none"] = NONE
    return PROFILES.get(key)


NONE_CHOICE = "-none-"


def choices():
    """
    (key, name) for every program, for the Setup page -- "-none-" first, then
    the rest by name.
    """
    rest = sorted(((key, profile.name) for key, profile in PROFILES.items()
                   if key != "none"), key=lambda pair: pair[1].lower())
    # FIX (2026-11-10): "-none-", so it reads as no choice rather than as a
    # program called None (Mark). It is the default and comes first.
    return [("none", NONE_CHOICE)] + rest
