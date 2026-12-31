"""
The rigctld server for digital-mode programs (rigctl_server.py, 2026-12-18):
the protocol WSJT-X's "Hamlib NET rigctl" speaks, PTT with its keepalive and
release, and the radio command it sends (KD8CEC 1.21's command 22).

    cd src; python3 ../tests/test_rigctl_server.py .
"""
import ast
import socket
import sys
import time

sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

try:
    import rigctl_server as rs
except ImportError:
    rs = None


class FakeModel:
    def __init__(self):
        self.vfo_a, self.vfo_b, self.active = 14_074_000, 7_074_000, "a"
        self.mode_a = self.mode_b = "USB"
        self.filter_hz = 2600
        self.transmitting = False
        self.tx_inhibit = False
        self.locked_out = False
        self.band_table = None
    @property
    def rx_vfo(self): return self.active
    def frequency(self, which): return self.vfo_a if which == "a" else self.vfo_b
    def mode_of(self, which): return self.mode_a if which == "a" else self.mode_b
    def tx_locked_out(self): return self.locked_out
    def tx_dial_hz(self): return self.frequency(self.active)


class FakeLink:
    def __init__(self, model):
        self.model, self.sent = model, []
    def tune_to(self, hz, mode=None):
        self.sent.append(("tune", hz)); self.model.vfo_a = hz
    def set_mode_everywhere(self, mode):
        self.sent.append(("mode", mode)); self.model.mode_a = mode
    def set_digital_ptt(self, on):
        self.sent.append(("ptt", on))


class FakeApp:
    """after() on a clock the test moves by hand."""
    def __init__(self):
        self.model = FakeModel()
        self.connection = FakeLink(self.model)
        self.rig_state = "connected"
        self.now, self.timers, self.next = 0, {}, 0
    def after(self, ms, fn):
        self.next += 1; self.timers[self.next] = (self.now + ms, fn); return self.next
    def after_cancel(self, ident):
        self.timers.pop(ident, None)
    def advance(self, ms):
        end = self.now + ms
        while True:
            due = [(t, i) for i, (t, _) in self.timers.items() if t <= end]
            if not due: break
            t, i = min(due); self.now = t; _, fn = self.timers.pop(i); fn()
        self.now = end


def protocol(app=None):
    app = app or FakeApp()
    dm = rs.DigitalModes(app)
    return app, dm, rs.RigctlProtocol(dm, lambda fn: fn())


@case("the module exists")
def _():
    assert rs, "no rigctl_server"

@case("the open handshake: \\chk_vfo answers 0 (no VFO arguments)")
def _():
    _, _, p = protocol()
    assert p.handle("\\chk_vfo") == "0\n"

@case("\\dump_state reads the way Hamlib's netrigctl reads it, up to done")
def _():
    _, _, p = protocol()
    lines = p.handle("\\dump_state").split("\n")
    assert lines[-1] == "" and lines[-2] == "done", lines[-3:]
    it = iter(lines)
    assert next(it) == "1"                  # protocol version
    assert next(it) == "2"                  # model
    next(it)                                # ITU region
    rx = []
    for line in it:
        if line.split() == ["0"] * 7: break
        rx.append(line)
    tx = []
    for line in it:
        if line.split() == ["0"] * 7: break
        tx.append(line)
    assert rx and tx, (rx, tx)
    for line in it:                         # tuning steps
        if line.split() == ["0", "0"]: break
    for line in it:                         # filters
        if line.split() == ["0", "0"]: break
    fixed = [next(it) for _ in range(12)]   # rit xit ifshift ann preamp att + 6 masks
    assert all(f.split()[0].startswith(("0", "0x")) for f in fixed), fixed
    keys = dict(l.split("=", 1) for l in it if "=" in l)
    assert keys.get("ptt_type") == "0x1", keys

@case("frequency: f reads the receive VFO, F tunes it")
def _():
    app, _, p = protocol()
    assert p.handle("f") == "14074000\n"
    assert p.handle("F 7074000.000000") == "RPRT 0\n"
    assert ("tune", 7074000) in app.connection.sent
    assert p.handle("\\get_freq") == "7074000\n"

@case("F to the frequency already set sends nothing to the radio")
def _():
    app, _, p = protocol()
    p.handle("F 14074000"); assert not app.connection.sent, app.connection.sent

@case("F is rounded to the radio's 10 Hz step before it is sent")
def _():
    app, _, p = protocol()
    assert p.handle("F 14073855") == "RPRT 0\n"
    assert app.connection.sent[-1] == ("tune", 14073860), app.connection.sent
    app, _, p = protocol()
    p.handle("F 14074004"); assert not app.connection.sent, app.connection.sent   # rounds to where it is

@case("a second F before the first is confirmed is not lost (WSJT-X 14074060 then 14074000)")
def _():
    app, _, p = protocol()
    link = app.connection
    link._freq_intent, link._freq_sent = None, None
    def tune_unconfirmed(hz, mode=None):        # the radio has not reported yet
        link.sent.append(("tune", hz)); link._freq_sent = hz
    link.tune_to = tune_unconfirmed
    p.handle("F 14074060"); p.handle("F 14074000")
    assert link.sent == [("tune", 14074060), ("tune", 14074000)], link.sent

@case("f right after F answers the new frequency, before the radio has reported it")
def _():
    app, _, p = protocol()
    link = app.connection
    link._freq_intent, link._freq_sent = None, None
    def tune_unconfirmed(hz, mode=None):        # a band change: no report yet
        link.sent.append(("tune", hz)); link._freq_intent = hz; link._freq_sent = hz
    link.tune_to = tune_unconfirmed
    p.handle("F 10136000")
    assert app.model.vfo_a == 14074000          # the radio has not said so yet
    assert p.handle("f") == "10136000\n", "read back the old band"
    link._freq_intent = link._freq_sent = None  # reported: the model has it
    app.model.vfo_a = 10136000
    assert p.handle("f") == "10136000\n"

@case("the lock: get_lock_mode answers 0 then RPRT 0 -- two lines, as Hamlib 4.7 reads it")
def _():
    _, _, p = protocol()
    assert p.handle("\\get_lock_mode") == "0\nRPRT 0\n"
    assert p.handle("\\set_lock_mode 0") == "RPRT 0\n"

@case("PTT in CW: USB first, the PTT command a moment later, and the operator told")
def _():
    app, _, p = protocol()
    app.model.mode_a = "CWL"
    told = []
    app.digital_mode_note = lambda old, why="keyed": told.append(old)
    assert p.handle("T 1") == "RPRT 0\n"
    assert app.connection.sent == [("mode", "USB")], app.connection.sent
    app.advance(rs.MODE_SETTLE_MS)
    assert app.connection.sent == [("mode", "USB"), ("ptt", True)], app.connection.sent
    assert told == ["CWL"], told
    app.advance(rs.KEEPALIVE_MS)
    assert app.connection.sent[-1] == ("ptt", True), "no keepalive after the delayed start"

@case("PTT in CW released before the delayed start: never keyed")
def _():
    app, _, p = protocol()
    app.model.mode_a = "CWU"
    p.handle("T 1"); p.handle("T 0")
    app.advance(rs.MODE_SETTLE_MS + rs.KEEPALIVE_MS)
    assert ("ptt", True) not in app.connection.sent, app.connection.sent

@case("a program's first F with the radio in LSB (Mark, 2026-12-30: WSJT-X never sends M at start): USB, said once")
def _():
    # Mark's --debug rigctl: WSJT-X read "m" (LSB) and set F three times, and
    # never asked for a mode, so nothing decoded.
    app, _, p = protocol()
    app.model.mode_a = "LSB"
    told = []
    app.digital_mode_note = lambda old, why="keyed": told.append((old, why))
    p.handle("F 7074055", client=1); p.handle("F 7074000", client=1)
    assert app.connection.sent.count(("mode", "USB")) == 1, app.connection.sent
    app.advance(0)
    assert told == [("LSB", "connected")], told

@case("the first F only: the operator's LSB afterwards is left alone; a new program is checked again")
def _():
    app, dm, p = protocol()
    p.handle("F 7074000", client=1)                 # in USB: nothing to do
    app.model.mode_a = "LSB"                        # the operator's choice
    p.handle("F 7074100", client=1)
    assert ("mode", "USB") not in app.connection.sent, app.connection.sent
    dm._client_gone(1); dm._poll()                 # the socket thread's release, on the main loop
    p.handle("F 7074000", client=2)
    assert ("mode", "USB") in app.connection.sent, app.connection.sent

@case("USB on connect turned off in Setup: the frequency only")
def _():
    app, dm, p = protocol()
    dm.usb_on_connect = False
    app.model.mode_a = "CWU"
    p.handle("F 10136000", client=1)
    assert ("mode", "USB") not in app.connection.sent, app.connection.sent

@case("PTT in LSB: USB first, then the PTT (2026-12-30: LSB too, not only CW)")
def _():
    app, _, p = protocol()
    app.model.mode_a = "LSB"
    told = []
    app.digital_mode_note = lambda old, why="keyed": told.append((old, why))
    p.handle("T 1")
    assert app.connection.sent == [("mode", "USB")], app.connection.sent
    app.advance(rs.MODE_SETTLE_MS)
    assert app.connection.sent == [("mode", "USB"), ("ptt", True)], app.connection.sent
    assert told == [("LSB", "keyed")], told

@case("a switch out of CW is announced once, not again while the radio catches up")
def _():
    app, _, p = protocol()
    app.model.mode_a = "CWU"
    told = []
    app.digital_mode_note = lambda old, why="keyed": told.append(old)
    dm = p.rig
    assert dm._leave_for_usb("keyed PTT") and dm._leave_for_usb("keyed PTT")
    app.advance(0)
    assert told == ["CWU"], told

@case("M USB then T 1 before the radio reports USB: no switch of our own, no note, PTT after the settle")
def _():
    app, _, p = protocol()
    app.model.mode_a = "CWU"
    told = []
    app.digital_mode_note = lambda old, why="keyed": told.append(old)
    app.connection.set_mode_everywhere = lambda mode: app.connection.sent.append(("mode", mode))  # not reported yet
    p.handle("M USB -1"); p.handle("T 1")
    assert app.connection.sent == [("mode", "USB")], app.connection.sent
    app.advance(rs.MODE_SETTLE_MS)
    assert app.connection.sent == [("mode", "USB"), ("ptt", True)], app.connection.sent
    assert told == [], told

@case("PTT in USB: no mode change, keyed at once")
def _():
    app, _, p = protocol()
    p.handle("T 1")
    assert app.connection.sent == [("ptt", True)], app.connection.sent

@case("F outside the radio's range is refused")
def _():
    _, _, p = protocol()
    assert p.handle("F 144174000") == "RPRT -1\n"

@case("mode: m answers Hamlib's names, M takes data modes as the sideband")
def _():
    app, _, p = protocol()
    assert p.handle("m") == "USB\n2600\n"
    app.model.mode_a = "CWL"; assert p.handle("m").split("\n")[0] == "CWR"
    assert p.handle("M PKTUSB -1") == "RPRT 0\n"
    assert app.model.mode_a == "USB" and ("mode", "USB") in app.connection.sent
    assert p.handle("M CW 500") == "RPRT 0\n" and app.model.mode_a == "CWU"
    assert p.handle("M AM 6000") == "RPRT -1\n"

@case("VFO words in the arguments are skipped (T VFOA 1)")
def _():
    app, _, p = protocol()
    assert p.handle("T VFOA 1") == "RPRT 0\n"
    assert app.connection.sent[-1] == ("ptt", True)

@case("PTT: T 1 sends 22 1, then again every 2 s; T 0 sends 22 0 and stops")
def _():
    app, dm, p = protocol()
    assert p.handle("T 1") == "RPRT 0\n"
    app.advance(2000); app.advance(2000)
    assert [s for s in app.connection.sent if s[0] == "ptt"] == [("ptt", True)] * 3, app.connection.sent
    assert p.handle("t") == "1\n"
    assert p.handle("T 0") == "RPRT 0\n"
    app.advance(10000)
    assert app.connection.sent[-1] == ("ptt", False)
    assert [s for s in app.connection.sent if s[0] == "ptt"].count(("ptt", True)) == 3
    assert p.handle("t") == "0\n"

@case("PTT is refused with no radio, with TX stop on, and outside the band lock")
def _():
    app, _, p = protocol(); app.rig_state = "silent"
    assert p.handle("T 1") == "RPRT -6\n"
    app, _, p = protocol(); app.model.tx_inhibit = True
    assert p.handle("T 1") == "RPRT -9\n"
    app, _, p = protocol(); app.model.locked_out = True
    assert p.handle("T 1") == "RPRT -9\n"
    assert not app.connection.sent

@case("a refused PTT says why on the console (TX off, band lock, no radio)")
def _():
    import console
    said = []
    real = console.warn
    console.warn = lambda *a, **k: said.append(" ".join(map(str, a)))
    try:
        app, _, p = protocol(); app.model.tx_inhibit = True; p.handle("T 1")
        app, _, p = protocol(); app.model.locked_out = True; p.handle("T 1")
        app, _, p = protocol(); app.rig_state = "silent"; p.handle("T 1")
    finally:
        console.warn = real
    assert len(said) == 3, said
    assert "TX off" in said[0] and "band lock" in said[1] and "14074000" in said[1] \
        and "not connected" in said[2], said

@case("a program that disconnects while holding PTT has it released; another's is left")
def _():
    app, dm, p = protocol()
    p.handle("T 1", client=1)
    dm._release_ptt(client=2); assert dm._ptt_on
    dm._release_ptt(client=1); assert not dm._ptt_on
    assert app.connection.sent[-1] == ("ptt", False)

@case("stopping the server ends a transmission it started")
def _():
    app, dm, p = protocol()
    p.handle("T 1"); dm.stop()
    assert app.connection.sent[-1] == ("ptt", False)

@case("split: s answers off, S 0 is accepted, S 1 is not implemented")
def _():
    _, _, p = protocol()
    assert p.handle("s") == "0\nVFOA\n"
    assert p.handle("S 0 VFOA") == "RPRT 0\n"
    assert p.handle("S 1 VFOB") == "RPRT -4\n"

@case("unknown commands are 'not implemented'; q closes")
def _():
    _, _, p = protocol()
    assert p.handle("\\get_rit") == "RPRT -4\n"
    assert p.handle("l STRENGTH") == "RPRT -4\n"
    assert p.handle("q") is None

@case("over a real socket: a WSJT-X-like session, two commands in one packet")
def _():
    app = FakeApp()
    dm = rs.DigitalModes(app)
    server = rs.RigctlServer(rs.RigctlProtocol(dm, lambda fn: fn()), 0)
    assert server.start() is None
    try:
        s = socket.create_connection(("127.0.0.1", server.port), timeout=2)
        f = s.makefile("rwb")
        f.write(b"\\chk_vfo\n"); f.flush()
        assert f.readline() == b"0\n"
        f.write(b"\\dump_state\n"); f.flush()
        while f.readline() != b"done\n": pass
        f.write(b"f\nm\n"); f.flush()
        assert f.readline() == b"14074000\n"
        assert f.readline() == b"USB\n" and f.readline() == b"2600\n"
        f.write(b"F 10136000\n"); f.flush()
        assert f.readline() == b"RPRT 0\n"
        f.write(b"q\n"); f.flush()
        assert f.readline() == b""          # closed by the server
        s.close()
    finally:
        server.stop()
    assert ("tune", 10136000) in app.connection.sent

@case("a port already in use is reported, not raised")
def _():
    holder = socket.socket(); holder.bind(("127.0.0.1", 0)); holder.listen(1)
    try:
        port = holder.getsockname()[1]
        server = rs.RigctlServer(rs.RigctlProtocol(None, None), port)
        server._sock = None
        problem = server.start()
        if problem is None:                 # SO_REUSEADDR may allow it on some systems
            server.stop()
        else:
            assert str(port) in problem, problem
    finally:
        holder.close()

@case("the link's set_digital_ptt sends 59 58 68 | 22 on 0 0 0 | FF FF 73")
def _():
    src = open("ubitx_link.py").read()
    assert '"TS_CMD_PTT": 22' in src, "TS_CMD_PTT not in the command table"
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "set_digital_ptt")
    ns = {}
    exec(compile(ast.Module([fn], []), "set_digital_ptt", "exec"), ns)
    class L:
        toRadioCommandDict = {"TS_CMD_PTT": 22}
        def __init__(self): self.sent = []
        def sendCommandToMCU(self, b): self.sent.append(b)
    link = L()
    ns["set_digital_ptt"](link, True); ns["set_digital_ptt"](link, False)
    assert link.sent == [bytes([22, 1, 0, 0, 0]), bytes([22, 0, 0, 0, 0])], link.sent

@case("the settings have their defaults: off, port 4533")
def _():
    import defaultubitx_cec_desktop as d
    assert d.default_config_data["Rigctl Server Switch"] == "False"
    assert d.default_config_data["Rigctl Server Port"] == 4533
    assert d.default_config_data["Rigctl USB On Connect"] == "True"

for line in out:
    print(line)
print(f"\n{sum(l.startswith('PASS') for l in out)} passed, {sum(l.startswith('FAIL') for l in out)} failed")
