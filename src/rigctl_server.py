#!/usr/bin/python3
"""
rigctl_server -- uBITX CEC Desktop as a Hamlib rigctld server, so digital-mode
programs (WSJT-X, JS8Call, fldigi) can set the frequency and mode and key the
radio through it. Added 2026-12-18.

WHY THE APPLICATION AND NOT A SEPARATE PROGRAM

Only one program can open the radio's serial port, and uBITX CEC Desktop has
it. A separate server could reach the radio only through the application, so
the server lives here and uses what the application already has: the model
(frequency, mode, transmit state) and the link (commands to the radio).

WHAT THE OTHER PROGRAMS SEE

Hamlib's "network rig", listed in their radio settings as "Hamlib NET rigctl"
(Hamlib rig model 2), connected to localhost and this server's port (4533 by
default -- 4532, Hamlib's own default, is where the application finds Brown's
rigctld as a client). The server speaks enough of rigctld's protocol for
those programs: the open handshake (\\chk_vfo, \\dump_state), frequency (f F),
mode (m M), PTT (t T), VFO (v V) and split (s S, off only). Anything else is
answered RPRT -4, "not implemented", which Hamlib treats as such.

PTT AND THE RADIO'S WATCHDOG

PTT goes to the radio as KD8CEC 1.21's Nextion-protocol command 22: "22 1"
transmit, "22 0" receive. The firmware drops back to receive if "22 1" is not
repeated within 5 s, so while a program holds PTT the application repeats it
every 2 s (KEEPALIVE_MS). If the application, the connection or the program
dies, the radio is off the air within 5 s by itself. A program that
disconnects while holding PTT has it released at once.

THREADS

The server's sockets run on threads of their own. Everything that touches the
model or the link runs on the application's main loop: a request is put on a
queue that the main loop drains every POLL_MS, and the socket thread waits for
its answer. So the radio link is used from one place, as it always has been.
"""
import queue
import socket
import threading
import time

import console

DEFAULT_PORT = 4533
KEEPALIVE_MS = 2000          # the firmware's watchdog is 5 s
USB_SWITCH_QUIET_S = 3.0      # a switch to USB is announced once in this time
MODE_SETTLE_MS = 150         # after a mode change, before the PTT command (see set_ptt)
POLL_MS = 20
CALL_TIMEOUT_S = 2.0

# Hamlib error codes (negated in RPRT lines).
RIG_OK, RIG_EINVAL, RIG_ENIMPL, RIG_ETIMEOUT, RIG_EIO, RIG_ERJCTED = 0, 1, 4, 5, 6, 9

# The radio's modes as Hamlib names them, and back. CWU is Hamlib's CW, CWL
# its CWR. The data modes the programs may ask for land on the matching
# sideband: the uBITX has no separate data mode.
TO_HAMLIB = {"USB": "USB", "LSB": "LSB", "CWU": "CW", "CWL": "CWR"}
FROM_HAMLIB = {"USB": "USB", "PKTUSB": "USB", "LSB": "LSB", "PKTLSB": "LSB",
               "CW": "CWU", "CWR": "CWL"}

LOWEST_HZ, HIGHEST_HZ = 100_000, 30_000_000

# Words that name a VFO, skipped wherever an argument is looked for, so a
# program that sends them ("T VFOA 1", "F VFOA 14074000") is understood too.
VFO_WORDS = {"VFOA", "VFOB", "VFOC", "CURRVFO", "VFO", "MAIN", "SUB", "MEM",
             "MAINA", "MAINB", "SUBA", "SUBB", "TX", "RX"}

LONG_NAMES = {"get_freq": "f", "set_freq": "F", "get_mode": "m", "set_mode": "M",
              "get_ptt": "t", "set_ptt": "T", "get_vfo": "v", "set_vfo": "V",
              "get_split_vfo": "s", "set_split_vfo": "S", "quit": "q"}

# Hamlib mode bits: CW 0x2, USB 0x4, LSB 0x8, CWR 0x80, PKTLSB 0x400, PKTUSB 0x800.
_MODES = "0xc8e"

# What \dump_state answers: the rig's capabilities in rigctld's protocol 1.
# The fixed part is read line by line, in this order, by Hamlib's netrigctl;
# then key=value lines up to "done". Frequencies in Hz, power in mW.
DUMP_STATE = "".join(line + "\n" for line in (
    "1",                                            # rigctld protocol version
    "2",                                            # rig model: NET rigctl
    "2",                                            # ITU region
    f"100000.000000 30000000.000000 {_MODES} -1 -1 0x3 0x0",   # receive range
    "0 0 0 0 0 0 0",                                # end of receive ranges
    f"1800000.000000 30000000.000000 {_MODES} 1000 10000 0x3 0x0",  # transmit
    "0 0 0 0 0 0 0",                                # end of transmit ranges
    f"{_MODES} 1",                                  # tuning step: 1 Hz
    "0 0",                                          # end of tuning steps
    f"{_MODES} 2400",                               # filter width
    "0 0",                                          # end of filters
    "0",                                            # max RIT
    "0",                                            # max XIT
    "0",                                            # max IF shift
    "0",                                            # announces
    "0",                                            # preamps
    "0",                                            # attenuators
    "0x0", "0x0",                                   # get / set functions
    "0x0", "0x0",                                   # get / set levels
    "0x0", "0x0",                                   # get / set parameters
    "vfo_ops=0x0",
    "ptt_type=0x1",                                 # PTT by CAT
    "targetable_vfo=0x0",
    "has_set_vfo=0",
    "has_get_vfo=0",
    "has_set_freq=1",
    "has_get_freq=1",
    "has_set_conf=0",
    "has_get_conf=0",
    "has_power2mW=0",
    "has_mW2power=0",
    "timeout=1000",
    "done",
))


def rprt(code):
    return f"RPRT {-abs(code) if code else 0}\n"


class RigctlProtocol:
    """
    One line in, the reply out -- no sockets, so it can be tested alone.

    `rig` answers on the main loop: get_freq(), set_freq(hz), get_mode(),
    set_mode(mode), get_ptt(), set_ptt(on, client) -- the setters return a
    Hamlib error code (0 for done). `call(fn)` runs fn on the main loop and
    returns its result, or raises TimeoutError.
    """

    def __init__(self, rig, call):
        self.rig = rig
        self.call = call

    def handle(self, line, client=None):
        """The reply to one command line, or None to close the connection."""
        line = line.strip()
        if not line:
            return ""
        if line[0] in "+;|,":            # extended response: answered plainly
            line = line[1:].strip()
        if line.startswith("\\"):
            parts = line[1:].split()
            name = parts[0] if parts else ""
            args = parts[1:]
            cmd = LONG_NAMES.get(name, "\\" + name)
        else:
            cmd, args = line[0], line[1:].split()
        args = [a for a in args if a.upper() not in VFO_WORDS]

        try:
            return self._dispatch(cmd, args, client)
        except TimeoutError:
            return rprt(RIG_ETIMEOUT)

    def _dispatch(self, cmd, args, client):
        if cmd in ("q", "Q"):
            return None
        if cmd == "\\chk_vfo":
            return "0\n"
        if cmd == "\\dump_state":
            return DUMP_STATE
        if cmd == "\\get_powerstat":
            return "1\n"
        if cmd == "\\set_vfo_opt":
            return rprt(RIG_OK)
        # FIX (2026-12-24): THE MODE LOCK, AS RIGCTLD ANSWERS IT: "0", then
        # "RPRT 0". Hamlib 4.7's netrigctl asks \get_lock_mode before every
        # mode change and reads TWO lines. One line -- "RPRT -4", or "0" alone
        # -- left it waiting 20 s for the second, after which it dropped the
        # mode change: WSJT-X stalled 20 s per try and never sent "M USB"
        # (Mark's WSJT-X_RigControl.log: rig_set_mode elapsed=20020ms).
        if cmd == "\\get_lock_mode":
            return "0\nRPRT 0\n"
        if cmd == "\\set_lock_mode":
            return rprt(RIG_OK)

        if cmd == "f":
            return f"{self.call(self.rig.get_freq)}\n"
        if cmd == "F":
            try:
                hz = int(round(float(args[0])))
            except (IndexError, ValueError):
                return rprt(RIG_EINVAL)
            if not LOWEST_HZ <= hz <= HIGHEST_HZ:
                return rprt(RIG_EINVAL)
            return rprt(self.call(lambda: self.rig.set_freq(hz, client)))

        if cmd == "m":
            mode, width = self.call(self.rig.get_mode)
            return f"{mode}\n{width}\n"
        if cmd == "M":
            if not args:
                return rprt(RIG_EINVAL)
            mode = FROM_HAMLIB.get(args[0].upper())
            if mode is None:
                return rprt(RIG_EINVAL)
            return rprt(self.call(lambda: self.rig.set_mode(mode)))

        if cmd == "t":
            return f"{1 if self.call(self.rig.get_ptt) else 0}\n"
        if cmd == "T":
            try:
                on = int(args[-1]) != 0
            except (IndexError, ValueError):
                return rprt(RIG_EINVAL)
            return rprt(self.call(lambda: self.rig.set_ptt(on, client)))

        if cmd == "v":
            return "VFOA\n"
        if cmd == "V":
            return rprt(RIG_OK)
        if cmd == "s":
            return "0\nVFOA\n"
        if cmd == "S":
            # Only "split off". WSJT-X's Split Operation is set to None or
            # Fake It, which change the frequency instead.
            if args and args[0] == "0":
                return rprt(RIG_OK)
            return rprt(RIG_ENIMPL)

        return rprt(RIG_ENIMPL)


class RigctlServer:
    """The listening socket and one thread per connected program."""

    def __init__(self, protocol, port, host="127.0.0.1", on_disconnect=None):
        self.protocol = protocol
        self.port = port
        self.host = host
        self.on_disconnect = on_disconnect      # called (on a socket thread) with the client id
        self._sock = None
        self._stop = threading.Event()
        self._clients = set()
        self._lock = threading.Lock()
        self._next_id = 0

    def start(self):
        """Starts listening. Returns None, or a sentence saying why it could not."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(4)
        except OSError as e:
            try:
                sock.close()
            except Exception:
                pass
            return f"port {self.port} can't be used ({e.strerror or e})"
        sock.settimeout(0.5)
        self.port = sock.getsockname()[1]       # the real one, if 0 was asked for
        self._sock = sock
        self._stop.clear()
        threading.Thread(target=self._accept_loop, name="rigctl-accept", daemon=True).start()
        return None

    def stop(self):
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        with self._lock:
            clients = list(self._clients)
        for conn in clients:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass

    def client_count(self):
        with self._lock:
            return len(self._clients)

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                self._next_id += 1
                client = self._next_id
                self._clients.add(conn)
            threading.Thread(target=self._serve, args=(conn, client),
                             name=f"rigctl-{client}", daemon=True).start()

    def _serve(self, conn, client):
        console.debug("rig", f"[rigctl] program {client} connected")
        buf = b""
        try:
            conn.settimeout(None)
            while not self._stop.is_set():
                data = conn.recv(1024)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("ascii", "replace")
                    reply = self.protocol.handle(line, client)
                    # FIX (2026-12-24): every request and its answer, with
                    # --debug rigctl -- to see what a program asks and when.
                    # FIX (2026-12-24): with the time, to see the gaps.
                    console.debug("rigctl", f"[rigctl] {time.monotonic() % 1000:7.3f} "
                                  f"{client} < {line.strip()!r}  > {(reply or '').strip()!r}")
                    if reply is None:
                        return
                    if reply:
                        conn.sendall(reply.encode("ascii"))
        except OSError:
            pass
        finally:
            with self._lock:
                self._clients.discard(conn)
            try:
                conn.close()
            except Exception:
                pass
            console.debug("rig", f"[rigctl] program {client} disconnected")
            if self.on_disconnect:
                self.on_disconnect(client)


class DigitalModes:
    """
    The server as the application runs it: started and stopped from Setup,
    answering from the model, commanding through the link, keeping PTT alive.

    `app` gives: after(ms, fn), after_cancel(id), model, connection, rig_state.
    """

    def __init__(self, app):
        self.app = app
        self.server = None
        self.problem = None
        self._queue = queue.Queue()
        self._poll_id = None
        self._ptt_on = False
        self._ptt_owner = None
        self._keepalive_id = None
        self.on_status = None           # called on the main loop when the status changes
        # FIX (2026-12-30): USB FOR A PROGRAM THAT HAS JUST CONNECTED. WSJT-X reads
        # the mode when it starts but sets it only on a band change, so a radio
        # left in LSB stayed there and nothing decoded (Mark's --debug rigctl:
        # "m" answered LSB, no "M" at all). The first frequency a program sets
        # puts the radio in USB, once per program, unless Setup turns it off.
        self.usb_on_connect = True
        self._usb_checked = set()       # the programs whose first frequency has been seen

    # -- starting and stopping (main loop) ---------------------------------
    def start(self, port):
        self.stop()
        protocol = RigctlProtocol(self, self.call)
        server = RigctlServer(protocol, port, on_disconnect=self._client_gone)
        self.problem = server.start()
        if self.problem is None:
            self.server = server
            self._poll_id = self.app.after(POLL_MS, self._poll)
            console.debug("rig", f"[rigctl] listening on 127.0.0.1:{port}")
        else:
            console.warn(f"[rigctl] {self.problem}")
        self._status()

    def stop(self):
        self._release_ptt()
        if self.server is not None:
            self.server.stop()
            self.server = None
        if self._poll_id is not None:
            try:
                self.app.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        self.problem = None
        self._status()

    def status_text(self):
        if self.server is not None:
            return f"listening on port {self.server.port}"
        if self.problem:
            return self.problem
        return ""

    def _status(self):
        if self.on_status:
            self.on_status()

    # -- the bridge from the socket threads ----------------------------------
    def call(self, fn):
        """Runs fn on the main loop; called from a socket thread."""
        done = threading.Event()
        box = {}

        def run():
            try:
                box["value"] = fn()
            except Exception as e:          # an error in the app is the app's, not the program's
                console.warn(f"[rigctl] {type(e).__name__}: {e}")
                box["value"] = RIG_EIO
            done.set()

        self._queue.put(run)
        if not done.wait(CALL_TIMEOUT_S):
            raise TimeoutError
        return box["value"]

    def _poll(self):
        while True:
            try:
                fn = self._queue.get_nowait()
            except queue.Empty:
                break
            fn()
        if self.server is not None:
            self._poll_id = self.app.after(POLL_MS, self._poll)

    def _client_gone(self, client):
        # On a socket thread: the release happens on the main loop.
        self._queue.put(lambda: self._release_ptt(client))
        self._queue.put(lambda: self._usb_checked.discard(client))

    # -- the rig (main loop) ---------------------------------------------------
    def _connected(self):
        return getattr(self.app, "rig_state", "") == "connected"

    def get_freq(self):
        """
        FIX (2026-12-24): WHERE THE RADIO IS GOING while a write is on its way,
        as set_freq judges it. WSJT-X reads the frequency back as soon as it
        has set it; a band change takes the Nano a moment to report, so the
        read found the old band, WSJT-X took it that the radio had moved back,
        and its band box went back to the old band for a while, the radio
        already on the new one (Mark: 30 m, then 20 m again).
        """
        m = self.app.model
        link = getattr(self.app, "connection", None)
        pending = getattr(link, "_freq_intent", None)
        if pending is None:
            pending = getattr(link, "_freq_sent", None)
        if pending is not None:
            return int(pending)
        return int(m.frequency(m.rx_vfo))

    def set_freq(self, hz, client=None):
        if not self._connected():
            return RIG_EIO
        m = self.app.model
        # FIX (2026-12-20): TO THE RADIO'S 10 Hz STEP. Asked for 14 073 855
        # the radio holds 14 073 850, and the link then waited for a report of
        # the exact figure that could never come ("no report ... giving up").
        hz = int(round(hz / 10.0)) * 10
        console.debug("rig", f"[rigctl] program asks for {hz} Hz")
        # FIX (2026-12-20): AGAINST WHERE THE RADIO IS GOING, not where it was
        # last reported. Two requests close together (WSJT-X: 14 074 060, then
        # 14 074 000) found the model still on 14 074 000 -- the first write
        # unconfirmed -- so the second was taken as "already there" and
        # dropped. A write in flight or queued in the link is the target.
        link = self.app.connection
        target = getattr(link, "_freq_intent", None)
        if target is None:
            target = getattr(link, "_freq_sent", None)
        if target is None:
            target = int(m.frequency(m.rx_vfo))
        # FIX (2026-12-24): a switch out of CW here was a way round WSJT-X's 20 s
        # stall (the lock's one-line answer, see \get_lock_mode) and was taken
        # out, on the belief that WSJT-X then set USB itself. It does only on a
        # band change (2026-12-30) -- see usb_on_connect.
        if int(target) != hz:
            link.tune_to(hz)
        if client not in self._usb_checked:
            self._usb_checked.add(client)
            if self.usb_on_connect and self._leave_for_usb("connected", "connected"):
                link.set_mode_everywhere("USB")
        return RIG_OK

    def _leave_for_usb(self, what, why="keyed"):
        """
        True if the radio is in a mode other than USB (and so must go to USB):
        says so on the console and in the app's note. The caller sends the
        mode change. FIX (2026-12-30): LSB too, not only CW -- FT8 keyed in LSB
        goes out on the wrong side of the dial. `why` is "keyed" or
        "connected", for the note's wording.
        """
        m = self.app.model
        mode = m.mode_of(getattr(m, "tx_vfo", m.rx_vfo))
        if str(mode) == "USB":
            return False
        # FIX (2026-12-24): ONCE PER SWITCH. The radio reports USB a moment
        # after it is asked; a request meanwhile found CW again and said so
        # again (three warnings at WSJT-X's start).
        now = time.monotonic()
        if now - getattr(self, "_usb_asked_at", -1e9) < USB_SWITCH_QUIET_S:
            return True
        self._usb_asked_at = now
        console.warn(f"[rigctl] a program {what} in {mode}: digital modes need "
                     f"USB -- switching the radio to USB")
        note = getattr(self.app, "digital_mode_note", None)
        if note:
            self.app.after(0, lambda: note(mode, why))
        return True

    def get_mode(self):
        m = self.app.model
        mode = TO_HAMLIB.get(m.mode_of(m.rx_vfo), "USB")
        width = int(getattr(m, "filter_hz", 0) or 2400)
        return mode, width

    def set_mode(self, mode):
        if not self._connected():
            return RIG_EIO
        console.debug("rig", f"[rigctl] program asks for {mode}")
        m = self.app.model
        # FIX (2026-12-24): remembered, so a PTT straight after is not taken
        # for one in CW while the radio is still on its way (see set_ptt).
        self._program_mode = (mode, time.monotonic())
        if m.mode_of(m.rx_vfo) != mode:
            self.app.connection.set_mode_everywhere(mode)
        return RIG_OK

    def _program_left_cw(self):
        """
        FIX (2026-12-24): the program itself asked for a mode other than CW a
        moment ago. WSJT-X sends "M USB" and then "T 1" 180 ms later -- before
        the radio has reported USB -- and the PTT check took the CW the model
        still showed for a switch of its own, with a note saying the app had
        done what WSJT-X did (Mark).
        """
        asked = getattr(self, "_program_mode", None)
        # FIX (2026-12-30): asked for USB -- the PTT check now switches out of
        # any other mode, LSB included, so only USB is "on its way".
        return (asked is not None and str(asked[0]) == "USB"
                and time.monotonic() - asked[1] < USB_SWITCH_QUIET_S)

    def get_ptt(self):
        return self._ptt_on or bool(getattr(self.app.model, "transmitting", False))

    def set_ptt(self, on, client=None):
        if not on:
            self._release_ptt()
            return RIG_OK
        if not self._connected():
            console.warn(f"[rigctl] PTT refused: the radio is not connected "
                         f"(rig state: {getattr(self.app, 'rig_state', '?')})")
            return RIG_EIO
        m = self.app.model
        # FIX (2026-12-20): SAY WHY. The program only sees "Command rejected
        # by the rig" (RPRT -9); the operator needs to know which refusal.
        if getattr(m, "tx_inhibit", False):
            console.warn("[rigctl] PTT refused: TX off is on (the radio's "
                         "transmit stop) -- turn it off on the TX panel")
            return RIG_ERJCTED
        if m.tx_locked_out():
            table = m.band_table
            ranges = ", ".join(f"{lo}-{hi}" for lo, hi in table.ranges) if table else "none"
            console.warn(f"[rigctl] PTT refused: {m.tx_dial_hz()} Hz is outside the "
                         f"radio's band lock (bands in kHz: {ranges})")
            return RIG_ERJCTED
        # FIX (2026-12-24): NOT IN CW. A digital-mode program keying the radio
        # in CW sends no proper signal, and WSJT-X sets its mode only when it
        # connects -- a mode changed on the radio afterwards stays (Mark: FT8
        # on 30 m in CWL). The radio goes to USB first, the PTT command a
        # moment later (the Nano drops a command sent while it is still
        # carrying out the last), and the operator is told why.
        # A mode the program has just asked for is on its way: the PTT still
        # waits for it, but nothing is switched or announced.
        not_usb = str(m.mode_of(getattr(m, "tx_vfo", m.rx_vfo))) != "USB"
        settling = not self._ptt_on and not_usb and self._program_left_cw()
        to_usb = not self._ptt_on and not settling and self._leave_for_usb("keyed PTT")
        if to_usb:
            self.app.connection.set_mode_everywhere("USB")
        console.debug("rig", f"[rigctl] PTT on at {m.tx_dial_hz()} Hz")
        self._ptt_owner = client
        if not self._ptt_on:
            self._ptt_on = True
            if to_usb or settling:
                self.app.after(MODE_SETTLE_MS, self._key_after_mode)
            else:
                self._key()
        return RIG_OK

    def _key(self):
        self.app.connection.set_digital_ptt(True)
        self._keepalive_id = self.app.after(KEEPALIVE_MS, self._keepalive)

    def _key_after_mode(self):
        """The PTT command, once the mode change has gone -- unless released meanwhile."""
        if self._ptt_on and self._keepalive_id is None:
            self._key()

    def _keepalive(self):
        self._keepalive_id = None
        if self._ptt_on:
            self.app.connection.set_digital_ptt(True)
            self._keepalive_id = self.app.after(KEEPALIVE_MS, self._keepalive)

    def _release_ptt(self, client=None):
        """Ends a transmission this server started. With a client: only if it was that one's."""
        if not self._ptt_on:
            return
        console.debug("rig", "[rigctl] PTT off" + (f" (program {client} gone)" if client else ""))
        if client is not None and client != self._ptt_owner:
            return
        self._ptt_on = False
        self._ptt_owner = None
        if self._keepalive_id is not None:
            try:
                self.app.after_cancel(self._keepalive_id)
            except Exception:
                pass
            self._keepalive_id = None
        try:
            self.app.connection.set_digital_ptt(False)
        except Exception as e:
            console.warn(f"[rigctl] releasing PTT: {e}")
