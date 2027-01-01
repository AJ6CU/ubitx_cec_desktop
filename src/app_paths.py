#!/usr/bin/python3
"""
Where this application keeps its files on the operator's computer.

ONE FOLDER: ~/.ubitx_cec_desktop/, the same on every platform (the
operator's choice, 2026-09-27). The settings, the channel sets, the window's
size and place, the pinned pop-ups, and the operator's own additions to the
SDR programs and controls files all live in it, so the station can be backed
up, copied to another machine or cleared out by taking one folder. Every
module asks here for its file by name -- see config_path -- so the next thing
that needs a file does not invent a rule of its own.

Files shipped WITH the application -- sdr_programs.json, sdr_controls.json,
the theme -- are not here: they sit beside the code, and the operator's own
files in this folder are merged over them.
"""
import console
import os
import time

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".ubitx_cec_desktop")

_made = False


def config_path(name):
    """
    The full path of one of the application's own files, in CONFIG_DIR --
    the folder made the first time this is asked.
    """
    global _made
    if not _made:
        _made = True
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
        except OSError as err:
            console.warn(f"[app] could not make {shown(CONFIG_DIR)}: {err}")
    return os.path.join(CONFIG_DIR, name)


LOGS_DIR = "logs"


def log_path(kind, keep=5, now=None):
    """
    FIX (2026-12-31): a new log file for `kind`, dated in its name --
    ~/.ubitx_cec_desktop/logs/calibration-2026-12-31-114405.log -- with the
    oldest of that kind removed so that, with this one, `keep` are left.
    None if the folder can't be made.
    """
    folder = config_path(LOGS_DIR)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as err:
        console.warn(f"[app] could not make {shown(folder)}: {err}")
        return None
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
    name = f"{kind}-{stamp}.log"
    try:
        old = sorted(f for f in os.listdir(folder)
                     if f.startswith(kind + "-") and f.endswith(".log") and f != name)
    except OSError:
        old = []
    for f in old[:max(0, len(old) - (keep - 1))]:
        try:
            os.remove(os.path.join(folder, f))
        except OSError as err:
            console.warn(f"[app] could not remove the old log {f}: {err}")
    return os.path.join(folder, name)


def shown(path):
    """A path as the operator would write it: ~ for the home folder."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home) else path
