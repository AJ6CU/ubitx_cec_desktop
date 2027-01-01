#!/usr/bin/python3
"""
What uBITX CEC Desktop prints to the console, and when.

FIX (2026-11-30): QUIET BY DEFAULT (Mark, TODO "Console output under a
switch"). About 270 print() calls wrote to the console all the time -- the
rig's every message, the SDR link's every step -- so the lines an operator
needed (the radio not answering, a port that won't open, a settings file
that can't be read) were lost among them.

Now there are two kinds of line:

  * WARNINGS -- warn() -- always printed: something failed, was refused or
    is missing, and the operator may have to do something about it.
  * DETAIL -- debug(topic, ...) -- printed only when its topic is asked for:

        rig      the rig's messages, requests and state (ubitx_link)
        sdr      what the SDR link does and finds
        trace    every SDR command sent, and every change seen in the SDR
        rigctl   every request a digital-mode program makes of the rigctl
                 server, with its answer
        timing   how long after the reboot each step of the rig's start-up
                 arrives
        app      everything else -- channels, settings, the window
        all      all of them

ASKED FOR in either of two ways, since Windows and Mac shortcuts set an
environment variable more easily than they pass arguments:

        UBITX_DEBUG=rig,sdr            (environment)
        --debug rig,sdr  or  --debug=all    (command line)

The two older switches still work: UBITX_SDR_TRACE=1 is "trace" and
UBITX_RIG_TIMING=1 is "timing".
"""
import os
import sys
import threading
import time

TOPICS = ("rig", "sdr", "trace", "timing", "app", "rigctl")


def _names(text):
    return {name.strip().lower() for name in str(text or "").split(",") if name.strip()}


def chosen(environ=None, argv=None):
    """The topics asked for, from the environment and the command line."""
    environ = os.environ if environ is None else environ
    argv = sys.argv[1:] if argv is None else argv
    names = _names(environ.get("UBITX_DEBUG"))
    for i, arg in enumerate(argv):
        if arg == "--debug":
            names |= _names(argv[i + 1]) if i + 1 < len(argv) else {"all"}
        elif arg.startswith("--debug="):
            names |= _names(arg.split("=", 1)[1])
    if environ.get("UBITX_SDR_TRACE") == "1":
        names.add("trace")
    if environ.get("UBITX_RIG_TIMING") == "1":
        names.add("timing")
    if "all" in names:
        names |= set(TOPICS)
    unknown = names - set(TOPICS) - {"all"}
    if unknown:
        print(f"[app] UBITX_DEBUG / --debug: {', '.join(sorted(unknown))} not known; "
              f"the topics are {', '.join(TOPICS)} and all")
    return names & set(TOPICS)


ON = chosen()


def on(topic):
    """True if this topic's detail is being printed."""
    return topic in ON


def debug(topic, *args, **kwargs):
    """A line of detail -- printed only when its topic is asked for."""
    if topic in ON:
        print(*args, **kwargs)
    if _capture is not None and (topic in CAPTURED or topic in ON):
        _captured(args, kwargs)


def warn(*args, **kwargs):
    """A warning -- always printed."""
    print(*args, **kwargs)
    if _capture is not None:
        _captured(args, kwargs)


# FIX (2026-12-31): A CAPTURE TO A FILE, whatever was asked for on the command
# line (Mark: an operator whose calibration fails shouldn't need special
# parameters to show what happened). While one is open, the warnings and the
# detail of these topics go into it, each line timed; "trace" (every SDR
# command) and "timing" only if they are being printed anyway.
CAPTURED = ("rig", "sdr", "app", "rigctl")
_capture = None
_capture_lock = threading.Lock()


def _captured(args, kwargs):
    text = kwargs.get("sep", " ").join(str(a) for a in args)
    stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
    with _capture_lock:
        if _capture is None:
            return
        try:
            for line in text.splitlines() or [""]:
                _capture.write(f"{stamp}  {line}\n")
            _capture.flush()
        except (OSError, ValueError):
            pass


def capture_start(path, header=()):
    """Opens a capture file (closing any other). False if it can't be made."""
    global _capture
    capture_stop()
    try:
        f = open(path, "w", encoding="utf-8")
    except OSError as err:
        warn(f"[app] no log file {path}: {err}")
        return False
    with _capture_lock:
        _capture = f
    for line in header:
        note(line)
    return True


def note(*args):
    """A line for the capture file only -- nothing printed."""
    if _capture is not None:
        _captured(args, {})


def capture_stop():
    global _capture
    with _capture_lock:
        f, _capture = _capture, None
    if f is not None:
        try:
            f.close()
        except OSError:
            pass


# A warning that can come in a flood -- the rig sending messages that can't
# be read, through a bad cable or a wrong speed. The first few of a burst are
# printed in full, so what arrived can be seen; then one line says the rest
# of the burst is not shown.
_bursts = {}


def warn_burst(key, summary, *args, first=3, every=5.0):
    """
    A warning that may repeat many times a second.

    Args:
        key: names the kind of warning; each kind is counted on its own.
        summary: printed once when a burst goes past `first` lines.
        first: how many of a burst are printed in full.
        every: the burst's length in seconds; the count restarts after it.
    """
    now = time.monotonic()
    burst = _bursts.get(key)
    if burst is None or now - burst[0] > every:
        burst = _bursts[key] = [now, 0]
    burst[1] += 1
    if burst[1] <= first:
        print(*args)
    elif burst[1] == first + 1:
        print(f"{summary} -- more in the next {every:g} s not shown")
