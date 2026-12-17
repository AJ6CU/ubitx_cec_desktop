# FT8 and digital modes: the single-USB-cable plan (updated 2026-12-14)

Mark's chosen direction, after weighing Wi-Fi and tone-synthesis options. All the firmware work goes into a **KD8CEC 2.0 on Mark's GitHub**. Not started yet; for review.

## Inside the uBITX
- **Adafruit CH334F 4-port USB hub breakout**, one USB cable to the computer.
  - Port 1: USB-to-TTL adapter on the Nextion harness (the app's radio link, Nextion protocol, 57600 baud).
  - Port 2: RTL-SDR (receiver / panadapter), plugged into a USB-A breakout board (see **Internal USB wiring**).
  - Port 3: USB sound card (see **Sound card** below): its output to the uBITX mic input, its input from the uBITX headphone/audio line on the analog header (monitoring and fallback; receive normally comes from the SDR). Inside one chassis the sound card shares the radio's ground, so an isolation transformer is less likely to be needed; keep audio leads short and bypass RF on the mic input.
  - Port 4 (spare): the Raduino's own USB (Nano, or Pico 2 W on the new board), for firmware updates without opening the radio.

### Usable right away
- The hub needs no firmware or app changes: the USB-TTL adapter and the RTL-SDR behind it work at once with uBITX CEC Desktop RC2 (re-pick the adapter's port in Setup if its name changes behind the hub). The sound card works at once for audio.
- Waiting on KD8CEC 2.0 and the app: PTT for digital modes (command 22 and the rigctld server). Until the internal antenna switch is built, keep the external MFJ switch, with the RTL-SDR's coax run outside to it.
- First check after moving the RTL-SDR inside: noise (new birdies or a higher floor on the waterfall). Remedies: a ferrite on its USB lead, distance from the Raduino and Si5351, the clean 5 V supply.

### Powering the hub from the radio (checked against Adafruit's Eagle schematic, 4-port board)
- Power nets on the board:
  - **USB-C VBUS** → the "5.0V" net → CH334F V5 pin (the hub chip) and C2.
  - **PTC2**, a 5 V / 2 A polyfuse, joins "5.0V" to the **VBUS** net.
  - **VBUS** net → pin 1 of all four downstream ports (JP1–JP4) **and pin 1 of the USBHOST header (JP5)**, plus C3–C6.
- **Feed the radio's 5 V into JP5 pin 1.** It powers the four ports directly and the hub chip back through the polyfuse (tens of mA; a polyfuse doesn't mind reverse current).
- **JP5 wiring:**

  | JP5 pin | Connect to |
  |---|---|
  | 1 (5V, VBUS net) | the radio's 5 V supply, through a ~1 A fuse |
  | 2 (D+) | the laptop cable's D+ |
  | 3 (D−) | the laptop cable's D− |
  | 4 (GND) | the laptop cable's GND and the radio's ground |

  The laptop cable's own VBUS wire is **not connected**.
- **Don't use the board's USB-C port** in this setup: its VBUS is on the hub chip's side of the polyfuse, so a laptop cable there would tie the laptop's 5 V to the radio's.
- **Fuse the 5 V supply yourself** (~1 A): fed at JP5 the downstream ports bypass the board's polyfuse, and the breakout has no per-port switching or current limit (PWREN# not brought out).
- **Back-panel jack:** a panel-mount **USB-B** jack wired to JP5 pins 2–4 (VBUS pin unconnected) is simplest and rugged. A USB-C panel jack also works but needs 5.1 kΩ from CC1 and CC2 to ground, or the laptop won't enable it.
- Downstream ports JP1–JP4: 1 = 5V, 2 = D+, 3 = D−, 4 = GND.
- Budget: RTL-SDR V4 250–270 mA, sound card ~100 mA (the Sabrent asks for 100 mA), USB-TTL ~20 mA, hub chip tens of mA: about 0.5 A; the RTL bias tee adds up to 180 mA. A clean 5 V at ~1 A covers it.
- 5 V supply: linear 7805 is quietest (about 3 W to dissipate, heatsink) or a well-filtered buck.
- Bandwidth is fine: the RTL-SDR is high-speed; the sound card and USB-TTL are low-rate full-speed devices.

### Internal USB wiring
- **Hub pad order is 5 V, D+, D−, GND** (pins 1–4), which is *not* the usual USB order (VBUS, D−, D+, GND). Wire everything **by name, not by position**. Swapped D+/D− doesn't damage anything; the device just doesn't enumerate.
- **Cable ordered:** USB 2.0 pigtail cable, UL2725, 24 AWG × 2 (power) + 28 AWG × 2 (data), foil + braid, colors red 5 V / black GND / white D− / green D+. On arrival, strip a few cm and check that white and green are **twisted together** (needed for the RTL-SDR's 480 Mbit/s data and the panel-jack → JP5 run).
- Mark's 22 AWG 4C UL2464 shielded cable (foil + drain + braid, conductors not paired): good for the 5 V feed to JP5 pin 1, and fine for the full-speed sound card and USB-TTL runs; not for high-speed data.
- **RTL-SDR on a USB-A breakout board** (2.54 mm, pins VBUS / D− / D+ / GND): the dongle plugs straight in, so the high-speed path is as short as possible. Its pin order doesn't match the hub's, so it can't be soldered pin-to-pin: mount it beside the hub and wire it with four 1–2 cm wires, crossing D+ and D− (hub 1→VBUS, 2→D+, 3→D−, 4→GND). Fix the breakout to the chassis or a standoff (the dongle is a lever on the solder joints), strap the dongle down, give its coax slack, and keep it away from the Raduino, the Si5351 and its crystal (heat and noise); a short USB-A extension lets the dongle sit wherever is best. The same breakout can take the sound card uncracked.
- **JST connectors** on the hub runs are fine, and keyed: XH (2.50 mm) on 2.54 mm pads, PH on 2.0 mm pads; both well above the ~0.5 A. Same pin order on every connector, pin 1 marked. On high-speed runs keep D+/D− twisted to within 1 cm of the connector. Shield/drain need no pin (ground at the hub end only). Tie cables down near the connectors (friction lock only). Pre-crimped pigtails avoid needing a crimp tool.
- Shield and drain to ground at the hub end only. After wiring, confirm the RTL-SDR enumerates at 480 Mb/s (`lsusb -t`, or System Information → USB on the Mac). If it doesn't enumerate at all, D+ and D− are almost certainly swapped.

## Sound card
- **Any USB class-compliant card works** (no drivers on Mac, Windows, Linux, Pi). Prefer a **C-Media CM108 / CM119** chip: the one most ham digital-mode interfaces use, well-known on every OS.
- **Candidates:**
  - **Sabrent AU-MMSA** (USB-A): **Mark's unit arrived 2026-12-14 and passed on Linux.** Reports `0d8c:0014` (C-Media; the usual ID for the AU-MMSA, listed by `lsusb` as "Audio Adapter (Unitek Y-247A)", likely a CM119), ALSA card name `Device`, 48 kHz playback and capture, stereo output (left and right separate), mono mic, mic meter and record/playback OK (playback soft until the levels are raised; not a problem in the radio). Didn't show on the Mac through a hub; to retry plugged straight into the Mac. Keep the case closed until the internal build. Get the USB-A version, not USB-C: it's wired straight to a hub port anyway, and a newer USB-C design is where a chip substitution is likelier.
  - **Syba SD-AUD20101** (C-Media CM119), the one the AllStarLink community commonly uses; the case has to be cracked open, which suits mounting inside the radio. **Arriving Wednesday 2026-12-16**: same tests, then compare noise (record with the mic jack empty), board size and the hidraw (GPIO) interface. Amazon: https://www.amazon.com/Syba-external-Adapter-Windows-C-Media/dp/B001MSS6CS
  - Purpose-built: Masters Communications' RA-series radio adapter boards (Kevin Custer, W3KKC), all shipped with a genuine C-Media CM119A and a 12 MHz crystal, with trim pots on most models; made to be installed inside a radio or project box, powered from USB, ordered by PayPal from each model's page; more expensive. Audio and PTT come out on a DB9F on most RA models (Mini-DIN-6 on the RA-37M and the DRA series); some (e.g., RA-30) also have solder lands and headers, which suit wiring straight to the analog header. All RA models: https://masterscommunications.com/products/radio-adapter/ra-index.html (why they differ from a stock adapter: https://www.masterscommunications.com/products/radio-adapter/ra-description.html). They also sell a DRA series aimed at digital modes. Plan: start with the cheap cards, then look here.
- **Check the chip when it arrives**, before soldering it in: a C-Media chip reports USB vendor ID **0d8c** (`lsusb` on Linux, System Information → USB on the Mac). Cheap adapters can change chips between production runs under the same listing. On Apple-silicon Macs, a new USB device may need "Allow accessory to connect".
- **Test procedure (Linux)**, card name from `cat /proc/asound/cards` (e.g. `Device`):
  1. `cat /proc/asound/Device/stream0`: 48000 under Playback and Capture.
  2. `alsamixer -c Device` (F5 shows all): Speaker ~50 % unmuted, Mic capture on ~50–75 %, Mic playback muted, Auto Gain Control off; `sudo alsactl store`.
  3. Output: `speaker-test -D plughw:Device -c 2 -r 48000 -t sine -f 1000 -s 1` (then `-s 2`): one ear each.
  4. Mic meter: `arecord -D plughw:Device -f S16_LE -r 48000 -c 1 -vv /dev/null`.
  5. Record and play back: `arecord -D plughw:Device -f S16_LE -r 48000 -c 1 -d 5 test.wav`, then `aplay -D plughw:Device test.wav`.
  6. Optional loopback (green → pink through an attenuator, Speaker ~10 %), and `sudo dmesg | grep -i hidraw` for the GPIO interface.
- **Opening the case:** wait for the internal build (test the whole chain from outside first; a sealed card stays returnable and a spare). Then: smaller, soldered USB and audio, fewer plugs to work loose, less RF pickup. Pry the snap-together case with a spudger; note which pads the jacks use before desoldering (green: tip L, ring R; pink: tip mic + bias); leave the jacks on if there's room.
- **Wiring:**
  - Card output → uBITX mic input: a divider of about 10 kΩ over 100 Ω (roughly 40 dB down) and a DC-blocking capacitor (the mic input carries electret bias). Set the final level with the computer's volume, for clean output without ALC.
  - uBITX audio → card mic input: a DC-blocking capacitor (the card's mic input supplies a few volts of "plug-in power"), and reduce the level if the uBITX line is above mic level.
  - About 1 nF to ground at the mic input against RF; short leads.
- **Bonus:** CM108/CM119 GPIO pins can key PTT (as Digirig and the AIOC do), and Hamlib can drive a CM108's GPIO. A possible stopgap PTT before KD8CEC 2.0 (one transistor from GPIO3 to the PTT line), but Hamlib's CM108 PTT is mainly Linux and Brown's support is unknown: for testing, not the plan.

## Antenna switch (protecting the SDR on transmit)
- **V3, V4, V5:** the antenna jack reaches the board by a wire, so the switch can be inserted on that lead, all inside the case.
- **V6:** probably a board-mounted BNC (to confirm on Mark's V6). Options:
  1. Cut the trace from the BNC center pad to the LPF / T/R relay and wire the switch in (neat, permanent board mod; check the V6 schematic first).
  2. A second antenna BNC drilled in the rear panel feeding the switch, with a short BNC–BNC jumper back to the board's original jack (no board mod, reversible).
  3. An IF tap instead (the SDR listens to the uBITX's IF; needs high-isolation, terminating switching and different frequency mapping in the app). A separate project.
- **Decision (for review): a DPDT signal relay, 12 V coil, uBITX's relay family**, rather than PIN diodes:
  - Pole 1: antenna → SDR with the relay off (receive), → uBITX with the relay on (transmit).
  - Pole 2: grounds the SDR input during transmit, so the relay's own leakage goes to ground.
  - Coil: from the Raduino's T/R line through one transistor, with a diode across the coil.
  - With the relay off (and with the radio unpowered) the SDR listens; the SDR gets the full signal (no split).
  - Switching time (3–10 ms) is not a problem: the uBITX already switches T/R with relays and KD8CEC sequences them before RF; the new relay follows the same line. Wear: FT8 switches ~4 times a minute, a few hundred thousand operations a year, well within a signal relay's life.
- PIN-diode alternatives considered (all workable, set aside for the relay's simplicity):
  - **Option 1, SDR branch only:** the uBITX stays wired to the antenna; a series 1N4007 (on in RX) and a shunt 1N4007 to ground (on in TX) feed the SDR, with a back-to-back 1N4148 limiter. No diode carries transmit power. Both receivers share the signal on receive: each about 3.5 dB down (3 dB split + ~0.5 dB mismatch, two 50 Ω inputs in parallel), about half an S-unit, usually inaudible below 20 MHz where band noise dominates. A ~100 Ω resistor in series with the series diode protects against a fast-switching 1N4007 batch conducting on the ~32 V RF peaks (the SDR then gets ~9 dB less, the uBITX nearly all the signal).
  - **Option 3 with diodes:** a diode in the transmit path carries ~0.45 A RF at 10 W; needs 50–100 mA bias (two 1N4007 in parallel at ~50 mA each, ~110 Ω / 2 W from 12 V) and testing at full power on 80 m.
  - 1N4007 behaves as a PIN diode at HF (thick intrinsic layer), but it varies by manufacturer: buy one maker and batch, and test. Through-hole purpose-made PIN diodes (MPN3700, TO-92) are scarce. A 1N4007 costs roughly 5–20 cents each in small quantities.
  - A splitter (transformer) would give both receivers a matched 50 Ω if the uBITX's own receiver must stay usable alongside the SDR.

## PTT
- **Extend KD8CEC with a Nextion-protocol PTT command: 22** (free; the line uses 1–21, 31–32, 74–79, 85, 95).
  - 1 → `startTx(TX_SSB, 1)` unless already in TX or TX is inhibited (TX STOP, `isTxType & 0x01`); 0 → `stopTx()`.
  - `checkPTT()` must skip while a software PTT is active, or it unkeys at once (PTT pin high).
  - Watchdog: unkey by itself after about 15–20 s (FT8 transmits 12.6 s), and on loss of the link.
  - The rig already reports TX/RX state on the Nextion line, so the app can confirm the key-down.
  - The Nextion feature set builds at about 88 % of the Nano's flash; this adds roughly 100–150 bytes. Same command on the Pico Raduino firmware.
  - The T/R line (and the antenna-switch relay on it) must switch before the Si5351 starts and release after RF stops.
- Existing commands checked against KD8CEC 1.2 source: TX STOP (7) toggles transmit inhibit; SWTRIG (21) only starts WSPR. CAT (FT-817) has PTT but on the Nano's USB serial, not the Nextion line; not used.

## Software
- **uBITX CEC Desktop as a rigctld server** (frequency, mode, PTT, plus the Hamlib client handshake), translating to Tune Requests and the new PTT command. Any digital-mode program connects as "Hamlib NET rigctl": WSJT-X, JS8Call, fldigi.
- **SDRoxide Brown** can do it without WSJT-X: its own FT8/FT4 transmit through a sound card, a "CAT family: Hamlib rigctld (network)" rig (PTT by CAT, since DTR/RTS don't work over a socket), and pairing the RTL-SDR as the transceiver's panadapter ("one radio can receive for another", manual §6.2.15). Untested; first check that Brown accepts that pairing with an RTL-SDR.
- Avoid a feedback loop between the app polling Brown and Brown driving the app (an FT8 mode where Brown leads).

## Notes
- Duty cycle: FT8 is 50 % key-down; run reduced power for the IRF510s.
- Frequency: the Si5351 crystal is fine for FT8 if kept away from heat (drift within a 12.6 s over is what matters; absolute error just moves you in the passband); the RTL-SDR V4's 1 ppm TCXO is the station's reference for calibration (a possible "calibrate against the SDR" feature). A 25 MHz TCXO on the new Raduino is cheap insurance.
- Receiver choice (for the panadapter): the RTL-SDR V4 (about 2 MHz view, 8-bit, cheap enough to dedicate to the radio) is fine for FT8 and casual use; an Airspy HF+ Discovery (about 660 kHz view, much better strong-signal handling) or the RSPdx (up to ~10 MHz view, three antenna inputs, needs the SDRplay API) are the external alternatives Mark has. Compare on 40 m in the evening.
- Alternatives considered and set aside for the simpler hub design:
  - Wi-Fi from a Pico 2 W: control (Nextion protocol over TCP, pySerial `socket://`) is easy; RTL-SDR I/Q (~20–40 Mbit/s) is too fast for its Wi-Fi and its full-speed USB, so a Pi Zero 2 W with rtl_tcp would be needed (Brown supports "RTL-SDR over rtl_tcp").
  - QDX-style tone measurement: the app measures the frequency of the program's TX audio and the Pico sets the Si5351 to carrier + tone (timestamped, ~100 ms buffer for Wi-Fi jitter). Mode-agnostic for one-tone modes (FT8/FT4/FT2, WSPR, FST4, Q65, JT65/JT9, JS8, Olivia, MFSK, RTTY, CW, SSTV); not for PSK, voice, FreeDV, OFDM. KD8CEC's WSPR already keys this way (`TXSubFreq`).
