## uBITX CEC Desktop: for developers

For running from source and working on the code. Users want the
[README](README.md) and the manual.

### Running from source

```bash
pip install -r requirements.txt
cd src
python3 ubitx_cec_desktop.py
```

It needs `customtkinter`, `scustomtkinter` (the themed widget library it is
built on), `pyserial` and `psutil`; Tk comes with Python. To see what it's
doing, start it with `--debug rig,sdr` (or `all`); the manual's "Seeing what
uBITX CEC Desktop is doing" lists the topics.

### Where it keeps its files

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

### The code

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

### The one rule

**No view code writes to the model.** A control sends a command; the rig
confirms; the confirmation updates the model; the model asks for one redraw.
Grep for `self.model.<something> =` outside the transports: the only hits
should be seeding values at startup.

That's what makes the display trustworthy: it always shows what the rig
reported, never what a control asked for.
