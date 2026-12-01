## uBITX CEC Desktop

<img src="../src/help/images/hero.png" alt="uBITX CEC Desktop above SDRoxide Brown's spectrum and waterfall, working as one" width="800">

A control panel for the uBITX running KD8CEC's firmware, on your laptop or
desktop, with an SDR as the receiver. The uBITX transmits; the SDR receives;
uBITX CEC Desktop keeps the two in step both ways. Tune the radio and the SDR
follows; click a signal on the SDR's waterfall and the radio tunes to it.

By Mark Hatch, AJ6CU. GPL v3.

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

* **A uBITX** (any version) running **KD8CEC firmware 1.2**, the Nextion build
  at **57600 baud**. Ready-made files are in the
  [firmware](https://github.com/AJ6CU/ubitx_cec_desktop_nextgen/tree/main/firmware)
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
   [Releases](https://github.com/AJ6CU/ubitx_cec_desktop_nextgen/releases)
   page, under **Assets** of the newest release.
2. Unpack it and run the installer inside. It checks for Python, installs
   everything else in a folder of its own and makes a shortcut. No
   administrator password is needed.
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

### For developers

#### Running from source

```bash
pip install -r requirements.txt
cd src
python3 ubitx_cec_desktop.py
```

It needs `customtkinter`, `scustomtkinter` (the themed widget library it is
built on), `pyserial` and `psutil`; Tk comes with Python. To see what it's
doing, start it with `--debug rig,sdr` (or `all`); the manual's "Seeing what
uBITX CEC Desktop is doing" lists the topics.

#### Where it keeps its files

Everything it saves is in one hidden folder in your home directory, the same
on macOS, Linux and Windows: `~/.ubitx_cec_desktop/`.

| File | What it holds |
| :--- | :--- |
| `settings.json` | The settings: rig port, SDR program and address, filter defaults, logbook, and the rest |
| `channels.json` | Your channel sets, and how long a scan stays on each channel |
| `geometry.json` | The window's size and position |
| `pinned_aids.json` | Which listening-aid pop-ups were left pinned, and where |
| `sdr_programs.json` | *Optional.* Your own SDR program entries, merged over the shipped ones |
| `sdr_controls.json` | *Optional.* Your own ranges and labels for the SDR's controls, merged over the shipped ones |

To back up the station or move it to another machine, copy the whole folder.
To start afresh, quit uBITX CEC Desktop and delete it. Put your own changes to
`sdr_programs.json` and `sdr_controls.json` in this folder, not beside the
code, which is replaced on every update.

#### The code

| File | What it is |
| :--- | :--- |
| `ubitx_cec_desktop.py` | The window. Reads the model, sends commands, and knows no SDR by name. |
| `radio_model.py` | The model: what the rig last reported, in one form. |
| `ubitx_link.py` | The rig's protocol, the one the Nextion display used. |
| `serial_ports.py` | Finding and opening the rig's port. |
| `sdr_link.py` | Keeps the SDR in step with the rig, and describes every SDR's functions the same way for the window. |
| `rigctl_sdr.py`, `rigctl_client.py` | Driving SDRoxide, SDRoxide Brown, SDR++, Gqrx and rigctld over rigctl. |
| `rest_sdr.py` | Driving SDRangel over its REST API. |
| `sdr_programs.py` + `.json` | What each SDR program is. |
| `sdr_controls.py` + `.json` | What each SDR program's controls are. |
| `sdr_launcher.py` | Starting and closing SDR programs. |
| `console.py` | What is printed to the console, and when. |
| `system_audio.py` | The computer's volume, for an SDR with no level of its own. |
| `scanner.py` | Scanning a channel set, by tuning the rig. |
| `channel_sets.py` | Your channel sets. |
| `configuration.py` | The settings. |
| `app_paths.py` | Where the application's files live. |

In `docs/`: `ARCHITECTURE.md` (the layering, the rules, and why; read first),
`ADDING_AN_SDR.md` (adding an SDR program, an SDRangel demodulator or device,
or a protocol), `TODO.md` (outstanding work and what to check at the
station), `SDROXIDE_UPGRADE.md` and `SDRANGEL_REST_NOTES.md`.

#### The one rule

**No view code writes to the model.** A control sends a command; the rig
confirms; the confirmation updates the model; the model asks for one redraw.
Grep for `self.model.<something> =` outside the transports: the only hits
should be seeding values at startup.

That's what makes the display trustworthy: it always shows what the rig
reported, never what a control asked for.
