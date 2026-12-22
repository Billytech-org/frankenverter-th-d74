# mmdvm-rx

`mmdvmrx.py` is a Python transcription of the YSF receive path of the **MMDVM** modem firmware by Jonathan
Naylor, G4KLX — `YSFRX.cpp`, the constants of `YSFDefines.h`, and the `RRC_0_2_FILTER` taps that `IO.cpp` runs
over the discriminator samples before `CYSFRX` sees them.

It is here, rather than in `tools/`, because it is derived work under the GNU General Public License, version 2
or later, and is not ours to relicense. Upstream: <https://github.com/g4klx/MMDVM>.

## Why it exists

`dv_rx` auto-detects polarity, re-hunts the frame sync word every frame and slices in floating point; a modem
does none of those things. On 2026-12-13 an off-air burst decoded in our own receiver with zero FICH, DCH and
sequence errors while the owner's hotspot would not touch it. This replays a transmission through the modem's
own acquisition instead, whose terms are far harsher — two bit errors allowed in the sync word's forty on
initial acquisition (`MAX_SYNC_BIT_START_ERRS`), and a slicing threshold derived from those 20 symbols alone.

`tests/emu/b_dsp.py` calls it as the `tx_mmdvm` gate, so every build is checked against the receiver it has to
satisfy.

## Trusting it

It was validated against a capture holding three transmitters with known verdicts: the owner's FT2D and the
hotspot's own transmission, both of which the hotspot demonstrably decoded, acquire here and deliver 40 and 41
frames at exactly 100 ms — and only in the polarity the firmware's own convention predicts. A replay that
accepted everything would prove nothing.

    python3 third_party/mmdvm-rx/mmdvmrx.py build/emu/.../ch36_t3_vfo_reply_ysf.raw
    python3 third_party/mmdvm-rx/mmdvmrx.py --invert burst.s16     # an off-air capture, +3 arriving positive
