# uBITX hardware: handoff for the hardware conversation

Written 2026-12-17, as uBITX CEC Desktop RC3 is put on hold (only the Linux Scale setting, the SDRoxide-scanner help note and the help PDF are left). Mark's aim for this next phase: **"too many cables and complexity" is what stops people using the app.** Fewer boxes and wires: one USB cable from the computer to the radio, the SDR protected on transmit, and a Raduino that does PWR/SWR and proper CW keying.

This file is the starting point. The details live in four earlier docs beside it in `docs/hardware/` (also kept in the Claude project under `ubitx_cec_desktop/hardware/`). The three Raduino docs and their four pictures (`rev10_clock_routing.png`, `rev6a_clock_routing.png`, `rev10_proposed_placement.png`, `next_rev_proposed_layout.png`) are also in AJ6CU/32bit-Raduino-Board_Designs, branch Rev11, under `RaduinoClone/RaspberryPiPico/pico_raduino_review/`; the copies here are from there, 2026-12-17.

| Doc | What's in it |
|---|---|
| `FT8_SINGLE_USB_PLAN.md` (2026-12-14) | **The plan for this phase.** The hub inside the radio, its power and wiring, the sound cards and their test procedure, the antenna switch decision, the PTT command, the software side. |
| `NEXT_REV_PROPOSAL.md` (2026-11-18) | The proposed next Pico Raduino ("V11"): parts removed and added, placement, Si5351 module wiring, the full Pico pin map, connectors, two USB serial ports, firmware changes, checks before layout. |
| `PICO_RADUINO_NEXT_REVISION_NOTES.md` (2026-11-18) | The reasoning and the options: freeing analog pins, CW key input choices (separate jack, keyer chip), PWR/SWR input and detectors, through-hole build, dropping the S-meter and LCD connector, V3/V4/V5 vs V6 ("one core, two outlines"), the SDR T/R board at the antenna jack, protocols (CAT, TCI, the app as hub), native FT8. |
| `PICO_RADUINO_LAYOUT_REVIEW.md` (2026-11-18) | Review of the Rev 10 layout: clock crosstalk and the Si5351 placement, its supply, USB back-feed, the LM358 on 3.3 V, ADC references, the opto output, the pin map; the proposed placement sketch. |

## Where things stand

### Bought and tested
- **Sabrent AU-MMSA sound card** (USB-A, C-Media `0d8c:0014`): passed every test on Linux on 2026-12-14: 48 kHz both ways, separate left/right output, mono mic. It didn't show on the Mac through a hub; to retry straight into the Mac.
- **Cable for the hub runs:** a USB 2.0 pigtail (UL2725, 24 AWG power + 28 AWG data, foil + braid). Check on arrival that the data pair is twisted. Mark's 22 AWG 4-conductor UL2464 shielded cable is fine for the 5 V feed and the full-speed runs, not for the RTL-SDR's high-speed data.
- **An Airspy HF+ Discovery**, running on SDRoxide Brown (reported upstream and thanked). It's an alternative to the RTL-SDR for the panadapter.

### Ordered or arriving
- **Syba SD-AUD20101** sound card (C-Media CM119): due 2026-12-16. Not yet reported. Run the same tests as the Sabrent and compare noise, board size and the hidraw (GPIO) interface.
- **Adafruit CH334F 4-port USB hub breakout:** the hub for inside the radio. Its power and wiring are worked out against Adafruit's schematic (see the plan).
- **USB-A breakout** for the RTL-SDR inside the radio. Its pin order differs from the hub's, so wire it by name with short wires, crossing D+ and D−.

### Not started
- The hub inside the radio, the internal RTL-SDR, the antenna switch, the PTT command, the app's rigctld server, the new Raduino board.

## Decisions already made (Mark)

**Single cable**
- Hub ports: (1) USB-TTL to the Nextion harness, the app's link; (2) RTL-SDR; (3) sound card; (4) spare, the Raduino's own USB for firmware updates.
- Power the hub from the radio's 5 V on the hub's JP5 pin 1, through a ~1 A fuse. The laptop cable's VBUS is not connected. Don't use the breakout's USB-C port.
- Use a USB-B panel jack on the back, or USB-C with 5.1 kΩ on CC1 and CC2.
- JST-XH or JST-PH connectors on the hub runs are fine.

**The antenna switch** (protecting the SDR on transmit)
- A DPDT 12 V signal relay, driven from the radio's T/R line.
- One pole switches the antenna, the other grounds the SDR input on transmit.
- With the relay off (receive), the SDR listens.
- On a V6, where the BNC is on the board, either cut the trace or fit a second BNC with a jumper back to the board's jack.

**PTT for digital modes**
- A new Nextion-protocol command **22** in KD8CEC: 1 = start TX, 0 = stop.
- It needs a watchdog of about 15–20 s and must not be undone by `checkPTT()`.
- Firmware work goes into a **KD8CEC 2.0 on Mark's GitHub**.

**Software**
- uBITX CEC Desktop as a **rigctld server** (frequency, mode, PTT), so WSJT-X, JS8Call and fldigi connect as "Hamlib NET rigctl".
- Brown's own FT8 transmit is an alternative; it's untested.

**The next Raduino board (V11), as far as decided**
- An Adafruit Si5351 module, with its own LDO and Vin from 3.3 V (the RP2040's I2C pins aren't 5 V tolerant).
- No LCD connector. The displays are a Nextion or uBITX CEC Desktop.
- A separate Nextion socket.
- Two USB serial ports on the Pico's USB via TinyUSB: one for CAT, one for the app.
- A Schottky diode from +5 V to VSYS, so the computer's USB can't power the radio.
- **CW paddles on digital inputs** with their own key jack and connector. Mark's latest wording (2026-12-16): "free up the analog pins on the Pico for SWR and PWR, moving CW to a new input".
- **Analog pin map (decided 2026-12-17):** A0 = the front-panel key jack through the legacy resistor ladder (it stays, OR'd with the new digital paddle jack, so both jacks are live with no setting); A1 = forward power; A2 = reflected power.
- **No on-board S-meter (decided 2026-12-17).** The S-meter comes from the SDR only. JP1 (A1 = SMeter-In) is dropped, and no jumper is needed on A0.
- A PWR/SWR connector.
- It must fit the V3/V4/V5 Raduino layout as well as the V6: one schematic core, two board outlines.
- Through-hole where possible.
- Board designs live in AJ6CU/32bit-Raduino-Board_Designs (RaduinoClone/RaspberryPiPico; the V11 work is on branch Rev11).

## Open questions to settle first

1. ~~**Which analog pin carries what.**~~ **Decided 2026-12-17:** `NEXT_REV_PROPOSAL.md`'s map: A0 = legacy front-panel ladder (kept), A1 = forward, A2 = reflected; the S-meter comes only from the SDR, and JP1 is dropped. The A0/A1/A2 table in `PICO_RADUINO_NEXT_REVISION_NOTES.md` is superseded.
2. **The PWR/SWR detector:** a diode bridge (cheap, poor below ~1 W) or an AD8307 per direction (needs power). This decides the divider and the connector's power pin.
3. **The CW keyer:** firmware keying on digital pins, or a keyer chip (K16-style). With a chip, the app's CW tab no longer controls speed and key type; one option is a footprint left unfitted.
4. **Whether the hub, sound card and switch** go on the Raduino board itself, or stay separate modules joined by short leads.
5. **The order of work.** A suggestion follows.

## Progress (2026-12-20)

- **Steps 1–2 done:** KD8CEC 1.21 on branch `version1.21` (AJ6CU/KD8CEC-V2.0-for-uBITX): Nextion build defaults, 57600 baud, PTT command 22 with a 5 s watchdog (`22 1` repeated every 2 s holds transmit), version `+v1.210`. Bench-tested (once, keepalive, and "crash"). Not yet published as hex files.
- **rigctld server in uBITX CEC Desktop** (patches 0001–0004, applied): WSJT-X as "Hamlib NET rigctl" at localhost:4533. CAT, frequency, mode and PTT work. Use Split Operation **None**; Fake It changed the frequency mid-transmission and held the radio in TX (to retest later with `--debug rig`). WSJT-X hops 60 Hz off the dial for a moment when it connects, then sets the right frequency; harmless.
- **Clone Nanos:** some can't hold the 57600 link. Measured clock error with `tests/tools/nano_link_test` (5-minute clock mode): +0.057 %, −0.087 % and −0.134 % work in the radio; −0.36 % fails. Rough guide for the help: within about ±0.15 %.
- **Noise on the bench:** a drifting hump near 14.0 MHz was the Airspy HF+ Discovery picking up local noise through its thin coax and micro-USB cable. The RTL-SDR V4 and RSPdx were clean in the same place. Lessons for the internal build: short, well-shielded coax (RG316DS/RG400) to the SDR with a mix-31 choke at the SDR end; short, twisted, shielded hub leads; ferrites on USB cables.
- **FT8 receive working (2026-12-21):** Brown's Speakers set to a Multi-Output Device ("Brown+BlackHole": Mac mini Speakers as primary, BlackHole 2ch with drift correction, 48 kHz); WSJT-X input BlackHole 2ch, output the USB sound card. Decodes every cycle, DT about +0.4 s (Brown's audio delay; fine). Input level to about 30–40 dB.
- **Next:** set the transmit level with Tune into a dummy load (needs a wattmeter, or the supply's current; the uBITX has no power reading yet), then on air at low power.
- **Sound cards compared on the Mac (2026-12-21),** each plugged straight into the Mac (not a hub), checked for: shows up, 48 kHz, clean Tune tone in headphones with smooth level. All three pass. Their inputs (mic) don't matter while receive comes from the SDR.
  - **HW-349 bare board** (C-Media 0x0014, 48-pin chip with a 12 MHz crystal, likely CM119 family; PCB-edge USB plug): **chosen for inside the radio.** Solder the hub's wires to its four USB pads and the audio leads to the jack pads.
  - **Sabrent AU-MMSA** (C-Media 0x0014): bench card and spare. Its earlier failure to appear on the Mac was the hub, not the card.
  - **"USB PnP Sound Device"** (C-Media 0x0008, a different/older model): spare.
- **Later:** FT8 in Brown without WSJT-X. Brown decodes FT8 itself (band/mode section → FT8). Transmitting from Brown would need it to send tones to the USB sound card and key the uBITX through uBITX CEC Desktop's rigctld server; not yet known whether Brown can act as a rig-control client.

## Progress (2026-12-23): FT8 on the air

- **"No SSB power" was the firmware build:** `UBITX_BOARD_VERSION` was 2. It must be 5 for V5/V6 (4 for V3/V4), or the usbCarrier check replaces the stored carrier and SSB is silent on TX and RX while CW works. KD8CEC 1.21 now defaults to 5 (patch 0005).
- **Transmit audio:** C-Media green (output) jack → 1 kΩ series → 1 kΩ trimmer to ground → wiper → 10 µF (+ toward radio) → MIC. First through the V6 front mic jack (tip = MIC, ring = PTT, sleeve = GND), then moved to the **AUDIO1 header inside the radio**. On Mark's board, checked with a meter: **the end pin is MIC (continuity to the mic-jack tip), the next pin is GND.** Two AI-written pinouts found online disagreed; don't trust either. Use shielded cable, shield grounded at the radio end only. PTT needs no wire (command 22 over CAT). Leave the front mic jack empty during FT8 (it's in parallel).
- **Power, WSJT-X Pwr slider (about 3 dB per 10 %):** 20 m tops out near 4.3 W and compresses above ~90 % → use **90 % (~2.75 W)**. 40 m into the end-fed compresses from ~85 % → use **80–85 % (~4.7–6.6 W)**. Tick "Remember power settings by band". Re-measure if the trimmer changes.
- **First spots:** W5ZN on 20 m (1,303 miles, 23:47 UTC 12-23); on 40 m 25+ stations in 3 minutes, 29–1,877 miles.
- **SDR quiet on transmit** (uBITX CEC Desktop patch 0005, applied): while the rig transmits, the app drops the SDR's RF gain to the bottom of its range and restores it on receive. Works for SDRoxide/Brown (rigctl RF level) and SDRangel (REST); nothing changes for SDR++/Gqrx or with auto gain. Setting "SDR Quiet On TX" (default True); no Setup toggle yet. Confirmed on air with `--debug sdr`.
- **The comb on transmit is in the RTL-SDR V4, not on the air.** Even at 0 gain it sees about −30 to −39 dBm of leakage past the MFJ T/R switch and shows an intermod comb spaced at the audio offset (~1.5 kHz), shrinking faster than the signal as power drops. A remote KiwiSDR (7.035–7.11 MHz) showed only the FT8 segment, no comb. For a clean display: the RSPdx (14-bit) or a fixed attenuator in the SDR line.
- **Hub power (2026-12-24):** the Adafruit hub fed from a bench 7805 blacked out and reconnected after warming up with the HF+; the 7805's heatsink was hot (thermal shutdown). A linear regulator from 12–13.8 V at 0.5–1 A must shed ~4–9 W: **step 8's board needs a buck converter**, with LC/ferrite filtering, a switching frequency away from HF (or spread spectrum), and placement away from the SDR. Separately, an external powered hub's adapter was cycling every ~30 s.
- **HF+ and the gain cut:** Brown's rigctl `RF` drives the HF+ attenuator (verified: `L RF 0` → −48 dB, floor down ~42 dB; the Settings slider doesn't redraw for rigctl changes). During TX at −48 dB the HF+ read −67 dBm → leakage at the SDR ≈ −19 dBm at ~2.75 W (+34 dBm), so **the MFJ gives only ~53 dB of isolation**. The HF+ still showed a comb. Target for the relay switch (series + shunt): 80–90 dB.
- **A stuck carrier once** (~700 Hz tone, steady carrier near the dial, rig in receive) cleared by power-cycling the rig. Not explained. If it returns, before power-cycling note: TX indicator and wattmeter, the app's TX/RX state, whether the carrier follows the rig's tuning, and what happened just before.

## Idea: protecting the SDR on transmit

The leakage seen now (about −30 to −39 dBm, ~1 µW) is harmless to the RTL-SDR, about 40 dB below the commonly quoted ~+10 dBm limit. The danger is a fault: the MFJ switch failing or a wiring mistake would put 5–10 W (+37 to +40 dBm) into the SDR.

- **Fixed attenuator, 10–20 dB,** in the SDR line: also reduces the overload comb; HF has signal to spare.
- **A limiter/protector on the SDR input.** Example: KiwiSDR NZ "SDR Protection Circuit V2" (https://kiwisdr.nz/products/sdr-protection-circuit-v2), $60 NZD, sold out at the time: clamp diodes after an RF transformer, back-to-back switching diodes, and a replaceable 100 mA fast-blow fuse (the author measured ~2 s to blow at 1 W, ~1 s at 10 W, instant at 100 W). Needs a good ground for the diodes to work, especially with an ungrounded antenna. The page gives no insertion loss, frequency range or connectors (the RTL-SDR needs SMA). It does nothing in normal use, so it won't fix the comb.
- **DIY version:** a small fuse or resistor, then back-to-back diodes to ground, in a small box with SMA/BNC connectors.
- **For step 8's board:** consider a protector (diodes + fuse) on the SDR port in addition to the relay that grounds the SDR input on transmit, so a relay or timing fault can't kill the SDR.

## Mark's plan (2026-12-17)

This plan supersedes the suggested order below. Open issues get settled as each step reaches them.

1. **Confirm the 1.2 base.** Check that Mark's GitHub copy of KD8CEC 1.2 is the latest (compare with upstream phdlee/ubitx). Mark is sorting out where the 1.2 repo lives.
2. **Add PTT (command 22) to 1.2.** Check the Nano's flash headroom first. Include the 15–20 s watchdog, and make sure `checkPTT()` doesn't undo it.
3. **Wire the hub:** RTL-SDR, USB sound card, USB-TTL (the app's link) and the Raduino's CAT/flash port.
4. **Test with Brown and WSJT-X.** Keep the external antenna switch in line. Test the watchdog by killing WSJT-X in the middle of a transmission.
5. **Move the PTT change to the Pico (KD8CEC 2.0).** Mostly the same code; the serial port differs.
6. **Test** on the Pico board.
7. **EEPROM emulation on the Pico, so U4 can come off the board. Decided 2026-12-25 (Mark): the Pico core's EEPROM emulation (RAM copy + `commit()`), not LittleFS** — with the save rules below, flash writes happen almost only when someone changes a setting, so wear levelling isn't needed.
   - The firmware already switches on `USE_I2C_EEPROM` (`ubitx.h`): without it, `EEPROMTYPE` is the standard `EEPROM` object. The begin call at `ubitx_20.ino:1637` changes, and `MAXEEPROMSIZE` stays 2048.
   - A small wrapper behind `EEPROMTYPE` (the call sites stay as they are) marks the RAM image changed; `commit()` follows these rules. Every commit erases a 4 KB sector and stalls the CPU for tens of ms, so **never while transmitting or keying** (wait for receive).
   - **The EEPROM writes, in three groups** (traced in 2.0, 2026-12-25):
     - **Group 1, operating state** — VFO A/B frequency and mode (`storeFrequencyAndMode`, today 10 s after the dial stops), the last spot on each band (`HAM_BAND_FREQS`, every band change), the tuning step. **Not saved by default on the Pico:** a new `#define` in `ubitx.h` (Pico section) turns group 1 saving on; **default off.** Reason: the Pico is used with uBITX CEC Desktop nearly always; the app restarts the radio at connect (`reboot_ubitx`), keeps its own band memory, and will remember and restore VFO A/B (RC3 list, item 17). With the define on (standalone use), save group 1 on a long idle timer (around 5 minutes).
     - **Group 2, deliberate settings** — front-panel/Nextion menus (CW speed, sidetone, delays, key type, IF shift, SDR mode, calibration, BFOs, channel memories), CAT writes (Settings Editor byte writes, FT-817 CW writes, calibration), the app's Nextion writes (channels, band table, CW settings, calibration, callsign, CW memory text). **Committed 2 s after the last write**, a quiet timer restarted by every write, so a Settings Editor restore of hundreds of single-byte writes is one commit.
     - **Group 3, build info** — `updateExtEEPROM` rewrites about 100 bytes (version, date, pin names) **on every boot** on the Pico (`eepromSize > 1024`). Change it to write only what differs; after the first boot of a build, nothing.
   - Optional, for the new Raduino: a power-down save (12 V sense to a GPIO, enough hold-up on 5 V for one commit) would keep even group 1 at switch-off.
   - Possible later: a "save now" Nextion command the app sends as it closes.
   - Existing boards moving over: the `eeprom_transfer` sketch, a one-time copy at boot from a 24C256 at 0x50, or a Settings Editor restore. The help should say to back up before reflashing (changing the Arduino IDE's flash/filesystem size moves the storage area).
8. **One board for the hub, the 5 V supply and the antenna switch**, with the Adafruit hub as a daughter card and the relay driven by the Raduino's opto PTT output. To consider: a jumper option for the radio's T/R line so standard Raduinos (no opto output) can use it, keeping the 5 V supply's switching noise away from the SDR, and a protector (diodes + fuse) on the SDR port (see "Idea: protecting the SDR on transmit").
9. **The new Raduino:** a CW connector, the Nextion socket, the Si5351 daughter board, perhaps a built-in USB-TTL daughter board (a build option on the V6, where the Pico's two USB serial ports overlap it). **Under consideration:** a write-only SPI output to a 2.8" status display (power on, frequency, etc.) to replace the V6's present screen, filling the front-panel cutout without a Nextion.
   - Pins: SPI on GP16–19 is free, but the D/C line (GP8 on Rev 10) clashes with the AUX UART on GP8/9 in the proposal. Pick one, or put D/C on GP13.
   - Noise: keep the SPI traces short and away from the clocks, and update slowly.

## A suggested order

1. **Test the hub on the bench**, outside the radio: the USB-TTL adapter, RTL-SDR and sound card behind it, from one cable. The app should work unchanged. Re-pick the serial port in Setup if its name changes.
2. **Test the Syba card** the same way as the Sabrent, and choose one.
3. **Inside the radio:** fit the hub on the radio's 5 V, then the RTL-SDR on its breakout. Check for new noise (birdies, a higher noise floor). Keep the external MFJ antenna switch until the internal relay is built.
4. **The antenna-switch relay** on the T/R line.
5. **KD8CEC 2.0:** command 22, then the app's rigctld server, then FT8 from WSJT-X.
6. **The V11 Raduino:** settle the open questions, then schematic, then layout. Check first:
   - the Si5351 module's outline, pinout and pull-up voltage;
   - its height behind the front panel;
   - the micro-USB's reach;
   - TinyUSB with two serial ports on Mac, Windows and Linux.

## Already in the app, waiting for the hardware

- **Machine settings** has a PWR/SWR switch and PWR and SWR factors. They're greyed out until a board reports power, and the meter's PWR/SWR half is drawn but empty.
- **The S-meter** already uses the SDR's reading when an SDR is connected.
- **The radio's band table** is now read and written by the app (RC3, patches 0064–0066). The transmit lock is honored and shown as "TX LOCKED". This doesn't depend on the board.

## Equipment on hand for testing

- **Computers:** Mac mini M4 (main), Mac laptop, Linux machine, Raspberry Pi 5 (Debian 13), a Windows 11 / Ubuntu 26.04 dual-boot laptop, a fast Windows 11 desktop.
- **SDRs:** RTL-SDR Blog V3, V4 and V4L (V4L standard), SDRplay RSPdx, RSP1A and RSP1B, Airspy Mini with SpyVerter, Airspy HF+ Discovery.
- **Sound cards:** Sabrent AU-MMSA (tested), Syba SD-AUD20101 (arriving).
- **SDR programs:** SDRoxide Brown (main), upstream SDRoxide (1.8.1), SDRangel, SDR++, Gqrx.

## Working rules carried over

- Patches are delivered for `git am`, checked against the current origin/main.
- Never push or merge: Mark pushes.
- Test before claiming a result; tests should fail without the fix.
- In shell commands given to Mark, no `#` comments.
- Use American spelling, and "uBITX CEC Desktop" in the help.
