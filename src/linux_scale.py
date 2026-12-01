"""
FIX (2026-12-01): THE DESKTOP'S SCALING ON LINUX (Mark, Ubuntu on a
high-resolution screen at 166 %: the window came out tiny, the side tabs
about 6 pt).

CustomTkinter follows the display's scaling on Windows and macOS, and on
Linux does nothing ("DPI awareness on Linux not implemented"), so every
widget was drawn at 100 % on a screen set to 166 %. This finds the desktop's
scale and gives it to CustomTkinter the way it gets Windows' -- as the
window's display scale -- so the window is sized and fitted to the screen
exactly as on Windows, the screen-fit scaling and all.

Where the scale comes from, first found wins:

    UBITX_SCALE   set by hand, e.g. UBITX_SCALE=1.5 -- the way out if the
                  rest guess wrong
    Xft.dpi       the X resource the desktop sets for X programs (GNOME,
                  KDE, Xfce and the rest do), as dpi / 96: 159 for 166 %
    GDK_SCALE     GTK's whole-number scale, times GDK_DPI_SCALE if set

Nothing found: 1, as before. Between 1 and 4 only.
"""
import os
import subprocess
import sys

LOWEST, HIGHEST = 1.0, 4.0


def _xft_dpi():
    """Xft.dpi from the X resource database, or None."""
    try:
        out = subprocess.run(["xrdb", "-query"], capture_output=True, text=True,
                             timeout=2).stdout
    except Exception:
        return None
    for line in out.splitlines():
        name, _, value = line.partition(":")
        if name.strip().lower() == "xft.dpi":
            try:
                return float(value.strip())
            except ValueError:
                return None
    return None


def display_scale(environ=None, xft_dpi=_xft_dpi):
    """The desktop's scale, 1.0 for none or unknown."""
    environ = os.environ if environ is None else environ
    scale = None
    try:
        if environ.get("UBITX_SCALE"):
            scale = float(environ["UBITX_SCALE"])
    except ValueError:
        scale = None
    if scale is None:
        dpi = xft_dpi()
        if dpi:
            scale = dpi / 96.0
    if scale is None and environ.get("GDK_SCALE"):
        try:
            scale = float(environ["GDK_SCALE"]) * float(environ.get("GDK_DPI_SCALE") or 1)
        except ValueError:
            scale = None
    if scale is None:
        return 1.0
    return round(max(LOWEST, min(HIGHEST, scale)), 2)


def apply(scale=None):
    """
    Gives CustomTkinter the desktop's scale as every window's display scale.
    Before the first window. Linux only; returns the scale in use.
    """
    if not sys.platform.startswith("linux"):
        return 1.0
    scale = display_scale() if scale is None else scale
    if scale <= 1.0:
        return 1.0
    from customtkinter.windows.widgets.scaling import ScalingTracker
    # CustomTkinter asks this for each window, and again every moment while
    # running to catch a change -- on Linux it would answer 1 and undo this.
    ScalingTracker.get_window_dpi_scaling = classmethod(lambda cls, window: scale)
    return scale
