#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# All-mode loopback through the engine: both vocoder back ends clean, mbelib-neo with noise (RMS 400 on the 48 kHz
# discriminator, about the level where DMR's raw voice bits start to need the vocoder FEC). Exit status 0 = all PASS.
cd "$(dirname "$0")/.." || exit 1
S=tests/data/speech_joe_radio.wav
st=0
for v in neo own; do
  echo "== vocoder $v, no noise"; ./build/fv_host -v $v selftest $S | grep -E "^[A-Z0-9]+:|sent|answers|C heard|PASS|FAIL" || st=1
  ./build/fv_host -v $v selftest $S >/dev/null || st=1
done
echo "== vocoder neo, task mode (work_inline = 0, fv_work once per 20 ms, at most 2 decodes per call)"
FV_TASK=1 ./build/fv_host -v neo selftest $S | grep -E "PASS|FAIL" | tr '\n' ' '; echo
FV_TASK=1 ./build/fv_host -v neo selftest $S >/dev/null || st=1
echo "== vocoder neo, noise RMS 400"; ./build/fv_host -v neo selftest $S "" 400 | grep -E "^[A-Z0-9]+:|sent|PASS|FAIL"
./build/fv_host -v neo selftest $S "" 400 >/dev/null || st=1
[ $st = 0 ] && echo "ALL PASSED" || echo "SOMETHING FAILED"
exit $st
