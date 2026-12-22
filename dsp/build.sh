#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Cross-build dsp/fv_bench for C674x (TI CGT) and run it on the TH-D74 emulator's C674x simulator.
#   dsp/build.sh [SECONDS]      needs build/st/*_air.pcm (fv_host selftest tests/data/speech_joe_radio.wav build/st)
set -e
cd "$(dirname "$0")/.."
CGT=${CGT:-/opt/ti/ti-cgt-c6000_8.5.0.LTS}
RUN=${C6XRUN:-${TH_D74:-../TH-D74}/emu/build/c6x/c6xrun}
B=build/dsp; mkdir -p $B
[ -f build/st/DMR_air.pcm ] || ./build/fv_host selftest tests/data/speech_joe_radio.wav build/st >/dev/null
python3 dsp/gen_data.py build/st ${1:-3} $B/bench_data.c
OPT="-mv6740 --abi=eabi --c99 --mem_model:data=far --preinclude=dsp/ti_compat.h -O3 --opt_for_speed=5 --fp_mode=relaxed -q --include_path=$CGT/include --diag_suppress=179,552,1311,238,191"
for f in dsp/fv_bench.c src/fv_voc_own.c $B/bench_data.c; do
  $CGT/bin/cl6x $OPT -fr=$B -fs=$B -c $f
done
# -c (ROM autoinit): entry _c_int00; without it the linker has no root and drops every section
$CGT/bin/cl6x -mv6740 --abi=eabi -q -z -c -i$CGT/lib -o $B/fv_bench.out -m $B/fv_bench.map dsp/lnk.cmd \
  $B/fv_bench.obj $B/fv_voc_own.obj $B/bench_data.obj -l rts6740_elf.lib
echo "sections (map, without the benchmark data):"; grep -A40 "MODULE SUMMARY" $B/fv_bench.map | grep -E "fv_bench|fv_voc_own|bench_data|Total"
timeout 7200 $RUN -n 2000000000000 -p $B/prof.txt $B/fv_bench.out
echo "profile (whole run):"; python3 dsp/prof.py $B/fv_bench.out $B/prof.txt 25
