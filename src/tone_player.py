"""
FIX (2026-12-26): TEST TONES INTO THE RADIO (RC3 item 18, the SSB BFO).

A sine wave played on one chosen sound device -- the one wired to the radio's
audio input, the device WSJT-X transmits through -- at a fixed, low level,
its frequency changeable while it plays, the phase carried across changes
so the radio hears no clicks.

Uses sounddevice (PortAudio). It comes with PortAudio on macOS and Windows;
on Linux the system's libportaudio2 is needed too. Imported here only, and
only when asked for: without it the app runs as before and the BFO
calibration says what is missing. A raw stream of 16-bit samples, so numpy
isn't needed.
"""
import math
from array import array

SAMPLE_RATE = 48000
LEVEL_DB = -20.0                # of full scale: low, so the radio's audio isn't overdriven
_FULL = 32767

_sd = None
_problem = None


def _load():
    """sounddevice, or None with the reason in _problem."""
    global _sd, _problem
    if _sd is None and _problem is None:
        try:
            import sounddevice
            _sd = sounddevice
        except Exception as err:            # not installed, or no PortAudio (OSError)
            _problem = (f"audio output isn't available ({err}). Install it with "
                        f"'pip install sounddevice'; on Linux also the system's "
                        f"libportaudio2 (sudo apt install libportaudio2).")
    return _sd


def problem():
    """Why tones can't be played, or None."""
    _load()
    return _problem


def output_devices():
    """The names of the sound devices that can play, in the system's order,
    each once."""
    sd = _load()
    if sd is None:
        return []
    names = []
    try:
        for dev in sd.query_devices():
            name = str(dev.get("name", ""))
            if dev.get("max_output_channels", 0) > 0 and name and name not in names:
                names.append(name)
    except Exception:
        return []
    return names


class TonePlayer:
    """
    TonePlayer(device_name) opens that device and plays silence;
    set_tone(hz) plays a tone, set_tone(None) silence again; close() stops.
    Raises RuntimeError (with what to do) if it can't be opened.
    """

    def __init__(self, device_name, level_db=LEVEL_DB):
        sd = _load()
        if sd is None:
            raise RuntimeError(_problem)
        index = None
        for i, dev in enumerate(sd.query_devices()):
            if str(dev.get("name", "")) == device_name and dev.get("max_output_channels", 0) > 0:
                index = i
                break
        if index is None:
            raise RuntimeError(f"the sound device '{device_name}' isn't connected")
        self._amp = _FULL * (10 ** (level_db / 20.0))
        self._freq = None
        self._phase = 0.0
        try:
            self._stream = sd.RawOutputStream(device=index, channels=1, dtype="int16",
                                              samplerate=SAMPLE_RATE, callback=self._fill)
            self._stream.start()
        except Exception as err:
            raise RuntimeError(f"the sound device '{device_name}' couldn't be opened ({err})")

    def set_tone(self, hz):
        self._freq = float(hz) if hz else None

    def set_level(self, level_db):
        """FIX (2026-12-27): the tone's level, in dB of full scale (the calibration
        sets it -- see calibration.LEVEL_LOW_DB). Takes effect at the next buffer."""
        self._amp = _FULL * (10 ** (min(0.0, float(level_db)) / 20.0))

    def _fill(self, outdata, frames, time_info, status):
        freq = self._freq
        if not freq:
            outdata[:] = bytes(2 * frames)
            return
        step = 2.0 * math.pi * freq / SAMPLE_RATE
        phase, amp = self._phase, self._amp
        outdata[:] = array("h", [int(amp * math.sin(phase + i * step))
                                 for i in range(frames)]).tobytes()
        self._phase = (phase + frames * step) % (2.0 * math.pi)

    def close(self):
        self._freq = None
        stream, self._stream = getattr(self, "_stream", None), None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
