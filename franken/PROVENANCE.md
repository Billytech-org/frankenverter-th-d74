# Provenance of franken/

Copied unchanged on 2026-12-08 from the author's earlier IC-705 project (`usb-debug-monitor/apps/common`, not published) at commit bf30d94 (last change to
these files: 0eb0938, 2026-12-07). The same owner wrote all of them (LicenseRef-BICAT-Proprietary). When they change
upstream, copy them again. Keep local edits out of this directory.

| Files | What |
|---|---|
| dv_fsk.h, dv_taps.h | 4FSK front end, RRC filters, sync correlation |
| dv_pocsag.h | POCSAG frame layer (**written here, 2026-12-14; not from upstream**) |
| dv_fec.h, dv_dmr.h, dv_p25.h, dv_nxdn.h, dv_ysf.h, dv_m17.h | frame layers |
| dv_rx.h, dv_tx.h, dv_vocoder.h | five receivers with D-STAR detection, transmit framing and modulator, vocoder interface |
| vox_fec.h, vox_mbe.h, vox_imbe*.h, vox_ambe2*.h | clean-room IMBE / AMBE+2 coders (the AMBE+2 half implements US 8,359,197, in force until 2028-05-20: see README, *Patents*) |
| own_c2dsp.h, own_c2dec.h, own_c2enc.h, mdsp.h | our own Codec 2 (3200 / 1300) |

## Local changes (to send upstream)

* 2026-12-08 `dv_fsk.h` `dv_sync_corr`: a whole-sample fast path. The hunt correlates at whole-sample times, where
  the linear interpolation returns `ring[i]` exactly, so the double-precision interpolation is skipped. The sums are
  the same, and the self-test output and every modulation file are byte-identical. Listening costs about 30 % less
  on the host. On the C674x it avoids double-precision arithmetic in the hottest loop.
* 2026-12-08 `dv_fsk.h` `dv_sync_corr`: plain strided loads when the window does not wrap (no mask per tap), and
  `dv_div()`. On the C674x, `dv_div` is the reciprocal estimate with two Newton steps, because float division there
  is a library call, 23 % of all cycles in the first profile. Elsewhere it is `a / b`, so host output is
  byte-identical.
* 2026-12-08 `dv_fsk.h` `dv_sync_rho2()`: the hunt needs only rho2, so it skips the q / gain / DC divisions.
  `dv_sync_errs` and `dv_rx.h` `dv__levels_refine` use `dv_div`.
* 2026-12-08 `vox_mbe.h` `vm_div()` and `mdsp.h` `md_div()`, the same idea for the vocoders. They are used in the inner
  loops of `vmbe_synth` and `vmbe_unvoiced`, the IMBE / AMBE+2 encoders' analysis and DCTs, the decoders'
  prediction, `md_atan2` and the Codec 2 synthesis window. Host output is byte-identical.
* 2026-12-08 `vox_mbe.h` `vm_fft`, `own_c2dsp.h` `oc_fft`: each stage's twiddles come from a table, cached per
  (size, direction) for n <= 512. The tables hold the values the plain loops computed (the same recurrence and the
  same `oc__s`), so results are bit-identical. The butterfly loop has no loop-carried twiddle update and uses
  `restrict` pointers, so the C674x compiler can software-pipeline it. `oc_fft` now runs blocks outside and
  butterflies inside; within a stage the butterflies are independent, so the order does not change the results.
* 2026-12-08 `dv_rx.h` exclusive mode (`r->exclusive`, off by default; FrankenVerter turns it on). While one receiver
  is locked in a call, the other four are parked (`dv__park`: call ended, capture and lock dropped). When the call
  ends they hunt afresh from the newest samples. The owner is re-chosen every 32 samples (1.3 ms). One channel carries one
  transmission at a time. A call in another mode that starts during a call is heard only once the first receiver
  loses lock. The self-test output is byte-identical.
* 2026-12-08 `vox_imbe_enc.h`: the analysis window and its oversampled spectrum (`win`, `wsp`) are now shared static
  tables, built on first use (`venc_tables`). The encoder holds pointers to them. Every encoder reset used to
  rebuild them, about 0.5 M cosines (~8 M C674x cycles, ~30 ms) at each transmit start. Each encoder state is also
  9 KB smaller. Values are identical.
* 2026-12-14 `dv_pocsag.h` (new), `dv_fsk.h` `dv_sync_init_bin` / `dv_sync_errs_bin` and `struct dv_sync.p[32]`,
  `dv_rx.h` receiver slot 5: a POCSAG pager receiver, 2-FSK NRZ at 1200 bit/s off the existing 2400 Bd ring at
  20 samples a symbol. Off by default (`enabled = 31`). `docs/POCSAG.md`.
* 2026-12-14 `dv_rx.h` `dv__fsk_bits` / `dv__gate`: **bug fix.** R4's hard-bit registers read `r24[n]`, a slot
  the filter writes twenty samples later, so `reg24` held values from one whole ring ago and the NXDN hunt gate
  was comparing against noise. Now `r24[n - DV_R24_LAG]`, and `dv__gate` is passed the newest sample available in
  that mode's ring. DMR (`reg48`) is unaffected and `air_rx.sh` reports identical numbers. `docs/LESSONS.md`.
* 2026-12-14 `dv_rx.h` `dv__mode_sample`: `nosync` hoisted above the flywheel's window so the correlations it
  discards are not computed. Identical results (the branch that consumes them was already gated on `!nosync`).
