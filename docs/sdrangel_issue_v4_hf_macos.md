# SDRangel issue: RTL-SDR Blog V4 receives no HF on macOS (8.1.0)

Status: drafted 2026-12-01, not yet filed (f4exb/sdrangel). Mark to check SDRangel's open issues for "V4" first, in case it's already reported.

---

**Title:** RTL-SDR Blog V4: no HF reception on macOS (8.1.0), VHF fine

**Setup:** SDRangel 8.1.0-3-g8da84e35f (Qt 6.11.3, 64-bit) on a Mac mini M4 (Apple silicon), macOS. RTL-SDR Blog V4 (R828D) over USB.

**What happens:** with the V4 as an RTL-SDR device, direct sampling (DS) off, 2.4 MS/s, manual gain:

- VHF works: broadcast FM around 88–108 MHz shows clearly on the spectrum.
- HF doesn't: on 20 m (14.074 MHz) the noise floor rises, even at 0 dB gain, and no signals appear (no FT8).

**Expected:** HF through the V4's built-in upconverter, as the RTL-SDR Blog driver switches it in below 28.8 MHz.

**The same dongle elsewhere:** on the same Mac, antenna and USB port, SDRoxide Brown receives FT8 on 14.074 with this V4, so the dongle and its upconverter work. My guess is that the macOS build's bundled librtlsdr doesn't include the RTL-SDR Blog V4 changes, or doesn't switch the upconverter in, but I haven't checked which library the build uses.

**Not tested:** Linux or Windows builds; an RTL-SDR Blog V4L in SDRangel.

73, Mark AJ6CU
