"""
FIX (2026-12-25): VFO A AND B KEPT BY THE APP (RC3 item 17).

The app restarts the radio when it connects, and the Pico firmware's flash
build no longer saves the VFOs itself (KD8CEC 2.0, SAVE_OPERATING_STATE off
by default -- docs/hardware/HARDWARE_HANDOFF.md, step 7). So the app keeps
them: noted as the window redraws, saved in the settings file
(Preferences -> "vfos") when the app closes, and sent to the radio once it
has answered at connect. A restart the app asks for while connected keeps
them too.

Pure bookkeeping here, no rig and no window: what to keep, what was kept,
and which VFOs differ from what the radio says.
"""

MODES = ("LSB", "USB", "CWL", "CWU")
LOW_HZ = 100_000
HIGH_HZ = 60_000_000


def _spot(hz, mode):
    """{"hz", "mode"} for a usable pair, else None."""
    try:
        hz, mode = int(hz), str(mode).upper()
    except (TypeError, ValueError):
        return None
    if not LOW_HZ <= hz <= HIGH_HZ or mode not in MODES:
        return None
    return {"hz": hz, "mode": mode}


def snapshot(model):
    """
    VFO A and B as they are now, {"a": {...}, "b": {...}}, or None while the
    radio has not reported a frequency (the model's seeds are not the rig's).

    WITH RIT ON, the RIT's VFO is kept at the base -- where RIT was switched
    on -- as band memory does: the radio comes back with RIT off.
    """
    if not getattr(model, "frequency_heard", True):
        return None
    out = {}
    for which in ("a", "b"):
        try:
            hz = model.frequency(which)
            if getattr(model, "rit", False):
                rit_vfo = getattr(model, "rit_vfo", None) or model.rx_vfo
                base = getattr(model, "rit_base_hz", None)
                if which == rit_vfo and base:
                    hz = base
            spot = _spot(hz, model.mode_of(which))
        except (AttributeError, TypeError, ValueError):
            spot = None
        if spot is None:
            return None
        out[which] = spot
    return out


def parse(stored):
    """What the settings file held, checked: {"a": .., "b": ..} with either
    left out if unreadable; None if neither is usable."""
    if not isinstance(stored, dict):
        return None
    out = {}
    for which in ("a", "b"):
        spot = stored.get(which)
        if isinstance(spot, dict):
            spot = _spot(spot.get("hz"), spot.get("mode"))
            if spot is not None:
                out[which] = spot
    return out or None


def differing(spots, model):
    """
    {"a": (hz, mode), ...} for each kept VFO the radio does not already hold.
    """
    out = {}
    for which, spot in (spots or {}).items():
        try:
            same = (model.frequency(which) == spot["hz"]
                    and model.mode_of(which) == spot["mode"])
        except (AttributeError, TypeError, ValueError, KeyError):
            same = False
        if not same:
            out[which] = (spot["hz"], spot["mode"])
    return out
