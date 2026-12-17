#!/usr/bin/python3
"""
chirp_csv -- a channel set to and from CHIRP's CSV.

FIX (2026-12-16): CHANNEL EXPORT AND IMPORT (Mark; RC3, TODO.md "Channel
export and import"). CHIRP's CSV is the common format: Brown and SDRoxide
import and export their memory channels in it, and repeater directories hand
it out. A set exports to one file; a file imports as a new set.

WHAT MAPS

    channel            CHIRP column
    -------            ------------
    freq_hz            Frequency    (MHz, six decimals)
    mode               Mode         (USB, LSB; CWU <-> CW, CWL <-> CWR)
    label              Name
    name (the notes)   Comment
    the set's name     Folder       SDRoxide's and Brown's own column: their
                                    memories are kept in folders. Exported:
                                    the set's name. Imported: one new set
                                    per folder (see groups)
    bandwidth          --           no column: not written, and a channel
                                    read from a file has none (the mode's
                                    default width is used)

Everything else CHIRP has -- tones, DTCS, repeater offsets, power, tuning
step -- is for FM radios and is written as CHIRP's own defaults.

CW. CHIRP names one side "CW" and the other "CWR" (reverse). CWU is written
as CW and CWL as CWR, and read back the same way, so the app's own files
round-trip. A plain "CW" from another program -- Brown writes CW for every
CW channel -- is read as the uBITX's usual side for the frequency: CWL below
10 MHz, CWU from 10 MHz up, as the starter sets have them.

WHAT IS LEFT OUT ON IMPORT (Mark: skip, and say how many). The uBITX
receives and transmits LSB, USB and CW below 30 MHz, simplex. So a row is
skipped when its mode is FM, AM, DV or any other the radio has no use for,
when it has a repeater offset (Duplex + or -, or split), or when its
frequency is missing or above 30 MHz. CHIRP's digital names (DIG, PKT) are
read as USB, where the uBITX runs FT8 and the like.
"""

import csv
import io
import os

# CHIRP's own column order, as its CSV export writes it.
COLUMNS = ("Location", "Name", "Frequency", "Duplex", "Offset", "Tone",
           "rToneFreq", "cToneFreq", "DtcsCode", "DtcsPolarity", "RxDtcsCode",
           "CrossMode", "Mode", "TStep", "Skip", "Power", "Comment",
           "URCALL", "RPT1CALL", "RPT2CALL", "DVCODE", "Folder")

# CHIRP's defaults for the FM-radio columns -- what it writes for a simplex
# channel with no tone.
_FM_DEFAULTS = {"Duplex": "", "Offset": "0.000000", "Tone": "",
                "rToneFreq": "88.5", "cToneFreq": "88.5", "DtcsCode": "023",
                "DtcsPolarity": "NN", "RxDtcsCode": "023",
                "CrossMode": "Tone->Tone", "TStep": "5.00", "Skip": "",
                "Power": "", "URCALL": "", "RPT1CALL": "", "RPT2CALL": "",
                "DVCODE": ""}

TO_CHIRP = {"USB": "USB", "LSB": "LSB", "CWU": "CW", "CWL": "CWR"}
# Digital modes run in USB on the uBITX.
_FROM_CHIRP = {"USB": "USB", "LSB": "LSB", "CWR": "CWL", "DIG": "USB", "PKT": "USB"}
_CW_NAMES = {"CW", "NCW"}

MAX_HZ = 30_000_000
# Below this a plain "CW" is read as CWL, from it up as CWU.
CW_LOWER_BELOW_HZ = 10_000_000


def export_text(channels, folder=""):
    """The CHIRP CSV for a list of channels, as text; `folder` fills Folder."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    location = 0
    for ch in channels:
        hz = int(ch.get("freq_hz") or 0)
        if hz <= 0:
            continue
        row = dict(_FM_DEFAULTS)
        row.update({
            "Location": str(location),
            "Name": ch.get("label") or "",
            "Frequency": f"{hz / 1_000_000:.6f}",
            "Mode": TO_CHIRP.get(str(ch.get("mode", "")).upper(), "USB"),
            "Comment": ch.get("name") or "",
            "Folder": folder or "",
        })
        writer.writerow([row[c] for c in COLUMNS])
        location += 1
    return out.getvalue()


def write_file(path, channels, folder=""):
    """Writes the CHIRP CSV; returns how many channels went into it."""
    text = export_text(channels, folder)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return text.count("\r\n") - 1


def _hz(text):
    try:
        mhz = float(str(text).strip())
    except (TypeError, ValueError):
        return 0
    return int(round(mhz * 1_000_000))


def _mode(chirp_mode, hz):
    name = str(chirp_mode or "").strip().upper()
    if name in _CW_NAMES:
        return "CWL" if hz < CW_LOWER_BELOW_HZ else "CWU"
    return _FROM_CHIRP.get(name)


def _location(row, index):
    try:
        return (0, int(str(row.get("Location", "")).strip()), index)
    except ValueError:
        return (1, 0, index)


def import_text(text):
    """
    Channels from CHIRP CSV text: (channels, skipped).

    `skipped` counts the rows left out, by reason: {"mode FM": 3,
    "repeater offset": 2, "above 30 MHz": 1, ...}. Rows come in Location
    order; headers are matched by name, any case, so extra or missing FM
    columns don't matter.
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValueError("the file is empty")
    lower = {name.strip().lower(): name for name in reader.fieldnames if name}
    if "frequency" not in lower:
        raise ValueError("not a CHIRP CSV file: it has no Frequency column")

    def get(row, column):
        key = lower.get(column.lower())
        return (row.get(key) or "").strip() if key else ""

    rows = sorted(((r, i) for i, r in enumerate(reader)),
                  key=lambda pair: _location({"Location": get(pair[0], "Location")}, pair[1]))
    channels, skipped = [], {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    for row, _ in rows:
        hz = _hz(get(row, "Frequency"))
        if hz <= 0:
            skip("no frequency")
            continue
        if hz > MAX_HZ:
            skip("above 30 MHz")
            continue
        duplex = get(row, "Duplex").lower()
        if duplex in ("+", "-", "split"):
            skip("repeater offset")
            continue
        chirp_mode = get(row, "Mode")
        mode = _mode(chirp_mode, hz)
        if mode is None:
            skip(f"mode {chirp_mode.upper() or 'missing'}")
            continue
        channels.append({"freq_hz": hz, "mode": mode,
                         "label": get(row, "Name"), "name": get(row, "Comment"),
                         "folder": get(row, "Folder")})
    return channels, skipped


def groups(channels):
    """
    The imported channels by SDRoxide's Folder column: [(folder, channels)]
    in the order the folders first appear, "" for rows in no folder. One
    group when the file has no folders. The folder is dropped from each
    channel; a set has no use for it.
    """
    order, by = [], {}
    for ch in channels:
        folder = ch.get("folder", "")
        if folder not in by:
            by[folder] = []
            order.append(folder)
        by[folder].append({k: v for k, v in ch.items() if k != "folder"})
    return [(f, by[f]) for f in order]


def read_file(path):
    """Channels from a CHIRP CSV file: (channels, skipped). See import_text."""
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as handle:
        return import_text(handle.read())


def set_name_for(path):
    """The name an imported set gets: the file's name, without .csv."""
    return os.path.splitext(os.path.basename(path))[0].strip() or "Imported"


def skipped_words(skipped):
    """'3 FM, 2 with a repeater offset' -- the reasons, for a message."""
    parts = []
    for reason, count in sorted(skipped.items(), key=lambda kv: -kv[1]):
        if reason.startswith("mode "):
            parts.append(f"{count} {reason[5:]}")
        elif reason == "repeater offset":
            parts.append(f"{count} with a repeater offset")
        else:
            parts.append(f"{count} {reason}")
    return ", ".join(parts)
