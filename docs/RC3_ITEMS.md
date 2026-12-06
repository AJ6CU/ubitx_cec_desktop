# uBITX CEC Desktop: items for RC3

Collected 2026-12-01 to 2026-12-05, from the RC2 tests and from recording and reviewing the videos.

## Already in main (patches 0025, 0026)
- **Linux help window:** the help opens in a new browser window and the app lowers itself (GNOME on Wayland kept Firefox behind). Still to check on Ubuntu.
- **Linux menu:** Categories `AudioVideo;Audio;HamRadio;`, so on Raspberry Pi OS the app sits beside Brown under Sound & Video.

## To do
1. **Linux Scale setting:** a Scale box on the Setup tab, Linux only, with `UBITX_SCALE` still overriding it. Ubuntu at 166 % with legacy-app scaling on reports Xft.dpi 192, so the window came out too big. With that setting off, it's right.
2. **DEC changes AGC and the filter:** turning DEC on narrows the filter to 250 Hz, turns AGC off and turns the CW peak filter on (`sdr_link._set_decoding`, by design since 2026-09-27). With AGC off, the audio clipped in every DEC recording.
   - SDRoxide and Brown decode from a tap before AGC and before the peak filter, so the set-up does nothing for them.
   - Fix: do the set-up only for SDRangel.
   - Document what DEC changes in the help's lamp section; today it isn't mentioned.
3. **The 700 Hz CW offset in two places:**
   - **Log QSO** logs VFO B's dial setting, 14.024700, while TX shows 14.024.000, the transmitted frequency.
   - **The small "vfo b" figure** shows the dial setting, 14.044.450, while the split TX showed 14.043.750.
   - Fix: show and log the transmitted frequency everywhere.
   - Log both sides in split: ADIF `FREQ` is the transmit frequency and `FREQ_RX` the receive frequency. Logging TX in `FREQ` is right; it should be the transmitted carrier, not the dial.
4. **Split on with a stale VFO B:** turning split on uses VFO B as it was. In one take TX showed 13.999.300, below the 20 m band edge. Warn, or refuse to transmit, when VFO B is out of band or on another band. Consider a simpler default for split.
5. **RIT label lags:** while turning the dial, "rit +N Hz" updates a beat after the frequency. At rest the two agree. Cosmetic: update both in the same step.
6. **Clicking a Brown skimmer label:** the filter changed from 250 to 500 Hz. Check whether this comes from Brown or the app, and whether the operator's width should be kept.
7. **Scan status says "signal S12":** while holding on 40 m FT8, the Channels tab read "scan holding -- signal S12". There is no S12: above S9 it should read "S9+18 dB", the same way the S-meter does.
8. **Band change doesn't remember where you were:** picking a band always goes to the band's lower edge (`_on_band` sends `BANDS[i][1]`, the start), and the mode resets to LSB/USB or CWL/CWU. Going 20 m → 40 m → 20 m loses your 20 m spot.
   - Fix: band memory in the app. Whenever the receive frequency is inside a band, remember that frequency and mode for the band (kept in the settings file, so it survives a restart). On a band pick, go to the remembered spot; with none yet, the band edge as now.
   - The firmware's own band step (`Change_Band`, TS_CMD_BAND) is defined in `ubitx_link.py` but nothing calls it, so the app doesn't use KD8CEC's band handling at all.
   - Add a line to the help's band-picker section.
9. **Help: a tuning tip, coarse and fine.** Add to the help's tuning section: leave the app's dial on the hundreds digit for the bigger moves, get close, then fine-tune with the radio's own knob, which always moves the tens digit (10 Hz a step, because connecting sets the radio's step to its finest). From Mark, while recording scene 3.
10. **CW: which frequency the big numbers show (to decide).** In CW without split, RX shows the dial (14.026.000) and TX shows 700 Hz away (14.025.300, "−700 Hz cw tone"), which looks odd since both are one signal. Most transceivers show one number in CW: the transmitted carrier, which is also the frequency of a station you've tuned to your sidetone pitch. Option: in CW, show the carrier frequency as the main figure on both sides, so they agree without split, and keep the dial setting as small print. Ties in with item 3. From Mark, reviewing the video.
11. **Help: link the videos.** In the help's introduction, show the videos the way the README does (patches 0032–0034): title-card thumbnails for the demo (https://youtu.be/i3SgWCp2lnM), Arranging Windows (https://youtu.be/q9wRnVbvEuo) and How it works (https://youtu.be/LO7_lAquv5Y), plus the playlist (https://www.youtube.com/playlist?list=PLIH5yDktRyKs). In the help, the links open in a new tab (`target="_blank"`), which GitHub's README can't do. Then rebuild the PDF.

## Not bugs, noted
- NB has no effect on steady CW carriers, which is correct. The spectrum shows the signal before the receiver's processing.
- On macOS, OBS screen capture stops at the screen saver. Use `caffeinate -d` while recording.
- GitHub strips `target="_blank"` from README links, so README links always open in the same tab.
