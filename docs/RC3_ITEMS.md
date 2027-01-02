# uBITX CEC Desktop: items for RC3

Collected 2026-12-01 to 2026-12-05, from the RC2 tests and from recording and reviewing the videos.

## Plan to finish RC3 (Mark, 2026-12-16)
1. Items 7 and 8 first — **done and confirmed at the station 2026-12-16** (0039–0041).
2. Fix or defer the rest of the bugs below — **done 2026-12-16/17** except 1 (Ubuntu), 13 (waits for SDRoxide's release), 14 (last).
3. ~~Channel import/export (CHIRP CSV)~~ **done 2026-12-17 (0060, 0063), confirmed**; ~~the radio's band table (item 15)~~ **done 2026-12-17 (0064–0066), confirmed at the station.**

**Left for RC3:** item 1 (Linux Scale, on the Ubuntu machine), item 13 (once SDRoxide releases #1068), item 16 (start other programs with the app), item 18 (calibrate with the SDR: the SSB BFO to test), then item 14 (help PDF) last — Mark: the PDF waits until the remaining ones are dealt with.

**After RC3 — the hardware, "what is really preventing people from using this: too many cables and complexity" (Mark):**
- USB hub testing (single cable: hub, USB-TTL, RTL-SDR, sound card inside the radio; `hardware/FT8_SINGLE_USB_PLAN.md`).
- The Raduino board and the antenna switch board.
- Free the Pico's analog pins for SWR and power, moving the CW key to a new input.

## Earlier plan (week of 2026-12-07)
1. ~~**Upstream `u SCANNING`**~~ **Done.** dividebysandwich/sdroxide PR #1068, merged 2026-12-16; waiting for a release.
2. **sCustomTkinter issues:** review the open issues on AJ6CU/sCustomTkinter and decide which are worth fixing before RC3. Add: `sCTkMessagebox` sets topmost while still withdrawn, so on the Mac it opens behind a main window kept on top (the app works around it, 0062).

## Patches
**All pushed — main 840d903, 2026-12-17.** Nothing waiting.
- 0036–0051 — scan, band memory, CW carrier and split, Next/Skip, captions (see git log).
- 0052 — DEC sets the receiver up only for SDRangel (item 2).
- 0053 — RIT note keeps up with the digits (item 5).
- 0054 — help: coarse-and-fine tuning tip (item 9).
- 0055, 0056 — the decoded line always on screen, "CW Decoding: On/Off"; SDRangel decode width 200.
- 0057 — CW wide/narrow retrace on the 100 Hz grid; confirmed at the station.
- 0058 — help: a skimmer click in Brown sets its CW filter to 500 Hz (item 6).
- 0059 — help: the videos (item 11).
- 0060 — Channels: import/export as CHIRP CSV (one new set per file or per SDRoxide folder; FM/AM/repeaters/above 30 MHz skipped and counted; CWU↔CW, CWL↔CWR).
- 0061 — no "keeps sending sh" warning for the memory replies.
- 0062 — message boxes in front of a main window kept on top (the Delete set "hang").
- 0063 — the radio's memories export as CHIRP CSV too.
- Mark's commits: new `hero.png` and `operate.png` (with the CW Decoding line), `channels.png`.
- 0064 — Bands: the radio's band table read at connect (firmware's fallback rule), used for the band box, band memory, OUT OF BAND, split copy, SDR framing; Setup → Bands… dialog (Region 1/2/3, TX lock on by default, write + read back + restart); forced open on an unconfigured radio. `src/band_table.py`.
- 0065 — the table read in two 20-byte halves (a 40-byte reply exceeded the reader's 64-byte frame and was dropped).
- 0066 — TX LOCKED: the radio's own lock test (dial, from ≤ kHz < to, top edge out) shown on the TX panel.

Confirmed at the station 2026-12-17: read, write, restart, lock refusing at 14.350.000 with TX LOCKED shown; Settings Editor count 0 → the app's "not set up" dialog; deleting a band (30 m) by clearing its row.

**uBITX Settings Editor (separate repo), for its final release:** patch `0001-Bands-Region-2-wrote-15-m-as-2145-kHz-12-m-starts-at.patch` on main 7822d0f (RC6), **confirmed by Mark 2026-12-16**.

## To do
1. **Linux Scale setting:** a Scale box on the Setup tab, Linux only, with `UBITX_SCALE` still overriding it. Ubuntu at 166 % with legacy-app scaling on reports Xft.dpi 192, so the window came out too big. Needs the Ubuntu machine. (Also still to check there: the Linux help window, 0025.)
2. ~~DEC changes AGC and the filter~~ **Done (0052, 0055, 0056).**
3. ~~The 700 Hz CW offset in two places~~ **Done (0042, 0043).**
4. ~~Split on with a stale VFO B~~ **Done (0042, 0044, 0049);** uses the radio's bands since 0064.
5. ~~RIT label lags~~ **Done (0053).**
6. ~~Clicking a Brown skimmer label~~ **Done (0058).** Brown's own choice; no issue opened (Mark).
7. ~~Scan status says "signal S12"~~ **Done (0039).**
8. ~~Band change doesn't remember where you were~~ **Done (0040, 0041).**
9. ~~Help: a tuning tip~~ **Done (0054).**
10. ~~CW: which frequency the big numbers show~~ **Decided: RX the dial, TX the carrier.**
11. ~~Help: link the videos~~ **Done (0059).**
12. ~~CW peak filter on upstream SDRoxide~~ **Done (0038).**
13. **Help: upstream SDRoxide's scanner.** Once #1068 is in a release, add upstream SDRoxide (PANO included) to the "Don't use the SDR program's own scanner, except Brown's" note, with its minimum version.
14. **Rebuild the help PDF** — last.
15. ~~The radio's band table~~ **Done (0064–0066), confirmed.** Notes: the firmware ignores a table with fewer than 5 usable starts (so a 2-band table is impossible); band membership is from ≤ kHz < to on the dial; Region 3 preset is the IARU plan (the Settings Editor's is Japan's).
16. **Start other programs with the app (added 2026-12-25, Mark).** Auto-start additional applications, such as WSJT-X, when uBITX CEC Desktop starts. For each one: the path to the application, and a switch to leave it running or close it when the app exits.
17. ~~Remember and restore VFO A/B (added 2026-12-25, Mark).~~ **Done (0020), passed at the station 2026-12-26.** Also kept across a restart the app asks for (Restart rig, the CW restart). Save VFO A and B (frequency and mode) in the settings file when the app exits, and send them to the radio after connecting (the app restarts the radio at connect, and the Pico firmware will no longer save them by default — see `hardware/HARDWARE_HANDOFF.md`, step 7). Next to the band memory the app already keeps.
18. **Calibrate with the SDR (added 2026-12-25, Mark).** Master calibration **done (0021, 0023–0025), passed at the station 2026-12-26** (new Si5351 and crystal: −71 ppm, −54168 → −54443, then +1 Hz). SSB BFO **done (0026), to be tested on the station:** test tones 200–3500 Hz through `sounddevice` into the radio's audio input, the passband's −6 dB edges from the SDR, the BFO moved until the middle is at 1500 Hz (the direction learned from the measurements). **At the station 2026-12-27:** the radio's SSB BFO (11,059,800, the Nano's factory value) was on the wrong side of the filter: USB went out as LSB and the reverse (found with WSJT-X Tune and the SDR). Set to the V6 default 11,056,500, the calibration took it to **11,055,847** (passband about 200–2775 Hz), confirmed with HF Signals' BFO tuning aid on receive. **0028:** the wrong sideband detected and said, the firmware's own BFO limits (V5/V6 11,048,000–11,060,000), the measured width used when one edge is past the tones, a step that keeps the seen edge in view, 2000 Hz first, too weak said as such. **0029:** the levels set by the calibration (the SDR's RF gain for both; the tone's level too for the SSB BFO; the operator's gain put back), and a quick sideband check before the SSB BFO is measured: the tones must come out above the dial; below it or nowhere (an unset BFO: 0/0xFF stored, the firmware on 11,052,000), the BFO is stepped across the firmware's range until they do. Later, with firmware: a Nextion command to set the BFO and master cal live (no restart per step). **At the station 2026-12-28:** an MFJ RF-sensing T/R switch didn't switch over at the calibrations' low power from round 2 on (its light confirmed it), so the SDR heard the radio 60 dB stronger; with the SDR's coax lying loose next to the dummy load, both calibrations ran clean (master −54392, +0.8 Hz; SSB BFO 11,055,734). **0030:** the master sweep reads the whole span and takes the strongest region (a filter-edge bump of a strong carrier had been taken for it, +507 Hz written), the tone sweeps stop short of the dial, too strong turns the SDR's gain down before the tone, tones under 600 Hz checked against the carrier alone, a jump of 20 dB or more between rounds stops with the loose-pickup advice, a "Copy to the CW BFO" button after a good SSB BFO, and the help: the loose pickup, and any SDR with a TCXO (RTL-SDR Blog V3/V4/V4L too).

## After RC3 (noted)
- Maybe (Mark, 2026-12-28): measure the receive passband (a steady signal into the radio, the dial stepped, the sound card's input recorded) and set IF shift from it. Little use with an SDR as the receiver; noted only.
- **The radio restarting by itself (seen 2027-01-01, Nano 1.21 on the V6, once, mid key-down).** The app took the start-up burst as ordinary reports: the radio came back on its own knob step (preset 4) and with RIT off, and the app still showed RIT on. An unasked-for start-up burst (the version report arriving mid-session) should be handled like the app's own restart: the knob step sent again, RIT, split, lock and the rest put to their start-up states, the VFOs put back. (The reset itself didn't repeat in the next ten key-downs: probably a supply dip or RF on that setup.)
- **To check: the 20 x 4 status LCD's new lines on 1.21 (firmware 1.21 0018, 2027-01-01).** Line 1 with the RIT offset ("RIT +120"), line 4 with the knob step ("STEP 10 Hz") and TX OFF (TX inhibit, or the TX lock with the transmit VFO out of band). Built for the Nano but not yet seen on a real LCD: the Nano V6 test setup has none. Check when the Nano is next on the V4 with the 20 x 4 (USE_LCD_STATUS, LCD_STATUS_2004; board 4). The same code runs the Pico's TFT, where it works.
- CHIRP import straight into the radio's 20 memory slots (today: import as a set, then copy).
- SDR++ Frequency Manager and Gqrx bookmark formats.
- Possibly: "my bands" in the app (a subset the band box and warnings follow, on top of the radio's ≥5-band table) — Mark asked how to use only 20 and 40.
- **Low priority (Mark, 2026-12-26): save the radio's operating state when the app exits.** KD8CEC 2.0's flash build doesn't save VFO A/B, the band spots or the tuning step (`SAVE_OPERATING_STATE` off); the app keeps them (item 17). A new Nextion-protocol command (after PTT's 22) would copy them into the RAM image and commit once, never while transmitting; the app sends it on close, before the port closes. One flash write per session; the radio used later without the app starts where the app left off. Older firmware ignores it. Meanwhile the Settings Editor notes that the stored VFOs may be out of date on that build.

## Not bugs, noted
- NB has no effect on steady CW carriers, which is correct.
- On macOS, OBS screen capture stops at the screen saver. Use `caffeinate -d` while recording.
- GitHub strips `target="_blank"` from README links.
- While connected, the SDR is kept in the uBITX's modes (LSB, USB, CW): for broadcasts, VHF and UHF, use the SDR program on its own (help note in 0050).
- Brown's skimmer click sets the CW filter (500 Hz) — Brown's design, left alone (item 6).
