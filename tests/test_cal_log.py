"""
A log file for each calibration run (app patch 0049): console's capture,
app_paths.log_path's dated names and its keeping of the last five, and the
app's _calibration_log_start / _calibration_log_stop.

    cd src; python3 ../tests/test_cal_log.py .
"""
import ast, os, sys, tempfile, textwrap, time, types, importlib
folder = sys.argv[1] if len(sys.argv) > 1 else "."
sys.path.insert(0, folder)

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

sys.argv = [sys.argv[0]]                     # no --debug: nothing asked for
import console
import app_paths

def fresh_home():
    home = tempfile.mkdtemp()
    app_paths.CONFIG_DIR = os.path.join(home, ".ubitx_cec_desktop")
    app_paths._made = False
    return home

@case("console: while capturing, rig detail goes to the file though not asked for")
def _():
    d = tempfile.mkdtemp(); path = os.path.join(d, "x.log")
    assert console.capture_start(path, ["header line"])
    console.debug("rig", "[cal] round 1:", "error -2.2 Hz")
    console.debug("trace", "every SDR command")           # not captured unless printed
    console.warn("[cal] the radio refused it")
    console.note("[window] Done.")
    console.capture_stop()
    console.debug("rig", "after the end")
    text = open(path).read()
    for want in ("header line", "[cal] round 1: error -2.2 Hz",
                 "[cal] the radio refused it", "[window] Done."):
        assert want in text, (want, text)
    assert "every SDR command" not in text and "after the end" not in text, text
    line = text.splitlines()[1]
    assert line[2] == ":" and line[12:14] == "  ", line      # 11:44:05.123  ...

@case("console: no capture -- nothing written, nothing fails")
def _():
    console.capture_stop()
    console.note("nowhere"); console.debug("rig", "nowhere")

@case("console: a file that can't be made -- False, and no capture left open")
def _():
    assert console.capture_start("/nonexistent/dir/x.log") is False
    assert console._capture is None

@case("log_path: dated name in ~/.ubitx_cec_desktop/logs")
def _():
    fresh_home()
    when = time.mktime((2026, 12, 31, 11, 44, 5, 0, 0, -1))
    path = app_paths.log_path("calibration", now=when)
    assert path.endswith(os.path.join(".ubitx_cec_desktop", "logs",
                                      "calibration-2026-12-31-114405.log")), path

@case("log_path: the last five kept, the oldest removed; other files left")
def _():
    fresh_home()
    logs = os.path.join(app_paths.CONFIG_DIR, "logs")
    os.makedirs(logs)
    names = [f"calibration-2026-12-{d:02d}-100000.log" for d in range(20, 27)]
    for n in names + ["other-2026-12-01-100000.log", "notes.txt"]:
        open(os.path.join(logs, n), "w").close()
    when = time.mktime((2026, 12, 31, 11, 44, 5, 0, 0, -1))
    path = app_paths.log_path("calibration", now=when)
    open(path, "w").close()
    left = sorted(f for f in os.listdir(logs) if f.startswith("calibration-"))
    assert left == names[-4:] + [os.path.basename(path)], left
    assert "other-2026-12-01-100000.log" in os.listdir(logs)
    assert "notes.txt" in os.listdir(logs)

# ---- the app's two methods
src = open(os.path.join(folder, "ubitx_cec_desktop.py")).read()
tree = ast.parse(src)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "UbitxCecDesktop")
found = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)
         and n.name in ("_calibration_log_start", "_calibration_log_stop", "_cal_log_title")}

def app():
    home = fresh_home()
    m = types.SimpleNamespace(firmware="+v2.00", rx_vfo="a", split=False, rit=False,
                              frequency=lambda w: 14145580, mode_of=lambda w: "USB")
    ns = {"log_path": app_paths.log_path, "console": console, "time": time,
          "CAL_LOGS_KEPT": 5,
          "gv": types.SimpleNamespace(APPVERSION="1.0rc2", config=types.SimpleNamespace(
              config_data={"SDR Software": "SDRoxide"}))}
    W = type("W", (), {"CAL_KINDS": {"master": {"name": "master calibration"},
                                     "bfo": {"name": "SSB BFO"}}})
    for name, node in found.items():
        exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
        setattr(W, name, ns[name])
    w = W(); w.model = m; w.rig_note = "connected on /dev/cu.usbserial-0001"
    w._cal_log_state = {"log": None}
    return w

@case("app: a run opens a log with a header, and closing it gives its path")
def _():
    assert set(found) == {"_calibration_log_start", "_calibration_log_stop",
                          "_cal_log_title"}, set(found)
    w = app()
    w._calibration_log_start("master")
    path = w._cal_log_state["log"]
    assert path and os.path.exists(path), path
    console.debug("rig", "[cal] round 1: carrier 14145579.2 Hz")
    assert w._calibration_log_stop() == path
    text = open(path).read()
    assert "calibration calibration" not in text, text.splitlines()[0]
    for want in ("uBITX CEC Desktop 1.0rc2: master calibration, ", "+v2.00",
                 "/dev/cu.usbserial-0001", "SDRoxide", "14145580 USB",
                 "[cal] round 1", "end of the run"):
        assert want in text, (want, text)
    assert console._capture is None
    assert w._calibration_log_stop() is None          # nothing open: nothing to say

@case("app: six runs leave five logs")
def _():
    w = app()
    for i in range(6):
        w._calibration_log_start("bfo")
        w._calibration_log_stop()
        time.sleep(1.05)                               # a new second, a new name
    logs = os.path.join(app_paths.CONFIG_DIR, "logs")
    assert len(os.listdir(logs)) == 5, os.listdir(logs)

# ---- the window's box, and its setting
csrc = open(os.path.join(folder, "configuration.py")).read()
cfound = {n.name: n for n in ast.walk(ast.parse(csrc)) if isinstance(n, ast.FunctionDef)
          and n.name in ("get_Calibration_Log", "set_Calibration_Log")}

@case("config: the log on unless turned off, and kept when turned off")
def _():
    import defaultubitx_cec_desktop as d
    c = types.SimpleNamespace(config_data={})
    c.getValueOrDefault = lambda k: c.config_data.get(k, d.default_config_data.get(k))
    c.saveConfig = lambda: None
    c._notify_observers = lambda *a: None
    for name, node in cfound.items():
        ns = {}
        exec(textwrap.dedent(ast.get_source_segment(csrc, node)), ns)
        setattr(c, name, types.MethodType(ns[name], c))
    assert c.get_Calibration_Log() is True
    c.set_Calibration_Log(False)
    assert c.get_Calibration_Log() is False and c.config_data["Calibration Log"] == "False"

@case("window: a run is logged only with the box ticked; the end names file and folder")
def _():
    dialog = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_calibrate_dialog")
    text = ast.get_source_segment(src, dialog)
    assert "Save a log file of each run" in text, "no box"
    assert "get_Calibration_Log()" in text and "set_Calibration_Log(" in text
    assert "if on and log_on.get():" in text, "a run logged whatever the box says"
    assert "Log saved: {os.path.basename(path)}" in text and "os.path.dirname(path)" in text

@case("FIX (2027-01-01): the kind in the name, five kept of each")
def _():
    w = app()
    for kind in ("master", "bfo", "master"):
        w._calibration_log_start(kind); w._calibration_log_stop()
        time.sleep(1.05)
    names = sorted(os.listdir(os.path.join(app_paths.CONFIG_DIR, "logs")))
    assert [n.split("-")[1] for n in names] == ["bfo", "mc", "mc"], names
    for i in range(5):
        w._calibration_log_start("master"); w._calibration_log_stop()
        time.sleep(1.05)
    names = os.listdir(os.path.join(app_paths.CONFIG_DIR, "logs"))
    assert sum(n.startswith("calibration-mc-") for n in names) == 5, names
    assert sum(n.startswith("calibration-bfo-") for n in names) == 1, names

@case("FIX (2027-01-01): Copy log path puts the full path on the clipboard")
def _():
    dialog = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_calibrate_dialog")
    text = ast.get_source_segment(src, dialog)
    assert '"Copy log path"' in text and "command=copy_log_path" in text, "no button"
    assert "self._to_clipboard(path)" in text, "not copied"
    assert 'state["log_path"] = path' in text
    node = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_to_clipboard")
    ns = {"console": console}
    exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
    board = []
    w = types.SimpleNamespace(clipboard_clear=board.clear, clipboard_append=board.append,
                              update=lambda: None)
    ns["_to_clipboard"](w, "/Users/mark/.ubitx_cec_desktop/logs/calibration-mc-x.log")
    assert board == ["/Users/mark/.ubitx_cec_desktop/logs/calibration-mc-x.log"], board

@case("FIX (2027-01-01): the headers read \"master calibration\" and \"SSB BFO calibration\"")
def _():
    w = app()
    assert w._cal_log_title("master") == "master calibration"
    assert w._cal_log_title("bfo") == "SSB BFO calibration"

@case("FIX (2027-01-01): Copy log path under the window's text, not in the row of buttons")
def _():
    dialog = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_calibrate_dialog")
    text = ast.get_source_segment(src, dialog)
    assert 'sCTkButtonSecondary(body, text="Copy log path"' in text, "not under the text"
    assert 'copy_log.pack(anchor="w", pady=(6, 0), after=status)' in text

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
