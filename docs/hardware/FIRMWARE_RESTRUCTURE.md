# KD8CEC firmware: restructuring, the Nextion protocol, and where the project could go

Written 2027-01-01, after the RIT/split/TX-lock work on 1.21 and 2.0. Post-1.0 work, to do while the new boards are being designed and made.

Three layers, from the most concrete to the most open:

1. **Restructure 2.0** — worth doing whatever is decided about 2 and 3.
2. **The link between the radio and the app** — keep the Nextion protocol, or replace it.
3. **The radio itself** — whether the hybrid (SDR dongle receive, uBITX analog transmit) is the right base, or a more general SDR radio project is.

Decide 2 and 3 before stage 3 of the restructuring below: stages 1 and 2 are useful whatever the answers.

---

## 1. Restructuring 2.0

### Why
The firmware is compact and field-proven, and it fits a great deal into 30 KB on a classic Nano. But every bug found on 2026-12-30 and 2027-01-01 came from the same causes:

- **Shared state changed from everywhere.** `frequency`, `vfoA`/`vfoB`, `ritOn`, `splitOn`, `inTx` and `isTxType` are globals that the menus, the Nextion commands, CAT, the keyer and the displays all change directly. The bugs were two of those places disagreeing:
  - `stopTx` swapped the VFOs "back" after a `startTx` that had refused (TX lock in split): receive moved to the transmit VFO, and the next key-down went out on the old receive VFO.
  - Split turned RIT off without retuning; with RIT on, `startTx` transmitted on the RIT base and ignored split.
  - The VFO switch (`menuVfoToggle` → `ritDisable`) retunes the *new* VFO to the old one's RIT base.
  - The TX lock tested the dial in split, not the transmit VFO.
- **Transmit has no single owner.** `startTx` can refuse but returns nothing; the keyer, the CW text keyer, PTT, the Nextion PTT and CAT each do the on/off sequence their own way, assuming it worked.
- **"Where will it transmit?" is answered in several places.** `txLockFrequency()` (2.0 0021) was the first step toward one answer.
- **Duplication and `#ifdef`s:** a display driver per LCD type; processor differences as scattered `#ifdef`s; the Nextion handler one long if/else chain; the build depending on the order Arduino joins the `.ino` files.

### What stays as it is
- **1.21** is the maintained classic-Nano release. It's at 81–89 % of flash; restructuring it would cost room and risk for little gain. Bug fixes only.
- **The behavior the app relies on**, unless the app changes with it (see section 2).

### Plan
On a branch off `version2.0` (e.g. `version2.1-restructure`), so 2.0 stays releasable. Each stage ends with the host tests green and a radio check on the Pico and the Nano R4 (about an hour with the checks used on 2027-01-01).

**Stage 1 — tests, no behavior change.**
The radio's logic built on the host with stand-ins for the hardware (Si5351, pins, EEPROM, serial), as was done for `startTx`/`stopTx` on 2027-01-01, and run in CI on GitHub. Pin down today's behavior:
- VFO A/B, A⇄B, A→B; RIT on/off/tune, per VFO; split on/off; RIT in split.
- Transmit: SSB, CW, the CW text keyer, PTT, the Nextion PTT, CAT; where each transmits; the return to receive.
- The TX lock: in band, out of band, in split, with RIT; a refused TX changing nothing.
- The knob step (presets, the snap to grid); frequencies set exactly (no rounding).
- The Nextion reports the app reads, in the order it reads them (e.g. `cr 0` before `cs 1` was once relied on).

**Stage 2 — one radio-state module and a transmit state machine.**
- A small API for the state: `selectVfo()`, `setVfoFrequency()`, `setRit()`, `setSplit()`, `rxFrequency()`, `txFrequency()`, `txAllowed()`.
- The rules in one place: RIT is receive-only; split means TX is the other VFO; a refused TX changes nothing; the TX lock tests `txFrequency()`.
- Transmit as a state machine (RX → TX → RX) with `beginTx()`/`endTx()` returning whether they acted. The keyer, PTT, the Nextion PTT and CAT become sources of "key" and "unkey".
- Everything else calls the API, not the globals.

**Stage 3 — the link to the app** (depends on section 2).
At the least: the Nextion command handler as a table of commands, the protocol written down, and a capability/version report at start-up so the app can ask what the firmware does instead of assuming.

**Stage 4 — trim and a processor layer.**
- 2.0 keeps what the Pico and the R4 need: the link to the app and the status displays (LCD, TFT). Candidates to drop: the character-LCD menu UIs, the parallel LCDs, WSPR (already off, unsupported), the factory alignment menus if the app covers them.
- A thin layer for pins, EEPROM/flash, serial and timers in place of the processor `#ifdef`s.

### Risk
Losing behavior nobody wrote down — such as the quirks the app was built around. That's why stage 1 comes first.

---

## 2. The Nextion protocol: keep it or replace it?

### What it is today
KD8CEC's protocol for a Nextion touch screen, which uBITX CEC Desktop speaks in the screen's place. The radio reports state as Nextion text commands (`pm.vc.val=14074000`, `cr`, `cs`, `cv`, `ct`, ...); the "screen" sends 5-byte commands framed `59 58 68 … ff ff 73`. Extended by us: PTT (22), live calibration (23–26), the tuning step, the band table and EEPROM writes.

### What's awkward about it
- **Designed for a display, not a controller.** Reports are "what changed on screen", sent when the firmware's display loop notices a difference. Nothing is asked for and answered: the app learns state by restarting the radio and collecting the start-up burst.
- **No acknowledgement for most commands**, and a frequency write of the current frequency gets no report at all (app 0056 works around it).
- **Fragile framing:** a 20-byte receive buffer (writes limited to 9 data bytes, app 2026-12-28), no length or checksum on most messages, the EEPROM write's checksum not wrapping.
- **Toggles, not set-to-value** for RIT, split, lock and others, so the app must track state to know which way a toggle will go.
- **Borrowing VFO A** to set the other VFO, visible on the status displays (RC3 "After RC3").
- **Tied to the Nextion's variable names and page model.**

### Options
1. **Keep it, tidy it.** Document it, add set-to-value commands, a "send everything" request, acknowledgements, a capability report, a direct "set VFO B" command. Cheapest; keeps a real Nextion working.
2. **A new protocol for the app, the Nextion as an optional extra.** Request/response with explicit set and get, sequence numbers, acks, state reported on change. Text (line-based, easy to debug) or framed binary with a checksum. The Nextion code kept only if someone still uses a Nextion.
3. **A standard CAT protocol.** E.g. Kenwood TS-480/TS-2000-style or Icom CI-V, which Hamlib and most logging/digital programs already speak: WSJT-X, loggers and SDR programs could then talk to the radio directly, and the app's rigctl server would matter less. The catch: standard CAT has no words for much of what the app does (the knob step, live calibration, the band table, EEPROM), so it would need vendor extensions — or the two side by side.
4. **Both:** standard CAT for frequency/mode/PTT/split/RIT (the part other programs need), plus a small extension set for the app's own features.
5. **A minimal read-only Nextion HMI, mirroring the status LCD and TFT** (Mark, 2027-01-01). For a Nextion wired in parallel with the USB-serial adapter (receive only). KD8CEC's HMI carries a lot of timers and logic; a new one wouldn't need them, because the firmware writes straight to named components (`pm.vc.val=14074000`, `pm.cr.val=1`, ...): a page `pm` with components named to match (`vc`, `cc`, `va`, `vb`, `ca`, `cb`, `cr`, `cs`, `ct`, ...) fills itself in. Left to do: the frequency's dots (a few lines of Nextion script on change or a short timer), the layout and fonts (both VFOs, RIT offset and SPLIT, the TX box, the step and TX OFF line), no touch handling. Costs: the Nextion Editor is Windows-only, fonts generated per screen size, a test on at least one real Nextion model. Tied to the Nextion protocol: decide it with options 1–4 — if the protocol is replaced, this goes with it (or needs the old reports kept for it).

### Questions to settle
- Does anyone still use a real Nextion with this firmware? If not, nothing holds option 1 in place.
- Should other programs talk to the radio directly (option 3/4), or always through the app?
- USB CDC on the Pico and the R4 makes the link faster and removes the USB-serial adapter: does that change the choice?

---

## 3. The radio itself: does the hybrid have legs?

### Today
An SDR dongle (Airspy HF+, RTL-SDR, RSP) receives, with the SDR program as the receiver; the uBITX's analog chain transmits; the app keeps the two together (frequency, mode, RIT, split, calibration, band lock). It works, and it gives an existing uBITX a much better receiver. But from the RC3 notes (Mark): "what is really preventing people from using this: too many cables and complexity" — two radios, two programs, a T/R switch to protect the dongle, several USB cables, a sound card.

### Questions
- **Who is it for?** Existing uBITX owners who want a better receiver and a desktop UI — a real but finite group. Is the aim to serve them well, or to build something more general?
- **What does the hybrid cost them?** Cables, the T/R switch, two programs, calibration of two oscillators, drift between them.
- **What would a single-box SDR transceiver give up?** The uBITX's existing hardware, and its owners' investment in it.

### Directions to weigh
1. **Polish the hybrid.** The single-USB plan (`hardware/FT8_SINGLE_USB_PLAN.md`), the new Raduino and antenna switch boards, the app as it is. Lowest risk; serves today's users.
2. **A generic radio project:** a control layer (firmware API, protocol, app) not tied to the uBITX, able to drive
   - the hybrid (SDR receive, analog transmit), and
   - full SDR transceivers (SDR receive and transmit), and
   - possibly FPGA-based hardware where it fits.
   The app's SDR abstraction (Brown/SDRoxide, SDRangel, Gqrx, SDR++) is already half of this.
3. **SDR transmit on the uBITX-class hardware:** a quadrature exciter (Si5351 plus a codec, or an SDR's TX path) feeding the uBITX's PA and filters — one box, one program, the SDR doing both directions.
4. **Build on an existing open SDR transceiver** (e.g. the FPGA-based Hermes-Lite 2, or the small Si5351-based class such as the (tr)uSDX) and bring the app's strengths — the desktop UI, calibration, band lock, digital-mode glue — to it, rather than designing new radio hardware.

### What would help decide
- A short list of what users actually struggle with today (cables, setup, calibration, audio routing).
- What an SDR-transmit path would need on the new boards, so the board designs now in progress don't close the door on it (e.g. room or a connector for a codec/exciter).
- Whether the restructured firmware API (section 1, stage 2) is designed as "a radio" rather than "a uBITX", so any of these directions can use it.

---

## Next steps
- [ ] Settle the RC3 triage first (2027-01-02).
- [ ] Decide section 2 (keep/tidy Nextion, new protocol, CAT, or both) before stage 3.
- [ ] Decide the direction in section 3 enough to check the board designs against it.
- [ ] Start stage 1 (host tests, CI) on a new branch off `version2.0`.
