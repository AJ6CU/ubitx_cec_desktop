# SDRplay RSPdx tests (2026-11-29/30)

**Setup:** RSPdx R2 on the Mac Mini, SDRplay API 3.15.1 (installed fresh; links in /usr/local/lib to /Library/SDRplayAPI/3.15.1). Brown and SDRoxide 1.7.4 both find it.

## Span (works)
| Rate | Span (app) | Brown's widest view |
|---|---|---|
| 2 MS/s | 2 MHz | 1.536 MHz (1.351 with CTR on) |
| 4 MS/s | 4 MHz | 1.536 MHz |
| 6 MS/s | 6 MHz | 6 MHz |
| 10 MS/s | 10 MHz | 8 MHz |

6 MS/s is the sweet spot. Small tuning steps keep the waterfall; jumps of ~0.1 MHz or more make Brown refill it (Brown's behaviour, not the app's).

App changes pushed to main (7873647): span label fit, "62.5 kHz" log line, span list re-read on a rate change, label at 3 significant figures, level-settle (1.5 s read-back wait for RF gain, volume, squelch).

## RF gain
- On an RSP, rigctl's RF level is the LNA state (Brown and SDRoxide alike); Brown shows it live as the Gain slider in the RX chip (minus the state). Settings → Radio's LNA state is only the saved starting value. With the RSP's AGC on, the AGC compensates, so RF gain changes little; with it off, Brown's audio AGC still keeps the speaker level steady, so the change shows on the S-meter and noise floor more than in the audio.
- Brown's S-meter rises as RF gain goes down on an empty channel: it refers the level to the antenna, so the receiver's own noise reads higher as the LNA gain drops. A strong carrier reads the same.
- **Brown bug, fixed in PR madmedicnl/sdroxide-brown#767** (opened 2026-11-30, merged 2026-12-01): `l RF` didn't follow an `L RF` on an RSP (the SDRplay control thread programs the LNA after `set_gain_element` returns; the engine read the gains straight away and never again). The PR ports only upstream's `IqSource::rx_gains_moved` / `Engine::poll_source_gains` hook (from upstream's automatic LNA, dividebysandwich/sdroxide 6cef0c40, KC2RGW) and says so. Tested: `L RF 0.20` from 0.722222 reads back 0.222222, the audio drops; the app's RF gain moves the Gain slider and stays; converter test 19 passed; cargo check no warnings. Commit without the Claude-Session line (Mark's choice).
- Not in #767 (one thing per PR): after Apply / reconnect Brown restores the LNA it remembered at SetGain time, read before the device took the new state. A possible follow-up.
- **App (2026-11-30, done):** RF steps over rigctl learned from the SDR's raw levels (k/N), with a guard so a coarser count that also fits (9ths for 18ths, 13ths for 26ths) isn't taken until a request is seen rounded too far for twice as many steps. Tested on the Airspy Mini in Brown (21 steps) and the RSPdx in Brown on 20 m (26 steps: 0.153846 = 4/26 is Gain -22; then -23, -24, one state a click). The first click or two of a session may take two clicks a step while the count is learned.

## SDRangel (2026-11-30, done)
- **Mac:** SDRangel's SDRplay plugin (`libinputsdrplayv3.dylib`) looks for `@rpath/libsdrplay_api.so.3`, and its only rpath is `@executable_path/../Frameworks`, so the RSP wasn't listed. Fix: `sudo ln -s /usr/local/lib/libsdrplay_api.so.3 /Applications/SDRangel.app/Contents/Frameworks/libsdrplay_api.so.3`; redo after each SDRangel update. In the manual.
- **Frequency, span, mode and filter:** work.
- **RF gain = LNA.** REST: `lnaIndex` is the state (read and write); `lnaGain` is write-only (dB → SDRangel picks the state for the model and band; reads 0). **Never write `lnaIndex` out of range:** state 25 on 40 m left the RF list blank, the RSP deaf, and SDRangel hung on Stop (force-quit, replug, set RF by hand). The app sets `lnaGain` in dB and reads `lnaIndex`, shown as dB from the model's table for the band. Tested: knob 3 dB a click, 6 dB across -18 → -24 on 20 m, SDRangel's RF list matches at every step, never out of range.
- **Per model (2026-12-01):** SDRangel's `/deviceset/N/device/report` names the model (`sdrPlayV3Report.deviceType`: RSP1, RSP1A, RSP1B, RSP2, RSPduo, RSPdx, RSPdx-R2). The app asks once at connect and uses that model's table (copied from SDRangel's `sdrplayv3input.cpp`; RSPdx-R2 → RSPdx; unknown → RSPdx with a warning). Tested: **RSP1A** on 40 and 20 m, 7 states 0/-6/-12/-18/-37/-42/-61, matching SDRangel both ways; **RSPdx R2** again after the change (40 m: no -18; 20 m: -18 present). RSP1B not available to test.
- **SDR set up after the program started** (SDRangel came up without the RSP1A): RF gain stays "not available" until Connect is pressed on Setup — the app learns what the program offers at connect. In the help's "When things go wrong". Possible later fix: notice SDRangel's device changing and look again.
- **Volume:** the WDSP receiver's knob is -20..+20 dB (the app had used SSBDemod's -10..+40, so its 0 was audible); now per channel, and the bottom sends 0 (silent). Volume (all SDRs) throttled: sent at once, then every 150 ms while moving. Tested.

## Airspy Mini in SDRangel (2026-11-30, done)
- With a SpyVerter: Bias T on, transverter delta -120 MHz and the X button lit (without it SDRangel tunes the Mini to its 24 MHz floor and nothing is heard; +120 puts the dial at 144 MHz).
- Frequency both ways; RF gain = `lnaGain` 0..14 dB, one dB a click, both ways; `lnaAGC` on shows "LNA AGC ON" in the knob's value line (not a note beneath — that added a line to the panel).
