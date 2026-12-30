"""
RC3 items 3 and 4 (Mark, 2026-12-16):
- RX shows the dial and TX the carrier in CW (patch 0043 took back 0042's
  carrier on both panels -- Mark preferred the dial on RX);
- Log QSO logs the TX carrier, and FREQ_RX in split (ADIF);
- split with the other VFO out of band copies the active VFO first;
- the TX panel warns when what is transmitted leaves the band (CW carrier,
  SSB's 3 kHz).

    cd src; python3 ../tests/test_cw_carrier.py .
"""
import sys, ast, types, textwrap, tempfile, os
sys.path.insert(0, '.')
import radio_model, logbook

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def model(hz=14_026_000, mode="CWU", b_hz=None, b_mode=None, split=False, tone=700):
    m = radio_model.RadioModel()
    m.set_frequency("a", hz); m.set_mode("a", mode)
    m.set_frequency("b", b_hz or hz); m.set_mode("b", b_mode or mode)
    m.cw_tone, m.cw_tweak = tone, 0
    m.split = split
    return m

# --- the model -----------------------------------------------------------------
@case("CW: RX shows the dial (14.026.000), TX the carrier (14.026.700 in CWU)")
def _():
    m = model()
    assert m.role_frequency("rx") == 14_026_000, m.role_frequency("rx")
    assert m.role_frequency("tx") == 14_026_700, m.role_frequency("tx")
    assert not hasattr(m, "shown_frequency"), "0042's carrier display is back"

@case("the sign, measured on the air (2026-12-30): CWU dial 14.005.000, tone 800, carrier 14.005.800; CWL below")
def _():
    # At the station: a CWU key-down on a dial of 14.005.000 with an 800 Hz
    # sidetone put the carrier at 14.005.800 on the SDR, as KD8CEC's
    # setFrequency keys it (frequency + sideTone in CWU, - in CWL).
    m = model(14_005_000, "CWU", tone=800)
    assert m.role_frequency("tx") == 14_005_800, m.role_frequency("tx")
    m = model(14_005_000, "CWL", tone=800)
    assert m.role_frequency("tx") == 14_004_200, m.role_frequency("tx")
    assert m.cw_offset_note("CWU").startswith("+800") and m.cw_offset_note("CWL").startswith("\u2212800")

@case("out of band: CWL on 14.000.000 transmits 13.999.300")
def _():
    assert model(14_000_000, "CWL").tx_out_of_band() is True
    assert model(14_000_700, "CWL").tx_out_of_band() is False

@case("out of band: LSB on 7.000.000 (voice below), USB within 3 kHz of the top")
def _():
    assert model(7_000_000, "LSB").tx_out_of_band() is True
    assert model(7_003_000, "LSB").tx_out_of_band() is False
    assert model(14_348_000, "USB").tx_out_of_band() is True
    assert model(14_347_000, "USB").tx_out_of_band() is False

@case("out of band: split with VFO B somewhere else (13.999.300)")
def _():
    m = model(14_026_000, "CWL", b_hz=14_000_000, split=True)
    assert m.tx_vfo == "b"
    assert m.tx_out_of_band() is True
    m2 = model(14_026_000, "CWL", b_hz=14_030_000, split=True)
    assert m2.tx_out_of_band() is False

@case("band_of the carrier")
def _():
    assert radio_model.RadioModel().band_of(13_999_300) is None
    assert radio_model.RadioModel().band_of(14_025_300) == "20 m"

# --- the logbook ---------------------------------------------------------------
QSO = dict(call="k1abc", band="20m", mode="CW", qso_date="20261216", time_on="1800",
           freq="14.025300", rst_sent="599", rst_rcvd="599")

@case("ADIF: FREQ_RX written in split, after FREQ")
def _():
    path = os.path.join(tempfile.mkdtemp(), "log.adi")
    ok, msg = logbook.append_qso(path, dict(QSO, freq_rx="14.023300"))
    assert ok, msg
    text = open(path).read()
    assert "<freq:9>14.025300 <freq_rx:9>14.023300 " in text, text

@case("ADIF: no FREQ_RX out of split, or when it equals FREQ")
def _():
    path = os.path.join(tempfile.mkdtemp(), "log.adi")
    logbook.append_qso(path, dict(QSO))
    logbook.append_qso(path, dict(QSO, call="k2abc", freq_rx="14.025300"))
    assert "freq_rx" not in open(path).read()

@case("CSV keeps the old nine columns (an existing logbook carries on)")
def _():
    path = os.path.join(tempfile.mkdtemp(), "log.csv")
    ok, msg = logbook.append_qso(path, dict(QSO, freq_rx="14.023300"))
    assert ok, msg
    assert open(path).readline().strip().split(",") == list(logbook.FIELDS)

# --- the app: Log QSO, the RX dial, split -------------------------------------
def lift(cls_name, names, path="ubitx_cec_desktop.py"):
    src = open(path).read()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    return {n.name: textwrap.dedent(ast.get_source_segment(src, n))
            for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names}

@case("Log QSO fills in the transmitted carrier and its band, and RX in split")
def _():
    src = open("ubitx_cec_desktop.py").read()
    body = src.split("def _log_qso(self):")[1].split("def refresh(self):")[0]
    assert "s.frequency(s.tx_vfo) / 1_000_000" not in body, "still logs the dial"
    assert 'tx_hz = s.role_frequency("tx")' in body
    assert '("freq_rx", "RX frequency (MHz)"' in body and "if s.split:" in body

@case("split with the other VFO out of band: A copied to B first, then split")
def _():
    code = lift("UbitxCecDesktop", {"_split_from_copy"})["_split_from_copy"]
    import time as _t
    ns = {"time": _t}; exec(code, ns)
    calls = []
    for b_hz, expect in ((13_999_300, "copy"), (14_030_000, None)):
        calls.clear()
        m = model(14_026_000, "CWU", b_hz=b_hz)
        w = types.SimpleNamespace(model=m, refresh=lambda: None)
        w.connection = types.SimpleNamespace(
            Toggle_Split=lambda: calls.append("split"),
            copy_active_then=lambda then: (calls.append(("copy", then)), True)[1],
            copy_mode_then=lambda then: (calls.append(("mode", then)), True)[1])
        started = ns["_split_from_copy"](w)
        if expect:
            assert started is True and calls and calls[0][0] == "copy", calls
            assert calls[0][1] is w.connection.Toggle_Split
            assert "out of band" in w._offset_message[0]
        else:
            assert started is False and calls == [], calls

@case("split with the other VFO in band but another mode: B takes A's mode first")
def _():
    code = lift("UbitxCecDesktop", {"_split_from_copy"})["_split_from_copy"]
    import time as _t
    ns = {"time": _t}; exec(code, ns)
    for b_mode, expect in (("CWU", "mode"), ("USB", "mode"), ("CWL", None)):
        calls = []
        m = model(14_000_000, "CWL", b_hz=14_030_000, b_mode=b_mode)
        w = types.SimpleNamespace(model=m, refresh=lambda: None)
        w.connection = types.SimpleNamespace(
            Toggle_Split=lambda: calls.append("split"),
            copy_active_then=lambda then: (calls.append(("copy", then)), True)[1],
            copy_mode_then=lambda then: (calls.append(("mode", then)), True)[1])
        started = ns["_split_from_copy"](w)
        if expect:
            assert started is True and calls[0][0] == "mode", (b_mode, calls)
            assert "CWL" in w._offset_message[0]
        else:
            assert started is False and calls == [], (b_mode, calls)

@case("link: copy_mode_then writes B's own frequency back with A's mode")
def _():
    code = lift("uBITX_Link", {"copy_mode_then"}, "ubitx_link.py")["copy_mode_then"]
    ns = {}; exec(code, ns)
    writes = []
    m = model(14_000_000, "CWL", b_hz=14_030_000, b_mode="CWU")
    link = types.SimpleNamespace(_model=m, _tx_write_state=None,
                                 _begin_borrowed_write=lambda hz, mode=None: writes.append((hz, mode)))
    assert ns["copy_mode_then"](link, lambda: None) is True
    assert writes == [(14_030_000, "CWL")], writes
    assert link._tx_write_then is not None

@case("the split note: TX carrier against the station heard -- 'up 1' reads 1 kHz above rx in CW")
def _():
    code = lift("UbitxCecDesktop", {"_split_note"})["_split_note"]
    import time as _t
    ns = {"time": _t}; exec(code, ns)
    w = types.SimpleNamespace()
    # CWL: RX dial 14.000.000, DX at 14.000.700; up 1 puts B's dial at
    # 14.001.000 (carrier 14.001.700)
    m = model(14_000_000, "CWL", b_hz=14_001_000, b_mode="CWL", split=True)
    assert ns["_split_note"](w, m) == "1 kHz above rx", ns["_split_note"](w, m)
    m0 = model(14_000_000, "CWL", b_hz=14_000_000, b_mode="CWL", split=True)
    assert ns["_split_note"](w, m0) == "on the rx frequency"
    assert ns["_split_note"](w, model(14_000_000, "USB")) == ""          # out of split
    w._offset_message = ("vfo b set to CWL, like vfo a, for split", _t.monotonic() + 5)
    assert ns["_split_note"](w, m).startswith("vfo b set to CWL")

@case("split offsets: from the station heard -- CWU 14.000.000, up 1 transmits 14.001.700, 0 is zero-beat")
def _():
    code = lift("uBITX_Link", {"set_split_offset"}, "ubitx_link.py")["set_split_offset"]
    ns = {"STEP_SETTLE_MS": 0}; exec(code, ns)
    for mode, off, b_dial, carrier in (("CWU", 1000, 14_001_000, 14_001_700),
                                       ("CWU", 0, 14_000_000, 14_000_700),
                                       ("CWL", 1000, 14_001_000, 14_000_300),
                                       ("USB", 5000, 14_005_000, 14_005_000)):
        writes = []
        m = model(14_000_000, mode, split=True)
        link = types.SimpleNamespace(_model=m, _begin_borrowed_write=lambda hz: writes.append(hz))
        ns["set_split_offset"](link, off)
        assert writes == [b_dial], (mode, off, writes)
        m.set_frequency("b", writes[0])
        assert m.role_frequency("tx") == carrier, (mode, off, m.role_frequency("tx"))
        assert m.role_frequency("tx") - m.rx_station_hz() == off

@case("split: a mode mismatch that lasts is put right -- tx takes rx's mode; not at once, not while busy")
def _():
    code = lift("UbitxCecDesktop", {"_keep_split_modes"})["_keep_split_modes"]
    ns = {"time": types.SimpleNamespace(monotonic=lambda: clock[0])}
    exec(code, ns)
    W = type("W", (), {"SPLIT_MODE_GRACE_S": 1.5, "_keep_split_modes": ns["_keep_split_modes"]})
    def window(busy=None, b_mode="CWU", split=True):
        w = W(); w.rig_state = "connected"; w.calls = []
        w.after = lambda ms, fn: None; w.refresh = lambda: None
        w.model = model(14_000_000, "CWL", b_hz=14_001_000, b_mode=b_mode, split=split)
        w.connection = types.SimpleNamespace(_tx_write_state=busy,
            copy_mode_then=lambda then: (w.calls.append("mode"), True)[1])
        return w
    clock = [100.0]
    w = window()
    w._keep_split_modes(); assert w.calls == [], "acted at once"
    clock[0] += 1.0; w._keep_split_modes(); assert w.calls == [], "acted inside the grace"
    clock[0] += 0.6; w._keep_split_modes(); assert w.calls == ["mode"], w.calls
    assert "set to CWL" in w._offset_message[0]
    clock[0] += 0.5; w._keep_split_modes(); assert w.calls == ["mode"], "retried too soon"
    for kw in ({"busy": "awaiting-return"}, {"b_mode": "CWL"}, {"split": False}):
        w = window(**kw); clock[0] += 10
        w._keep_split_modes(); clock[0] += 2; w._keep_split_modes()
        assert w.calls == [], (kw, w.calls)

@case("band change sets the mode on both VFOs (set_mode_everywhere), not just receive")
def _():
    src = open("ubitx_cec_desktop.py").read()
    body = src.split("    def _on_band(self, *_):")[1].split("\n    def ")[0]
    assert "self.connection.set_mode(" not in body, "a band change still sets only one VFO's mode"
    assert body.count("set_mode_everywhere(mode)") == 2, body.count("set_mode_everywhere(mode)")

@case("link: copy_active_then runs `then` when the borrow hands the slot back")
def _():
    code = lift("uBITX_Link", {"copy_active_then", "_advance_tx_write"}, "ubitx_link.py")
    ns = {"STEP_SETTLE_MS": 0, "FOLLOW_UP_DELAY_MS": 0,
          "console": types.SimpleNamespace(debug=lambda *a, **k: None)}
    L = type("L", (), {})
    for n, c in code.items():
        exec(c, ns); setattr(L, n, ns[n])
    l = L.__new__(L)
    later = []
    l.root = types.SimpleNamespace(after=lambda ms, fn: later.append(fn), after_cancel=lambda t: None)
    l._tx_write_state, l._tx_write_next, l._tx_write_timer = None, None, None
    l._arm_tx_write_timeout = lambda: None
    l._model = types.SimpleNamespace(resume_notifications=lambda: None)
    done = []
    l.copy_active_to_other = lambda: setattr(l, "_tx_write_state", "awaiting-return")
    assert l.copy_active_then(lambda: done.append("split")) is True
    l._advance_tx_write("cv")
    for fn in later: fn()
    assert done == ["split"], done
    l._tx_write_state = "awaiting-borrow"
    assert l.copy_active_then(lambda: None) is False     # busy: not started

@case("TX panel: the out-of-band warning is wired; RX and VFO B show the dial")
def _():
    src = open("ubitx_cec_desktop.py").read()
    body = src.split("    def update_view(self, radio):")[1].split("    def _readable_step(self):")[0]
    assert "radio.tx_out_of_band()" in body and "set_alarm_state(alarm)" in body
    assert "OUT OF BAND" in body and "TX LOCKED" in body
    assert "radio.role_frequency(self._role)" in body, "RX must show the dial"
    assert "radio.frequency(other)" in body, "the VFO B figure is the dial, beside RX"
    assert "_split_note(radio)" in body, "the split note is not on the TX panel"
    assert "if extra and not radio.split:" in body, "'follows rx' would flash while split is set up"
    pre = body.split("if extra and not radio.split:")[1].split("elif extra:")[0]
    assert "cw_offset_note(mode)" in pre and 'f"{base}  ·  {extra}"' in pre, \
        "before split the note must read as it will in split, or it moves when split comes on"

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
