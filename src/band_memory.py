"""
FIX (2026-12-16): BAND MEMORY (RC3 item 8).

Picking a band always went to the band's lower edge, with the mode reset to
LSB/USB (or CWL/CWU in CW): going 20 m -> 40 m -> 20 m lost the 20 m spot.

Now, whenever the receive frequency is inside an amateur band, the frequency
and mode are remembered for that band; picking a band goes back there. A band
never visited still goes to its lower edge, as before. Kept in the settings
file (Preferences -> "band_memory"), so it survives a restart.

Pure bookkeeping, no rig and no window: the app notes the spot as it redraws
and asks for it when a band is picked. KD8CEC's own band step
(Change_Band, TS_CMD_BAND) is not used by the app at all, so its band memory
in the rig plays no part.
"""

MODES = ("LSB", "USB", "CWL", "CWU")


class BandMemory:
    def __init__(self, bands, stored=None):
        """
        bands: the model's BANDS -- (name, low_hz, high_hz) for each.
        stored: what the settings file held, {band name: {"hz": .., "mode": ..}};
        anything unreadable or outside its band is dropped.
        """
        self._bands = tuple(bands)
        self._spots = {}
        self.changed = False
        for name, spot in (stored or {}).items():
            try:
                hz, mode = int(spot["hz"]), str(spot["mode"]).upper()
            except (KeyError, TypeError, ValueError):
                continue
            if self.band_of(hz) == name and mode in MODES:
                self._spots[name] = {"hz": hz, "mode": mode}

    def band_of(self, hz):
        """The band holding hz, or None."""
        for name, low, high in self._bands:
            if low <= hz <= high:
                return name
        return None

    def note(self, hz, mode):
        """
        The receive frequency and mode as they are now. Remembered for the band
        it is in; outside a band, or in a mode that isn't one of the four,
        nothing changes. True if the memory changed.
        """
        try:
            hz, mode = int(hz), str(mode).upper()
        except (TypeError, ValueError):
            return False
        name = self.band_of(hz)
        if name is None or mode not in MODES:
            return False
        spot = {"hz": hz, "mode": mode}
        if self._spots.get(name) == spot:
            return False
        self._spots[name] = spot
        self.changed = True
        return True

    def spot(self, band):
        """(hz, mode) remembered for a band, or None if never visited."""
        spot = self._spots.get(band)
        return (spot["hz"], spot["mode"]) if spot else None

    def stored(self):
        """What to keep in the settings file. Clears `changed`."""
        self.changed = False
        return {name: dict(spot) for name, spot in self._spots.items()}
