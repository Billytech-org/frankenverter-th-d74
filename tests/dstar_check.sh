#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# dstar_check.sh: compare src/fv_dstar.h with an independent D-STAR generator, bit for bit and sample by sample.
# The reference is the TH-D74 emulator's emu/dstar_gen.py (GPL; run as a separate program, nothing copied):
# DSTAR_GEN=/path/to/emu/dstar_gen.py (default: ../TH-D74/emu/dstar_gen.py next to this repo).
set -e
cd "$(dirname "$0")/.."
G=${DSTAR_GEN:-../TH-D74/emu/dstar_gen.py}
T=${TMPDIR:-/tmp}/dstar_check.$$; mkdir -p $T; trap 'rm -rf $T' EXIT
cc -O2 -Wall -o $T/dstar_bits tests/dstar_bits.c -lm
fail=0
# The reference cycles a message freely; fv_dstar.h starts it over in every superframe. They agree without a message
# and, with one, within the first superframe's message (frames 0-8).
for args in "N0CALL||63" "3112345|DMR 3112345>TG91|9" "JA1ABC|M17 JA1ABC>ALL|5"; do
  my=${args%%|*}; rest=${args#*|}; msg=${rest%|*}; nf=${rest##*|}
  $T/dstar_bits "$my" "$msg" $nf $T/c.txt $T/c.f32
  python3 - "$G" "$my" "$msg" $nf $T/c.txt $T/c.f32 <<'PY' || fail=1
import sys, importlib.util, numpy as np
g, my, msg, nf, bits_f, wave_f = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], sys.argv[6]
spec = importlib.util.spec_from_file_location("dstar_gen", g); d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
ref = d.transmission(nf, my.ljust(8)[:8], message=msg or None)
ours = [int(c) for c in open(bits_f).read().strip()]
ok_bits = ours == ref
w = np.fromfile(wave_f, "<f4"); rw = -d.gmsk(ref)
lag = 12                               # reference: centred ('same') filter; ours: causal, (taps - 1) / 2 later
n = len(rw); seg = w[lag:lag + n]
err = float(np.max(np.abs(seg - rw))) if len(seg) == n else float("inf")
print(f"{my:8} {nf:3} frames: bits {'identical' if ok_bits else 'DIFFER'} ({len(ours)} / {len(ref)}), "
      f"waveform max error {err:.2e}")
sys.exit(0 if ok_bits and err < 1e-4 else 1)
PY
done
[ $fail = 0 ] && echo "D-STAR CHECK PASSED" || { echo "D-STAR CHECK FAILED"; exit 1; }
