"""
Channel sets to and from CHIRP CSV (RC3, channel export and import).

    cd src; python3 ../tests/test_chirp_csv.py .
"""
import sys, os, csv, io, json, tempfile, re
sys.path.insert(0, '.')

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

try:
    import chirp_csv
except ImportError:
    chirp_csv = None

starter = json.load(open("starter_channels.json"))["sets"]

# A file as CHIRP itself writes one (CHIRP-next, Generic CSV), with rows the
# uBITX can't use: a 2 m repeater, an FM simplex, AM broadcast, 6 m.
CHIRP_FILE = (
    "Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,"
    "RxDtcsCode,CrossMode,Mode,TStep,Skip,Power,Comment,URCALL,RPT1CALL,RPT2CALL,DVCODE\r\n"
    "3,20M FT8,14.074000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,USB,5.00,,50W,ft8,,,,\r\n"
    "1,40M CW,7.030000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,CW,5.00,,50W,qrp,,,,\r\n"
    "2,WWV 10,10.000000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,AM,5.00,,50W,,,,,\r\n"
    "4,W6XYZ,29.620000,-,0.100000,Tone,100.0,88.5,023,NN,023,Tone->Tone,FM,5.00,,50W,,,,,\r\n"
    "5,10M FM,29.600000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,FM,5.00,,50W,,,,,\r\n"
    "6,6M SSB,50.125000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,USB,5.00,,50W,,,,,\r\n"
    "0,30M CW,10.106000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,CW,5.00,,50W,,,,,\r\n"
    "7,80M LSB,3.985000,,0.000000,,88.5,88.5,023,NN,023,Tone->Tone,LSB,5.00,,50W,,,,,\r\n")

@case("the module exists")
def _():
    assert chirp_csv, "no chirp_csv"

@case("export writes CHIRP's header and one row per channel, MHz with six decimals")
def _():
    text = chirp_csv.export_text(starter["CW calling"])
    rows = list(csv.reader(io.StringIO(text)))
    assert tuple(rows[0]) == chirp_csv.COLUMNS, rows[0]
    assert len(rows) == 1 + len(starter["CW calling"]), len(rows)
    r = dict(zip(rows[0], rows[1]))
    assert (r["Location"], r["Name"], r["Frequency"], r["Mode"], r["Comment"]) == \
        ("0", "80M QRP", "3.560000", "CWR", "80 m QRP CW calling"), r

@case("every starter set round-trips: frequency, mode, label, notes")
def _():
    for name, chans in starter.items():
        back, skipped = chirp_csv.import_text(chirp_csv.export_text(chans))
        assert not skipped, (name, skipped)
        want = [(c["freq_hz"], c["mode"], c["label"], c["name"]) for c in chans]
        got = [(c["freq_hz"], c["mode"], c["label"], c["name"]) for c in back]
        assert got == want, (name, got[:2], want[:2])

@case("filter width has no CHIRP column: not written, not read")
def _():
    text = chirp_csv.export_text(starter["FT8"])
    assert "2600" not in text
    back, _ = chirp_csv.import_text(text)
    assert all("bandwidth" not in c for c in back), back[0]

@case("a CHIRP file: kept in Location order, the rest skipped with reasons")
def _():
    chans, skipped = chirp_csv.import_text(CHIRP_FILE)
    got = [(c["freq_hz"], c["mode"], c["label"]) for c in chans]
    assert got == [(10106000, "CWU", "30M CW"), (7030000, "CWL", "40M CW"),
                   (14074000, "USB", "20M FT8"), (3985000, "LSB", "80M LSB")], got
    assert skipped == {"mode AM": 1, "repeater offset": 1, "mode FM": 1,
                       "above 30 MHz": 1}, skipped
    words = chirp_csv.skipped_words(skipped)
    assert "1 AM" in words and "1 with a repeater offset" in words and "1 above 30 MHz" in words, words

@case("plain CW: CWL below 10 MHz, CWU from 10 MHz; CWR is CWL anywhere")
def _():
    hdr = "Location,Name,Frequency,Mode\n"
    chans, _ = chirp_csv.import_text(hdr + "0,a,7.030,CW\n1,b,10.106,CW\n2,c,14.060,CWR\n3,d,3.573,DIG\n")
    assert [c["mode"] for c in chans] == ["CWL", "CWU", "CWL", "USB"], chans

@case("headers in any case, a BOM, and missing FM columns are fine")
def _():
    chans, _ = chirp_csv.import_text("\ufefflocation,NAME,frequency,mode,comment\n0,x,7.074000,USB,hi\n")
    assert chans == [{"freq_hz": 7074000, "mode": "USB", "label": "x", "name": "hi", "folder": ""}], chans

@case("not a CHIRP file: a clear error")
def _():
    try:
        chirp_csv.import_text("Date,Call,Band\n2026-12-16,AJ6CU,20m\n")
    except ValueError as err:
        assert "Frequency" in str(err), err
    else:
        raise AssertionError("no error")

@case("a file round-trips through disk; the set is named after the file")
def _():
    path = os.path.join(tempfile.mkdtemp(), "My CW.csv")
    n = chirp_csv.write_file(path, starter["CW calling"])
    assert n == len(starter["CW calling"]), n
    back, skipped = chirp_csv.read_file(path)
    assert len(back) == n and not skipped
    assert chirp_csv.set_name_for(path) == "My CW"

@case("the Channels set menu offers Import and Export")
def _():
    app = open("ubitx_cec_desktop.py").read()
    for item in ("Import CHIRP CSV…", "Export CHIRP CSV…"):
        assert app.count(item) >= 2, item
    assert "def _import_chirp" in app and "def _export_chirp" in app

@case("the radio's memories export too, once read")
def _():
    app = open("ubitx_cec_desktop.py").read()
    assert 'if in_set or self.model.channels_state == "read":' in app
    assert 'self._export_chirp("Radio memories", self._rig_channels())' in app

# SDRoxide's own export (Mark's FT8 memories, 2026-12-16), with its Folder column.
here = os.path.dirname(os.path.abspath(sys.argv[0]))
@case("SDRoxide's own export: ten FT8 channels in, 6 m left out")
def _():
    chans, skipped = chirp_csv.read_file(os.path.join(here, "sdroxide_memories.csv"))
    assert len(chans) == 10 and skipped == {"above 30 MHz": 1}, (len(chans), skipped)
    assert all(c["mode"] == "USB" for c in chans)
    assert (chans[0]["freq_hz"], chans[0]["label"]) == (1840000, "FT8 160m"), chans[0]
    assert chirp_csv.groups(chans) == [("", [{k: v for k, v in c.items() if k != "folder"} for c in chans])]

@case("folders: exported as the set's name; imported one set per folder")
def _():
    text = chirp_csv.export_text(starter["FT8"], folder="FT8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert {r["Folder"] for r in rows} == {"FT8"}
    both = text + chirp_csv.export_text(starter["CW calling"], folder="CW").split("\r\n", 1)[1]
    chans, _ = chirp_csv.import_text(both)
    g = chirp_csv.groups(chans)
    assert [f for f, _ in g] == ["FT8", "CW"] and [len(c) for _, c in g] == [8, 8], [(f, len(c)) for f, c in g]
    assert "folder" not in g[0][1][0]

print("\n".join(out)); print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
