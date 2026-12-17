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
