"""
Retired SDR programs: not offered, and a saved setting naming one is mapped.

    cd src && python3 ../tests/test_retired_programs.py

FIX (2026-12-04): the plain "rigctld (Hamlib)" entry was never tested against
a real rigctld, so it is no longer offered; a saved "rigctld" means no SDR.
"""
import os, sys
sys.path.insert(0, os.getcwd())
import sdr_programs as sp

checks = [
    ("rigctld is not offered", "rigctld" not in sp.PROFILES),
    ("a saved rigctld means no SDR", sp.profile_for("rigctld") is sp.NONE),
    ("sdrangel-rigctl still maps to sdrangel", sp.profile_for("sdrangel-rigctl") is sp.PROFILES["sdrangel"]),
    ("the tested programs are all offered",
     {"sdroxide-brown", "sdroxide", "sdr++", "gqrx", "sdrangel"} <= set(sp.PROFILES)),
]
ok = 0
for name, good in checks:
    print(("ok   " if good else "FAIL ") + name); ok += good
print(f"{ok} of {len(checks)} passed")
