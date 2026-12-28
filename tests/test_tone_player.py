"""
Test tones into the radio (tone_player.py, RC3 item 18): the device chosen by
name, a low level, the phase carried across buffers and tone changes, silence
when off, and a clear message without sounddevice. Runs on a fake
sounddevice -- no sound card needed.

    cd src; python3 ../tests/test_tone_player.py .
"""
import sys, types, math, array, importlib
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

class FakeStream:
    def __init__(self, **kw): self.kw = kw; self.started = self.closed = False
    def start(self): self.started = True
    def stop(self): pass
    def close(self): self.closed = True

def fake_sd(devices):
    sd = types.ModuleType("sounddevice")
    sd.query_devices = lambda: devices
    sd.streams = []
    def raw(**kw):
        st = FakeStream(**kw); sd.streams.append(st); return st
    sd.RawOutputStream = raw
    return sd

DEVICES = [{"name": "MacBook Microphone", "max_output_channels": 0},
           {"name": "Mac mini Speakers", "max_output_channels": 2},
           {"name": "C-Media USB Headphone Set", "max_output_channels": 2},
           {"name": "BlackHole 2ch", "max_output_channels": 2}]

def player_module(devices=DEVICES, missing=False):
    if missing:
        sys.modules["sounddevice"] = None          # import fails
    else:
        sys.modules["sounddevice"] = fake_sd(devices)
    try:
        import tone_player
    except ImportError:
        return None
    return importlib.reload(tone_player)

def samples(player, frames):
    buf = bytearray(2 * frames)
    view = memoryview(buf)
    player._fill(view, frames, None, None)
    return array.array("h", bytes(buf))

@case("the output devices only, each once")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    assert tp.output_devices() == ["Mac mini Speakers", "C-Media USB Headphone Set", "BlackHole 2ch"]

@case("opens the device chosen by name, mono 16-bit at 48 kHz")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    p = tp.TonePlayer("C-Media USB Headphone Set")
    st = sys.modules["sounddevice"].streams[-1]
    assert st.kw["device"] == 2 and st.kw["channels"] == 1 and st.kw["dtype"] == "int16", st.kw
    assert st.kw["samplerate"] == 48000 and st.started
    p.close(); assert st.closed

@case("a device that isn't there, or no sounddevice: said, with what to do")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    try:
        tp.TonePlayer("Nonexistent")
        assert False, "no error"
    except RuntimeError as err:
        assert "isn't connected" in str(err)
    tp = player_module(missing=True)
    assert tp, "no tone_player"
    assert tp.output_devices() == [] and "sounddevice" in tp.problem() and "libportaudio2" in tp.problem()
    try:
        tp.TonePlayer("C-Media USB Headphone Set"); assert False
    except RuntimeError as err:
        assert "sounddevice" in str(err)

@case("silence until a tone is asked for, and after None")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    p = tp.TonePlayer("C-Media USB Headphone Set")
    assert max(abs(x) for x in samples(p, 256)) == 0
    p.set_tone(1000); assert max(abs(x) for x in samples(p, 256)) > 0
    p.set_tone(None); assert max(abs(x) for x in samples(p, 256)) == 0

@case("a low level: -20 dB of full scale")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    p = tp.TonePlayer("C-Media USB Headphone Set"); p.set_tone(1000)
    peak = max(abs(x) for x in samples(p, 4800))
    assert 3100 < peak < 3300, peak

@case("the level set by the calibration: -26 dBFS, and never above full scale")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    p = tp.TonePlayer("C-Media USB Headphone Set"); p.set_tone(1000)
    p.set_level(-26.0)
    peak = max(abs(x) for x in samples(p, 4800))
    assert 1580 < peak < 1700, peak
    p.set_level(6.0)
    peak = max(abs(x) for x in samples(p, 4800))
    assert peak <= 32767, peak

@case("the right frequency, and no jump between buffers or at a tone change")
def _():
    tp = player_module()
    assert tp, "no tone_player"
    p = tp.TonePlayer("C-Media USB Headphone Set"); p.set_tone(1000)
    a = samples(p, 480); b = samples(p, 480)
    joined = list(a) + list(b)
    crossings = sum(1 for i in range(1, len(joined)) if joined[i - 1] < 0 <= joined[i])
    assert crossings in (19, 20), crossings           # 1000 Hz for 20 ms (the first at sample 0)
    step_max = 2 * math.pi * 1000 / 48000 * 3277 * 1.05
    assert abs(b[0] - a[-1]) <= step_max, (a[-1], b[0])
    p.set_tone(1100); c = samples(p, 480)
    assert abs(c[0] - b[-1]) <= 2 * math.pi * 1100 / 48000 * 3277 * 1.05, (b[-1], c[0])

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
