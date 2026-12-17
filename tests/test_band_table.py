"""
The radio's band table (RC3 item 15): read from EEPROM with the firmware's
own fallback rule, written in pieces the firmware accepts, and used for the
app's bands.

    cd src; python3 ../tests/test_band_table.py .
"""
import sys, ast
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

try:
    import band_table as bt
except ImportError:
    bt = None
import radio_model

def eeprom(ranges, count=None, tx_type=102):
    data = []
    for lo, hi in ranges:
        data += [lo & 0xFF, lo >> 8, hi & 0xFF, hi >> 8]
    data += [0xFF] * (40 - len(data))
    return [len(ranges) if count is None else count, tx_type], data

@case("the module exists")
def _():
    assert bt, "no band_table"

@case("a configured table is read as stored, with its transmit lock")
def _():
    r1 = bt.REGIONS[1][1]
    t = bt.decode(*eeprom(r1, tx_type=102))
    assert t.configured and t.ranges == tuple(r1) and t.tx_lock, t
    t = bt.decode(*eeprom(r1, tx_type=2))
    assert t.configured and not t.tx_lock

@case("the firmware's fallback: no count, erased chip, odd type, too few starts")
def _():
    r2 = bt.REGIONS[2][1]
    for head, why in ((eeprom(r2, count=0), "no bands"),
                      (eeprom(r2, count=255), "255"),
                      (eeprom(r2, tx_type=50), "transmit setting of 50"),
                      (eeprom(r2[:4]), "only 4")):
        t = bt.decode(*head)
        assert not t.configured and t.ranges == bt.FIRMWARE_DEFAULT and t.tx_type == 2, (why, t)
        assert why in t.reason, (why, t.reason)
    t = bt.decode([255, 255], [255] * 40)           # a chip never written
    assert not t.configured

@case("encode: count and type, then 40 bytes, low byte first, zeros after")
def _():
    head, data = bt.encode(bt.REGIONS[3][1], tx_lock=True)
    assert head == [9, 102] and len(data) == 40, (head, len(data))
    assert data[:4] == [1800 & 0xFF, 1800 >> 8, 2000 & 0xFF, 2000 >> 8]
    assert data[36:] == [0, 0, 0, 0]
    assert bt.encode(bt.REGIONS[3][1], tx_lock=False)[0] == [9, 2]
    assert bt.decode(head, data).ranges == tuple(bt.REGIONS[3][1])

@case("every region preset is a table the firmware will use")
def _():
    for n, (_, ranges) in bt.REGIONS.items():
        assert bt.check(ranges) == "", (n, bt.check(ranges))
        assert bt.decode(*bt.encode(ranges)).configured, n
    assert (24890, 24990) in bt.REGIONS[2][1] and (21000, 21450) in bt.REGIONS[2][1]

@case("what can't be written: fewer than five, out of order, end below start, above 30 MHz")
def _():
    r = list(bt.REGIONS[2][1])
    assert "At least 5" in bt.check(r[:4])
    assert "order" in bt.check([r[1], r[0]] + r[2:])
    assert "above the start" in bt.check([(2000, 1800)] + r[1:])
    assert "30 MHz" in bt.check(r[:9] + [(28000, 54000)])
    try:
        bt.encode(r[:4]); raise AssertionError("encoded")
    except ValueError:
        pass

@case("edges as typed: 21.450 or 21450; 21.45 refused")
def _():
    assert bt.parse_khz("21.450") == 21450 and bt.parse_khz(" 21450 ") == 21450
    assert bt.parse_khz("") is None and bt.format_khz(21450) == "21.450"
    for bad in ("21.45", "21,450", "abc"):
        try: bt.parse_khz(bad); raise AssertionError(bad)
        except ValueError: pass

@case("names by frequency; a second 80 m range is '80 m 2'")
def _():
    names = [n for n, _, _ in bt.to_bands([(1800, 1825), (3500, 3550), (3790, 3800), (7000, 7200),
                                           (10100, 10150), (14000, 14350)])]
    assert names == ["160 m", "80 m", "80 m 2", "40 m", "30 m", "20 m"], names
    assert bt.to_bands([(14000, 14350)])[0] == ("20 m", 14_000_000, 14_350_000)

@case("reads and writes fit: <= 23 bytes, checksum sum < 256, replies within the reader's frame")
def _():
    src = open("ubitx_link.py").read()
    node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "RIG_EEPROM")
    specs = ast.literal_eval(node.value)
    frame = next(ast.literal_eval(n.value) for n in ast.parse(src).body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") == "READER_MAX_FRAME")
    for name, addr, length in (("band_head", 260, 2),
                               ("band_ranges_1", 262, 20), ("band_ranges_2", 282, 20)):
        lsb, msb, n = specs[name][:3]
        assert (msb << 8 | lsb, n) == (addr, length), (name, lsb, msb, n)
        assert n <= 23 and lsb + msb + n < 256, (name, lsb + msb + n)
        # the reply, 'pm.sh.txt="' + 2 hex characters a byte + '"' + ff ff ff,
        # must fit the reader's longest report (a 40-byte read did not: Mark)
        assert len('pm.sh.txt="') + 2 * n + 1 + 3 <= frame, (name, n, frame)
    for name, spec in specs.items():                    # nothing longer anywhere
        assert len('pm.sh.txt="') + 2 * spec[2] + 1 + 3 <= frame, (name, spec[2], frame)

@case("the model uses the radio's bands once read: Region 1's 40 m stops at 7.200")
def _():
    m = radio_model.RadioModel()
    assert m.band_of(7_250_000) == "40 m"                   # the app's own Region 2 list
    head, data = bt.encode(bt.REGIONS[1][1])
    m.eeprom_settings.update(band_head=head, band_ranges_1=data[:20], band_ranges_2=data[20:])
    m.band_table_read()
    assert m.band_table.configured and m.band_of(7_250_000) is None and m.band_of(7_100_000) == "40 m"
    assert m.band_of(5_355_000) == "60 m"
    assert radio_model.RadioModel().band_of(7_250_000) == "40 m"     # another model untouched

@case("an unconfigured radio: the app shows the firmware's built-in bands")
def _():
    m = radio_model.RadioModel()
    head, data = eeprom([], count=0)
    m.eeprom_settings.update(band_head=head, band_ranges_1=data[:20], band_ranges_2=data[20:])
    m.band_table_read()
    assert not m.band_table.configured
    assert m.band_of(3_900_000) is None and m.band_of(3_700_000) == "80 m"   # 80 m to 3.800

@case("TX LOCKED: the radio's own test -- the dial, from <= kHz < to")
def _():
    m = radio_model.RadioModel()
    m.set_frequency("a", 14_350_000); m.set_mode("a", "CWU")
    assert not m.tx_locked_out()                              # table not read yet
    head, data = bt.encode(bt.REGIONS[2][1], tx_lock=True)
    m.eeprom_settings.update(band_head=head, band_ranges_1=data[:20], band_ranges_2=data[20:])
    m.band_table_read()
    assert m.tx_locked_out()                                  # 14.350.000: the top edge is out
    assert not m.tx_out_of_band()                             # though the CWU carrier (14.349.300) is in
    m.set_frequency("a", 14_349_990); assert not m.tx_locked_out()
    m.set_frequency("a", 14_000_000); assert not m.tx_locked_out()
    m.set_frequency("a", 13_999_990); assert m.tx_locked_out()
    head, data = bt.encode(bt.REGIONS[2][1], tx_lock=False)
    m.eeprom_settings.update(band_head=head)
    m.band_table_read()
    m.set_frequency("a", 14_350_000); assert not m.tx_locked_out()     # no lock, no refusal

@case("the app: read at connect, Bands… in Setup, forced open when not configured")
def _():
    app = open("ubitx_cec_desktop.py").read()
    assert '("Bands…", self._bands_dialog)' in app
    assert "self._read_band_table()" in app and "self.connection.read_settings(uBITX_Link.BAND_READS)" in app
    assert "self._bands_dialog(forced=True)" in app and "not table.configured" in app
    assert 'lock = tk.BooleanVar(value=True)' in app

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
