"""
FIX (2026-11-30): the rig's port -- serial only in 1.0; a network rig
(socket://) is refused like any other port that can't be used, and comes
back with serial_ports.NETWORK_RIG for 1.1.

    cd src && python3 ../tests/test_rig_port.py
"""
import sys
sys.path.insert(0, ".")
import serial_ports
from serial_ports import parse_rig_port

out = []
def case(name):
    def wrap(fn):
        try: fn(); out.append(f"PASS  {name}")
        except AssertionError as e: out.append(f"FAIL  {name}: {e}")
        except Exception as e: out.append(f"FAIL  {name}: {type(e).__name__}: {e}")
    return wrap

@case("a serial port, as before")
def _():
    assert parse_rig_port("/dev/cu.usbserial-A5069RR4") == ("serial", "/dev/cu.usbserial-A5069RR4", "")
    assert parse_rig_port("COM3") == ("serial", "COM3", "")

@case("nothing chosen, as before")
def _():
    assert parse_rig_port("")[0] == "" and parse_rig_port("")[2] == "no port chosen yet"

@case("a network rig is refused in 1.0")
def _():
    kind, value, problem = parse_rig_port("socket://192.168.1.50:8080")
    assert kind == "" and "not a serial port" in problem, (kind, problem)

@case("switched back on, a network rig opens as before (1.1)")
def _():
    serial_ports.NETWORK_RIG = True
    try:
        assert parse_rig_port("socket://192.168.1.50:8080") == ("socket", "socket://192.168.1.50:8080", "")
    finally:
        serial_ports.NETWORK_RIG = False

print("\n".join(out))
print(f"{sum(o.startswith('PASS') for o in out)} of {len(out)} passed")
