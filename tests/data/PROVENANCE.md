# tests/data: where every fixture came from

| File | What | Source and licence |
|---|---|---|
| `speech_joe_radio.wav` | 11.9 s of 8 kHz speech ("CQ CQ CQ, this is November Zero Charlie Alfa Lima Lima ...") that every loopback selftest encodes | **Synthetic.** Generated with the Piper TTS voice `en_US-joe-medium`, whose model card gives its training data as CC0. No real person or call sign. Same terms as this repository. |
| `pocsag_1200_commons.pcm` | 2.49 s of a real off-air POCSAG 1200 bps transmission, 48 kHz s16le | "POCSAG sample - 1200 bps", Wikimedia Commons, **public domain** (<https://commons.wikimedia.org/wiki/File:POCSAG_sample_-_1200_bps.flac>, sha256 of the original FLAC `4f9c0a644aec9ded6f6843b9b18030007ef1412deefc73c8ecc21152a45618f0`), resampled from 22,050 Hz to 48 kHz. |
| `cs_fixture.csv`, `cid_fixture.csv`, `nxdn_fixture.csv` | caller-ID test databases in RadioID's `user.csv` / `nxdn.csv` column layout | **Synthetic.** Every call sign is an invented `N0...` one; every name and town is made up. Not RadioID data. |
| `qso_stock_line.tsv` | one line of the radio's own microSD QSO log format | Written by the stock firmware running in the TH-D74 emulator (2026-12-16), call sign field `N0CALL`, no position. |

## Not distributed

These fixtures exist in the original development tree but are **not** part of this repository. The tests that
need them skip with a message saying so.

| File | Why it is not here | Used by |
|---|---|---|
| `air_ysf_ft2d.pcm`, `air_ysf_mmdvm.pcm`, `air_dmr_mmdvm.pcm` | off-air recordings of a licensed operator's own transmissions; they decode to his call sign | `tests/air_rx.sh` (skips) |
| `wx_cmd_conn_*.bin`, `wx_reply_conn_*.bin`, `WIRESX_FIXTURES.md` | Wires-X traffic captured on a private hotspot; carries a real call sign | nothing in `make test` |

To run the off-air checks, put your own 48 kHz s16le discriminator recordings in under the same names. The expected
frame counts in `tests/air_rx.sh` are those of the original captures, so expect to adjust them.

No RadioID.net export, and nothing generated from one, is or may be committed here (`tests/test_fvcid.py` checks
that no `user.csv` or `.cid` file is tracked).
