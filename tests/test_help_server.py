"""
FIX (2026-12-01): the help served over http on Linux, pictures included.

    cd src && python3 ../tests/test_help_server.py
"""
import os, sys, urllib.request
sys.path.insert(0, ".")
import help_server

HELP = os.path.join(os.getcwd(), "help")
out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.read()

@case("the page, on this computer only, with a section")
def _():
    url = help_server.url_for(HELP, section="first-start")
    assert url.startswith("http://127.0.0.1:") and url.endswith("/index.html#first-start"), url
    status, body = get(url.split("#")[0])
    assert status == 200 and b"uBITX CEC Desktop" in body

@case("the pictures beside it are served too")
def _():
    base = help_server.url_for(HELP).rsplit("/", 1)[0]
    status, body = get(base + "/images/station_labeled_light.jpg")
    assert status == 200 and body[:2] == b"\xff\xd8", body[:4]

@case("one server, the same port each time")
def _():
    assert help_server.url_for(HELP).split("/")[2] == help_server.url_for(HELP).split("/")[2]

@case("stopped, and safe to stop twice")
def _():
    help_server.stop(); help_server.stop()
    assert help_server._server is None

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
