"""
The radio's knob step on the RX tab (app patch 0047).

    cd src; python3 ../tests/test_knob_step.py .

The link's Set_Tuning_Preset, the config getter and the app's methods,
lifted out with ast and run on stand-ins -- no rig, no window.
"""
import ast, os, sys, textwrap, types
folder = sys.argv[1] if len(sys.argv) > 1 else "."
sys.path.insert(0, folder)

def lift(path, names, cls=None):
    src = open(os.path.join(folder, path)).read()
    tree = ast.parse(src)
    if cls:
        tree = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
    found = {n.name: n for n in ast.walk(tree)
             if isinstance(n, ast.FunctionDef) and n.name in names}
    return src, found

def bind(obj, src, found, ns, on_class=False):
    for name, node in found.items():
        exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
        fn = ns[name]
        static = any(getattr(d, "id", "") == "staticmethod" for d in node.decorator_list)
        if static:
            fn = staticmethod(fn) if on_class else fn
        if on_class:
            setattr(obj, name, fn)
        else:
            setattr(obj, name, fn if static else types.MethodType(fn, obj))

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

quiet = types.SimpleNamespace(debug=lambda *a, **k: None, warn=lambda *a, **k: None)

# ---- the link -----------------------------------------------------------
lsrc, lfound = lift("ubitx_link.py", {"Set_Tuning_Preset"})
lsrc_all = lsrc

def link():
    sent = []
    l = types.SimpleNamespace(toRadioCommandDict={"TS_CMD_TUNESTEP": 17})
    l.sendCommandToMCU = lambda b: sent.append(bytes(b))
    bind(l, lsrc, lfound, {"console": quiet})
    return l, sent

@case("link: presets 1 to 5 are sent as command 17")
def _():
    l, sent = link()
    for n in range(1, 6):
        assert l.Set_Tuning_Preset(n) is True, n
    assert sent == [bytes([17, n, 0, 0, 0]) for n in range(1, 6)], sent

@case("link: 0, 6 and nonsense are not sent (the firmware doesn't check)")
def _():
    l, sent = link()
    for bad in (0, 6, 255, -1, "x", None):
        assert not l.Set_Tuning_Preset(bad), bad
    assert sent == [], sent

def body_of(name):
    tree = ast.parse(lsrc)
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    calls = [c for c in ast.walk(node) if isinstance(c, ast.Call)]
    return {getattr(c.func, "attr", getattr(c.func, "id", "")) for c in calls}

@case("link: connecting no longer sends a preset a fixed time after the reboot")
def _():
    tree = ast.parse(lsrc)
    inits = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "__init__"]
    for node in inits:
        names = {getattr(c.func, "attr", "") for c in ast.walk(node) if isinstance(c, ast.Call)}
        assert "Set_Tuning_Preset" not in names, "an __init__ still sends it"

@case("link: restart_rig no longer sends a preset either")
def _():
    assert "Set_Tuning_Preset" not in body_of("restart_rig")

# ---- the configuration ---------------------------------------------------
csrc, cfound = lift("configuration.py", {"get_Rig_Tuning_Preset", "set_Rig_Tuning_Preset"})

def config(value=None):
    c = types.SimpleNamespace(config_data={}, saves=0)
    import defaultubitx_cec_desktop as d
    defaults = getattr(d, "default_config_data", None) or next(
        v for v in vars(d).values() if isinstance(v, dict) and "Rig Tuning Preset" in v)
    c.getValueOrDefault = lambda k: c.config_data.get(k, defaults.get(k))
    c.saveConfig = lambda: setattr(c, "saves", c.saves + 1)
    c._notify_observers = lambda *a: None
    bind(c, csrc, cfound, {})
    if value is not None:
        c.config_data["Rig Tuning Preset"] = value
    return c

@case("config: the finest step (1) until chosen")
def _():
    assert config().get_Rig_Tuning_Preset() == 1

@case("config: a chosen step is kept; anything out of 1-5 reads as 1")
def _():
    assert config("3").get_Rig_Tuning_Preset() == 3
    for bad in ("0", "6", "x", ""):
        assert config(bad).get_Rig_Tuning_Preset() == 1, bad
    c = config(); c.set_Rig_Tuning_Preset(4)
    assert c.get_Rig_Tuning_Preset() == 4 and c.saves == 1

# ---- the app ---------------------------------------------------------------
NAMES = {"_knob_step_labels", "_knob_step_live", "_knob_step_picked",
         "_put_back_knob_step", "_show_knob_step"}
asrc, afound = lift("ubitx_cec_desktop.py", NAMES, cls="UbitxCecDesktop")

class Picker:
    def __init__(self): self.values, self.chosen, self.state = [], None, "disabled"
    def configure(self, **kw):
        if "values" in kw: self.values = list(kw["values"])
        if "state" in kw: self.state = kw["state"]
    def set(self, v): self.chosen = v

class Clock:
    t = 100.0
    def monotonic(self): return self.t
clock = Clock()

def app(stored=1, rig="connected", presets=(10, 50, 100, 500, 1000), active=2):
    sent, saved = [], []
    cfg = types.SimpleNamespace(get_Rig_Tuning_Preset=lambda: stored,
                                set_Rig_Tuning_Preset=lambda n: saved.append(n))
    ns = {"gv": types.SimpleNamespace(config=cfg), "time": clock, "console": quiet}
    W = type("W", (), {"KNOB_STEP_HOLD_S": 1.5})
    bind(W, asrc, afound, ns, on_class=True)
    w = W()
    w._ready, w.rig_state = True, rig
    w.model = types.SimpleNamespace(tuning_presets=list(presets), active_tuning_preset=active)
    w.connection = types.SimpleNamespace(Set_Tuning_Preset=lambda n: sent.append(n))
    w.knob_step_picker = Picker()
    w._knob_step_shown, w._knob_step_held_until = None, 0.0
    return w, sent, saved

@case("app: the buttons are named from the radio's presets")
def _():
    lab = app()[0]._knob_step_labels
    assert lab([10, 50, 100, 500, 1000]) == ["10 Hz", "50 Hz", "100 Hz", "500 Hz", "1 kHz"]
    assert lab([10, 20, 2500, 1050, 10000]) == ["10 Hz", "20 Hz", "2.5 kHz", "1050 Hz", "10 kHz"]
    names = lab([50, 50, 100, 100, 100])
    assert len(set(names)) == 5, names
    assert names[0] == "50 Hz" and names[1] == "50 Hz (2)", names

@case("app: the active preset shown, live once connected")
def _():
    w, _, _ = app(active=2)
    w._show_knob_step()
    p = w.knob_step_picker
    assert p.values[1] == "50 Hz" and p.chosen == "50 Hz" and p.state == "normal", vars(p)

@case("app: no rig -- greyed, nothing chosen")
def _():
    w, _, _ = app(rig="disconnected")
    w._show_knob_step()
    p = w.knob_step_picker
    assert p.chosen == "" and p.state == "disabled", vars(p)

@case("app: a click is remembered and sent, and held until the radio reports it")
def _():
    w, sent, saved = app(active=2)
    w._show_knob_step()
    w._knob_step_picked("1 kHz")
    assert sent == [5] and saved == [5], (sent, saved)
    w.knob_step_picker.set("1 kHz")             # what the button shows
    w._show_knob_step()                         # the rig still says 2: held
    assert w.knob_step_picker.chosen == "1 kHz"
    clock.t += 2
    w._show_knob_step()                         # no report came: the rig's shown
    assert w.knob_step_picker.chosen == "50 Hz", w.knob_step_picker.chosen
    w.model.active_tuning_preset = 5
    w._show_knob_step()
    assert w.knob_step_picker.chosen == "1 kHz"

@case("app: nothing sent with no rig")
def _():
    w, sent, saved = app(rig="disconnected")
    w._knob_step_picked("10 Hz")
    assert sent == [] and saved == [], (sent, saved)

@case("app: after a boot the chosen step is sent; nothing with no rig")
def _():
    w, sent, _ = app(stored=3)
    w._put_back_knob_step()
    assert sent == [3], sent
    w, sent, _ = app(stored=3, rig="disconnected")
    w._put_back_knob_step()
    assert sent == [], sent

@case("app: the step goes before the VFOs are put back, after every boot")
def _():
    tree = ast.parse(asrc)
    node = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "_restore_vfos")
    order = [getattr(c.func, "attr", "") for c in ast.walk(node) if isinstance(c, ast.Call)]
    assert "_put_back_knob_step" in order, "not called"
    assert order.index("_put_back_knob_step") < order.index("restore_vfos"), order


# ---- 0048: the sizes edited and written into the radio ----------------------
SNAMES = {"steps_to_byte", "byte_to_steps", "storable_steps_near", "write_tuning_steps"}
ssrc, sfound = lift("ubitx_link.py", SNAMES)

def steps_link():
    wrote = []
    class L:
        TUNING_STEP_MAX = 60000
        TUNING_STEP_DEFAULTS = (10, 50, 100, 500, 1000)
    ns = {}
    bind(L, ssrc, sfound, ns, on_class=True)
    ns["uBITX_Link"] = L
    l = L()
    l.set_rig_bytes = lambda name, data, shown=None: wrote.append((name, list(data), shown))
    return l, wrote

def firmware_byte_to_steps(b):          # ubitx_20.ino byteToSteps, as written
    power, base = b >> 6, b & 0x3F
    return base * {1: 10, 2: 100, 3: 1000}.get(power, 1)

@case("0048: every storable size encodes to a byte the firmware reads back as it")
def _():
    l, _ = steps_link()
    sizes = {u * n for u in (1, 10, 100, 1000) for n in range(1, 64) if u * n <= 60000}
    for hz in sizes:
        b = l.steps_to_byte(hz)
        assert b is not None and 0 <= b <= 255, hz
        assert firmware_byte_to_steps(b) == hz == l.byte_to_steps(b), (hz, b)

@case("0048: sizes the radio can't store are refused, with the nearest named")
def _():
    l, _ = steps_link()
    for bad in (0, -5, 65, 750, 6500, 61000, 63000, "x"):
        assert l.steps_to_byte(bad) is None, bad
    assert l.storable_steps_near(750) == (700, 800)
    assert l.storable_steps_near(65) == (63, 70)

@case("0048: the five sizes go to EEPROM 343-347 in one write")
def _():
    l, wrote = steps_link()
    l.write_tuning_steps([10, 25, 100, 250, 1000])
    name, data, shown = wrote[0]
    assert name == "tuning_steps" and shown == [10, 25, 100, 250, 1000], wrote
    assert [firmware_byte_to_steps(b) for b in data] == [10, 25, 100, 250, 1000], data
    spec = None
    tree = ast.parse(lsrc_all)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "RIG_EEPROM":
            spec = ast.literal_eval(node.value)["tuning_steps"]
    assert spec is not None, "no RIG_EEPROM entry"
    assert spec[0] + 256 * spec[1] == 343 and spec[2] == 5, spec
    assert spec[0] + spec[1] + spec[2] < 256, "the firmware's checksum"

@case("0048: a bad size or a wrong count raises, nothing written")
def _():
    l, wrote = steps_link()
    for sizes in ([10, 50, 750, 500, 1000], [10, 50, 100, 500]):
        try:
            l.write_tuning_steps(sizes)
            assert False, sizes
        except ValueError:
            pass
    assert wrote == [], wrote

esrc, efound = lift("ubitx_cec_desktop.py", {"_knob_steps_entered"}, cls="UbitxCecDesktop")

@case("0048: the Edit steps window's entries checked, the nearest named")
def _():
    l, _ = steps_link()
    E = type("E", (), {})
    bind(E, esrc, efound, {"uBITX_Link": type(l)}, on_class=True)
    f = E._knob_steps_entered
    assert f(["10", "50", "100", "500", "1,000"], type(l)) == ([10, 50, 100, 500, 1000], "")
    sizes, problem = f(["10", "50", "750", "500", "1000"], type(l))
    assert sizes is None and "Step 3" in problem and "700 or 800" in problem, problem
    sizes, problem = f(["10", "fifty", "100", "500", "1000"], type(l))
    assert sizes is None and "Step 2" in problem, problem
    sizes, problem = f(["10", "50", "100", "500", "70000"], type(l))
    assert sizes is None and "60,000" in problem, problem

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
