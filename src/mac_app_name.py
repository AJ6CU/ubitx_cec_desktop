"""
FIX (2026-12-01): ITS OWN NAME IN THE MAC'S MENU BAR (Mark, testing 1.0rc1:
the menu read "Python  File  Edit  Window  Help").

To macOS this program is Python: the app the installer makes in
~/Applications only starts the environment's Python, and the menu bar takes
its first menu's name from the running process's bundle, which is
Python.app. Tk has no way to change it. What it reads is the bundle's
CFBundleName, so this sets that, in memory, before the first window -- the
same thing PyObjC programs do with NSBundle, here through ctypes so nothing
new has to be installed.

macOS only, and best-effort: a failure costs the name, nothing more. Must run
before Tk starts (before the first window is made), since the menu is built
then.
"""
import sys


def set_app_name(name):
    """The menu bar's application menu reads `name`. True if it was set."""
    if sys.platform != "darwin":
        return False
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("Foundation"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value

        # objc_msgSend must be called with the exact prototype of each
        # message on Apple silicon, so one function type per shape.
        send0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(send)
        send_str = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_char_p)(send)
        send2 = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                 ctypes.c_void_p, ctypes.c_void_p)(send)

        def sel(s):
            return objc.sel_registerName(s.encode())

        def nsstring(s):
            return send_str(objc.objc_getClass(b"NSString"),
                            sel("stringWithUTF8String:"), s.encode("utf-8"))

        bundle = send0(objc.objc_getClass(b"NSBundle"), sel("mainBundle"))
        if not bundle:
            return False
        key, value = nsstring("CFBundleName"), nsstring(name)
        done = False
        # The localized dictionary wins where Python.app has one, so both.
        for getter in ("localizedInfoDictionary", "infoDictionary"):
            info = send0(bundle, sel(getter))
            if info:
                send2(info, sel("setObject:forKey:"), value, key)
                done = True
        return done
    except Exception:
        return False


def bring_to_front():
    """
    FIX (2026-12-01): this program to the front again, as macOS's active
    application -- after an SDR program it started has taken the front (a Qt
    program can activate itself even when opened behind). macOS only;
    best-effort. True if it was asked.
    """
    if sys.platform != "darwin":
        return False
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        send0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(send)
        send_bool = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_bool)(send)
        app = send0(objc.objc_getClass(b"NSApplication"),
                    objc.sel_registerName(b"sharedApplication"))
        if not app:
            return False
        send_bool(app, objc.sel_registerName(b"activateIgnoringOtherApps:"), True)
        return True
    except Exception:
        return False
