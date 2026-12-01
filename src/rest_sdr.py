#!/usr/bin/python3
"""
RestSDR -- drives SDRangel over its REST API.

The second SDR transport, beside RigctlSDR, and the same shape: SDR_Link
calls the same methods and reads the same attributes, so nothing above this
needs to know which one it has. See SDRANGEL_REST_NOTES.md for what was
established by hand against a running SDRangel, and why REST rather than
SDRangel's own rigctl server.

WHAT IT DRIVES: frequency, mode and filter (the demodulator's passband),
volume and mute, the device's RF gain and starting and stopping, and the
demodulator's own DSP functions -- see CHANNEL_DSP. Each is offered only
where the channel has it; the interface greys out what is not.

WHAT IT TALKS TO. SDRangel has device sets, each with any number of
channels. Discovery takes the first receiving device set with a demodulator
in it, and in it the WDSP receiver where there is one, else the SSB
demodulator -- see DEMODULATOR_PREFERENCE -- and says so. With none, it
refuses to connect and says what to add.

THE S-METER comes from a Channel Power channel in the same device set, kept
on the passband, where there is one; else the demodulator's own report --
never the WDSP receiver's, which crashed SDRangel before 8.x and reads a
frozen number since (REPORT_UNSAFE); else none. See discover() and _sync_meter().

TUNING IS A PAIR. What is heard is the device's centre frequency plus the
channel's offset from it. A move that stays well inside the sampled band
changes the offset alone; one that would reach the edge retunes the centre
and resets the offset. See set_frequency.

IT POLLS, as RigctlSDR does, and for the same reason it records what it sets
at once: the next poll must not mistake its own change for one made in
SDRangel. SDRangel's REST adds a wrinkle rigctl did not have -- a change may
take effect after the PATCH has been answered, so a poll straight after can
still see the old value. See SETTLE_SECONDS.

BLOCKING, ON THE INTERFACE THREAD, like RigctlClient: every request has
REPLY_TIMEOUT, and a refused connection fails at once. The worst case is a
hung SDRangel, which is RigctlClient's worst case too.
"""
import console
import json
import math
import socket
import time
import urllib.error
import urllib.request

import globalvars as gv
import sdr_controls
from sdr_programs import (FREQUENCY, SIGNAL, VOLUME, MUTE, MODE, FILTER, AGC, NR,
                          NOTCH, NB, CW_PEAK, SQUELCH_SWITCH, RF_GAIN, BANDWIDTH,
                          DECODER)

POLL_MS = 200

# How long one request may take. SDRangel on this computer answers in
# milliseconds; this is only long enough to be sure an answer is not coming,
# and it is the most one request can hold up the interface.
REPLY_TIMEOUT = 0.5

# How long after setting the frequency a poll that disagrees is ignored.
# SDRangel may apply a PATCH after answering it, so a poll straight after can
# still report the old centre or offset -- and would be passed to the rig as
# a click in SDRangel, pulling it back. Ignored, not lost: a real change made
# in SDRangel during this time is still reported, by the first poll after.
SETTLE_SECONDS = 0.6

# How far from the centre the channel may be moved before the centre is
# retuned instead: this share of the sampled band, each way. The last tenth
# of each side is kept clear, where the edge filtering is.
OFFSET_REACH_SHARE = 0.4

# Where a retuned signal lands: this share of the sampled band above the new
# centre. Not ON the centre, where an RTL dongle has its DC spike.
RETUNE_OFFSET_SHARE = 0.125

# A retuned centre is rounded down to this, and the channel offset takes the
# remainder. SDRangel's device dial shows the centre in kHz, so a centre of
# 11,000,115 reads "11000" and the 115 Hz looks lost; a centre on a whole kHz
# reads true, and centre plus offset still equals the rig exactly.
CENTRE_ROUNDING_HZ = 1000

# THE SAMPLED BAND'S WIDTH is the device's sample rate over 2^log2Decim --
# what SDRangel's spectrum and waterfall show. Never narrower than this: the
# demodulators run at 48 kHz, and a narrower band starves them.
MIN_BANDWIDTH_HZ = 48000
# How far log2Decim goes -- 2^6, the most SDRangel's devices offer.
MAX_LOG2_DECIMATION = 6

# How long after connecting the RIG LEADS whatever SDRangel says. SDRangel
# answers over REST before it has finished applying its saved settings, and
# those can land on top of the frequency just sent -- observed: the rig on
# 21 MHz, SDRangel restoring its last 11 MHz, and the poll taking that for a
# click and pulling the rig there. A disagreement in this time is SDRangel
# settling, so the rig's frequency is sent again rather than SDRangel's
# reported. The same allowance as SDR_Link.CAPABILITY_RECHECK_MS, for the
# same reason: a program still starting answers badly about itself.
STARTUP_LEAD_SECONDS = 3.0

# The channel's volume and mute are read every this many polls -- once a
# second. They change only when someone turns SDRangel's own knob, and the
# settings block they live in is large; five times a second is the meter's
# rate, not theirs.
AUDIO_POLL_EVERY = 5

# SDRangel's `volume` is a LINEAR factor behind a logarithmic knob: 0.1 at
# its minimum, 1 by default, 10000 at its maximum. SDR_Link maps its slider
# linearly onto an SDR's range, so it is given dB instead -- as Gqrx gives
# it -- and the factor is converted at this edge only.
#
# 10 log10, not 20: SDRangel's knob reads -10 dB at 0.1 and +40 dB at 10000
# (seen on the knob; it shows -9 at the bottom, its own rounding of the
# float 0.100000001). The range is in the profile's volume_range, [-10, 40],
# so this application's figure is the one on SDRangel's knob.
# MODE AND FILTER ARE ONE THING IN SDRangel's SSB DEMODULATOR: its passband.
# Two fields, both in Hz from the tuned frequency, confirmed on the station:
#   rfBandwidth  "high cut" -- its SIGN is the sideband: +3000 USB, -3000 LSB
#   lowCutoff    "low cut"  -- the same sign as rfBandwidth; negative in LSB
# So LSB 300-2700 Hz is lowCutoff -300, rfBandwidth -2700. CW is the same
# demodulator with a narrow passband placed round the CW pitch. No channel is
# ever swapped: all four of the rig's modes live in this one demodulator.
#
# The span limits the passband. It is SPAN_BASE_HZ / 2**spanLog2 -- 6k at
# spanLog2 3, seen on the station -- and SDRangel's high-cut slider runs to
# the FULL span (it stops at 6k in a 6k span). Over REST, though, SDRangel
# takes a high cut past its span without complaint -- 10.1k was accepted in
# a 6k span, the slider simply pinned at its end -- and did not take a
# spanLog2 sent to widen it. So the span is the operator's, set in SDRangel,
# and the passband is kept inside it here: a wider request stops at the span.
SPAN_BASE_HZ = 48000

# THE SPAN'S BASE, by channel. FIX: the WDSP receiver's is the SAME as the SSB
# demodulator's, 48 kHz / 2**spanLog2. It was taken as half -- "3400 sent,
# 3000 held at spanLog2 3" -- but that 3000 was a STALE READ-BACK (see
# STALE_PASSBAND_CHANNELS), not a limit: SDRangel's own log shows the WDSP
# window allowing a far cut to 6000 Hz at spanLog2 3 (bwMax 60).
SPAN_BASE_BY_CHANNEL = {"SSBDemod": 48000, "WDSPRx": 48000}

# THE WDSP RECEIVER'S PASSBAND IS WRITE-ONLY over REST, in SDRangel
# 7.27.2-1315 (found 2026-09-27 from its debug log). A PATCH is built from
# the channel's STORED settings plus the fields sent -- and the stored copy's
# cutoffs never take a change: "WDSPRx::applySettings" logs nothing for
# lowCutoff or highCutoff, and every GET reads back the cutoffs the channel
# was loaded with. So:
#   - one field at a time undoes the other: rfBandwidth -3000 went out with
#     the stale low cut +600, then lowCutoff -600 with the stale far cut
#     +3000 -- the window showed bw -30 lw 6, then bw 30 lw -6, and the
#     sideband never changed. Both cutoffs go in ONE PATCH.
#   - a read-back says nothing: it is not checked, and the poll does not
#     read a passband from it (it would report a mode change nobody made).
#   - EVERY other PATCH -- AGC, RIT, volume -- would carry the stale cutoffs
#     to SDRangel's window, which then showed the old passband while the
#     receiver used the new one. The passband last written rides along with
#     each one, so the window stays true.
# Changes made at SDRangel's own filter knobs cannot be seen, for the same
# reason.
#
# FIX (2026-11-11): FIXED IN SDRANGEL 8.x (its commit a0918b57 maps
# rfBandwidth to the WDSP receiver's high cut). Checked by hand on 8.1.0 at
# the station: LSB written as two PATCHes read back -3000 / -600, and USB
# back again. So the workaround applies only to an SDRangel OLDER than
# PASSBAND_FIXED_IN -- or one whose version cannot be read, the safe side.
# 8.1.0 is the build tested; 8.0.0 may well be fixed too, untested.
STALE_PASSBAND_CHANNELS = {"WDSPRx"}
PASSBAND_FIXED_IN = (8, 1, 0)

# THE DEMODULATOR'S DSP FUNCTIONS, PER CHANNEL TYPE, and each device's RF
# gain: read from sdr_controls.json (see sdr_controls.py) -- which settings
# a demodulator has, their ranges, labels, units and how each is stored.
# Each function is a switch and its adjustments; each adjustment says what
# the knob for it is, so the interface builds its pop-ups from this rather
# than knowing any channel. An adjustment is held in DIAL UNITS -- the whole
# number the operator reads, or a choice's index -- and converted at this
# edge by its `store` and `load`.
#
# Facts behind the entries, kept here where the code that relies on them is:
# SSBDemod's dnrScheme was accepted over REST and not applied before 8.x --
# applied on 8.1.0, checked at the station 2026-11-11 (its "read_only_before"
# in the file); its alpha is 1 - 10^(-n/10), the 0.2056717... captured
# being exactly n = 1. WDSPRx: PATCH applies to every field, confirmed on the
# station; agcSlope is stored in TENTHS (dial 10 read back 100); numbering
# by the dialogs' order, 0 Long and 3 Fast, NR2 1, AM 1 and FM 2 confirmed.
# RTLSDR's gain is in tenths of a dB, in the R820T tuner's fixed steps, with
# the dongle's own AGC in `agc`.
# FIX (2026-11-30): SDRplayV3 (Mark's RSPdx): the LNA is set as dB in
# `lnaGain` (write-only; reads 0) and read as the state in `lnaIndex`; the
# table of each band's dB is the RSPdx's, from SDRangel's sdrplayv3input.cpp
# (rspDxAttenuation). See _rf_steps_raw.
# FIX (2026-11-30): Airspy (Mark's Mini, read from SDRangel's device
# settings): `lnaGain` 0..14 in whole dB, its AGC in `lnaAGC` -- the LNA, the
# first stage, as Brown's rigctl RF level drives. `mixerGain` and `vgaGain`
# stay SDRangel's.

def _int(value):
    return int(round(float(value)))


CHANNEL_DSP, RF_GAIN_DEVICES = sdr_controls.load("sdrangel")

# The demodulators, most wanted first. The WDSP receiver has everything the
# SSB demodulator has and more; the operator's choice, 2026-09-27.
DEMODULATOR_PREFERENCE = ("WDSPRx", "SSBDemod")

# The channel that measures power for the S-meter -- see _sync_meter.
METER_CHANNEL = "ChannelPower"

# Channels whose REPORT MUST NOT BE READ. The WDSP receiver's report code
# writes into the SSB demodulator's report object, never created for it: a
# null pointer, and SDRangel crashes (seen on the station, 2026-09-27; the
# cause read in its source -- see the notes).
#
# FIX (2026-11-11), NOT VERSION-GATED ON PURPOSE: SDRangel 8.x (commit
# cf483c06) fills a WDSPRxReport of its own and no longer crashes -- but its
# channelPowerDB is FROZEN, 34.89 dB on noise and on a signal alike, while
# a Channel Power channel beside it read -64 and -60 (station, 8.1.0). So
# still never read as the S-meter: on 8.x it is safe and useless.
REPORT_UNSAFE = {"WDSPRx"}

# SDRangel's Morse decoder, a FEATURE rather than a channel -- see
# set_decoder. Its text comes over UDP, not REST: the feature has settings
# over REST but no report.
DECODER_FEATURE = "MorseDecoder"
# The most one poll reads, so a flood cannot hold up the interface.
DECODER_READS_PER_POLL = 20

# The CW peaking filter's peak frequency, as its dialog allows.
CW_PEAK_RANGE = (300, 1000)


# RF GAIN IS THE DEVICE'S, and each kind names and scales it its own way, so
# it is described per deviceHwType -- in sdr_controls.json, loaded above as
# RF_GAIN_DEVICES. A device not listed has no RF gain here: the control is
# greyed rather than guessed at.

# The CW pitch when the rig has not reported its tone. SDR_Link passes the
# rig's reported tone as cw_pitch before choosing a CW mode.
CW_PITCH_FALLBACK_HZ = 500

# SDRangel keeps the low cut on the high cut's side of zero and inside it,
# clamping one that is not. Both edges in one PATCH could arrive with the low
# cut checked against the OLD high cut -- -250 against +2700 when USB becomes
# CWL -- and be clamped, leaving only the high cut moved. So the high cut is
# sent first and the low cut after, and the next read checks that SDRangel
# kept both: a mismatch then is SDRangel's correction, not the operator's,
# and is sent again rather than reported to the rig. Tried this many times.
PASSBAND_RETRIES = 2
#
# FIX: CHANGING SIDEBAND GOES THROUGH ZERO. High cut first was not enough
# for USB <-> LSB on the WDSP receiver: -2900 sent while the low cut was
# still +300 is a passband with its edges on opposite sides of zero, and the
# high cut ("far cut" in its dialog) was put back -- it never changed side.
# So a change of side sends the low cut to 0 first, valid on either side,
# then the high cut, then the low cut: every state SDRangel sees in between
# is one it keeps. A retry goes the same way, since a correction may have
# left the edges on opposite sides.

# SDRangel's low-cut and high-cut sliders move in 100 Hz steps, and what the
# slider can show is what it keeps: sent 250, it holds 200; sent -750, -700
# (seen on the station in CW). So the passband is put on that grid here, and
# asks only for what SDRangel can hold -- CW 500 Hz on a 500 Hz tone is
# 200-700, where SDRangel would have put it anyway.
PASSBAND_STEP_HZ = 100


def _volume_to_db(factor):
    return 10.0 * math.log10(max(float(factor), 1e-6))


def _db_to_volume(db):
    return 10.0 ** (float(db) / 10.0)


# FIX (2026-11-30): THE VOLUME KNOB'S RANGE IS THE CHANNEL'S, and its bottom is
# silence (Mark: the RSPdx in SDRangel's WDSP receiver was still heard with
# the app's volume at 0). The profile's [-10, 40] dB is the SSB demodulator's
# knob; the WDSP receiver's runs -20 to +20 dB (wdsprxgui.ui), so the app's
# 0 was mid-way up it. And neither knob reaches silence -- -10 and -20 dB
# are only quieter -- so the bottom of the range is sent as a volume of 0.
CHANNEL_VOLUME_RANGE = {"WDSPRx": (-20.0, 20.0)}


class ConnectionLost(Exception):
    """SDRangel refused the connection or closed it -- it has gone."""


class RestClient:
    """
    Requests to SDRangel's REST API.

    Two kinds of failure, kept apart as RigctlClient keeps them:

      * SDRangel ANSWERED, but not with what was asked -- a 4xx or 5xx, a
        reply that is not JSON, or no reply within the time. The request
        failed; the connection did not. Returns None or False.
      * Nothing is listening, or the connection broke. Raises ConnectionLost.
    """

    def __init__(self, reply_timeout=REPLY_TIMEOUT):
        self._base = None
        self.reply_timeout = reply_timeout
        # FIX: what GET /sdrangel answered at open() -- its "version" says
        # which of SDRangel's REST bugs this build has. None until open.
        self.info = None
        # NO PROXY. urllib otherwise uses any proxy set in the environment,
        # and a request for 127.0.0.1 sent to a proxy fails in ways that
        # look nothing like "SDRangel is not running".
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def connected(self):
        return self._base is not None

    def open(self, host, port):
        """Whether SDRangel answers at this address."""
        self._base = f"http://{host}:{int(port)}/sdrangel"
        self.info = None
        try:
            reply = self.get("")
            if isinstance(reply, dict):
                self.info = reply       # FIX: kept, for its version
                return True
        except ConnectionLost:
            pass
        self.close()
        return False

    def close(self):
        self._base = None

    def get(self, path):
        """The JSON at a path, or None."""
        return self._send(urllib.request.Request(self._url(path), method="GET"))

    def patch(self, path, body):
        """A partial settings change. True if SDRangel accepted it."""
        request = urllib.request.Request(
            self._url(path), data=json.dumps(body).encode("utf-8"),
            method="PATCH", headers={"Content-Type": "application/json"})
        return self._send(request) is not None

    def post(self, path, body=None):
        """
        An action -- starting a device, with no body; or one described by a
        JSON body, as a feature's actions are. True if accepted.
        """
        if body is None:
            request = urllib.request.Request(self._url(path), data=b"", method="POST")
        else:
            request = urllib.request.Request(
                self._url(path), data=json.dumps(body).encode("utf-8"),
                method="POST", headers={"Content-Type": "application/json"})
        return self._send(request) is not None

    def delete(self, path):
        """The opposite action -- stopping a device. True if accepted."""
        request = urllib.request.Request(self._url(path), method="DELETE")
        return self._send(request) is not None

    def _url(self, path):
        if self._base is None:
            raise ConnectionLost("not connected")
        return self._base + path

    def _send(self, request):
        try:
            with self._opener.open(request, timeout=self.reply_timeout) as reply:
                text = reply.read()
        except urllib.error.HTTPError as err:
            # It answered, and refused. Said, because a refused PATCH is how
            # a wrong guess about SDRangel's JSON would show itself.
            console.warn(f"[sdr] SDRangel refused {request.get_method()} "
                  f"{request.full_url}: {err.code} {err.reason}")
            return None
        except urllib.error.URLError as err:
            if isinstance(err.reason, TimeoutError):
                return None             # silence: this request failed
            self.close()
            raise ConnectionLost(str(err.reason))
        except TimeoutError:
            return None
        except OSError as err:
            self.close()
            raise ConnectionLost(str(err))
        if not text:
            return {}                   # accepted, with nothing to say
        try:
            return json.loads(text)
        except ValueError:
            return None


def _block_key(block, suffix):
    """
    The one key in a reply ending in `suffix` whose value is a block --
    "SSBDemodSettings", "rtlSdrSettings", "SSBDemodReport". Named after the
    hardware or channel type, so FOUND rather than looked up; anything but
    exactly one is refused.
    """
    if not isinstance(block, dict):
        return None
    keys = [key for key, value in block.items()
            if key.endswith(suffix) and isinstance(value, dict)]
    return keys[0] if len(keys) == 1 else None


def _settings_key(block):
    """
    The one key in a settings reply that holds the settings themselves.

    SDRangel names it after the hardware or channel type -- rtlSdrSettings,
    SSBDemodSettings -- so it is FOUND, not looked up in a table that would
    need an entry for every device. Anything but exactly one such key is
    refused: a guess here would PATCH the wrong block.
    """
    if not isinstance(block, dict):
        return None
    keys = [key for key, value in block.items()
            if key.endswith("Settings") and isinstance(value, dict)]
    return keys[0] if len(keys) == 1 else None


def _locate(listing):
    """
    Where the demodulator is, from the device-set list.

    Returns:
        (set index, channel index, channel type, centre Hz, offset Hz,
        band Hz, meter index) -- or None if there is no receiving device set
        with a demodulator in it. `meter index` is a Channel Power channel in
        the same device set, or None.

    WHICH DEMODULATOR: the first receiving device set that has one, and in it
    the most wanted by DEMODULATOR_PREFERENCE -- the WDSP receiver over the
    SSB demodulator -- else the first receiving channel that is not the
    meter. A Channel Power channel is never the demodulator.

    THE BAND IS THE LIST'S "bandwidth" -- 64000 for an RTL dongle at
    1024000 samples a second decimated by 16, which is the sampled band a
    channel can be placed in. Checked against the device's own settings at
    discovery, where it has them to check against.
    """
    if not isinstance(listing, dict):
        return None
    for set_index, device_set in enumerate(listing.get("deviceSets") or ()):
        device = device_set.get("samplingDevice") or {}
        if device.get("direction", 0) != 0:
            continue                    # a transmitter
        receiving = [channel for channel in device_set.get("channels") or ()
                     if channel.get("direction", 0) == 0]
        meters = [channel for channel in receiving
                  if channel.get("id") == METER_CHANNEL]
        demodulators = [channel for channel in receiving
                        if channel.get("id") != METER_CHANNEL]
        if not demodulators:
            continue
        rank = {kind: n for n, kind in enumerate(DEMODULATOR_PREFERENCE)}
        chosen = min(demodulators,
                     key=lambda channel: rank.get(channel.get("id"), len(rank)))
        try:
            return (set_index, int(chosen["index"]), str(chosen["id"]),
                    int(device["centerFrequency"]),
                    int(chosen["deltaFrequency"]),
                    int(device["bandwidth"]),
                    int(meters[0]["index"]) if meters else None)
        except (KeyError, TypeError, ValueError):
            return None
    return None


class RestSDR:
    """SDRangel, over its REST API."""

    def __init__(self, root, profile):
        self.root = root
        self.profile = profile
        self._client = RestClient()
        self._poll_id = None
        # FIX: SDRangel's version, (8, 1, 0), read at connect -- see
        # _fixed(). None: not read, and every workaround applies.
        self.sdrangel_version = None

        self.capabilities = frozenset()
        self.frequency = None
        self.mode = None
        self.filter_width = None
        self.signal = None
        self.volume = None
        self.muted = None
        # The demodulator's DSP functions -- see CHANNEL_DSP. On or off, and
        # their adjustments in dial units, by function; present only where
        # the demodulator has them. The AGC is the DEMODULATOR's
        # (SSBDemodSettings.agc) -- not the dongle's (rtlSdrSettings.agc),
        # which drives the RF gain and is left to the operator in SDRangel.
        self.dsp_on = {}
        self.dsp_settings = {}
        # The device's RF gain in dB, and whether its own AGC is setting it --
        # see RF_GAIN_DEVICES.
        self.rf_gain = None
        self.rf_gain_auto = None
        self._rf_spec = None
        self.squelch = None

        # Called with the new value when it changes in the SDR itself.
        self.on_frequency = None
        self.on_mode = None
        self.on_filter = None
        self.on_signal = None
        self.on_volume = None
        self.on_mute = None
        self.on_dsp = None              # called with the function's name: "agc", "nr"
        self.on_rf_gain = None          # no arguments: gain or its AGC changed
        self.on_squelch = None
        self.on_disconnect = None

        # WHERE THE DEMODULATOR IS, found by discovery. The paths below are
        # built from these.
        self._set_index = None
        self._channel_index = None
        self._channel_type = None       # "SSBDemod"
        self._channel_key = None        # "SSBDemodSettings"
        self._hw_type = None            # "RTLSDR"
        self._hw_key = None             # "rtlSdrSettings"
        self._device_direction = 0

        # The tuning pair as last read or set, and the band it lives in.
        self._centre = None
        self._offset = None
        self._band = None
        self._dev_rate = None           # the device's sample rate, for bandwidth

        self._quiet_until = 0.0         # see SETTLE_SECONDS
        self._lead_until = 0.0          # see STARTUP_LEAD_SECONDS
        self._wanted = None             # the frequency last sent -- the rig's
        self._settling_said = False
        self._polls = 0                 # see AUDIO_POLL_EVERY
        self._missing_said = False      # the demodulator vanished; said once
        # WHY THE LAST connect() FAILED: "unreachable" (no answer) or
        # "nothing to tune" (it answered, but has no receiving device set with
        # a channel). SDR_Link reported both as "could not reach", which sent
        # the operator looking at the network when SDRangel was running.
        self.last_failure = None
        self._nothing_said = False      # "nothing to tune", said once

        # The passband as last read or written, as magnitudes -- see the
        # note above SPAN_BASE_HZ. The mode's sideband is kept apart, since
        # CW and SSB share one: the passband alone cannot say which it is.
        self._sideband = None           # "U" or "L"
        self._low = None                # low cut, Hz
        self._high = None               # high cut, Hz
        self._span_log2 = None
        self._ssb_low = 0               # the operator's SSB low cut, kept
        self.cw_pitch = None            # set by SDR_Link: the rig's CW tone
        self._passband_check = None     # (mode, width, tries) -- see PASSBAND_RETRIES
        self._written_passband = None   # (rf, lc) last sent -- see STALE_PASSBAND_CHANNELS
        self._decoder_index = None      # the Morse Decoder feature -- see set_decoder
        self._decoder_socket = None
        self._decoder_was = None
        self._decoder_was_running = None
        self.on_decoded = None          # called with decoded CW text

        # THE S-METER'S SOURCE -- see discover(): a Channel Power channel
        # when there is one, else the demodulator's own report where that is
        # safe to read, else none. `_signal_index` is the channel read.
        self._meter_index = None        # the Channel Power channel, or None
        self._meter_key = None          # "ChannelPowerSettings"
        self._meter_sent = None         # (offset, bandwidth) last sent to it
        self._signal_index = None
        # Which source was last announced. Starts as something no source is,
        # so the first -- even "none" -- is said.
        self._signal_said = False

        # The WDSP receiver's RIT, as last set -- see _automate_mode. The
        # meter follows it, since RIT moves what is heard.
        self._rit_hz = 0
        self._peak_clamp_said = False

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
    # Connecting, and finding the demodulator
    # ------------------------------------------------------------------
    def connect(self, host, port):
        """
        Connects, and finds the demodulator to drive.

        Returns False if SDRangel does not answer, or has nothing this can
        tune -- no receiving device set with a channel in it.
        """
        self.disconnect()
        self.last_failure = "unreachable"
        if not self._client.open(host, port):
            return False
        # FIX (2026-11-11): which SDRangel this is, so the workarounds for
        # bugs it no longer has are left off -- see _fixed().
        text = (self._client.info or {}).get("version")
        self.sdrangel_version = sdr_controls.parse_version(text)
        console.debug("sdr", f"[sdr] SDRangel {text or '(version not given)'}"
              + ("" if self._stale_passband_possible() else
                 "; its WDSP passband is read and written as SDRangel's own"))
        # FIX: forgotten, so discovery reads it afresh -- see discover().
        self.frequency = None
        self._wanted = None
        try:
            if not self.discover():
                self.last_failure = "nothing to tune"
                self._client.close()
                return False
        except ConnectionLost:
            return False
        self.last_failure = None
        self._lead_until = time.monotonic() + STARTUP_LEAD_SECONDS
        self._settling_said = False
        self._poll_id = self.root.after(POLL_MS, self._poll)
        return True

    def discover(self):
        """
        Finds the demodulator and the device it listens through. READS ONLY.

        Nothing is kept unless everything is found: called again later --
        SDR_Link asks a few seconds after connecting -- a failure leaves
        what was found before in place.

        Returns False, saying why, if there is nothing to tune.
        """
        client = self._client
        located = _locate(client.get("/devicesets"))
        if located is None:
            # FIX: "yet" -- SDRangel answers before its saved device sets
            # are loaded, so this is usual while it starts, and the next
            # attempt normally finds them.
            if not self._nothing_said:
                self._nothing_said = True
                # FIX (2026-11-30): detail -- usual while SDRangel starts; the
                # link warns if it never comes (connect_when_ready).
                console.debug("sdr", "[sdr] SDRangel is answering, but has no receiving device "
                      "set with a channel in it yet -- still loading, or it "
                      "needs a demodulator (SSB). Waiting for one.")
            return False
        set_index, channel_index, channel_type, centre, offset, band, meter = located

        device = client.get(f"/deviceset/{set_index}/device/settings")
        hw_key = _settings_key(device)
        if hw_key is None:
            console.warn(f"[sdr] SDRangel's device settings for device set {set_index} "
                  f"are not in a shape this recognises")
            return False

        path = f"/deviceset/{set_index}/channel/{channel_index}/settings"
        channel = client.get(path)
        channel_key = _settings_key(channel)
        if channel_key is None:
            console.warn(f"[sdr] SDRangel's settings for channel {channel_index} are not "
                  f"in a shape this recognises")
            return False

        # THE POLL READS THE OFFSET FROM THE DEVICE-SET LIST, one request for
        # both halves of the pair. That rests on the list's deltaFrequency
        # being the channel's inputFrequencyOffset -- observed equal at 0, not
        # yet seen to move together. Checked here, and refused if not: a
        # frequency built from the wrong number would send the rig somewhere
        # plausible and wrong.
        settings = channel[channel_key]
        if settings.get("inputFrequencyOffset") != offset:
            console.warn(f"[sdr] SDRangel's channel offset reads {offset} Hz in the "
                  f"device-set list but {settings.get('inputFrequencyOffset')} Hz "
                  f"in its settings; not connecting until that is understood")
            return False

        # And the band against the device's own sample rate and decimation,
        # where it has them -- an RTL dongle does.
        hardware = device[hw_key]
        rate, decimation = hardware.get("devSampleRate"), hardware.get("log2Decim")
        if isinstance(rate, int) and isinstance(decimation, int):
            expected = rate // (2 ** decimation)
            if expected != band:
                console.debug("sdr", f"[sdr] note: SDRangel reports a {band} Hz band, but "
                      f"{rate} / 2^{decimation} is {expected} Hz; using {band}")

        if (set_index, channel_index) != (self._set_index, self._channel_index):
            console.debug("sdr", f"[sdr] driving SDRangel device set {set_index} "
                  f"({device.get('deviceHwType')}), channel {channel_index} "
                  f"({channel_type}); the sampled band is {band} Hz wide")
        # A different kind of demodulator has different functions: what was
        # held for the last one is not carried over.
        if channel_type != self._channel_type:
            self.dsp_on, self.dsp_settings = {}, {}
            self._rit_hz = 0
            self._written_passband = None

        self._set_index, self._channel_index = set_index, channel_index
        self._channel_type, self._channel_key = channel_type, channel_key
        self._hw_type, self._hw_key = device.get("deviceHwType"), hw_key
        self._device_direction = device.get("direction", 0)
        self._centre, self._offset, self._band = centre, offset, band
        # FIX: only when not known. Rediscovery -- SDR_Link asks again three
        # seconds after connecting -- used to adopt SDRangel's frequency
        # silently, so a disagreement at that moment was never seen by the
        # poll, and rig and SDRangel stayed apart.
        if self.frequency is None:
            self.frequency = centre + offset
        self._missing_said = False
        self._nothing_said = False

        caps = {FREQUENCY}
        # SIGNAL -- the S-meter. FALLBACK, never required (decided
        # 2026-09-27): a Channel Power channel when there is one, for either
        # demodulator, so the meter has one source and one calibration; else
        # the demodulator's own report -- NEVER the WDSP receiver's, see
        # REPORT_UNSAFE; else none. Missing Channel Power costs the meter and
        # nothing else. Said once which it is.
        self._meter_index, self._meter_key, self._meter_sent = None, None, None
        if meter is not None:
            block = client.get(f"/deviceset/{set_index}/channel/{meter}/settings")
            self._meter_key = _settings_key(block)
            if self._meter_key is not None:
                self._meter_index = meter
        if self._meter_index is not None:
            source, where = self._meter_index, f"SDRangel's Channel Power channel {meter}"
        elif channel_type not in REPORT_UNSAFE:
            source, where = channel_index, f"the {channel_type} channel's own report"
        else:
            source, where = None, None
        level = self._read_report(set_index, source) if source is not None else None
        if level is not None:
            caps.add(SIGNAL)
            self.signal = level
            self._signal_index = source
        else:
            self._signal_index, where = None, None
        if where != self._signal_said:
            self._signal_said = where
            if where:
                console.debug("sdr", f"[sdr] S-meter from {where}")
            else:
                console.warn(f"[sdr] no S-meter: {channel_type}'s own report cannot be "
                      f"read safely -- add a Channel Power channel to device set "
                      f"{set_index} in SDRangel for one")
        # VOLUME and MUTE: fields of the channel's own settings, already read
        # above. Offered where this channel type has them -- SSBDemod does.
        if isinstance(settings.get("volume"), (int, float)):
            caps.add(VOLUME)
            self.volume = round(_volume_to_db(settings["volume"]), 1)
        if settings.get("audioMute") in (0, 1, True, False):
            caps.add(MUTE)
            self.muted = bool(settings["audioMute"])
        # BANDWIDTH: the device's decimation, where it has one with a sample
        # rate to divide -- an RTL dongle does. See set_bandwidth.
        if (isinstance(hardware.get("devSampleRate"), int)
                and isinstance(hardware.get("log2Decim"), int)):
            self._dev_rate = int(hardware["devSampleRate"])
            if self.bandwidth_choices():
                caps.add(BANDWIDTH)
        # RF GAIN: the device's -- see RF_GAIN_DEVICES.
        spec = RF_GAIN_DEVICES.get(self._hw_type)
        if spec and isinstance(hardware.get(spec["field"]), (int, float)):
            caps.add(RF_GAIN)
            self._rf_spec = spec
            # FIX (2026-12-01): which model's table -- see _rf_row.
            self._rf_model = None
            if spec.get("tables"):
                self._rf_model = self._device_model(client, set_index)
                if self._rf_model in spec["tables"]:
                    console.debug("sdr", f"[sdr] the device is an {self._rf_model}: its LNA steps")
                else:
                    console.warn(f"[sdr] the device's model ({self._rf_model or 'not given'}) has "
                                 f"no LNA table here; the {spec['default_model']}'s figures "
                                 f"are shown, and may not match SDRangel's")
            self._take_rf_gain(hardware)
        # The demodulator's own functions -- see CHANNEL_DSP. Offered where
        # this channel's settings have the function's switch.
        for function, spec in self._dsp_table(channel_type).items():
            if settings.get(spec["switch"]) in (0, 1, True, False):
                caps.add(spec["capability"])
                self.dsp_on[function] = bool(settings[spec["switch"]])
                self.dsp_settings[function] = {}
                self._take_dsp_settings(function, settings)
        if isinstance(settings.get("ritFrequency"), (int, float)) and settings.get("rit"):
            self._rit_hz = int(settings["ritFrequency"])
        # MODE and FILTER: the passband -- see the note above SPAN_BASE_HZ.
        rf, lc, span = (settings.get("rfBandwidth"), settings.get("lowCutoff"),
                        settings.get("spanLog2"))
        if all(isinstance(v, (int, float)) for v in (rf, lc, span)):
            caps.update((MODE, FILTER))
            self._span_log2 = int(span)
            self._take_passband(rf, lc)
            if self._sideband and self.mode is None:
                self.mode = "LSB" if self._sideband == "L" else "USB"
            if self.mode in ("USB", "LSB"):
                self._ssb_low = self._low
        # THE CW DECODER: SDRangel's Morse Decoder feature, where there is one.
        # Its audio source is chosen in its own window.
        self._decoder_index = self._find_decoder()
        if self._decoder_index is not None:
            caps.add(DECODER)
        self.capabilities = frozenset(caps)
        return True

    # ------------------------------------------------------------------
    # The CW decoder -- SDRangel's Morse Decoder feature
    # ------------------------------------------------------------------
    def _find_decoder(self):
        """The Morse Decoder feature's index, or None."""
        listing = self._client.get("/featureset")
        for feature in (listing or {}).get("features") or ():
            if feature.get("id") == DECODER_FEATURE and isinstance(feature.get("index"), int):
                return feature["index"]
        return None

    def set_decoder(self, on):
        """
        Starts or stops taking the Morse decoder's text.

        ON, in order, each step said in the console:
          1. a UDP socket of our own on 127.0.0.1, at a port the system picks;
          2. the decoder's UDP output pointed at it (off by default) -- its
             UDP settings as they were kept, to put back;
          3. its SOURCE set to the demodulator this drives -- an ACTION
             (deviceId, channelId), not a setting, which is why choosing it
             in the decoder's own window was needed before;
          4. the decoder started (its Start button), if it was not running --
             and whether it was, kept, so stopping leaves it as found.
        Checked afterwards by reading back: UDP on, and running.

        OFF: its UDP settings put back, stopped if it was not running before,
        and the socket closed.
        """
        if DECODER not in self.capabilities or self._decoder_index is None:
            return False
        base = f"/featureset/feature/{self._decoder_index}"
        key = f"{DECODER_FEATURE}Settings"
        try:
            if not on:
                if self._decoder_was:
                    self._client.patch(f"{base}/settings",
                                       {"featureType": DECODER_FEATURE, key: self._decoder_was})
                if self._decoder_was_running is False:
                    self._client.delete(f"{base}/run")
                self._decoder_was, self._decoder_was_running = None, None
                self._close_decoder_socket()
                return True

            if self._decoder_socket is None:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.bind(("127.0.0.1", 0))
                sock.setblocking(False)
                self._decoder_socket = sock
            port = self._decoder_socket.getsockname()[1]

            held = (self._client.get(f"{base}/settings") or {}).get(key) or {}
            self._decoder_was = {k: held[k] for k in ("udpEnabled", "udpAddress", "udpPort")
                                 if k in held}
            udp = self._client.patch(f"{base}/settings", {
                "featureType": DECODER_FEATURE,
                key: {"udpEnabled": 1, "udpAddress": "127.0.0.1", "udpPort": port}})
            source = self._client.post(f"{base}/actions", {
                "featureType": DECODER_FEATURE,
                f"{DECODER_FEATURE}Actions": {"deviceId": self._set_index,
                                              "channelId": self._channel_index}})
            state = (self._client.get(f"{base}/run") or {}).get("state")
            self._decoder_was_running = state == "running"
            if not self._decoder_was_running:
                self._client.post(f"{base}/run")
                state = (self._client.get(f"{base}/run") or {}).get("state")

            now = (self._client.get(f"{base}/settings") or {}).get(key) or {}
            udp_ok = bool(udp) and now.get("udpEnabled") in (1, True) and now.get("udpPort") == port
            console.debug("sdr", f"[sdr] CW decoder: UDP to 127.0.0.1:{port} "
                  f"{'on' if udp_ok else 'NOT on -- reads back ' + repr({k: now.get(k) for k in ('udpEnabled', 'udpPort')})}; "
                  f"source device set {self._set_index} channel {self._channel_index} "
                  f"({self._channel_type}) {'chosen' if source else 'NOT chosen'}; "
                  f"decoder {state or 'state unknown'}")
            if not udp_ok:
                self._close_decoder_socket()
                return False
            return True
        except ConnectionLost:
            self._close_decoder_socket()
            self._lost()
            return False

    def _close_decoder_socket(self):
        if self._decoder_socket is not None:
            try:
                self._decoder_socket.close()
            except OSError:
                pass
            self._decoder_socket = None

    def _read_decoder(self):
        """Whatever text the decoder has sent since the last poll, to on_decoded."""
        if self._decoder_socket is None:
            return
        text = []
        for _ in range(DECODER_READS_PER_POLL):
            try:
                data = self._decoder_socket.recv(4096)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                self._close_decoder_socket()
                break
            text.append(data.decode("utf-8", errors="replace"))
        if text:
            self._call(self.on_decoded, "".join(text))

    def disconnect(self):
        # The decoder's UDP settings put back as they were, while SDRangel
        # can still be told.
        if self._decoder_socket is not None:
            try:
                self.set_decoder(False)
            except Exception:
                self._close_decoder_socket()
        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        self._client.close()
        self.capabilities = frozenset()

    # ------------------------------------------------------------------
    # Starting and stopping the device
    #
    # SDR_Link decides WHEN, by the same rules as for every program: start()
    # on every connect, as Gqrx's receiver is started; stop() only from
    # close_program() and a switch of program -- never on a plain
    # disconnect, which leaves an operator's SDRangel running as it was.
    # ------------------------------------------------------------------
    def _run_path(self):
        return f"/deviceset/{self._set_index}/device/run"

    # How long after asking the device to start to look whether it did. The
    # POST is answered before the device is up -- its reply still says
    # "idle" -- so the state is read again rather than taken from the reply.
    START_CHECK_MS = 1000

    def device_state(self):
        """
        SDRangel's word for the device, or None.

        Seen so far: "idle" before it was ever started, "ready" after a stop
        (opened, not streaming), and "running". Only "running" means
        streaming; anything else is treated as not.
        """
        try:
            reply = self._client.get(self._run_path())
        except ConnectionLost:
            self._lost()
            return None
        return reply.get("state") if isinstance(reply, dict) else None

    def start(self):
        """
        Starts the device streaming, unless it already is.

        Asked first rather than started blind: a POST to a running device is
        at best a no-op, and whether SDRangel treats it as one is not
        something to find out on the operator's receiver.
        """
        if not self.is_connected or self._set_index is None:
            return False
        if self.device_state() == "running":
            return True
        try:
            ok = self._client.post(self._run_path())
        except ConnectionLost:
            self._lost()
            return False
        if not ok:
            console.warn("[sdr] SDRangel's device did not start")
            return False
        console.debug("sdr", "[sdr] asked SDRangel's device to start")
        self.root.after(self.START_CHECK_MS, self._report_start)
        return True

    # FIX (2026-11-30): LOOKED AT AGAIN BEFORE IT IS CALLED A FAILURE. Mark's
    # RTL-SDR read "error" a second after the start and then ran, so the
    # warning ("is another program holding the dongle?") was false. Asked up
    # to START_CHECKS times, START_CHECK_MS apart.
    START_CHECKS = 4

    def _report_start(self, checks=None):
        """Says whether the device came up -- the POST's own reply cannot."""
        if not self.is_connected:
            return
        checks = self.START_CHECKS if checks is None else checks
        state = self.device_state()
        if state == "running":
            console.debug("sdr", "[sdr] SDRangel's device is running")
        elif checks > 1:
            console.debug("sdr", f"[sdr] SDRangel's device is {state!r}; looking again")
            self.root.after(self.START_CHECK_MS, lambda: self._report_start(checks - 1))
        else:
            console.warn(f"[sdr] SDRangel's device did not come up (state {state!r}) -- "
                  f"is another program holding the dongle?")

    def stop(self):
        """Stops the device streaming, if it is."""
        if not self.is_connected or self._set_index is None:
            return True
        if self.device_state() != "running":
            return True                 # "idle" and "ready" are both stopped
        try:
            ok = self._client.delete(self._run_path())
        except ConnectionLost:
            self._lost()
            return False
        console.debug("sdr", f"[sdr] SDRangel's device {'stopped' if ok else 'did not stop'}")
        return ok

    # ------------------------------------------------------------------
    # Frequency
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # The sampled band's width -- the spectrum and waterfall
    # ------------------------------------------------------------------
    @property
    def bandwidth(self):
        """The sampled band's width in Hz, as SDRangel last reported it."""
        return self._band

    def bandwidth_choices(self):
        """
        The widths the device can sample, narrowest first: its sample rate
        over each power of two, no narrower than MIN_BANDWIDTH_HZ.
        """
        rate = getattr(self, "_dev_rate", None)
        if not rate:
            return []
        return sorted(rate >> n for n in range(MAX_LOG2_DECIMATION + 1)
                      if rate >> n >= MIN_BANDWIDTH_HZ)

    def set_bandwidth(self, hz):
        """
        Sets the sampled band's width -- the device's log2Decim, to the
        choice nearest `hz`. The caller retunes afterwards (SDR_Link frames
        the band again): a narrower band may leave the channel's offset
        outside it.
        """
        if BANDWIDTH not in self.capabilities or not self._dev_rate:
            return False
        width = min(self.bandwidth_choices(), key=lambda w: abs(w - int(hz)))
        decimation = int(round(math.log2(self._dev_rate / width)))
        try:
            if not self._patch_device({"log2Decim": decimation}):
                return False
        except ConnectionLost:
            self._lost()
            return False
        self._band = width
        self._quiet_until = time.monotonic() + SETTLE_SECONDS
        return True

    def set_frequency(self, hz, band=None):
        """
        Tunes SDRangel to a frequency -- by the channel offset where the
        signal stays well inside the sampled band, else by retuning the
        centre and resetting the offset.

        FRAMING A BAND: given `band`, the amateur band's (start, end), the
        centre is placed half the sampled band above its start, so the
        spectrum starts at the band edge rather than showing what lies below
        it -- after a band change, say. Never so far that the signal itself
        falls outside OFFSET_REACH_SHARE: a signal near the top of a band
        wider than the sampled one keeps the usual placement.

        RECORDS WHAT SDRANGEL WAS LEFT AT, not what was asked for. If the
        centre moved and the offset then failed, SDRangel is somewhere new;
        recording the request instead would make the next poll report that
        somewhere as a click in SDRangel, and the rig would be pulled there.
        """
        if not self.is_connected or self._band is None:
            return False
        hz = int(hz)
        self._wanted = hz               # the rig's, for STARTUP_LEAD_SECONDS
        reach = int(self._band * OFFSET_REACH_SHARE)
        framed = None
        if band is not None:
            framed = int(band[0]) + self._band // 2
            framed = max(hz - reach, min(hz + reach, framed))
            # Down to a whole kHz -- see CENTRE_ROUNDING_HZ -- and not
            # below what reach allows.
            framed -= framed % CENTRE_ROUNDING_HZ
            if hz - framed > reach:
                framed += CENTRE_ROUNDING_HZ
        try:
            # FIX: a centre off a whole kHz -- left by an earlier session, or
            # set over the API -- is retuned once rather than kept, or its
            # odd Hz ride along in every offset and SDRangel's kHz dial
            # never reads true. See CENTRE_ROUNDING_HZ.
            if (framed is None and abs(hz - self._centre) <= reach
                    and self._centre % CENTRE_ROUNDING_HZ == 0):
                if self._patch_offset(hz - self._centre):
                    self._offset = hz - self._centre
            else:
                if framed is not None:
                    centre = framed
                else:
                    centre = hz - int(self._band * RETUNE_OFFSET_SHARE)
                    # FIX: down to a whole kHz -- see CENTRE_ROUNDING_HZ.
                    # Down, so the offset only grows, by under a kHz, and
                    # stays well inside OFFSET_REACH_SHARE.
                    centre -= centre % CENTRE_ROUNDING_HZ
                if centre == self._centre:
                    if self._patch_offset(hz - centre):
                        self._offset = hz - centre
                elif self._patch_centre(centre):
                    self._centre = centre
                    if self._patch_offset(hz - centre):
                        self._offset = hz - centre
        except ConnectionLost:
            self._lost()
            return False
        self.frequency = self._centre + self._offset
        self._quiet_until = time.monotonic() + SETTLE_SECONDS
        self._sync_meter()
        return self.frequency == hz

    def _fixed(self, since):
        """
        FIX (2026-11-11): whether this SDRangel is at least `since`, a
        version tuple -- so a bug fixed there needs no workaround. An
        unknown version is taken as OLD: the workarounds are harmless on a
        fixed build, and needed on an old one.
        """
        return self.sdrangel_version is not None and self.sdrangel_version >= since

    def _stale_passband_possible(self):
        """Whether this SDRangel has the WDSP write-only passband at all."""
        return not self._fixed(PASSBAND_FIXED_IN)

    @property
    def _stale_passband(self):
        """
        FIX: whether the channel driven has a write-only passband -- see
        STALE_PASSBAND_CHANNELS: the WDSP receiver, on an SDRangel before
        PASSBAND_FIXED_IN.
        """
        return (self._channel_type in STALE_PASSBAND_CHANNELS
                and self._stale_passband_possible())

    def _read_only(self, spec):
        """
        FIX: whether an adjustment can only be shown -- always, or on an
        SDRangel older than its "read_only_before" (the SSB demodulator's NR
        scheme, applied over REST from 8.1.0).
        """
        before = spec.get("read_only_before")
        return bool(spec["read_only"] or (before and not self._fixed(before)))

    def _patch_offset(self, offset):
        return self._patch_channel({"inputFrequencyOffset": int(offset)})

    def _patch_channel(self, fields):
        """
        A partial change to the channel's own settings -- with the passband
        last written riding along, for a channel whose stored passband is
        stale (see STALE_PASSBAND_CHANNELS).
        """
        if (self._stale_passband        # FIX: version-gated
                and self._written_passband is not None
                and "rfBandwidth" not in fields and "lowCutoff" not in fields):
            rf, lc = self._written_passband
            fields = dict(fields, rfBandwidth=rf, lowCutoff=lc)
        return self._client.patch(
            f"/deviceset/{self._set_index}/channel/{self._channel_index}/settings",
            {"channelType": self._channel_type, "direction": 0,
             self._channel_key: fields})

    def _patch_device(self, fields):
        """A partial change to the device's own settings."""
        return self._client.patch(
            f"/deviceset/{self._set_index}/device/settings",
            {"deviceHwType": self._hw_type, "direction": self._device_direction,
             self._hw_key: fields})

    def _patch_centre(self, centre):
        return self._client.patch(
            f"/deviceset/{self._set_index}/device/settings",
            {"deviceHwType": self._hw_type, "direction": self._device_direction,
             self._hw_key: {"centerFrequency": int(centre)}})

    # ------------------------------------------------------------------
    # Mode and filter -- the demodulator's passband
    # ------------------------------------------------------------------
    def set_mode(self, sdr_mode, width=0):
        """
        Chooses the mode -- which here is where the passband sits.

        USB and CWU put it above the tuned frequency, LSB and CWL below. SSB
        keeps the operator's low cut and sets the high cut `width` above it;
        CW centres a passband `width` wide on the CW pitch.
        """
        if MODE not in self.capabilities:
            return False
        mode = str(sdr_mode).upper()
        if mode not in ("USB", "LSB", "CWU", "CWL"):
            return False
        width = int(width) if width else self.default_filter_width(mode)
        # The WDSP receiver's automatic CW behaviour FIRST: RIT moves where
        # the passband is heard, and the meter follows both.
        self._automate_mode(mode)
        if not self._write_passband(mode, width):
            return False
        self.mode = mode
        self._sync_meter()
        return True

    # ------------------------------------------------------------------
    # The WDSP receiver's automatic behaviour, by mode -- no controls
    #
    # Decided 2026-09-27. In CW:
    #   RIT to minus the CW pitch (plus in CWL) -- the WDSP readme's trick:
    #     the signal on the tuned frequency is heard at the pitch, and sits on
    #     the channel marker. ASSUMES the rig's displayed CW frequency is the
    #     signal's own -- the open question in TODO step 5; CW_RIT is the
    #     switch if it proves otherwise.
    #   squelch type AM, the level squelch -- the voice squelch opens on
    #     speech, which CW is not;
    #   ANF off -- an automatic notch takes out any steady tone, and a CW
    #     signal is one;
    #   the CW peaking filter's peak on the rig's CW tone, within what its
    #     dialog allows (CW_PEAK_RANGE).
    # In SSB: RIT off, and squelch type Voice. FM never: the rig has no FM.
    # ------------------------------------------------------------------
    CW_RIT = True

    def _automate_mode(self, mode):
        if self._channel_type != "WDSPRx":
            return
        cw = mode.startswith("CW")
        fields = {"demod": 0}               # SSB: every rig mode is sideband
        if cw:
            pitch = int(self.cw_pitch or CW_PITCH_FALLBACK_HZ)
            low, high = CW_PEAK_RANGE
            peak = max(low, min(high, pitch))
            if peak != pitch and not self._peak_clamp_said:
                console.warn(f"[sdr] the rig's CW tone of {pitch} Hz is outside the WDSP "
                      f"peaking filter's {low}-{high} Hz; peaking at {peak}")
                self._peak_clamp_said = True
            rit = (-pitch if mode == "CWU" else pitch) if self.CW_RIT else 0
            fields.update({"rit": 1 if rit else 0, "ritFrequency": rit,
                           "squelchMode": 1, "anf": 0,
                           "cwPeakFrequency": float(peak)})
        else:
            rit = 0
            fields.update({"rit": 0, "ritFrequency": 0, "squelchMode": 0})
        try:
            ok = self._patch_channel(fields)
        except ConnectionLost:
            self._lost()
            return
        if ok:
            self._rit_hz = rit
            if cw:
                self.dsp_on["notch"] = False

    # ------------------------------------------------------------------
    # The S-meter's Channel Power channel, kept on what is heard
    #
    # Its bandwidth is CENTRED on its offset; the passband sits to one side
    # of the tuned frequency. So it is put midway between the cuts, on the
    # passband's sideband, shifted by RIT, and made as wide as the passband:
    # USB 300-3000 Hz is 1650 Hz above the channel, 2700 Hz wide. Sent only
    # when that changes; checked every poll, so a click in SDRangel's
    # waterfall or a filter dragged there moves it too.
    # ------------------------------------------------------------------
    def _sync_meter(self):
        if self._meter_index is None or self._offset is None:
            return
        wanted_offset = self._offset + self._rit_hz
        wanted = {"frequencyMode": 0}       # by offset, not absolute frequency
        if self._low is not None and self._high:
            sign = -1 if self._sideband == "L" else 1
            wanted_offset += sign * (self._low + self._high) // 2
            wanted["rfBandwidth"] = int(self._high - self._low)
        wanted["inputFrequencyOffset"] = int(wanted_offset)
        key = (wanted["inputFrequencyOffset"], wanted.get("rfBandwidth"))
        if key == self._meter_sent:
            return
        try:
            ok = self._client.patch(
                f"/deviceset/{self._set_index}/channel/{self._meter_index}/settings",
                {"channelType": METER_CHANNEL, "direction": 0, self._meter_key: wanted})
        except ConnectionLost:
            self._lost()
            return
        if ok:
            self._meter_sent = key

    def set_filter_width(self, width):
        """Narrows or widens the passband, in the current mode."""
        if FILTER not in self.capabilities or self.mode is None:
            return False
        ok = self._write_passband(self.mode, int(width))
        self._sync_meter()
        return ok

    def _passband_for(self, mode, width):
        """(low, high) magnitudes, in Hz, for a mode and a width."""
        step = PASSBAND_STEP_HZ
        width = max(step, int(round(int(width) / step)) * step)
        if mode.startswith("CW"):
            pitch = int(self.cw_pitch or CW_PITCH_FALLBACK_HZ)
            low = max(0, int((pitch - width / 2) // step) * step)
        else:
            low = int(round(int(self._ssb_low or 0) / step)) * step
        high = low + width
        # Inside the span -- see the note above SPAN_BASE_HZ. On the grid, so
        # the edge is one SDRangel's slider can show.
        if self._span_log2 is not None:
            base = SPAN_BASE_BY_CHANNEL.get(self._channel_type, SPAN_BASE_HZ)
            span = int(base / 2 ** self._span_log2) // step * step
            if high > span:
                high = span
                low = min(low, high - step)
        return low, high

    def _write_passband(self, mode, width, tries=0):
        """
        PATCHes the passband, kept inside the span -- see SPAN_BASE_HZ.
        High cut first, low cut second -- and through a low cut of 0 when
        the side changes, or on a retry: see PASSBAND_RETRIES.
        """
        low, high = self._passband_for(mode, width)
        sideband = "L" if mode in ("LSB", "CWL") else "U"
        sign = -1 if sideband == "L" else 1
        stale = self._stale_passband     # FIX: version-gated
        through_zero = tries > 0 or (self._sideband is not None
                                     and sideband != self._sideband)
        try:
            if stale:
                # Both in ONE PATCH -- see STALE_PASSBAND_CHANNELS.
                ok = self._patch_channel({"rfBandwidth": sign * high,
                                          "lowCutoff": sign * low})
            else:
                ok = ((not through_zero or self._patch_channel({"lowCutoff": 0}))
                      and self._patch_channel({"rfBandwidth": sign * high})
                      and self._patch_channel({"lowCutoff": sign * low}))
        except ConnectionLost:
            self._lost()
            return False
        if ok and stale:
            self._written_passband = (sign * high, sign * low)
        # Checked against the next read -- except where the read is stale.
        self._passband_check = (mode, width, tries) if ok and not stale else None
        if ok:
            # Recorded as written, so the next read does not report it back.
            self._sideband, self._low, self._high = sideband, low, high
            self.filter_width = high - low
            if not mode.startswith("CW"):
                self._ssb_low = low
        return ok

    def _passband_check_failed(self, rf, lc):
        """
        After a write, whether SDRangel kept the passband sent. If not, it
        is SDRangel's correction, not the operator's: sent again, up to
        PASSBAND_RETRIES times, and never reported to the rig. Returns True
        while that is going on, so the caller reads nothing into it.
        """
        if self._passband_check is None:
            return False
        mode, width, tries = self._passband_check
        sign = -1 if self._sideband == "L" else 1
        wanted = (sign * self._high, sign * self._low)
        held = (int(rf), int(lc))
        if held == wanted:
            self._passband_check = None
            return False
        if tries < PASSBAND_RETRIES:
            console.debug("sdr", f"[sdr] SDRangel holds high cut {held[0]}, low cut {held[1]} "
                  f"after being sent {wanted[0]}, {wanted[1]} for {mode}; "
                  f"sending it again")
            self._write_passband(mode, width, tries + 1)
            return True
        console.warn(f"[sdr] SDRangel will not hold high cut {wanted[0]}, low cut "
              f"{wanted[1]} for {mode}; it keeps {held[0]}, {held[1]}")
        self._passband_check = None
        # Adopted as SDRangel's, silently: reporting it would move the rig
        # because of a correction the operator never made.
        self._take_passband(rf, lc)
        return True

    def _take_passband(self, rf, lc):
        """
        Records a passband read from SDRangel. Returns (sideband changed,
        width changed). A high cut of 0 is no passband at all -- the knob
        dragged through zero -- and is ignored rather than read as a mode.
        """
        if rf == 0:
            return False, False
        sideband = "L" if rf < 0 else "U"
        low, high = abs(int(lc)), abs(int(rf))
        sideband_changed = self._sideband is not None and sideband != self._sideband
        width_changed = (self._low, self._high) != (low, high)
        self._sideband, self._low, self._high = sideband, low, high
        self.filter_width = high - low
        return sideband_changed, width_changed

    @property
    def volume_range(self):
        """FIX (2026-11-30): the volume's range in dB, for this channel."""
        return (CHANNEL_VOLUME_RANGE.get(self._channel_type)
                or getattr(self.profile, "volume_range", None))

    def set_level(self, level, value):
        """
        Sets a level SDR_Link asks for by rigctl's name. Only "AF", the
        channel's volume, in dB -- see _volume_to_db. Recorded on success,
        so the next audio poll does not report it back.
        """
        if level != "AF" or VOLUME not in self.capabilities:
            return False
        db = float(value)
        # FIX (2026-11-30): the bottom of the range is silence -- see
        # CHANNEL_VOLUME_RANGE.
        bottom = self.volume_range[0] if self.volume_range else None
        factor = 0.0 if bottom is not None and db <= bottom + 1e-6 else _db_to_volume(db)
        try:
            ok = self._patch_channel({"volume": factor})
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            self.volume = round(db, 1)
        return ok

    def get_level(self, level):
        """
        A level read fresh. Only "STRENGTH" so far -- the channel's power,
        in dB, as SDR_Link's auto-squelch asks for it.
        """
        if level != "STRENGTH" or SIGNAL not in self.capabilities:
            return None
        try:
            return self._read_report(self._set_index, self._signal_index)
        except ConnectionLost:
            self._lost()
            return None

    # FIX (2026-11-30): A GAIN IN STATES, WHOSE dB DEPEND ON THE BAND -- an
    # SDRplay RSP's LNA in SDRangel. lnaIndex, the state, is all SDRangel
    # reads back, and a state the band does not have, set over REST, left the
    # RSP deaf and SDRangel hung on Stop (Mark's RSPdx). So the gain is SET as
    # dB in lnaGain, which SDRangel turns into a valid state for the RSP and
    # band it has (-24 gave state 7 on 20 m), and READ as the state, shown as
    # dB from the device's table for the band -- the same figures as
    # SDRangel's own RF list. See "table" and "read_field" in sdr_controls.json.
    #
    # FIX (2026-12-01): AND THE TABLE IS THE MODEL'S. The RSPdx's was shown for
    # every RSP; an RSP1A's LNA on HF has 7 states (0, -6, ... -61 dB), not
    # the RSPdx's 19-20, so its figures were wrong and most 3 dB clicks did
    # nothing. SDRangel's device report names the model ("RSP1A"); see
    # _device_model. Rows are in state order -- an RSP1's are not monotonic
    # (0, -24, -19, -43), so a state is never found by sorting.
    def _rf_row(self):
        """The gain of each state, state 0 first, for this model and band; or None."""
        spec = self._rf_spec
        tables = spec.get("tables") or {}
        table = tables.get(getattr(self, "_rf_model", None)) or spec.get("table")
        if not table:
            return None
        freq = getattr(self, "_rf_freq", None) or 0
        for row in table:
            if row.get("below") is None or freq < row["below"]:
                return list(row["steps"])
        return list(table[-1]["steps"])

    def _rf_steps_raw(self):
        """The gain steps in the field's units, lowest first, for this band."""
        row = self._rf_row()
        return tuple(sorted(set(row))) if row else self._rf_spec["steps"]

    def _device_model(self, client, set_index):
        """FIX (2026-12-01): the model SDRangel's device report names, or None."""
        try:
            report = client.get(f"/deviceset/{set_index}/device/report")
        except ConnectionLost:
            raise
        except Exception:
            return None
        for block in (report or {}).values() if isinstance(report, dict) else ():
            if isinstance(block, dict) and isinstance(block.get("deviceType"), str):
                return block["deviceType"]
        return None

    def rf_gain_range(self):
        """(lowest, highest) RF gain in dB, or None without one."""
        if not self._rf_spec:
            return None
        steps = self._rf_steps_raw()
        return steps[0] / self._rf_spec["per_db"], steps[-1] / self._rf_spec["per_db"]

    @property
    def rf_gain_auto_label(self):
        """FIX (2026-11-30): what the device's AGC is called -- "LNA AGC"."""
        return (self._rf_spec or {}).get("auto_label") or "AGC"

    def rf_gain_steps(self):
        """The device's gain steps, in dB, lowest first."""
        if not self._rf_spec:
            return []
        return [step / self._rf_spec["per_db"] for step in self._rf_steps_raw()]

    def snap_rf_gain(self, db):
        """The device's nearest gain step to `db`, in dB."""
        if not self._rf_spec:
            return None
        per_db = self._rf_spec["per_db"]
        raw = min(self._rf_steps_raw(), key=lambda step: abs(step - float(db) * per_db))
        return raw / per_db

    def set_rf_gain(self, db):
        """Sets the device's RF gain, at its nearest step."""
        if RF_GAIN not in self.capabilities:
            return False
        db = self.snap_rf_gain(db)
        raw = int(round(db * self._rf_spec["per_db"]))
        try:
            ok = self._patch_device({self._rf_spec["field"]: raw})
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            self.rf_gain = db
        return ok

    def _take_rf_gain(self, hardware):
        """Records the gain and its AGC from device settings; True if either changed."""
        spec = self._rf_spec
        gain = hardware.get(spec["field"])
        auto = hardware.get(spec["auto"]) if spec.get("auto") else None
        changed = False
        # FIX (2026-11-30): a gain read back as a state -- see _rf_steps_raw.
        if spec.get("read_field"):
            if isinstance(hardware.get("centerFrequency"), (int, float)):
                self._rf_freq = hardware["centerFrequency"]
            state = hardware.get(spec["read_field"])
            row = self._rf_row() or []          # FIX (2026-12-01): in state order
            gain = row[state] if isinstance(state, int) and 0 <= state < len(row) else None
        if isinstance(gain, (int, float)):
            db = gain / spec["per_db"]
            if db != self.rf_gain:
                self.rf_gain, changed = db, True
        if auto in (0, 1, True, False) and bool(auto) != self.rf_gain_auto:
            self.rf_gain_auto, changed = bool(auto), True
        return changed

    def _read_rf_gain(self):
        """Reads the device's gain, and reports one changed in SDRangel."""
        block = self._client.get(f"/deviceset/{self._set_index}/device/settings")
        if isinstance(block, dict) and isinstance(block.get(self._hw_key), dict):
            if self._take_rf_gain(block[self._hw_key]):
                self._call(self.on_rf_gain)

    # ------------------------------------------------------------------
    # The demodulator's DSP functions -- see CHANNEL_DSP
    # ------------------------------------------------------------------
    @staticmethod
    def _dsp_table(channel_type):
        return CHANNEL_DSP.get(channel_type, {})

    def _dsp_spec(self, function):
        return self._dsp_table(self._channel_type).get(function)

    def _dsp_setting_spec(self, function, name):
        spec = self._dsp_spec(function)
        return spec["settings"].get(name) if spec else None

    def dsp_knob_names(self, function):
        """The adjustments a function's knobs show, in order."""
        spec = self._dsp_spec(function)
        if not spec:
            return []
        if "knobs" in spec:
            return spec["knobs"](self.dsp_settings.get(function, {}))
        return list(spec["settings"])

    def dsp_info(self, function, name):
        """
        What the interface needs to draw a knob: caption, kind, low, high,
        and for a choice its labels -- `short` for around the dial.
        """
        spec = self._dsp_setting_spec(function, name)
        if spec is None:
            return None
        return {key: spec[key] for key in ("caption", "kind", "low", "high",
                                           "labels", "short", "unit")}

    def dsp_defaults(self, function):
        """
        {name: default} for every adjustment of a function that has one and
        can be set -- all of them, not only the knobs on show (the SSB
        demodulator's NR shows one of three numbers, and all three reset).
        """
        spec = self._dsp_spec(function)
        if not spec:
            return {}
        held = self.dsp_settings.get(function, {})
        return {name: setting["default"] for name, setting in spec["settings"].items()
                if setting["default"] is not None and not self._read_only(setting)
                and name in held}

    def reset_dsp(self, function):
        """
        Puts a function's adjustments back to their defaults, in ONE PATCH,
        stored exactly -- a default between whole dial steps (WDSP's slope,
        3.5 dB) is not rounded to the knob's step. The switch is left as it is.
        """
        defaults = self.dsp_defaults(function)
        if not defaults:
            return False
        spec = self._dsp_spec(function)["settings"]
        fields = {spec[name]["field"]: spec[name]["store"](value)
                  for name, value in defaults.items()}
        try:
            ok = self._patch_channel(fields)
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            for name in defaults:
                stored = fields[spec[name]["field"]]
                self.dsp_settings[function][name] = spec[name]["load"](stored)
        return ok

    def dsp_range(self, function, name):
        """(lowest, highest) of an adjustment, in dial units."""
        spec = self._dsp_setting_spec(function, name)
        return (spec["low"], spec["high"]) if spec else (0, 0)

    def dsp_adjustable(self, function, name):
        """Whether an adjustment can be set from here, or is only shown."""
        spec = self._dsp_setting_spec(function, name)
        return bool(spec) and not self._read_only(spec)

    def dsp_setting_text(self, function, name, value):
        """An adjustment as the SDR's own dial shows it: "128 ms", "Medium"."""
        spec = self._dsp_setting_spec(function, name)
        value = _int(value)
        if spec is None:
            return str(value)
        if spec["text"]:
            return spec["text"](value)
        if spec["labels"]:
            labels = spec["labels"]
            return labels[value] if 0 <= value < len(labels) else str(value)
        return f"{value} {spec['unit']}".strip()

    def set_dsp_setting(self, function, name, value):
        """Sets one adjustment, within its range, in dial units."""
        spec = self._dsp_setting_spec(function, name)
        if spec is None or self._read_only(spec):   # FIX: version-gated
            return False
        if name not in self.dsp_settings.get(function, {}):
            return False
        value = _int(max(spec["low"], min(spec["high"], float(value))))
        try:
            ok = self._patch_channel({spec["field"]: spec["store"](value)})
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            self.dsp_settings[function][name] = value
        return ok

    def _take_dsp_settings(self, function, settings):
        """Records a function's adjustments from channel settings; True if any changed."""
        spec = self._dsp_spec(function)
        if not spec:
            return False
        changed = False
        held = self.dsp_settings.setdefault(function, {})
        for name, setting in spec["settings"].items():
            stored = settings.get(setting["field"])
            if isinstance(stored, (int, float)):
                # Held within the knob's range: a stored value past its end --
                # an SSB alpha of exactly 1, "infinite" smoothing, loads as 90
                # -- would put the pointer off the dial.
                value = max(setting["low"], min(setting["high"], setting["load"](stored)))
                if held.get(name) != value:
                    held[name] = value
                    changed = True
        return changed

    def set_dsp(self, function, on):
        """A DSP function -- "agc", "nr", "notch", ... -- on or off."""
        spec = self._dsp_spec(function)
        if not spec or spec["capability"] not in self.capabilities:
            return False
        try:
            ok = self._patch_channel({spec["switch"]: 1 if on else 0})
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            self.dsp_on[function] = bool(on)
        return ok

    def set_mute(self, muted):
        """The channel's own mute -- silences SDRangel and nothing else."""
        if MUTE not in self.capabilities:
            return False
        try:
            ok = self._patch_channel({"audioMute": 1 if muted else 0})
        except ConnectionLost:
            self._lost()
            return False
        if ok:
            self.muted = bool(muted)
        return ok

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    def _poll(self):
        """Reads where SDRangel is tuned, and reports a change made there."""
        self._poll_id = None
        if not self.is_connected:
            return
        try:
            self._read_frequency()
            self._sync_meter()
            if SIGNAL in self.capabilities:
                self._read_signal()
            self._polls += 1
            if (self._polls % AUDIO_POLL_EVERY == 0
                    and self.capabilities & {VOLUME, MUTE, MODE, FILTER, AGC, NR,
                                             NOTCH, NB, CW_PEAK, SQUELCH_SWITCH}):
                self._read_audio()
            if (self._polls % AUDIO_POLL_EVERY == 0
                    and RF_GAIN in self.capabilities):
                self._read_rf_gain()
            self._read_decoder()
        except ConnectionLost:
            self._lost()
            return
        self._poll_id = self.root.after(POLL_MS, self._poll)

    def _read_frequency(self):
        if time.monotonic() < self._quiet_until:
            return                      # our own change may not show yet
        located = _locate(self._client.get("/devicesets"))
        if located is None:
            if not self._missing_said:
                console.warn("[sdr] SDRangel's demodulator has gone; waiting for one")
                self._missing_said = True
            return
        set_index, channel_index, _, centre, offset, band, meter = located
        before = self.frequency
        # Rediscovered, too, when a Channel Power channel is added or
        # removed: the S-meter's source changes with it.
        if ((set_index, channel_index) != (self._set_index, self._channel_index)
                or meter != self._meter_index):
            # A different channel is now the first: find out about it before
            # reading it, so a PATCH never goes to a channel not looked at.
            if not self.discover():
                return
            centre, offset, band = self._centre, self._offset, self._band
        self._missing_said = False
        self._centre, self._offset, self._band = centre, offset, band
        hz = centre + offset

        # FIX: THE RIG LEADS WHILE SDRANGEL SETTLES -- see
        # STARTUP_LEAD_SECONDS. Nothing is reported; the rig's frequency is
        # sent again, and set_frequency records where that leaves SDRangel.
        if (hz != before and time.monotonic() < self._lead_until
                and self._wanted is not None):
            if hz != self._wanted:
                if not self._settling_said:
                    console.debug("sdr", f"[sdr] SDRangel moved to {hz} while still starting; "
                          f"sending the rig's {self._wanted} again")
                    self._settling_said = True
                self.set_frequency(self._wanted)
            else:
                self.frequency = hz
            return

        # Against the frequency BEFORE any rediscovery: a different channel
        # is a different frequency the rig should follow.
        self.frequency = hz
        if hz != before:
            self._call(self.on_frequency, hz)

    # ------------------------------------------------------------------
    # Signal
    # ------------------------------------------------------------------
    def _read_report(self, set_index, channel_index):
        """
        The channel's power from its report, in dB, or None.

        GET .../channel/{n}/report answers {"SSBDemodReport":
        {"channelPowerDB": -150}, ...} -- the block named after the channel
        type, found the same way as a settings block.
        """
        # NEVER a channel in REPORT_UNSAFE -- reading it crashes SDRangel.
        # Discovery never chooses one; this refuses one anyway.
        if channel_index is None or (channel_index == self._channel_index
                                     and self._channel_type in REPORT_UNSAFE):
            return None
        report = self._client.get(
            f"/deviceset/{set_index}/channel/{channel_index}/report")
        key = _block_key(report, "Report")
        if key is None:
            return None
        value = report[key].get("channelPowerDB")
        return float(value) if isinstance(value, (int, float)) else None

    def _read_audio(self):
        """
        Reads the channel's volume, mute and passband, and reports a change
        made in SDRangel -- so the application's controls follow its knobs.

        Compared in dB to a tenth, the precision set_level records: SDRangel
        stores the factor as a float, and 0.1 comes back 0.100000001.
        """
        block = self._client.get(
            f"/deviceset/{self._set_index}/channel/{self._channel_index}/settings")
        key = _settings_key(block)
        if key is None:
            return
        settings = block[key]
        if VOLUME in self.capabilities and isinstance(settings.get("volume"), (int, float)):
            db = round(_volume_to_db(settings["volume"]), 1)
            if db != self.volume:
                self.volume = db
                self._call(self.on_volume, db)
        if MUTE in self.capabilities and settings.get("audioMute") in (0, 1, True, False):
            muted = bool(settings["audioMute"])
            if muted != self.muted:
                self.muted = muted
                self._call(self.on_mute, muted)
        for function, spec in self._dsp_table(self._channel_type).items():
            if (spec["capability"] in self.capabilities
                    and settings.get(spec["switch"]) in (0, 1, True, False)):
                on = bool(settings[spec["switch"]])
                adjusted = self._take_dsp_settings(function, settings)
                if on != self.dsp_on.get(function) or adjusted:
                    self.dsp_on[function] = on
                    self._call(self.on_dsp, function)
        # The passband, changed at SDRangel's own knobs: the high cut dragged
        # across zero is a change of sideband -- CWU to CWL if in CW, USB to
        # LSB otherwise -- and any other move is a new width.
        # Not where the read-back is stale -- see STALE_PASSBAND_CHANNELS.
        if MODE in self.capabilities and not self._stale_passband:   # FIX: version-gated
            rf, lc = settings.get("rfBandwidth"), settings.get("lowCutoff")
            if isinstance(rf, (int, float)) and isinstance(lc, (int, float)):
                if isinstance(settings.get("spanLog2"), (int, float)):
                    self._span_log2 = int(settings["spanLog2"])
                if self._passband_check_failed(rf, lc):
                    return
                sideband_changed, width_changed = self._take_passband(rf, lc)
                if sideband_changed:
                    cw = bool(self.mode) and self.mode.startswith("CW")
                    lower = self._sideband == "L"
                    self.mode = ("CWL" if lower else "CWU") if cw else ("LSB" if lower else "USB")
                    self._call(self.on_mode, self.mode)
                if self.mode in ("USB", "LSB") and self._low is not None:
                    self._ssb_low = self._low
                if width_changed:
                    self._call(self.on_filter, self.filter_width)

    def _read_signal(self):
        """Reads the signal and reports it -- every poll, as RigctlSDR does."""
        if self._signal_index is None:
            return
        level = self._read_report(self._set_index, self._signal_index)
        if level is not None:
            self.signal = level
            self._call(self.on_signal, level)

    def _lost(self):
        self.disconnect()
        self._call(self.on_disconnect)

    @staticmethod
    def _call(callback, *args):
        if callable(callback):
            try:
                callback(*args)
            except Exception as err:
                console.warn(f"[sdr] a callback failed: {err}")
