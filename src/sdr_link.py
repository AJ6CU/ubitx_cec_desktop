#!/usr/bin/python3
"""
SDR_Link -- keeps SDR in step with the rig, in both directions.

A second transport, sitting beside uBITX_Link. It talks to SDR++ through
RigctlSDR over rigctl -- SDR++, Gqrx, sdrOxide, or a rigctld, chosen by the "SDR
Software" setting -- and connects it to the same RadioModel the
interface reads.

    rig  --reports-->  RadioModel  --follow()-->  SDR
    rig  <--commands-- uBITX_Link  <--callbacks-- SDR

TWO DIRECTIONS

  The rig leads. When the model's receive frequency or mode changes, follow()
  sends it to the SDR, so the waterfall shows what you are listening to.

  The SDR can lead too. Click a signal in the waterfall, or turn the SDR's own
  dial, and the controller's poll notices and calls back here -- and that goes
  to the RIG, as a command, like any other control. The model changes only
  when the rig confirms, which is the rule everywhere else in this
  application and holds here as well.

IT FOLLOWS THE RECEIVE ROLE, NOT THE RAW REPORT

The code this replaces sent SDR whatever frequency the rig reported as
primary (`vc_`). That goes wrong in split: to set the transmit frequency the
rig is briefly made to swap VFOs, so for a moment the primary VFO IS the
transmit one -- and SDR was retuned to the transmit frequency in the middle
of every split tuning step. Following role_frequency("rx") avoids it: the
roles are frozen for the length of that swap, and the model's notifications
are held, so follow() is not even called until it is over.

NEITHER SIDE ECHOES THE OTHER

Each direction remembers what it last passed on. A change that arrives from
SDR is recorded as already sent, so when the rig confirms it and the model
changes, follow() does not send it straight back. The controller has its own
share of this -- see its set_frequency_hz and set_mode.
"""
import console
import sys
import globalvars as gv
from time import sleep, monotonic

import sdr_launcher
import system_audio
from rigctl_sdr import RigctlSDR, VFO_AB
from rest_sdr import RestSDR
from sdr_programs import (profile_for, CW_EITHER, FILTER, VOLUME, MUTE, SQUELCH, SIGNAL,
                          AGC, NR, NOTCH, NB, CW_PEAK, SQUELCH_SWITCH, RF_GAIN,
                          BANDWIDTH, DECODER, RIT, SPLIT, SCAN_STATE)

# FIX: how long a RIT change asked of the rig because the SDR changed waits
# for the rig to confirm it. Past this the rig is taken as having said no, and
# the SDR is put back to the rig's RIT -- the rig leads. The rig answers in well
# under a second; this only stops a lost report from leaving the two apart.
RIT_CONFIRM_SECONDS = 3.0
# FIX (2026-11-10): the same wait for a split asked of the rig from the SDR.
SPLIT_CONFIRM_SECONDS = 3.0

# A mode asked of the rig because the SDR changed is PENDING until the rig
# reports it. Meanwhile the rig's older mode is not pushed back to the SDR:
# drag SDRangel's high cut to USB and back to LSB inside a second, and the
# rig's late confirmation of USB used to be sent to SDRangel as the rig's
# choice, leaving both in USB. Given up after this long, in case the rig
# never takes it.
RIG_MODE_PENDING_SECONDS = 2.0


# How long to let the operating system take the SDR device back after the
# program holding it has gone. Claimed again too quickly, the new program
# finds it still busy.
DEVICE_RELEASE_SECONDS = 1.0

# FIX (2026-11-06): a VFO chosen in the SDR waits this long for the rig to
# switch with it. Past this the rig is taken as having said no (transmitting,
# say) and the SDR is put back on the rig's VFO -- the rig leads.
VFO_CONFIRM_SECONDS = 2.0

# FIX (2026-11-08): IN SPLIT THE FIRMWARE SWAPS VFOs TO TRANSMIT. KD8CEC's
# startTx makes the other VFO active while it transmits and swaps back after
# (ubitx_20.ino), and it reports the swap BEFORE it reports transmitting.
# Followed, the SDR jumped to the transmit VFO every time the key went down
# (Mark). So with split on, a change of the rig's VFO waits this long for a
# transmit to show; while transmitting in split the SDR stays where it was.
SPLIT_TX_GRACE_SECONDS = 0.4

# FIX (2026-11-08): RIT IS THE RIG'S AROUND A VFO SWITCH. Brown keeps ONE RIT
# for both VFOs and leaves it on when its VFO changes; the rig turns RIT off
# on a switch and the app puts back each VFO's own (uBITX_Link._rit_saved).
# The SDR's RIT read in the meantime is its OLD VFO's -- pushed at the rig, it
# put A's RIT on B (Mark). So for this long after the receive VFO changes, a
# RIT -- or a frequency -- seen in the SDR is not asked of the rig; the SDR is
# given the rig's.
VFO_RIT_QUIET_SECONDS = 4.0

# FIX (2026-12-15): LATE CONFIRMATIONS FROM THE RIG (docs/PANO.md, Fix 1).
# Tuned twice in the SDR faster than the uBITX answers -- two quick clicks on
# the waterfall, or a scanner stepping in the SDR -- the rig's report of the
# FIRST frequency arrives after the second was asked. follow() saw a receive
# frequency that was not the latest sent, took it for a move made at the rig,
# and sent it to the SDR: the SDR bounced back to the first click, and an SDR
# scan was stopped (SDRoxide's PANO, Mark, 2026-11-19/20). So the frequencies
# asked of the rig from the SDR in the last ASKED_WINDOW_SECONDS are kept, and
# a report of one of them that is not the latest is the rig catching up, not
# the operator: it is not sent back. The list is cleared when the latest is
# confirmed. Past the window the rig leads again, so a rig that never reaches
# the latest (refused, a band limit) is followed as before.
ASKED_WINDOW_SECONDS = 1.5


class SDR_Link:
    """Keeps SDR++ and the rig in step through the shared RadioModel."""

    def __init__(self, root, model, rig):
        """
        Args:
            root: The Tk root, for the controller's polling loop.
            model: The RadioModel shared with the interface.
            rig: The uBITX_Link. Changes made in SDR++ are sent to the rig
                through it, so the rig confirms them like any other command.
        """
        self.root = root
        self._model = model
        self._rig = rig
        # WHICH SDR, from the "SDR Software" setting -- SDR++, Gqrx or a
        # plain rigctld. The profile says how it names modes and what it is
        # known not to do; the controller finds out the rest at connect.
        self.profile = profile_for(gv.config.get_sdr_software())
        self.controller = self._transport_for(self.profile)

        # What was last passed to SDR++. Compared on every follow() so only a
        # real change is sent, and set when SDR++ leads so its own change is
        # not sent straight back once the rig confirms it.
        self._sent_hz = None
        self._sent_mode = None
        self._sent_vfo = None           # FIX (2026-11-06): see _follow_vfos
        self._sent_other_hz = None
        self._vfo_pending = None
        self._rig_mode_asked = None     # see RIG_MODE_PENDING_SECONDS
        self._rig_mode_asked_at = 0.0
        # FIX: RIT. The offset last given the SDR, and a change the SDR asked
        # of the rig that the rig has not confirmed yet -- see _from_sdr_rit.
        self._sent_rit = None
        self._rit_asked = None
        self._rit_rx_asked = None
        self._sent_split = None         # FIX (2026-11-10): see _follow_split
        self._split_asked = None
        # FIX: a QSY made in the SDR with RIT on, waiting for the rig to
        # leave RIT -- see _from_sdr_frequency.
        self._qsy = None
        # FIX (2026-12-15): frequencies asked of the rig from the SDR, with
        # when -- see ASKED_WINDOW_SECONDS.
        self._asked_hz = []

        # Called with True or False when the connection comes or goes, so
        # the interface can say so. Set by the owner.
        self.on_status = None
        # THE PROGRAM THIS APPLICATION STARTED, if it started one. An SDR
        # that was already running is the operator's: it is attached to and
        # left running. Only what is held here is ever closed -- see
        # close_program() and disconnect().
        self._program = None
        self._waiting_for_program = None
        # Called with no arguments when the SDR's own volume or mute changes
        # in the SDR itself, so the interface can move its controls to match.
        self.on_audio = None
        # Called with no arguments when a new signal reading arrives -- five
        # times a second where the SDR reports one. The interface redraws the
        # meter alone, not the whole window.
        self.on_signal = None
        # FIX (2026-11-10): THE OPERATOR'S S-METER SCALE, 1.0 as it was --
        # set by the window from Setup > SDR settings (0-200 %). See s_units.
        self.s_meter_scale = 1.0
        # Asked before closing or forcing another program -- see
        # _close_for_switch. Each is called with the program's name and
        # answers True to go ahead. Nothing here opens a window: this link
        # says what it needs and the interface decides how to ask.
        self.on_needs_force = None      # ours, and it will not close
        self.on_needs_closing = None    # theirs, and it holds the device
        # The computer's mute, as this application last set it -- the state
        # used when the SDR has no mute of its own.
        self._system_muted = False

        # The CW decoder -- see _set_decoding. Called with each piece of
        # decoded text. Set by the owner.
        self.on_decoded = None
        self._decoding = False
        self._decode_saved = None       # what decoding changed, to put back

        # Volume changes wait for the slider to settle -- see set_volume.
        self._pending_volume = None
        self._volume_timer = None

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------
    @property
    def connected(self):
        return bool(self.controller.is_connected)

    def _transport_for(self, profile):
        """
        The code that drives this program, chosen by the protocol its entry
        names.

        "rigctl" for SDR++, Gqrx and rigctld; "rest" for SDRangel's own API
        -- a second class, not a variation on the first: it addresses device
        sets and channels by index and needs a discovery step to find the
        right demodulator. The entry says WHICH transport; how each works is
        code.
        """
        if profile.protocol in ("rigctl", "none"):
            return RigctlSDR(self.root, profile)
        if profile.protocol == "rest":
            return RestSDR(self.root, profile)
        console.warn(f"[sdr] {profile.name} speaks {profile.protocol}, which this "
              f"version cannot drive yet")
        return RigctlSDR(self.root, profile_for("none"))

    def reload_profile(self):
        """
        Reads which SDR program the settings now name, and prepares for it.

        The link object STAYS THE SAME. Controls are bound to its methods
        when the window is built -- the squelch's A and R among them -- so
        replacing it on a change of program would leave those buttons calling
        an object nobody else uses. This only changes what connect() will
        talk to.

        THE OLD PROGRAM IS DEALT WITH FIRST, and by the same rule as closing:
        one this application started is stopped, disconnected and asked to
        quit; one that was already running keeps its receiver and only loses
        the connection. Changing from an SDR++ this application started to
        Gqrx would otherwise leave that SDR++ running with nothing holding
        it -- it would never be closed, by anything, for the rest of the
        session.

        The program being closed is the OLD one, which is why a Started
        carries its own profile: by the time it is asked to quit, this
        object's profile is the new program's.
        """
        wanted = profile_for(gv.config.get_sdr_software())
        if wanted.key == self.profile.key and self.connected:
            return                      # the same program; nothing to change

        self._close_for_switch(wanted)
        self.profile = wanted
        self.controller = self._transport_for(self.profile)
        self.controller.on_frequency = self._from_sdr_frequency
        self.controller.on_mode = self._from_sdr_mode
        self.controller.on_filter = self._from_sdr_filter
        self.controller.on_rit = self._from_sdr_rit   # FIX: one hook, not five
        self.controller.on_bandwidth = lambda span: self._audio_changed()
        self.controller.on_split = self._from_sdr_split
        self.controller.on_vfo = self._from_sdr_vfo      # FIX (2026-11-06)
        self.controller.on_swap = self._from_sdr_swap    # FIX (2026-11-08)
        self.controller.on_volume = lambda level: self._audio_changed()
        self.controller.on_mute = lambda muted: self._audio_changed()
        self.controller.on_dsp = lambda function: self._audio_changed()
        self.controller.on_rf_gain = lambda: self._audio_changed()
        self.controller.on_squelch = lambda level: self._audio_changed()
        self.controller.on_signal = lambda level: self._signal_changed()
        self.controller.on_decoded = self._decoded_text
        self.controller.on_disconnect = self._lost
        self.controller.on_scanning = self._from_sdr_scanning   # FIX (2026-12-15)
        self._sent_hz = None            # FIX: was _sent_frequency, which nothing reads
        self._sent_mode = None
        self._sent_vfo = None           # FIX (2026-11-06): see _follow_vfos
        self._sent_other_hz = None
        self._vfo_pending = None
        self._sent_rit = None
        self._rit_asked = None
        self._rit_rx_asked = None
        self._sent_split = None         # FIX (2026-11-10): see _follow_split
        self._split_asked = None
        self._qsy = None
        self._asked_hz = []             # FIX (2026-12-15): see ASKED_WINDOW_SECONDS
        self._rig_mode_asked = None     # see RIG_MODE_PENDING_SECONDS
        self._rig_mode_asked_at = 0.0
        console.debug("sdr", f"[sdr] now set up for {self.profile.name}")

    @property
    def started_here(self):
        """Whether this application started the SDR program it is talking to."""
        return self._program is not None

    @property
    def capabilities(self):
        """
        What this SDR can do, found out at connect -- see sdr_programs for
        the names. Empty when not connected. The interface greys out what is
        missing.
        """
        return self.controller.capabilities

    def connect(self, quiet=False):
        """
        FIX (2026-11-30): quiet -- a failure not said. connect_when_ready
        tries a dozen times while the program starts, so "could not reach"
        came out before SDRangel was even up (Mark); it says why once,
        when it gives up.

        Connects to the SDR at the configured address, finds out what it can
        do, and brings it into step.

        Returns:
            True if connected. False if it could not be reached -- it may not
            be running, or its remote control may be switched off.
        """
        # "No SDR" is a setting, not a failure: nothing is tried, and the
        # interface greys what an SDR would have served.
        if not gv.config.sdr_enabled():
            console.debug("sdr", "[sdr] no SDR selected in the settings")
            self._report(False)
            return False

        host = gv.config.get_sdr_host()
        port = int(gv.config.get_sdr_port())

        if self.connected:
            self.controller.disconnect()

        self.controller.on_frequency = self._from_sdr_frequency
        self.controller.on_mode = self._from_sdr_mode
        self.controller.on_filter = self._from_sdr_filter
        self.controller.on_rit = self._from_sdr_rit   # FIX: one hook, not five
        self.controller.on_bandwidth = lambda span: self._audio_changed()
        self.controller.on_split = self._from_sdr_split
        self.controller.on_vfo = self._from_sdr_vfo      # FIX (2026-11-06)
        self.controller.on_swap = self._from_sdr_swap    # FIX (2026-11-08)
        self.controller.on_volume = lambda level: self._audio_changed()
        self.controller.on_mute = lambda muted: self._audio_changed()
        self.controller.on_dsp = lambda function: self._audio_changed()
        self.controller.on_rf_gain = lambda: self._audio_changed()
        self.controller.on_squelch = lambda level: self._audio_changed()
        self.controller.on_signal = lambda level: self._signal_changed()
        self.controller.on_decoded = self._decoded_text
        self.controller.on_disconnect = self._lost
        self.controller.on_scanning = self._from_sdr_scanning   # FIX (2026-12-15)

        if not self.controller.connect(host, port):
            # RestSDR says why; rigctl can only fail to answer. "Nothing to
            # tune" is said by the transport itself, once.
            failure = getattr(self.controller, "last_failure", "unreachable")
            if quiet:
                console.debug("sdr", f"[sdr] {self.profile.name} not ready yet ({failure})")
            elif failure == "unreachable":
                console.warn(f"[sdr] could not reach {self.profile.name} at {host}:{port}")
            elif failure == "nothing to tune":
                console.warn(f"[sdr] {self.profile.name} is answering but offers nothing "
                             f"to tune -- is the SDR device there, with an SSB demodulator?")
            self._report(False)
            return False

        self.controller.start()

        # Forget what was sent before, so the rig's current state is pushed
        # in full rather than compared against a previous connection.
        self._sent_hz = None
        self._sent_mode = None
        self._sent_vfo = None           # FIX (2026-11-06): see _follow_vfos
        self._sent_other_hz = None
        self._vfo_pending = None
        self._sent_rit = None
        self._rit_asked = None
        self._rit_rx_asked = None
        self._sent_split = None         # FIX (2026-11-10): see _follow_split
        self._split_asked = None
        self._qsy = None
        self._asked_hz = []             # FIX (2026-12-15): see ASKED_WINDOW_SECONDS
        self._rig_mode_asked = None     # see RIG_MODE_PENDING_SECONDS
        self._rig_mode_asked_at = 0.0
        self.follow()

        console.debug("sdr", f"[sdr] connected to {self.profile.name} at {host}:{port}; "
              f"it can do: {', '.join(sorted(self.capabilities))}")
        self._report(True)

        # ASK AGAIN SHORTLY. A program still starting accepts a connection
        # before its remote control is fully up, and answers "l ?" with
        # nothing -- which discovery takes as final, greying out volume,
        # squelch and the signal for the whole session. That is the ordinary
        # case when this application started the program itself.
        #
        # HERE, not in the callers: pressing Connect on the Setup page calls
        # this directly, so a second look scheduled only by connect_when_ready
        # never happened -- which is exactly when the fault was seen.
        self.root.after(self.CAPABILITY_RECHECK_MS, self.recheck_capabilities)
        return True

    def shutdown(self):
        """
        Everything this application should do about the SDR as it closes.

        One call, because the ORDER is the whole point -- see close_program.
        A program this application started is stopped, disconnected and asked
        to quit, in that order; one that was already running keeps its
        receiver and only loses the connection.
        """
        # SAYS WHAT IT IS DOING, because the interesting case is the one
        # where it does nothing: a closing application that prints not a word
        # about the SDR gives no way to tell "left it alone deliberately"
        # from "thought there was nothing to close".
        console.debug("sdr", f"[sdr] closing: started by us = {self.started_here}, "
              f"connected = {self.connected}")
        # FIX (2026-12-23): closing mid-transmission leaves the SDR as found.
        self._restore_tx_gain()
        if self.started_here:
            self.close_program()
            return
        console.debug("sdr", f"[sdr] {self.profile.name} was not started here; leaving it running")
        self.disconnect()

    def disconnect(self):
        """
        Closes the connection.

        DOES NOT STOP THE SDR'S RECEIVER unless this application started it.
        It used to, always -- the SDR++ controller had done so since before
        there was a reason -- and with Gqrx the effect was plain: quitting
        the panel, changing SDR, or even pressing Connect (which disconnects
        first) sent "U DSP 0" and left Gqrx with no waterfall and no audio
        until its play button was pressed.

        An SDR the operator started is theirs. When this application learns
        to launch one -- see TODO -- it will stop that one, and only that
        one; `started_here` is what will say so.
        """
        if self.connected:
            # ITS RECEIVER IS NOT TOUCHED HERE, even for a program this
            # application started. Closing it is close_program()'s job, and
            # that asks the application to quit, which stops its own
            # receiver properly and writes its settings. Stopping the DSP
            # first and then closing the window is two shutdowns racing --
            # and Gqrx is fragile about how it is shut down: an unclean exit
            # leaves its configuration half-written.
            self.controller.disconnect()
        self._report(False)

    # -- starting the program ------------------------------------------------
    def start_program(self):
        """
        Makes sure the SDR program is running, if autostart is on.

        Attaches to one already running -- the operator's, left alone when
        this closes -- or starts one, which becomes ours to close.

        Returns a sentence for the interface, or "" when there was nothing to
        do.
        """
        if not gv.config.sdr_enabled():
            return ""
        if str(gv.config.get_SDR_Autostart()) not in ("1", "True", "true"):
            return ""
        if self.started_here and self._program.is_running():
            return ""                   # already ours, still running

        if sdr_launcher.running_process(self.profile) is not None:
            console.debug("sdr", f"[sdr] {self.profile.name} is already running; "
                  f"attaching to it and leaving it running on exit")
            return f"{self.profile.name} is already running"

        handle, note = sdr_launcher.start(self.profile, gv.config.get_sdr_path())
        console.debug("sdr", f"[sdr] {note}")
        if handle is None:
            return note
        self._program = handle
        return note

    def close_program(self, force_if_needed=False):
        """
        Closes the SDR program IF this application started it.

        An instance that was already running was never held, so it cannot be
        closed by mistake: there is nothing here to close it with.
        """
        if self._program is None:
            console.debug("sdr", "[sdr] nothing to close -- no program is held")
            return True

        # THE ORDER MATTERS, and getting it wrong is what broke Gqrx.
        #
        # 1. Stop its receiver, so nothing is streaming.
        # 2. Close our socket, so its remote control has no client.
        # 3. Only then ask it to quit.
        #
        # Asking it to quit with our connection still open leaves its server
        # thread holding a live client while the application tries to shut
        # down -- which is what "Gqrx quit unexpectedly" and a configuration
        # that forgot which SDR was in use looked like. Nothing in flight,
        # then the request.
        if self.connected:
            self.controller.stop()
            self.controller.disconnect()

        running = self._program.is_running()
        console.debug("sdr", f"[sdr] asking {self._program.profile.name} to quit "
              f"(still running = {running}, process id = {self._program.pid})")
        closed, note = sdr_launcher.stop(self._program,
                                         force_if_needed=force_if_needed)
        console.debug("sdr", f"[sdr] {note or ('it had already gone' if closed else 'it is still there')}")
        # Let go either way: a program left running is the operator's to
        # close, and holding a handle would only tempt a later version into
        # forcing it.
        self._program = None
        return closed

    def recheck_capabilities(self):
        """
        Asks the SDR again what it can do, a few seconds after connecting.

        A PROGRAM STILL STARTING ANSWERS BADLY. Its remote control accepts a
        connection before everything behind it is ready, so "l ?" can come
        back empty or refused -- and discovery, taking that as final, greys
        out volume, squelch and the signal for the whole session. Connecting
        the moment the port opens, which is what autostart does, makes this
        the normal case rather than a rare one.

        Cheap to repeat: a handful of short questions. Anything gained is
        reported so the interface can light up what it had greyed.
        """
        if not self.connected:
            return
        before = set(self.capabilities)
        # FIX (2026-11-22): what discovery READS, as well as what it finds
        # the SDR can do. Asked again, discovery also re-reads the SDR's mute,
        # volume, squelch, RF gain and listening aids -- and sets them on the
        # controller without a word. A program still starting answers its
        # defaults first (Brown: unmuted), so when its saved state (muted)
        # arrived by the recheck, the controller held it, the poll then saw
        # no change to report, and the interface kept showing it unmuted
        # (Mark, 2026-11-22). Compared before and after, and said if changed.
        heard_before = self._audio_state()
        try:
            self.controller.discover()
        except Exception as err:
            console.warn(f"[sdr] asking {self.profile.name} again failed: {err}")
            return
        gained = set(self.capabilities) - before
        if gained:
            console.debug("sdr", f"[sdr] {self.profile.name} can also do: {', '.join(sorted(gained))}")
            self._report(self.connected)
        elif self._audio_state() != heard_before:
            self._audio_changed()

    def _audio_state(self):
        """What discovery reads of the SDR's audio, for comparing."""
        c = self.controller
        return tuple(repr(getattr(c, name, None)) for name in
                     ("muted", "volume", "squelch", "rf_gain", "dsp_on", "dsp_settings"))

    def _close_for_switch(self, wanted):
        """
        Clears the way for another SDR program.

        AN SDR DONGLE BELONGS TO ONE PROGRAM AT A TIME, so whatever is using
        it has to go before the next one can start -- there is nothing to
        switch to otherwise. That applies to a program this application
        started AND to one the operator started themselves, which is the case
        that was missed: switching away from a Gqrx they had opened merely
        disconnected from it, Gqrx kept the device, and the program they had
        just chosen could not open it. The switch failed quietly.

        WHOSE IT IS DECIDES WHAT IS ASKED:

          * ours, and it closes when asked -- done, no question;
          * ours, and it refuses -- the operator is asked before it is
            forced, since forcing can cost it its settings;
          * THEIRS -- the operator is asked before it is closed at all. They
            opened it; it is not this application's to close on a whim.

        With nobody to ask, nothing is closed and the switch fails honestly
        rather than taking a liberty.
        """
        leaving = self.profile
        ours = self.started_here
        started = self._program

        if self.connected:
            self.controller.stop()
            self.controller.disconnect()

        if not ours:
            # Is one of theirs actually holding the device? Switching from
            # "none", or from a program that is not running, needs nothing.
            process = sdr_launcher.running_process(leaving)
            if process is None or leaving.key == "none" or leaving.key == wanted.key:
                return True
            name = leaving.name
            if not (callable(self.on_needs_closing) and self.on_needs_closing(name)):
                console.warn(f"[sdr] {name} is yours and is left running; it holds the "
                      f"SDR device, so {wanted.name} may not be able to start")
                return False
            started = sdr_launcher.Started(leaving,
                                           pid=getattr(process, "pid", None))

        closed, note = sdr_launcher.stop(started)
        if note:
            console.debug("sdr", f"[sdr] {note}")

        if not closed:
            name = started.profile.name
            if callable(self.on_needs_force) and self.on_needs_force(name):
                closed, note = sdr_launcher.stop(started, force_if_needed=True)
                console.debug("sdr", f"[sdr] {note}")
            else:
                console.warn(f"[sdr] {name} is still running and holds the SDR device; "
                      f"{wanted.name} may not be able to start")

        self._program = None
        if closed:
            sleep(DEVICE_RELEASE_SECONDS)   # let the device come free
        return closed

    def connect_when_ready(self, attempts=12, wait_ms=1500):
        """
        Keeps trying to connect while the SDR program starts up.

        A freshly started SDR takes seconds to open its remote control, so a
        single attempt straight after launching always fails. This tries
        again on a timer -- not in a loop, which would freeze the window for
        the whole wait.
        """
        if self.connected:
            return
        if self.connect(quiet=True):
            # FIX (2026-12-01): a program started here may have come to the
            # front as it opened (Mark, on the Mac: its menu bar, not ours);
            # once it answers, this program is put back in front, once.
            if self.started_here and sys.platform == "darwin":
                import mac_app_name
                mac_app_name.bring_to_front()
            return                      # connect() looks again by itself
        if attempts <= 1:
            if getattr(self.controller, "last_failure", None) == "nothing to tune":
                console.warn(f"[sdr] {self.profile.name} is running but never offered "
                      f"anything to tune; giving up for now. Check its window: "
                      f"is the SDR device there, with an SSB demodulator?")
            else:
                console.warn(f"[sdr] {self.profile.name} did not answer; giving up for now")
            return
        self._waiting_for_program = self.root.after(
            wait_ms, lambda: self.connect_when_ready(attempts - 1, wait_ms))

    def _lost(self):
        """The controller found the connection gone -- SDR++ closed, say."""
        self._decoding, self._decode_saved = False, None
        self._tx_saved_gain = None          # FIX (2026-12-23): nothing left to restore it on
        console.warn(f"[sdr] lost the connection to {self.profile.name}")
        self._report(False)

    def _report(self, connected):
        if callable(self.on_status):
            try:
                self.on_status(connected)
            except Exception as err:
                console.warn(f"[sdr] status callback failed: {err}")

    # ------------------------------------------------------------------
    # Rig to SDR++
    # ------------------------------------------------------------------
    def follow(self):
        """
        Sends SDR++ the receive frequency and mode, if either has changed.

        Called whenever the model changes. Cheap when nothing has moved --
        two comparisons -- which matters, because the model changes for
        reasons that have nothing to do with the SDR: a meter reading, the
        split button, a mode on the other VFO.
        """
        if not self.connected:
            return

        # FIX (2026-12-23): the SDR's gain down while the rig transmits -- see
        # _quiet_on_transmit.
        self._quiet_on_transmit()
        # FIX (2026-12-25): the calibration has the SDR -- see begin_calibration.
        if getattr(self, "_calibrating", False):
            return

        # FIX (2026-11-08): note a change of the receive VFO, from wherever --
        # see VFO_RIT_QUIET_SECONDS.
        rx_vfo = self._model.rx_vfo
        if rx_vfo != getattr(self, "_last_rx_vfo", None):
            self._last_rx_vfo = rx_vfo
            self._vfo_switch_at = monotonic()

        # FIX (2026-11-06): THE SDR'S VFOs AS THE RIG'S -- see _follow_vfos.
        # While a VFO chosen in the SDR waits for the rig, the rig's receive
        # is still the OLD VFO's: sending it would undo the choice.
        if not self._follow_vfos():
            return

        hz = self._model.role_frequency("rx")
        if self._qsy_waiting():
            # FIX: a QSY from the SDR is under way. Until the rig is there,
            # the model holds where the rig WAS -- and sending that would put
            # the SDR back where the operator just left.
            pass
        elif hz and hz == self._sent_hz:
            # FIX (2026-12-15): the latest asked is confirmed; any older ones
            # still on their way are no longer late -- see _late_confirmation.
            self._asked_hz = []
        elif hz and self._late_confirmation(hz):
            # FIX (2026-12-15): the rig catching up with an earlier request
            # from the SDR, not a move made at the rig -- see
            # ASKED_WINDOW_SECONDS. Sent back, it undid the newer one.
            pass
        elif hz and hz != self._sent_hz:
            self._sent_hz = hz
            # After a band change, the new band FRAMED -- see frame_band.
            band = self._framing_for(hz)
            if band is not None:
                # FIX: less the RIT offset here too -- the SDR is sent the base
                # either way. FIX (2026-11-11): only an SDR with RIT -- see
                # _sdr_tuning().
                self.controller.set_frequency(self._sdr_tuning(hz), band=band)
            else:
                self.controller.set_frequency(self._sdr_tuning(hz))

        self._follow_rit()
        self._follow_split()            # FIX (2026-11-10)

        rig_mode = self._model.mode_of(self._model.rx_vfo)
        if self._rig_mode_asked is not None:
            waited = monotonic() - self._rig_mode_asked_at
            if rig_mode == self._rig_mode_asked or waited > RIG_MODE_PENDING_SECONDS:
                self._rig_mode_asked = None
            else:
                # The rig has not caught up with what the SDR asked for; its
                # current mode is older than the SDR's, so it is not sent.
                return
        # The SDR's own name for the mode -- SDR++ has one CW, Gqrx two.
        sdr_mode = self.profile.to_sdr.get(rig_mode)
        if sdr_mode and sdr_mode != self._sent_mode:
            previous = self._sent_mode
            self._sent_mode = sdr_mode
            # Out of CW, the decoder stops -- its filter is the new mode's.
            if self._decoding and not str(rig_mode).upper().startswith("CW"):
                self._set_decoding(False, restore_filter=False)
            # Between SSB and CW, the new mode's own default width: a 2600 Hz
            # SSB filter carried into CW lets in everything around the
            # signal. The defaults come from the configuration.
            #
            # Within one kind -- LSB to USB, CWL to CWU -- the width the
            # operator had is KEPT: only the sideband changed, and resetting
            # it undid an adjustment for no reason.
            same_kind = (previous is not None
                         and ("CW" in str(previous).upper()) == ("CW" in str(sdr_mode).upper()))
            width = self.controller.filter_width if same_kind else None
            if not width:
                width = self.controller.default_filter_width(sdr_mode)
            # The rig's CW tone, for a transport that places a CW passband
            # round it (RestSDR). Others have no such attribute and ignore it.
            if hasattr(self.controller, "cw_pitch"):
                self.controller.cw_pitch = getattr(self._model, "cw_tone", None)
            self.controller.set_mode(sdr_mode, width)
            if FILTER in self.capabilities:
                self._set_model_filter(self.controller.filter_width)
    # ------------------------------------------------------------------
    # SDR++ to rig
    # ------------------------------------------------------------------
    def _from_sdr_frequency(self, hz):
        """
        Tuned in SDR++ -- a click on the waterfall, or its own dial.

        Sent to the rig as a receive frequency. Recorded as sent first, so
        that when the rig confirms it and follow() runs, it is not sent back.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        hz = int(hz)
        # FIX (2026-12-15): A STEP OF THE SDR'S OWN SCANNER, not the operator
        # tuning -- see _from_sdr_scanning. Not asked of the rig, and
        # _sent_hz is left alone: set to the scan's step, follow() would see
        # the rig "move" away from it and send the rig's frequency back,
        # which stops the scan. FIRST, before the VFO checks below, which
        # clear _sent_hz.
        if self._sdr_scanning():
            return
        # FIX (2026-11-06): a VFO switch in the SDR changes its frequency
        # too -- to the other VFO's. That is not a QSY: while the rig is
        # switching, the reading is the other VFO's and is ignored.
        if getattr(self, "_vfo_pending", None) is not None:
            return
        # FIX (2026-11-08): NOR JUST AFTER ONE. Switched from the SDR, its
        # frequency moves several times as the rig switches and puts that
        # VFO's RIT back (to the base, then to base + offset), and the SDR
        # reports each a little late. Taken for a tune, it was a QSY -- and a
        # QSY clears RIT, so RIT vanished after a switch made in Brown (Mark).
        # Not believed for VFO_RIT_QUIET_SECONDS; the rig's is sent instead.
        if monotonic() - getattr(self, "_vfo_switch_at", -1e9) < VFO_RIT_QUIET_SECONDS:
            self._sent_hz = None
            return
        if self._qsy is not None:
            # Moved again while RIT is being cleared: the latest place wins.
            self._qsy = (hz, monotonic(), False)
            self._sent_hz = hz
            return
        if hz == self._sent_hz:
            return
        self._sent_hz = hz
        if self._model.rit:
            # FIX: A QSY CLEARS RIT. RIT is for the station being worked --
            # one that has drifted, or is a little off -- so moving somewhere
            # else means a different station, and the offset no longer
            # applies. Keeping it is not possible in one step anyway: the rig
            # has no command to move the frequency RIT holds.
            #
            # IN ORDER, because the rig's leaving RIT sends receive back to the
            # base (uBITX_Link._leave_rit): RIT off first, and only once the
            # rig has said so, the new frequency -- see _qsy_waiting.
            self._qsy = (hz, monotonic(), False)
            self._rig.toggle_rit_for_operator()   # the firmware's RIT, in split too (2027-01-01)
            return
        # FIX (2026-12-15): noted, so the rig's late report of it is known --
        # see ASKED_WINDOW_SECONDS. Exactly what follow() compares:
        # role_frequency("rx"), which with RIT off (this path) is hz.
        # getattr: a link made without __init__ (the tests) has none yet.
        self._asked_hz = getattr(self, "_asked_hz", []) + [(hz, monotonic())]
        self._rig.set_role_frequency("rx", hz)

    def _late_confirmation(self, hz):
        """
        FIX (2026-12-15): True if the rig's receive frequency `hz` is one
        asked of it from the SDR within ASKED_WINDOW_SECONDS that is NOT the
        latest -- the rig catching up, not the operator. See
        ASKED_WINDOW_SECONDS.
        """
        if self._sent_hz is None:
            return False                # the rig leads anyway
        now = monotonic()
        self._asked_hz = [(f, at) for f, at in getattr(self, "_asked_hz", [])
                          if now - at <= ASKED_WINDOW_SECONDS]
        return any(f == hz for f, _ in self._asked_hz) and hz != self._sent_hz

    def _sdr_scanning(self):
        """FIX (2026-12-15): True while the SDR's own scanner runs -- see SCAN_STATE."""
        return (SCAN_STATE in self.capabilities
                and bool(getattr(self.controller, "scanning", False)))

    def _from_sdr_scanning(self, on):
        """
        FIX (2026-12-15): THE SDR'S OWN SCANNER started or stopped (Brown's
        `u SCANNING`, PR #769).

        While it runs, its steps are not the operator tuning: the rig is left
        where it was and nothing is sent back -- see _from_sdr_frequency and
        _from_sdr_mode. Before, the rig was dragged to every step, and a late
        confirmation sent back stopped the scan (docs/PANO.md).

        When it stops, WHERE IT STOPPED IS TAKEN AS THE OPERATOR'S CHOICE: the
        rig is asked for the SDR's frequency and mode, as if the operator had
        tuned there. A scan is stopped to listen to what it found -- or by a
        click on the waterfall, which is a tune anyway. To decide at the
        station (Mark): whether the rig should rather stay where it was.

        Tuning the rig during a scan still reaches the SDR (follow), which
        stops the scan in Brown: the operator took over.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        console.debug("sdr", f"[sdr] {self.profile.name}'s scan "
                             f"{'started -- the rig stays put' if on else 'stopped'}")
        if on:
            return
        c = self.controller
        if c.mode:
            self._from_sdr_mode(c.mode)
        if c.frequency:
            self._from_sdr_frequency(c.frequency)

    def _qsy_waiting(self):
        """
        Moves a QSY on by one step if the rig is ready; True while it lasts.

        Steps: the rig leaves RIT; the new frequency is asked for; the rig
        reports it. Past RIT_CONFIRM_SECONDS from the last step it is given
        up, and the rig leads -- the SDR is sent where the rig is.
        """
        if self._qsy is None:
            return False
        target, at, asked = self._qsy
        m = self._model
        if monotonic() - at > RIT_CONFIRM_SECONDS:
            console.warn(f"[sdr] the rig did not reach {target} -- following the rig")
            self._qsy = None
            self._sent_hz = None
            return False
        if m.rit:
            return True                       # still leaving RIT
        if not asked:
            self._qsy = (target, monotonic(), True)
            self._rig.set_role_frequency("rx", target)
            return True
        if m.role_frequency("rx") == target:
            self._qsy = None                  # there; _sent_hz is already target
            return False
        return True

    def _from_sdr_mode(self, sdr_mode):
        """
        A mode chosen in SDR++.

        LSB and USB pass straight through. CW needs a sideband the rig can
        use: if the rig is already in CW its choice is kept, so moving
        between CW and CW in SDR++ never flips CWL to CWU; only coming from
        SSB does the band decide.

        Modes the rig cannot do -- AM, FM and the rest -- are NOT passed on.
        The code this replaces forced the rig to USB and warned with a dialog
        on every poll, which changed the transmitter because of a listening
        choice. Now SDR++ can be left in AM to listen while the rig keeps
        its own mode.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        sdr_mode = str(sdr_mode).upper()
        # FIX (2026-12-15): a MEM scan in the SDR sets each channel's mode.
        # Not the operator's: left alone, like its frequency -- see
        # _from_sdr_scanning, which asks for the mode the scan stopped in.
        if self._sdr_scanning():
            return
        if sdr_mode == self._sent_mode:
            return

        current = self._model.mode_of(self._model.rx_vfo)
        # The profile translates. A mode it leaves out is one the rig
        # cannot use; CW_EITHER is a CW with no sideband of its own.
        rig_mode = self.profile.from_sdr.get(sdr_mode)
        if rig_mode is CW_EITHER:
            # A CW with no sideband of its own. The rig's own choice is kept
            # if it is already in CW, so CW to CW never flips CWL to CWU;
            # otherwise the band's conventional sideband -- the same rule a
            # DFT channel uses.
            if current in ("CWL", "CWU"):
                rig_mode = current
            else:
                rig_mode = ("CWU" if self._model.default_sideband(
                    self._model.role_frequency("rx")) == "USB" else "CWL")
        elif rig_mode is None:
            # A mode the rig cannot use: not passed on.
            console.warn(f"[sdr] {self.profile.name} is in {sdr_mode}, which the rig "
                  f"cannot use; leaving the rig in {current}")
            self._sent_mode = sdr_mode
            return

        self._sent_mode = sdr_mode
        # Compared with what was last ASKED of the rig as well as what it
        # reports: a request still on its way leaves `current` behind, and
        # comparing with that alone skipped changing back.
        if rig_mode != current or (self._rig_mode_asked is not None
                                   and rig_mode != self._rig_mode_asked):
            self._rig_mode_asked = rig_mode
            self._rig_mode_asked_at = monotonic()
            self._rig.set_mode_everywhere(rig_mode)

    def _from_sdr_filter(self, width_hz):
        """The filter was widened or narrowed in SDR++ itself."""
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        self._set_model_filter(width_hz)

    # ------------------------------------------------------------------
    # RIT -- the rig leads
    #
    # FIX: replaces five hooks through which the transport read the model,
    # wrote it, and toggled the rig from inside its poll, with two flags on the
    # model (a seed and a turn-off) carrying messages between them.
    #
    # Now it goes like everything else. The SDR is told the rig's RIT:
    # follow() sends the base as its frequency (F) and the offset as its RIT
    # (J), 0 when RIT is off. A change made in the SDR is ASKED of the rig --
    # RIT switched on or off, the receive frequency moved -- and the model
    # changes only when the rig reports it did.
    #
    # In SDRoxide an offset of 0 IS RIT off; there is no separate switch. So
    # with the rig's RIT on and tuned back to exactly zero, the SDR shows RIT
    # off -- and stays in step, because receive and transmit are the same
    # frequency either way.
    # ------------------------------------------------------------------
    def _sdr_tuning(self, hz):
        """
        FIX (2026-11-11): where the SDR is tuned for the rig receiving at hz.

        An SDR with RIT of its own (Brown, over rigctl's J) is sent the BASE
        and the offset separately -- see _follow_rit. Any other -- SDRangel,
        SDR++, Gqrx -- is sent where the rig is actually listening, base PLUS
        offset, or it would sit on the base while the rig hears the offset.
        Found reading the code for SDRangel's VFO work (2026-11-11): since
        RIT went to Brown, the others were sent the base, on the belief that
        rit_offset is 0 for them -- it is the RIG's offset, whatever the SDR.
        """
        if RIT in self.capabilities:
            return hz - self._model.rit_offset
        return hz

    def _follow_rit(self):
        """Gives the SDR the rig's RIT offset, if it has changed."""
        if RIT not in self.capabilities:
            return
        m = self._model
        asked = self._rit_asked
        if asked is not None:
            offset, at, want_on = asked
            if monotonic() - at > RIT_CONFIRM_SECONDS:
                # The rig never confirmed. It leads: the SDR is put back to
                # the rig's RIT, below -- _sent_rit forgotten so it is sent.
                console.warn(f"[sdr] the rig did not confirm RIT "
                      f"{'on' if want_on else 'off'} -- following the rig")
                self._rit_asked = None
                self._sent_rit = None
            elif want_on and m.rit and m.rit_base_hz:
                if m.rit_offset == offset:
                    self._rit_asked = None        # done: the rig is there
                    self._sent_rit = offset       # and the SDR already is
                    return
                # RIT is on now; the receive frequency is the second half --
                # asked ONCE: follow() runs on every change to the model,
                # meters included, and the rig needs the request only once.
                if self._rit_rx_asked != m.rit_base_hz + offset:
                    self._ask_rig_rx(m.rit_base_hz + offset)
                return
            elif not want_on and not m.rit:
                self._rit_asked = None            # done: RIT is off
                self._sent_rit = 0
                return
            else:
                # Still waiting for the rig. The model is the rig's OLD
                # state, so it is not pushed at the SDR meanwhile.
                return

        offset = m.rit_offset
        if offset != self._sent_rit:
            self._sent_rit = offset
            self.controller.set_rit(offset)
            self._rit_sent_at = monotonic()     # FIX (2026-11-10): see _from_sdr_rit

    def _from_sdr_rit(self, offset):
        """
        The RIT offset changed in the SDR itself. Asked of the rig.

        Non-zero: RIT on (switched on first if it is off) at base + offset.
        Zero: RIT off. The rig is toggled only when the state it will be in
        -- after any toggle already asked for -- is not the one wanted, so a
        quick on-then-off in the SDR does not leave the rig inverted.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        offset = int(offset)
        # FIX (2026-11-08): not just after a VFO switch -- the SDR's RIT is
        # still its old VFO's (VFO_RIT_QUIET_SECONDS). The rig's is sent back.
        # FIX (2026-11-10): ...UNTIL THE SDR HAS BEEN GIVEN THE RIG'S RIT. Once
        # it has, since the switch, the SDR's old VFO's value is gone (and a
        # late read of it is _stale in the transport), so a change now is the
        # operator's. Held for the whole window, RIT off pressed in Brown just
        # after a switch was undone (Mark, E: "turn off RIT on Brown ignored").
        switched = getattr(self, "_vfo_switch_at", -1e9)
        if (monotonic() - switched < VFO_RIT_QUIET_SECONDS
                and getattr(self, "_rit_sent_at", -1e9) <= switched):
            self._sent_rit = None
            return
        want_on = offset != 0
        m = self._model
        asked = self._rit_asked
        pending = asked is not None and monotonic() - asked[1] <= RIT_CONFIRM_SECONDS
        expected_on = asked[2] if pending else m.rit
        self._rit_asked = (offset, monotonic(), want_on)
        self._rit_rx_asked = None
        if want_on != expected_on:
            self._rig.toggle_rit_for_operator()   # the firmware's RIT, in split too (2027-01-01)
        elif want_on and m.rit and m.rit_base_hz:
            self._ask_rig_rx(m.rit_base_hz + offset)

    def _ask_rig_rx(self, hz):
        """
        Asks the rig for the receive frequency a RIT offset set in the SDR
        means -- once per offset. NOT recorded in _sent_hz: follow() sets that
        from the model on every call, so until the rig reported, the two
        took turns and the rig was asked again on every follow.
        """
        self._rit_rx_asked = hz
        self._rig.set_role_frequency("rx", hz)

    # ------------------------------------------------------------------
    # FIX (2026-11-06): VFO A and B, kept with the rig's
    # ------------------------------------------------------------------
    def _follow_vfos(self):
        """
        Where the SDR has two VFOs (VFO_AB -- SDRoxide, Brown), keeps them as
        the rig's: the SDR's ACTIVE VFO is the rig's receive VFO, and the
        OTHER one holds the rig's other VFO's frequency -- so switching VFOs in
        either shows the right frequency at once, and in split the SDR's other
        VFO is where the rig transmits. The active VFO's frequency is sent by
        follow() as before.

        The RIG LEADS: a VFO chosen in the SDR is asked of the rig
        (_from_sdr_vfo) and pending until the rig reports it. False while
        pending -- follow() then sends nothing, since the rig's receive is
        still the old VFO's.
        """
        if VFO_AB not in self.capabilities:
            return True
        m = self._model
        rig_vfo = m.rx_vfo
        if self._vfo_pending is not None:
            target, at = self._vfo_pending
            if rig_vfo == target:
                self._vfo_pending = None
            elif monotonic() - at > VFO_CONFIRM_SECONDS:
                console.warn(f"[sdr] the rig did not switch to VFO {target.upper()} "
                      f"-- the SDR goes back to the rig's")
                self._vfo_pending = None
                self._sent_vfo = None
            else:
                return False
        # FIX (2026-11-08): the swap for a transmit in split is not followed --
        # see SPLIT_TX_GRACE_SECONDS. A real A/B press in split goes through
        # once the grace is over with no transmit.
        if m.split and self._sent_vfo is not None and rig_vfo != self._sent_vfo:
            if m.transmitting:
                return False
            seen = getattr(self, "_split_change_seen", None)
            if seen is None:
                self._split_change_seen = monotonic()
                self.root.after(int(SPLIT_TX_GRACE_SECONDS * 1000) + 50, self.follow)
                return False
            if monotonic() - seen < SPLIT_TX_GRACE_SECONDS:
                return False
        self._split_change_seen = None
        if rig_vfo != self._sent_vfo:
            if self.controller.set_vfo(rig_vfo):
                self._sent_vfo = rig_vfo
                # The newly active VFO's frequency is sent below in follow(),
                # and the other one's here -- both start afresh.
                self._sent_hz = None
                self._sent_other_hz = None
            if VFO_AB not in self.capabilities:
                return True                    # it refused: one VFO after all
        other = "b" if rig_vfo == "a" else "a"
        other_hz = m.frequency(other)
        if other_hz and other_hz != self._sent_other_hz:
            if self.controller.set_vfo_frequency(other, other_hz):
                self._sent_other_hz = other_hz
        return True

    def _from_sdr_vfo(self, which):
        """
        A VFO chosen in the SDR. Asked of the rig, which leads: the rig
        switches and reports it, and _follow_vfos then has nothing to do.
        Not while transmitting -- the SDR is put back at once.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        m = self._model
        if which == m.rx_vfo:
            self._sent_vfo = which
            return
        if m.transmitting:
            self._sent_vfo = None             # back to the rig's VFO
            self.follow()
            return
        self._sent_vfo = which
        self._vfo_pending = (which, monotonic())
        self._vfo_switch_at = monotonic()          # FIX (2026-11-08): RIT quiet
        self._rig.toggle_vfo()
        # Looked at again when the wait is over, in case nothing else changes
        # meanwhile -- a rig that never answers must not leave the two apart.
        self.root.after(int(VFO_CONFIRM_SECONDS * 1000) + 100, self.follow)

    def _from_sdr_swap(self):
        """
        FIX (2026-11-08): A and B EXCHANGED in the SDR (Brown's A<->B). Done on
        the rig too -- uBITX_Link.exchange_vfos -- which leads: the SDR's
        readings meanwhile are not taken for a tune (the same quiet window as
        a VFO switch). Not while transmitting or locked, nor with RIT on --
        the rig's RIT belongs to one VFO's contents -- and then the SDR is put
        back to the rig's VFOs instead.
        """
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        m = self._model
        self._vfo_switch_at = monotonic()
        if m.transmitting or m.locked:     # FIX (2026-11-09): RIT now goes with it
            console.warn("[sdr] A/B exchanged in the SDR -- not now; the SDR is put back")
            self._sent_hz = self._sent_other_hz = self._sent_mode = None
            self.follow()
            return
        self._rig.exchange_vfos()

    # ------------------------------------------------------------------
    # FIX (2026-11-10): SPLIT, both ways (Mark, E/B1). It was not followed at
    # all: Brown's Split did nothing on the rig, and the rig's never reached
    # Brown. The rig leads, as for RIT: a change made in the SDR is asked of
    # the rig, and the SDR follows the rig's report.
    # ------------------------------------------------------------------
    def _follow_split(self):
        """Gives the SDR the rig's split, if it has changed."""
        if SPLIT not in self.capabilities:
            return
        m = self._model
        asked = self._split_asked
        if asked is not None:
            want, at = asked
            if bool(m.split) == want:
                self._split_asked = None
                self._sent_split = want           # the SDR is there already
                return
            if monotonic() - at <= SPLIT_CONFIRM_SECONDS:
                return                            # the model is the rig's old state
            console.warn(f"[sdr] the rig did not confirm split "
                  f"{'on' if want else 'off'} -- following the rig")
            self._split_asked = None
            self._sent_split = None
        if bool(m.split) != self._sent_split:
            self._sent_split = bool(m.split)
            self.controller.set_split(bool(m.split))

    def _from_sdr_split(self, on, *args):
        """Split turned on or off in the SDR. Asked of the rig, which leads."""
        if getattr(self, "_calibrating", False):     # FIX (2026-12-25): RC3 item 18
            return
        m = self._model
        on = bool(on)
        if self._split_asked is not None and self._split_asked[0] == on:
            return
        if on == bool(m.split):
            self._sent_split = on
            return
        if m.transmitting or m.locked:
            console.warn("[sdr] split changed in the SDR -- not now; the SDR is put back")
            self._sent_split = None
            self.follow()
            return
        self._split_asked = (on, monotonic())
        self._rig.Toggle_Split()

    # ------------------------------------------------------------------
    # Audio
    #
    # Behind the SDR rather than in the interface, deliberately. SDR++ cannot
    # set its own audio level over rigctl, so for SDR++ this is the COMPUTER'S
    # output volume, changed with a different command on each platform. A
    # different SDR can do better -- SDRangel has its own audio gain -- and
    # answering here means the interface's volume control never has to know
    # which one it is talking to.
    # ------------------------------------------------------------------
    # How long after connecting to ask the SDR again what it can do.
    CAPABILITY_RECHECK_MS = 3000

    VOLUME_SETTLE_MS = 150

    @property
    def volume_is_system_wide(self):
        """
        True when "volume" moves every application, not just the SDR -- the
        SDR has no audio level of its own, as SDR++ has none. So the
        interface can say so.
        """
        return VOLUME not in self.capabilities

    def audio_description(self):
        """A sentence for the interface: what the volume and mute control."""
        if not self.connected:
            return "Volume and mute act on the SDR once it is connected."
        if not self.volume_is_system_wide:
            return (f"Volume and mute are {self.profile.name}'s own -- they "
                    f"change nothing else on the computer.")
        return (f"{self.profile.name} cannot set its own level, so the volume "
                f"is the computer's output volume -- every application follows it.")

    def _level_range(self):
        # FIX (2026-11-30): the controller's own range where it knows one --
        # SDRangel's differs by channel; see rest_sdr.CHANNEL_VOLUME_RANGE.
        return (getattr(self.controller, "volume_range", None)
                or self.profile.volume_range or (0.0, 100.0))

    def get_volume(self):
        """
        The current level, 0 to 100 -- the SDR's own where it has one, spread
        evenly across its range (for Gqrx, decibels from -80 to +50), else
        the computer's.
        """
        if not self.volume_is_system_wide and self.controller.volume is not None:
            bottom, top = self._level_range()
            share = (self.controller.volume - bottom) / (top - bottom)
            return int(round(max(0.0, min(1.0, share)) * 100))
        try:
            return int(system_audio.get_volume())
        except Exception:
            return 50

    def set_volume(self, percent):
        """
        Sets the level, 0 to 100 -- at once, then at most every
        VOLUME_SETTLE_MS while the control keeps moving.

        Each change is a command to the SDR, or for the computer's volume an
        external program on the interface thread, and a dragged slider sends
        dozens a second.
        FIX (2026-11-30): THROTTLED, NOT HELD BACK. Only the value it settled
        on used to be sent, 150 ms after the last move -- and a knob scrolled
        steadily never settles, so nothing changed until the scrolling
        stopped (Mark: "a noticeable delay"). Now the first move is sent at
        once, and while it keeps moving the latest value goes every 150 ms;
        the last one is always sent.
        """
        self._pending_volume = max(0, min(100, int(float(percent))))
        if self._volume_timer is None:
            self._apply_volume()
            self._volume_timer = self.root.after(self.VOLUME_SETTLE_MS,
                                                 self._volume_tick)

    def _volume_tick(self):
        """The throttle's interval is over: the latest value, if not yet sent."""
        self._volume_timer = None
        if self._pending_volume is not None and self._pending_volume != getattr(self, "_volume_sent", None):
            self._apply_volume()
            self._volume_timer = self.root.after(self.VOLUME_SETTLE_MS,
                                                 self._volume_tick)

    def _apply_volume(self):
        if self._pending_volume is None:
            return
        self._volume_sent = self._pending_volume
        if not self.volume_is_system_wide:
            bottom, top = self._level_range()
            level = bottom + (top - bottom) * self._pending_volume / 100
            self.controller.set_level("AF", round(level, 1))
        else:
            system_audio.set_volume(self._pending_volume)

    @property
    def muted(self):
        """Whether the SDR's audio is muted -- by its own mute, or the computer's."""
        if MUTE in self.capabilities and self.controller.muted is not None:
            return bool(self.controller.muted)
        return self._system_muted

    def set_muted(self, muted):
        """
        Mutes or restores the audio -- the SDR's own mute where it has one,
        which silences it and nothing else; otherwise the computer's.
        """
        if MUTE in self.capabilities:
            self.controller.set_mute(muted)
            return
        if muted:
            system_audio.mute()
        else:
            system_audio.unmute()
        self._system_muted = bool(muted)

    # -- The listening aids: AGC, NR, notch, squelch, NB, CW peak -----------
    #
    # ONE WAY OF DESCRIBING EVERY FUNCTION, whatever the SDR, so the window
    # needs no SDR's name and no SDR's numbers. By name -- "agc", "nr",
    # "notch", "squelch", "nb", "cw" -- each function:
    #
    #   has_dsp          exists with this SDR
    #   dsp_blocked      why it cannot be used just now, or None
    #   dsp_switchable   has an on/off switch of its own
    #   dsp_on           is on
    #   toggle_dsp       what clicking its lamp does
    #   dsp_knob_names   its adjustments, in order, each described by
    #                    dsp_info / dsp_range / dsp_setting / dsp_setting_text
    #                    and set by set_dsp_setting
    #   dsp_actions      buttons of its own -- (label, action, enabled)
    #
    # TWO KINDS BEHIND IT. A SWITCHED function (SDRangel's) is described by
    # the transport, from sdr_controls.json. A THRESHOLD SQUELCH (Gqrx's, a
    # rigctld's) has no switch -- fully open is its "off" -- and is described
    # here from the program's entry in sdr_programs.json: one threshold knob
    # in the program's own units, and its A and R.

    DSP_CAPABILITY = {"agc": AGC, "nr": NR, "notch": NOTCH,
                      "squelch": SQUELCH_SWITCH, "nb": NB, "cw": CW_PEAK}

    # Functions that must stay off in CW, and why -- the transport turns
    # them off on entering CW (see RestSDR._automate_mode); this keeps the
    # operator from turning them back on.
    OFF_IN_CW = {"notch": "off in CW -- it would notch out the signal"}

    THRESHOLD = "threshold"         # the threshold squelch's one knob

    def _switched(self, function):
        return self.DSP_CAPABILITY.get(function) in self.capabilities

    def _threshold_squelch(self, function):
        return function == "squelch" and not self._switched(function) and self.has_squelch

    def _decoder(self, function):
        return function == "decode" and DECODER in self.capabilities

    def has_dsp(self, function):
        return (self._switched(function) or self._threshold_squelch(function)
                or self._decoder(function))

    def dsp_blocked(self, function):
        """Why a function cannot be used just now -- or None if it can."""
        if not self.has_dsp(function):
            return (f"not available with {self.profile.name}" if self.connected
                    else "needs a connected SDR")
        in_cw = str(self._model.mode_of(self._model.rx_vfo)).upper().startswith("CW")
        reason = self.OFF_IN_CW.get(function)
        if reason and in_cw:
            return reason
        # FIX: what the transport can set only in CW -- SDRoxide Brown's CW
        # peak filter (APF), which it refuses in any other mode.
        reason = getattr(self.controller, "cw_only", {}).get(function)
        if reason and not in_cw:
            return reason
        if function == "decode" and not in_cw:
            return "CW only -- the decoder reads Morse"
        return None

    def dsp_switchable(self, function):
        return self._switched(function) or self._decoder(function)

    def dsp_on(self, function):
        """Whether a function is on -- None where the SDR has none."""
        if self._decoder(function):
            return self._decoding
        if self._threshold_squelch(function):
            threshold = self._squelch_now()
            return threshold is not None and threshold > self.squelch_range()[0]
        if not self._switched(function):
            return None
        return getattr(self.controller, "dsp_on", {}).get(function)

    def set_dsp(self, function, on):
        """Turns a switched function on or off."""
        if self._decoder(function):
            if not (on and self.dsp_blocked(function)):
                self._set_decoding(bool(on))
            return
        if self._switched(function) and not (on and self.dsp_blocked(function)):
            self.controller.set_dsp(function, bool(on))

    def toggle_dsp(self, function):
        """
        What clicking a function's lamp does: a switched one flips; the
        threshold squelch opens fully if closed (R), and otherwise closes
        just above what is heard now (A).
        """
        if self.dsp_blocked(function):
            return
        if self._threshold_squelch(function):
            if self.dsp_on(function):
                self.reset_squelch()
            elif self.can_auto_squelch:
                self.auto_squelch()
            return
        self.set_dsp(function, not self.dsp_on(function))

    def dsp_defaults(self, function):
        """A function's adjustments' defaults, {name: value} -- {} where none are known."""
        if not self._switched(function) or not hasattr(self.controller, "dsp_defaults"):
            return {}
        return self.controller.dsp_defaults(function)

    def reset_dsp(self, function):
        """Puts a function's adjustments back to their defaults; its switch is left alone."""
        if self.dsp_defaults(function):
            self.controller.reset_dsp(function)
            self._audio_changed()

    # -- The CW decoder ------------------------------------------------------
    #
    # DEC, the seventh lamp: the SDR's CW decoder (SDRangel's Morse Decoder
    # feature), its text handed to on_decoded as it arrives. CW only.
    #
    # DECODING SETS THE RECEIVER FOR IT, and puts it back after -- the
    # operator's choice, 2026-09-27. A decoder needs one signal in the
    # passband and a clean keying envelope, which is most of the fiddling
    # people do by hand: so the filter is narrowed to DECODE_FILTER_HZ (or
    # left if already narrower), AGC is turned off (it pumps the level
    # between elements), and the CW peak filter is turned on at the tone.
    # Stopping restores all three as they were; leaving CW stops it, and
    # the filter is then the new mode's, not restored.
    # FIX (2026-12-16): 200, not 250. SDRangel -- now the only program
    # set up for decoding -- moves its filter in 100 Hz steps, and 250
    # rounded to 200 (Mark, at the station). Asking for what it gives.
    DECODE_FILTER_HZ = 200
    #
    # FIX (2026-12-16): ONLY WHERE IT HELPS -- profile.decode_setup, i.e.
    # SDRangel. SDRoxide and Brown decode before AGC and the peak filter:
    # the set-up changed nothing their decoders heard, and with AGC off the
    # operator's audio clipped. For them DEC just starts the decoder.

    def _set_decoding(self, on, restore_filter=True):
        if on == self._decoding:
            return
        if on:
            if not self.controller.set_decoder(True):
                console.warn(f"[sdr] {self.profile.name}'s CW decoder could not be started")
                return
            if not getattr(self.profile, "decode_setup", True):
                self._decode_saved = {}
                self._decoding = True
                console.debug("sdr", f"[sdr] decoding CW through {self.profile.name} "
                                     "(receiver left as it is)")
                self._audio_changed()
                return
            self._decode_saved = {
                "filter": self.controller.filter_width,
                "agc": self.dsp_on("agc") if self._switched("agc") else None,
                "cw": self.dsp_on("cw") if self._switched("cw") else None,
            }
            width = self.controller.filter_width
            if FILTER in self.capabilities and (not width or width > self.DECODE_FILTER_HZ):
                self.set_filter(self.DECODE_FILTER_HZ)
            if self._decode_saved["agc"]:
                self.controller.set_dsp("agc", False)
            if self._decode_saved["cw"] is False:
                self.controller.set_dsp("cw", True)
            self._decoding = True
            console.debug("sdr", f"[sdr] decoding CW through {self.profile.name}")
        else:
            self.controller.set_decoder(False)
            saved, self._decode_saved = self._decode_saved or {}, None
            self._decoding = False
            if restore_filter and saved.get("filter"):
                self.set_filter(saved["filter"])
            if saved.get("agc"):
                self.controller.set_dsp("agc", True)
            if saved.get("cw") is False:
                self.controller.set_dsp("cw", False)
        self._audio_changed()

    def _decoded_text(self, text):
        if self._decoding and callable(self.on_decoded):
            try:
                self.on_decoded(text)
            except Exception as err:
                console.warn(f"[sdr] decoder callback failed: {err}")

    def dsp_actions(self, function):
        """A function's own buttons: [(label, action, enabled)] -- Gqrx's A and R."""
        if self._threshold_squelch(function):
            return [("A", self.auto_squelch, self.can_auto_squelch),
                    ("R", self.reset_squelch, True)]
        return []

    # The threshold squelch's knob is in DIAL UNITS like every other: whole
    # numbers, each one squelch_step of the program's own units -- 1 dB for
    # Gqrx; a hundredth of the range for one as narrow as rigctld's 0 to 1.
    def _squelch_step(self):
        bottom, top = self.squelch_range()
        return 1.0 if top - bottom >= 10 else (top - bottom) / 100.0

    def _squelch_now(self):
        """The threshold asked for and not yet sent, else the SDR's."""
        pending = getattr(self, "_pending_squelch", None)
        return pending if pending is not None else self.squelch

    def dsp_knob_names(self, function):
        """The adjustments a function's knobs show, in order -- [] without it."""
        if self._threshold_squelch(function):
            return [self.THRESHOLD]
        if not self._switched(function):
            return []
        return self.controller.dsp_knob_names(function)

    def dsp_info(self, function, name):
        """Caption, kind, range, labels and unit for an adjustment's knob."""
        if self._threshold_squelch(function):
            low, high = self.dsp_range(function, name)
            return {"caption": "Squelch", "kind": "range", "low": low, "high": high,
                    "labels": None, "short": None, "unit": self.profile.squelch_unit}
        return self.controller.dsp_info(function, name) if self._switched(function) else None

    def has_dsp_setting(self, function, name):
        if self._threshold_squelch(function):
            return name == self.THRESHOLD and self.squelch is not None
        return (self._switched(function)
                and name in getattr(self.controller, "dsp_settings", {}).get(function, {}))

    def dsp_setting(self, function, name):
        """An adjustment's value in dial units, or None."""
        if not self.has_dsp_setting(function, name):
            return None
        if self._threshold_squelch(function):
            return int(round(self._squelch_now() / self._squelch_step()))
        return self.controller.dsp_settings[function][name]

    def dsp_range(self, function, name):
        if self._threshold_squelch(function):
            step = self._squelch_step()
            bottom, top = self.squelch_range()
            return int(round(bottom / step)), int(round(top / step))
        return self.controller.dsp_range(function, name)

    def dsp_adjustable(self, function, name):
        """Whether an adjustment can be set from here, or only shown -- SSB NR's scheme."""
        if self._threshold_squelch(function):
            return self.has_dsp_setting(function, name)
        return (self.has_dsp_setting(function, name)
                and self.controller.dsp_adjustable(function, name))

    def dsp_setting_text(self, function, name, value):
        """As the SDR's dial shows it: "128 ms", "-100 dB", "Medium", "-95 dBFS"."""
        if self._threshold_squelch(function):
            return self.squelch_text(value * self._squelch_step())
        return self.controller.dsp_setting_text(function, name, value)

    def set_dsp_setting(self, function, name, value):
        """Sets an adjustment -- once its knob stops moving."""
        if self._threshold_squelch(function):
            self.set_squelch(float(value) * self._squelch_step())
            return
        key = (function, name)
        pending = self.__dict__.setdefault("_pending_dsp", {})
        timers = self.__dict__.setdefault("_dsp_timers", {})
        pending[key] = float(value)
        if timers.get(key) is not None:
            try:
                self.root.after_cancel(timers[key])
            except Exception:
                pass
        timers[key] = self.root.after(self.VOLUME_SETTLE_MS,
                                      lambda: self._apply_dsp_setting(key))

    def _apply_dsp_setting(self, key):
        self._dsp_timers[key] = None
        value = self._pending_dsp.pop(key, None)
        if value is not None and self.has_dsp_setting(*key):
            self.controller.set_dsp_setting(*key, value)

    # -- The sampled band: its width, and where it sits ---------------------
    #
    # What the SDR's spectrum and waterfall show. Its WIDTH is the device's
    # (SDRangel: decimation), set from the slider under the modes. Where it
    # SITS follows the frequency -- see the transport's set_frequency -- and,
    # after a band change, starts at the band's edge: on 20 m there is no
    # reason to look below 14 MHz.

    # How long after a band is chosen the rig's arrival there frames it.
    FRAME_BAND_SECONDS = 5.0

    @property
    def has_bandwidth(self):
        return BANDWIDTH in self.capabilities

    @property
    def bandwidth(self):
        """The sampled band's width in Hz, or None."""
        return self.controller.bandwidth if self.has_bandwidth else None

    def bandwidth_choices(self):
        """The widths the SDR can sample, narrowest first."""
        return self.controller.bandwidth_choices() if self.has_bandwidth else []

    def set_bandwidth(self, hz):
        """Sets the width -- once the slider settles -- then frames the band again."""
        self._pending_bandwidth = int(hz)
        timer = getattr(self, "_bandwidth_timer", None)
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass
        self._bandwidth_timer = self.root.after(self.VOLUME_SETTLE_MS,
                                                self._apply_bandwidth)

    def _apply_bandwidth(self):
        self._bandwidth_timer = None
        width = getattr(self, "_pending_bandwidth", None)
        if not self.has_bandwidth or width is None:
            return
        if self.controller.set_bandwidth(width):
            # Wider or narrower, the view is placed afresh on the band the
            # receiver is in -- a narrower one may no longer hold the signal.
            hz = self._model.role_frequency("rx")
            if hz:
                self._sent_hz = hz
                band = self._band_of(hz)
                # FIX: less the RIT offset, as in follow() -- only for an SDR
                # with RIT of its own; see _sdr_tuning().
                base = self._sdr_tuning(hz)
                if band is not None:
                    self.controller.set_frequency(base, band=band)
                else:
                    self.controller.set_frequency(base)

    def frame_band(self, start, end):
        """
        A band was chosen: when the rig arrives in it, the SDR's view starts
        at its lower edge. Only where the transport can place its view.
        """
        self._frame_band = (int(start), int(end), monotonic())

    def _framing_for(self, hz):
        """The (start, end) to frame `hz` in, if a band was just chosen and hz is in it."""
        pending = getattr(self, "_frame_band", None)
        if pending is None or not self.has_bandwidth:
            return None
        start, end, asked = pending
        if monotonic() - asked > self.FRAME_BAND_SECONDS:
            self._frame_band = None
            return None
        if start <= hz <= end:
            self._frame_band = None
            return (start, end)
        return None

    def _band_of(self, hz):
        """The amateur band (start, end) holding hz, from the model's list, or None."""
        for entry in getattr(self._model, "BANDS", ()) or ():
            try:
                _, start, end = entry[:3]
            except (TypeError, ValueError):
                continue
            if start <= hz <= end:
                return (int(start), int(end))
        return None

    # -- RF gain -------------------------------------------------------------
    #
    # The SDR hardware's front-end gain, where the transport knows how to set
    # it (SDRangel with an RTL dongle; over rigctl, a program with Hamlib's RF
    # level -- SDRoxide once released -- in percent of its range, not dB). Ridden while listening -- CW operators
    # turn it down to drop the noise under a weak signal -- so it is sent once
    # the slider settles, as volume and squelch are.

    @property
    def has_rf_gain(self):
        return RF_GAIN in self.capabilities

    @property
    def rf_gain(self):
        """The RF gain -- in dB, or percent over rigctl -- or None."""
        return self.controller.rf_gain if self.has_rf_gain else None

    @property
    def rf_gain_auto(self):
        """True while the hardware's own AGC sets the gain -- the slider does nothing then."""
        return bool(self.has_rf_gain and getattr(self.controller, "rf_gain_auto", False))

    def rf_gain_range(self):
        """(lowest, highest) in dB."""
        return (self.controller.rf_gain_range() if self.has_rf_gain else None) or (0.0, 50.0)

    def rf_gain_steps(self):
        """The hardware's gain steps, in dB -- what one knob click moves between."""
        return self.controller.rf_gain_steps() if self.has_rf_gain else []

    def rf_gain_text(self, db):
        """
        A gain as it will be set -- at the hardware's nearest step: "32.8 dB",
        or over rigctl, which knows no dB, a share of the range: "60 %".
        """
        if not self.has_rf_gain:
            return ""
        value = self.controller.snap_rf_gain(db)
        # FIX: the transport says what its gain is counted in -- dB unless it says.
        if getattr(self.controller, "rf_gain_unit", "dB") == "%":
            return f"{value:.0f} %"
        return f"{value:.1f} dB"

    def rf_gain_blocked(self):
        """Why the RF gain cannot be set just now -- or None if it can."""
        # FIX (2026-11-30): short, for the knob's value line -- see
        # _show_rf_gain (Mark: "not available with SDRangel" took two lines).
        if not self.has_rf_gain:
            return "not available" if self.connected else "no SDR"
        # FIX (2026-11-30): ONE LINE (Mark: the sentence wrapped and grew the
        # panel by several lines). Why, and where to switch it off, is in the
        # manual's "RF gain and volume".
        if self.rf_gain_auto:
            return f"{getattr(self.controller, 'rf_gain_auto_label', 'AGC')} ON"
        return None

    def rf_gain_toward(self, shown, value):
        """
        The gain a knob move reaches: the move read as a DIRECTION, to the
        hardware's next real step that way, however far apart they are -- an
        RTL dongle's run 0, 0.9, 1.4, 2.7 ... 49.6 dB. None if it goes nowhere.
        """
        steps = self.rf_gain_steps()
        if not steps:
            return None
        shown = shown or 0.0
        if value > shown:
            above = [step for step in steps if step > shown + 1e-6]
            return min(above) if above else max(steps)
        if value < shown:
            below = [step for step in steps if step < shown - 1e-6]
            return max(below) if below else min(steps)
        return None

    def set_rf_gain(self, db):
        """Sets the RF gain -- once the slider stops moving."""
        self._pending_rf_gain = float(db)
        timer = getattr(self, "_rf_gain_timer", None)
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass
        self._rf_gain_timer = self.root.after(self.VOLUME_SETTLE_MS, self._apply_rf_gain)

    def _apply_rf_gain(self):
        self._rf_gain_timer = None
        if self.has_rf_gain and getattr(self, "_pending_rf_gain", None) is not None:
            self.controller.set_rf_gain(self._pending_rf_gain)

    # -- the SDR quiet while the rig transmits (FIX 2026-12-23) ----------------
    #
    # The SDR shares the antenna through a T/R switch, and what leaks past it
    # while the rig transmits overloads the SDR's converter: the display fills
    # with a comb of spurious lines (made in the SDR, not on the air) and an
    # OVL warning (Mark, RTL-SDR V4 behind an MFJ switch, 2026-12-23). So the
    # SDR's RF gain goes to the bottom of its range when the rig reports
    # transmit, and back to what it was when the rig reports receive.
    #
    # Only where the transport can set the RF gain (SDRangel over REST; over
    # rigctl, a program with Hamlib's RF level: SDRoxide, Brown), and not
    # while the hardware's own AGC sets it. Nothing is changed if the present
    # gain isn't known, since it could not be put back. "SDR Quiet On TX" in
    # the settings turns it off.

    def _quiet_on_tx_wanted(self):
        try:
            return str(gv.config.get_SDR_Quiet_On_TX()).lower() not in ("false", "0", "off")
        except Exception:
            return True

    def _quiet_on_transmit(self):
        # FIX (2026-12-26): NOT DURING THE CALIBRATION, which measures the radio's
        # leftover carrier through the T/R switch: with the gain at its minimum it
        # was under the noise ("no carrier found", the waterfall gone dark). That
        # carrier is weak by design -- tens of dB under full power, then the
        # switch's isolation -- so the gain the operator had is kept.
        if getattr(self, "_calibrating", False):
            return
        tx = bool(getattr(self._model, "transmitting", False))
        if tx == getattr(self, "_tx_seen", False):
            return
        self._tx_seen = tx
        if not tx:
            self._restore_tx_gain()
            return
        if not (self._quiet_on_tx_wanted() and self.has_rf_gain) or self.rf_gain_auto:
            return
        saved = self.controller.rf_gain
        if saved is None:
            return
        low = self.rf_gain_range()[0]
        if saved <= low:
            return
        self._tx_saved_gain = saved
        console.debug("sdr", f"[sdr] transmitting: RF gain {saved} -> {low}")
        self.controller.set_rf_gain(low)

    def _restore_tx_gain(self):
        saved = getattr(self, "_tx_saved_gain", None)
        self._tx_saved_gain = None
        if saved is None or not self.connected or not self.has_rf_gain:
            return
        console.debug("sdr", f"[sdr] receiving: RF gain back to {saved}")
        self.controller.set_rf_gain(saved)

    # -- squelch -------------------------------------------------------------
    @property
    def has_squelch(self):
        return SQUELCH in self.capabilities

    def squelch_range(self):
        """(bottom, top) of the squelch threshold, in the SDR's own units."""
        return self.profile.squelch_range or (-150.0, 0.0)

    @property
    def squelch(self):
        """The squelch threshold, in the SDR's own units -- or None."""
        return self.controller.squelch if self.has_squelch else None

    def squelch_text(self, value):
        """A threshold as the SDR would show it: "-95 dBFS"."""
        unit = self.profile.squelch_unit
        return f"{value:.0f} {unit}" if unit else f"{value:.2f}"

    def set_squelch(self, value):
        """Sets the threshold -- once the slider stops moving, as volume does."""
        self._pending_squelch = float(value)
        timer = getattr(self, "_squelch_timer", None)
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass
        self._squelch_timer = self.root.after(self.VOLUME_SETTLE_MS,
                                              self._apply_squelch)

    # Gqrx's own A button, reproduced -- its MainWindow::setSqlLevelAuto():
    # the current signal plus 3 dB, unless that comes out above -10 dBFS, in
    # which case the squelch is left alone rather than set where nothing
    # could open it. (Older Gqrx added 1 dB; this follows the current one.)
    AUTO_SQUELCH_MARGIN_DB = 3.0
    AUTO_SQUELCH_CEILING_DBFS = -10.0

    @property
    def can_auto_squelch(self):
        """A needs the signal level as well as a squelch, both in dBFS."""
        return (self.has_squelch and SIGNAL in self.capabilities
                and self.profile.squelch_unit == "dBFS"
                and not self._signal_over_s9)

    def auto_squelch(self):
        """
        Sets the squelch just above what is being received now -- Gqrx's A.

        On a quiet channel that closes the squelch over the noise; on a busy
        one, it sets it just above that signal. The signal is read fresh, not
        taken from the last poll, so it is what is there as the button is
        pressed.
        """
        if not self.can_auto_squelch:
            return
        signal = self.controller.get_level("STRENGTH")
        if signal is None:
            return
        level = signal + self.AUTO_SQUELCH_MARGIN_DB
        if level > self.AUTO_SQUELCH_CEILING_DBFS:
            return
        # With the SDR's receiver stopped, the signal reads -200 dBFS and the
        # sum lands below the range; held at the bottom, which is "open".
        bottom, top = self.squelch_range()
        self._pending_squelch = None
        self.controller.set_level("SQL", round(max(bottom, min(top, level)), 1))
        self._audio_changed()

    def reset_squelch(self):
        """Opens the squelch fully -- Gqrx's R: the bottom of its range."""
        if self.has_squelch:
            self._pending_squelch = None
            self.controller.set_level("SQL", self.squelch_range()[0])
            self._audio_changed()

    def _apply_squelch(self):
        self._squelch_timer = None
        pending, self._pending_squelch = getattr(self, "_pending_squelch", None), None
        if self.has_squelch and pending is not None:
            # To a thousandth: a rigctld's squelch runs 0 to 1.
            self.controller.set_level("SQL", round(pending, 3))
            # FIX: tell the window, so the SQL lamp lights (or goes out) as
            # the threshold is set from its knob -- A and R already did; the
            # knob's path did not, and the lamp waited for some other redraw.
            self._audio_changed()

    # -- signal strength ------------------------------------------------------
    # WHERE S9 IS, in dBFS. Not derivable: dBFS is "below the loudest signal
    # the SDR can digitise", so the figure a true S9 gives depends on the
    # hardware and its gain. Gqrx itself shows dBFS, not S-units.
    #
    # CALIBRATED TO BAND NOISE, the one reference to hand: on the first
    # station this ran against, HF noise sat near -80 dBFS on Gqrx's -100 to
    # 0 meter, and a quiet band conventionally reads about S3. Six S-units of
    # 6 dB above that puts S9 at -44 dBFS. (The first guess, -60, had that
    # noise reading nearly S6.) A different SDR or gain moves the noise, and
    # this with it; a signal the rig's own meter calls S9 would be a better
    # reference once the rig's S-meter reports are wired.
    S9_DBFS = -44.0
    DB_PER_S_UNIT = 6.0
    # Gqrx reports -200 when its receiver is stopped: "no reading", not a
    # very weak signal. Anything this low is taken the same way.
    NO_READING_DBFS = -190.0

    @property
    def signal_dbfs(self):
        """
        The signal as the SDR gives it -- in dBFS, or over S9 where its
        profile says so (see signal_text) -- or None where there is no real
        reading.
        """
        if SIGNAL not in self.capabilities:
            return None
        level = self.controller.signal
        if level is None or level <= self.NO_READING_DBFS:
            return None
        return level

    # S9 in dBm on HF -- 50 microvolts into 50 ohms -- for showing a
    # reading given relative to S9 (Hamlib's STRENGTH) as dBm.
    S9_DBM = -73.0

    @property
    def _signal_over_s9(self):
        """
        True where the SDR gives the signal as decibels over S9 -- Hamlib's
        own meaning of STRENGTH (SDRoxide, rigctld) -- rather than dBFS.
        """
        return getattr(self.profile, "signal_unit", "dBFS") == "S9dB"

    def signal_text(self):
        """
        The signal as a figure with its unit -- "-73 dBFS", or "-72 dBm" where
        the SDR gives it over S9 -- or "" without one.
        """
        level = self.signal_dbfs
        if level is None:
            return ""
        if self._signal_over_s9:
            return f"{level + self.S9_DBM:.0f} dBm"
        return f"{level:.0f} dBFS"

    def s_units(self):
        """
        The signal on the S-meter's own scale -- 0 to 9 for S0 to S9, then
        9 plus the decibels over S9, as sCTkSMeterBar draws it -- or None.

        FIX: a reading already over S9 (Hamlib's STRENGTH -- SDRoxide) is used
        as it is; it was taken as dBFS, so SDRoxide's -72 dBm (+1 over S9)
        read as "1 dBFS", pinned far over S9.
        """
        level = self.signal_dbfs
        if level is None:
            return None
        over = level if self._signal_over_s9 else level - self.S9_DBFS
        if over <= 0:
            value = max(0.0, 9.0 + over / self.DB_PER_S_UNIT)
        else:
            value = 9.0 + over
        # FIX (2026-11-10): times the operator's scale (Mark: "a factor
        # 0-200% that the user enters manually to set S9. Let them worry about
        # the source"). A known S9 reading S7 at 100 % wants about 129 %.
        return value * getattr(self, "s_meter_scale", 1.0)

    def _signal_changed(self):
        if callable(self.on_signal):
            try:
                self.on_signal()
            except Exception as err:
                console.warn(f"[sdr] signal callback failed: {err}")

    def _audio_changed(self):
        """The SDR's own level, mute or squelch was changed in the SDR itself."""
        if callable(self.on_audio):
            try:
                self.on_audio()
            except Exception as err:
                console.warn(f"[sdr] audio callback failed: {err}")

    # ------------------------------------------------------------------
    # Filter
    # ------------------------------------------------------------------
    # FIX (2026-12-25): CALIBRATION (RC3 item 18) -- see calibration.py. The
    # calibration tunes the SDR itself, in steps, while the radio transmits:
    # the SDR must not follow the radio meanwhile, nor the radio the SDR (each
    # step would QSY the radio). Everything from the SDR is ignored until
    # end_calibration, which sends the radio's frequency, mode and the filter
    # width there was back to it.
    CALIBRATION_FILTER_HZ = 500

    def begin_calibration(self):
        """False if this SDR can't be used: not connected, or no signal level."""
        if not self.connected or SIGNAL not in self.capabilities:
            return False
        # FIX (2026-12-26): a gain the quiet-on-transmit took down (it shouldn't be,
        # the radio isn't transmitting now) is put back first.
        self._restore_tx_gain()
        self._tx_seen = False
        self._calibrating = True
        self._cal_gain = self.calibration_gain()        # FIX (2026-12-27): put back at the end
        self._cal_width = (self.controller.filter_width
                           if FILTER in self.capabilities else None)
        return True

    def calibration_mode(self, sideband, width=None):
        """The SDR in USB or LSB, narrow where it takes a width -- or, FIX
        (2026-12-27), as wide as asked (the SSB BFO's quick check)."""
        sdr_mode = self.profile.to_sdr.get(sideband, sideband)
        width = (width or self.CALIBRATION_FILTER_HZ) if FILTER in self.capabilities else 0
        self.controller.set_mode(sdr_mode, width)

    # FIX (2026-12-27): THE GAIN, SET BY THE CALIBRATION (calibration.LEVEL_LOW_DB),
    # and the operator's put back by end_calibration. None where it can't be set:
    # no RF gain, or the hardware's own AGC on.
    def calibration_gain(self):
        if not self.has_rf_gain or self.rf_gain_auto:
            return None
        return self.controller.rf_gain

    def calibration_gain_range(self):
        return self.rf_gain_range()

    def set_calibration_gain(self, value):
        if self.has_rf_gain and not self.rf_gain_auto:
            self.controller.set_rf_gain(value)

    def calibration_tune(self, hz):
        self.controller.set_frequency(int(hz))

    def calibration_level(self):
        """The signal read fresh, or None where there is no real reading."""
        try:
            level = self.controller.get_level("STRENGTH")
        except Exception:
            return None
        if level is None or level <= self.NO_READING_DBFS:
            return None
        return level

    def end_calibration(self):
        if not getattr(self, "_calibrating", False):
            return
        self._calibrating = False
        self._sent_hz = None
        self._sent_mode = None
        self._tx_seen = False           # FIX (2026-12-26): quiet-on-transmit starts afresh
        if not self.connected:
            return
        gain, self._cal_gain = getattr(self, "_cal_gain", None), None
        if gain is not None and self.calibration_gain() not in (None, gain):
            self.set_calibration_gain(gain)
        self.follow()
        width = getattr(self, "_cal_width", None)
        if width and FILTER in self.capabilities:
            self.set_filter(width)

    def set_filter(self, width_hz):
        """
        Sets SDR++'s receive filter width.

        The filter belongs to SDR++, not the rig -- the uBITX has no filter
        command -- so this is the only place it can be changed.
        """
        if not self.connected:
            console.debug("sdr", "[sdr] not connected; the filter is SDR++'s to set")
            return
        width_hz = max(50, int(width_hz))
        if FILTER not in self.capabilities:
            console.warn(f"[sdr] {self.profile.name} does not accept a filter width")
            return
        if self.controller.set_filter_width(width_hz):
            self._set_model_filter(self.controller.filter_width)

    def reset_filter(self):
        """Back to the configured default width for the current mode."""
        sdr_mode = self.profile.to_sdr.get(self._model.mode_of(self._model.rx_vfo), "USB")
        self.set_filter(self.controller.default_filter_width(sdr_mode))

    def _set_model_filter(self, width_hz):
        """
        Records the filter width SDR++ reports.

        This link is a transport, like uBITX_Link, so it writes to the model
        the way the rig's reports do -- and says so, so the interface redraws.
        """
        try:
            width_hz = int(width_hz)
        except (TypeError, ValueError):
            return
        if width_hz != self._model.filter_hz:
            self._model.filter_hz = width_hz
            self._model.changed()

