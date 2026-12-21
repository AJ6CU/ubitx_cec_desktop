#!/usr/bin/env python3
"""
nano_link_test.py -- run with nano_link_test.ino on the Nano.

    python3 nano_link_test.py NANO_USB_PORT CP2102_PORT
    python3 nano_link_test.py NANO_USB_PORT [SECONDS]   (clock only, no wiring;
                                                     default 300 s)

NANO_USB_PORT: the Nano's own USB port (for its clock report).
CP2102_PORT:   the USB-to-TTL adapter wired to D8/D9.

It sends 300 bursts of 1-60 random bytes to the Nano at 57600 and checks that
each comes back intact, and measures the Nano's clock against the Mac's over
the same time. Takes about a minute.
"""
import random
import sys
import threading
import time

import serial

BURSTS = 300


def clock_reader(port, samples, stop):
    with serial.Serial(port, 115200, timeout=1) as s:
        s.reset_input_buffer()
        while not stop.is_set():
            line = s.readline().decode(errors="replace").strip()
            if line.startswith("T "):
                try:
                    samples.append((time.monotonic(), int(line[2:])))
                except ValueError:
                    pass


def report_clock(samples):
    """
    The Nano's clock against the Mac's: the slope of a straight line through
    every report (its millis against the Mac's time when it arrived), not just
    the first and last -- USB delivers the reports late by up to ~16 ms, at
    random, and one late end point skewed the old figure. The uncertainty
    printed is the fit's own (two standard errors).
    """
    pts = samples[1:]                       # the first may straddle the restart
    if len(pts) >= 10:
        xs = [h * 1000.0 for h, _ in pts]   # Mac, ms
        ys = [float(n) for _, n in pts]     # Nano, ms
        n = len(pts)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        resid = [y - my - slope * (x - mx) for x, y in zip(xs, ys)]
        se = (sum(r * r for r in resid) / (n - 2) / sxx) ** 0.5
        err, unc = (slope - 1) * 100, 2 * se * 100
        span = (xs[-1] - xs[0]) / 1000
        print(f"clock: {err:+.3f} % +/- {unc:.3f} % over {span:.0f} s"
              f"  (for comparison: a Nano that works in the radio read +0.06 %, one that failed -0.36 %)")
    else:
        print("clock: no reports from the Nano's USB port -- is that the right port?")


def main():
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        sys.exit(1)
    nano_port = sys.argv[1]
    ttl_port = None
    clock_s = 300
    if len(sys.argv) == 3:
        if sys.argv[2].isdigit():
            clock_s = int(sys.argv[2])
        else:
            ttl_port = sys.argv[2]

    samples, stop = [], threading.Event()
    t = threading.Thread(target=clock_reader, args=(nano_port, samples, stop), daemon=True)
    t.start()
    print("waiting for the Nano to restart ...")
    time.sleep(3)

    if ttl_port is None:
        print(f"clock only: measuring for {clock_s} s ...")
        time.sleep(clock_s)
        stop.set()
        report_clock(samples)
        return

    rng = random.Random(1)
    good = bad = lost_bytes = wrong_bytes = 0
    with serial.Serial(ttl_port, 57600, timeout=0.5) as link:
        time.sleep(0.5)
        link.reset_input_buffer()
        for i in range(BURSTS):
            n = rng.randint(1, 60)
            data = bytes(rng.randrange(256) for _ in range(n))
            link.write(data)
            back = link.read(n)
            time.sleep(0.01)
            extra = link.read(link.in_waiting or 0)
            back += extra
            if back == data:
                good += 1
            else:
                bad += 1
                lost_bytes += max(0, n - len(back))
                wrong_bytes += sum(1 for a, b in zip(data, back) if a != b)
                if bad <= 5:
                    print(f"  burst {i}: sent {n} bytes, got {len(back)} back"
                          f"{' (different)' if len(back) == n else ''}")
                link.reset_input_buffer()

    time.sleep(1)
    stop.set()
    print()
    print(f"link at 57600: {good} of {BURSTS} bursts intact"
          f"{'' if not bad else f', {bad} bad ({lost_bytes} bytes lost, {wrong_bytes} wrong)'}")

    report_clock(samples)

    if bad == 0:
        print("PASS")
    else:
        print("FAIL")


if __name__ == "__main__":
    main()
