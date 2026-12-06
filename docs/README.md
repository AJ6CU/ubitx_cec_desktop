## uBITX CEC Desktop

<img src="../src/help/images/hero.png" alt="uBITX CEC Desktop above SDRoxide Brown's spectrum and waterfall, working as one" width="800">

A control panel for the uBITX running KD8CEC's firmware, on your laptop or
desktop, with an SDR as the receiver. The uBITX transmits; the SDR receives;
uBITX CEC Desktop keeps the two in step both ways. Tune the radio and the SDR
follows; click a signal on the SDR's waterfall and the radio tunes to it.

By Mark Hatch, AJ6CU. GPL v3.

### Videos

<table>
<tr>
<td align="center" width="33%"><a href="https://youtu.be/i3SgWCp2lnM"><img src="images/video-demo.jpg" width="280" alt="Play the demo: uBITX CEC Desktop, a big-screen front panel with an SDR receiver"></a><br>The demo,<br>in ten minutes</td>
<td align="center" width="33%"><a href="https://youtu.be/q9wRnVbvEuo"><img src="images/video-arranging-windows.jpg" width="280" alt="Play: arranging the windows to fit a smaller screen"></a><br>Arranging the windows<br>on a smaller screen</td>
<td align="center" width="33%"><a href="https://youtu.be/LO7_lAquv5Y"><img src="images/video-how-it-works.jpg" width="280" alt="Play: how it works, the radio, the SDR and the app"></a><br>How it works:<br>the radio, the SDR and the app</td>
</tr>
</table>

All of them in one place: the [uBITX CEC Desktop playlist](https://www.youtube.com/playlist?list=PLIH5yDktRyKs) on YouTube.

### Why it's worth it

What an SDR beside your uBITX gives you, depending on the SDR program:

* **A better receiver.** The SDR does the listening, with a cleaner signal
  than the uBITX's own receiver and a filter width you choose.
* **See the band.** A zoomable waterfall: click a signal and the uBITX is on
  it.
* **Listening aids the uBITX doesn't have:** AGC, noise reduction, noise
  blanker, notch, squelch and a CW peak filter.
* **An S-meter you can trust.** The SDR's own measurement, in S-units and
  dBm, not an uncalibrated sensor reading.
* **Split you can see.** Receive is always on the left and transmit always on
  the right, so nothing moves when split goes on. One click puts you "up 1" or
  "up 5", the way a DX station calls it.
* **CW decoding on screen,** from the SDR program's decoder.
* **RIT, VFO A/B and split** followed by the SDR (with SDRoxide or SDRoxide
  Brown).
* **One-click logging, channel sets and scanning,** with a scan that holds on
  a signal.
* **A big, readable panel.** A mouse, a keyboard and a full-size screen
  instead of a small touch screen. The radio's own knob still works.
* **Your choice of computer and SDR:** macOS, Windows, Linux or a Raspberry
  Pi; RTL-SDR, SDRplay or Airspy dongles; five SDR programs.

Without an SDR, it's still the uBITX's controls on a big screen, with both
VFOs shown in split and QSO logging.

### What you need

<img src="../src/help/images/station_labeled_dark.jpg" alt="The complete station, labeled: the uBITX with KD8CEC firmware 1.2, the USB-to-TTL adapter, the SDR dongle (RTL-SDR V4), the TX/RX antenna switch that protects the SDR, and a laptop running uBITX CEC Desktop and the SDR program" width="700">

* **A uBITX** (any version) running **KD8CEC firmware 1.2**, the Nextion build
  at **57600 baud**. Ready-made files are in the
  [firmware](https://github.com/AJ6CU/ubitx_cec_desktop/tree/main/firmware)
  folder.
* **A USB-to-TTL serial adapter**, wired where a Nextion display would plug in.
* **A computer** with Python 3.10 or newer.
* **An SDR**, if you want one, with one of these programs: SDRoxide or SDRoxide Brown
  (recommended), SDR++, Gqrx or SDRangel. Tested with RTL-SDR
  dongles (V3, V4, V4L), SDRplay's RSPdx and RSP1A, and an Airspy Mini.
* **With an SDR on the same antenna, a transmit/receive antenna switch.**
  Required: without one, the uBITX's transmit power burns out the SDR's input
  the first time you transmit.

### Getting started

1. Download the file for your computer from the
   [Releases](https://github.com/AJ6CU/ubitx_cec_desktop/releases)
   page, under **Assets** of the newest release.
2. Unpack it and run the installer inside. It checks for Python, installs
   everything else in a folder of its own and makes a shortcut. It needs no
   administrator rights (a Mac asks for your password or Touch ID once, to let
   the unsigned installer run).
3. Start uBITX CEC Desktop. On the first start it opens on **Setup**: choose
   the adapter's port and press **Connect**.

The manual walks through all of it, including flashing the firmware, wiring
the adapter and setting up each SDR program:
[uBITX-CEC-Desktop-Help.pdf](../src/help/uBITX-CEC-Desktop-Help.pdf). The
same manual opens from the **Help** button in the program.

### Where it stands

1.0 release candidate. The rig and the SDR side both work day to day.
`TODO.md` has what's planned next.

---

Developers: running from source, the files it keeps and how the code is laid
out are in [DEVELOPERS.md](DEVELOPERS.md).
