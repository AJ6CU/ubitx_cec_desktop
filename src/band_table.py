#!/usr/bin/python3
"""
band_table -- the radio's own band table, as KD8CEC's firmware keeps it.

FIX (2026-12-17): THE RADIO'S BANDS (RC3 item 15, Mark). The app had its own
Region 2 list; the radio has a table of its own in EEPROM, which decides
where its band button goes and -- with the transmit lock on -- where it will
transmit at all. Read at connect and used everywhere the app asks "which
band?"; written from the Bands dialog.

THE EEPROM (ubitx_eemap.h)

    260  HAM_BAND_COUNT   1 byte    how many bands, up to 10
    261  TX_TUNE_TYPE     1 byte    0-3, or 100-103 with the transmit lock
    262  HAM_BAND_RANGE   40 bytes  10 x (from, to) in kHz, 2 bytes each,
                                    low byte first
    302  HAM_BAND_FREQS   40 bytes  the firmware's own last spot per band
                                    (not touched here)

TX_TUNE_TYPE: 0 the band button tunes anywhere; 2 it steps between the
bands (the firmware's menu toggles 0 and 2); 100 or more adds the lock --
startTx refuses to key when the DIAL (or RIT's transmit frequency) is
outside every band. 1 and 3 are named in the source but not used.

THE FIRMWARE'S FALLBACK (ubitx_20.ino, at boot). If the type is not 0-3 or
100-103, or the count is under 1, or fewer than 5 of the starts are believable
(over 1 and under 55000 kHz), it ignores the table and uses a built-in one in
RAM only, with type 2 (no lock) -- FIRMWARE_DEFAULT below. The app applies the
same rule, so what it shows is what the radio is using; such a radio is
"not configured", and the Bands dialog opens on connect until it is. A count
over 10 is treated the same way: the firmware has room for ten, and an erased
chip reads 255.

BAND MEMBERSHIP. The firmware's test is from <= kHz < to, on the dial in
whole kHz. The app's checks (out-of-band warning, band box) use from..to
inclusive in Hz, as before.
"""

MAX_BANDS = 10
MIN_BANDS = 5            # fewer believable starts and the firmware ignores the table
TOP_KHZ = 30_000         # the uBITX covers up to 30 MHz
TX_TYPE_LOCKED = 102     # step between bands, transmit only inside them
TX_TYPE_UNLOCKED = 2     # step between bands, transmit anywhere

# ubitx_20.ino's built-in table (labelled "region 2" there).
FIRMWARE_DEFAULT = ((1810, 2000), (3500, 3800), (5351, 5367), (7000, 7300),
                    (10100, 10150), (14000, 14350), (18068, 18168), (21000, 21450),
                    (24890, 24990), (28000, 29700))

# The three presets, with the Settings Editor's descriptions. Region 1 and 2
# as the Settings Editor has them since its 2026-12-16 fix (12 m from 24.890;
# 15 m to 21.450), plus 60 m in Region 1 (WRC-15: 5351.5-5366.5 kHz, whole
# kHz inside it). Region 3 is the IARU Region 3 plan (the Settings Editor's
# preset is Japan's).
REGIONS = {
    1: ("Africa, Europe, Middle East and northern Asia",
        ((1810, 2000), (3500, 3800), (5352, 5366), (7000, 7200), (10100, 10150),
         (14000, 14350), (18068, 18168), (21000, 21450), (24890, 24990), (28000, 29700))),
    2: ("The Americas",
        ((1800, 2000), (3500, 4000), (5330, 5404), (7000, 7300), (10100, 10150),
         (14000, 14350), (18068, 18168), (21000, 21450), (24890, 24990), (28000, 29700))),
    3: ("Asia-Pacific",
        ((1800, 2000), (3500, 3900), (7000, 7300), (10100, 10150), (14000, 14350),
         (18068, 18168), (21000, 21450), (24890, 24990), (28000, 29700))),
}

# Names, matched by frequency: a range is named after the amateur band it
# lies in (or overlaps).
_NAMES = (("160 m", 1800, 2000), ("80 m", 3500, 4000), ("60 m", 5250, 5450),
          ("40 m", 7000, 7300), ("30 m", 10100, 10150), ("20 m", 14000, 14350),
          ("17 m", 18068, 18168), ("15 m", 21000, 21450), ("12 m", 24890, 24990),
          ("10 m", 28000, 29700))


class BandTable:
    """What the radio holds, and what it is using."""

    def __init__(self, count, tx_type, ranges, configured, reason=""):
        self.count = count              # as stored
        self.tx_type = tx_type          # as in use (2 when not configured)
        self.ranges = tuple(ranges)     # in use: [(from_khz, to_khz)]
        self.configured = configured
        self.reason = reason            # why not, in words

    @property
    def tx_lock(self):
        return self.tx_type >= 100

    def __repr__(self):
        return (f"BandTable({self.count}, {self.tx_type}, {self.ranges}, "
                f"configured={self.configured})")


def decode(head, ranges):
    """
    The table from EEPROM: `head` the 2 bytes at 260 (count, type), `ranges`
    the 40 bytes at 262. Applies the firmware's fallback rule.
    """
    head, ranges = list(head), list(ranges)
    if len(head) < 2 or len(ranges) < 4 * MAX_BANDS:
        raise ValueError(f"short read: {len(head)} + {len(ranges)} bytes")
    count, tx_type = head[0], head[1]
    stored = []
    for i in range(min(count, MAX_BANDS)):
        lo = ranges[4 * i] | (ranges[4 * i + 1] << 8)
        hi = ranges[4 * i + 2] | (ranges[4 * i + 3] << 8)
        stored.append((lo, hi))
    believable = sum(1 for lo, _ in stored if 1 < lo < 55000)
    reasons = []
    if count < 1:
        reasons.append("no bands")
    elif count > MAX_BANDS:
        reasons.append(f"a band count of {count}")
    if (3 < tx_type < 100) or tx_type > 103:
        reasons.append(f"a transmit setting of {tx_type}")
    if count >= 1 and believable < MIN_BANDS:
        reasons.append(f"only {believable} usable band starts")
    if reasons:
        return BandTable(count, TX_TYPE_UNLOCKED, FIRMWARE_DEFAULT, False,
                         "the radio's table has " + " and ".join(reasons))
    return BandTable(count, tx_type, stored, True)


def encode(ranges, tx_lock=True):
    """(head 2 bytes, ranges 40 bytes) to write. Unused bands are zeros."""
    problem = check(ranges)
    if problem:
        raise ValueError(problem)
    data = []
    for lo, hi in ranges:
        data += [lo & 0xFF, lo >> 8, hi & 0xFF, hi >> 8]
    data += [0] * (4 * MAX_BANDS - len(data))
    head = [len(ranges), TX_TYPE_LOCKED if tx_lock else TX_TYPE_UNLOCKED]
    return head, data


def check(ranges):
    """What is wrong with a table to write, in words, or ""."""
    n = len(ranges)
    if n < MIN_BANDS:
        return (f"At least {MIN_BANDS} bands are needed -- with fewer, the radio "
                "ignores the table and uses its built-in one.")
    if n > MAX_BANDS:
        return f"The radio holds {MAX_BANDS} bands at most."
    previous = 0
    for i, (lo, hi) in enumerate(ranges, start=1):
        if not 1 < lo < hi:
            return f"Band {i}: the end must be above the start."
        if hi > TOP_KHZ:
            return f"Band {i}: the uBITX covers up to 30 MHz (30.000)."
        if lo < previous:
            return f"Band {i}: the bands must go up in order, without overlapping."
        previous = hi
    return ""


def parse_khz(text):
    """
    A band edge as typed: "21.450" (the dot separates thousands, as in the
    Settings Editor) or "21450", in kHz. None when empty; ValueError when it
    is neither.
    """
    t = str(text or "").strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    head, dot, tail = t.partition(".")
    if dot and head.isdigit() and len(tail) == 3 and tail.isdigit():
        return int(head) * 1000 + int(tail)
    raise ValueError(f"{t!r}: write it as 21.450 or 21450 (kHz)")


def format_khz(khz):
    """21450 -> "21.450"."""
    return f"{khz // 1000}.{khz % 1000:03d}"


def to_bands(ranges):
    """
    The app's BANDS from a table: ((name, low_hz, high_hz), ...). Named after
    the amateur band each range lies in; a second range in the same band
    ("80 m" twice, as in Japan's plan) gets "80 m 2"; one in no band its
    lower edge in MHz.
    """
    out, seen = [], {}
    for lo, hi in ranges:
        name = next((n for n, a, b in _NAMES if lo < b and hi > a), None) \
            or f"{lo / 1000:g} MHz"
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = f"{name} {seen[name]}"
        out.append((name, lo * 1000, hi * 1000))
    return tuple(out)
