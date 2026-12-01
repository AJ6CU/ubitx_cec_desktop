"""
FIX (2026-12-01): THE HELP SERVED FROM THIS COMPUTER, ON LINUX (Mark, Ubuntu
testing 1.0rc1: every picture in the help said "Photo to come").

Ubuntu's Firefox is a snap, sandboxed: it can't read the hidden folder the
program is installed in (~/.local/share/...), so it is handed a copy of the
one page that was opened, without the images folder beside it. The text
showed, the pictures didn't.

So on Linux the help is served over http from inside the program, by
Python's own http.server, on this computer only (127.0.0.1) and on a port the
system picks. Any browser can open that, sandboxed or not, and the pictures,
the PDF and the section links all work. It starts the first time the help is
opened and stops with the program (its thread is a daemon).

macOS and Windows open the file as before: their browsers read the folder.
"""
import functools
import http.server
import threading

_server = None


class _Quiet(http.server.SimpleHTTPRequestHandler):
    """Serves the help folder without a line on the console per request."""

    def log_message(self, *args):
        pass


def url_for(folder, page="index.html", section=""):
    """
    The http address of `page` in `folder`, starting the server the first
    time. None if it could not start (the caller falls back to the file).
    """
    global _server
    if _server is None:
        try:
            handler = functools.partial(_Quiet, directory=folder)
            _server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        except OSError:
            _server = None
            return None
        threading.Thread(target=_server.serve_forever, daemon=True,
                         name="help-server").start()
    port = _server.server_address[1]
    return f"http://127.0.0.1:{port}/{page}" + (f"#{section}" if section else "")


def stop():
    """Stops the server, if it was started. Safe to call twice."""
    global _server
    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None
