#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Check the DSP build's transmit path against the host's: dsp/tx_check.c, built with gcc and with cl6x -O3 (run on
# the TH-D74 emulator's c6xrun), sends the bench speech in all five modes; each output is decoded by fv_host and
# the decoded speech compared. Expect "decoded speech r 1.00000, max |diff| 0" for every mode.
#   dsp/tx_check.sh          (needs build/fv_host and build/dsp/bench_data.c from dsp/build.sh)
set -e
cd "$(dirname "$0")/.."
CGT=${CGT:-/opt/ti/ti-cgt-c6000_8.5.0.LTS}
RUN=${C6XRUN:-${TH_D74:-../TH-D74}/emu/build/c6x/c6xrun}
B=build/txcheck; mkdir -p $B
gcc -O2 -std=gnu11 -w -Ithird_party/mbelib-neo/include -Ibuild/mbe/include -o $B/tx_check_host dsp/tx_check.c \
    src/fv_voc_own.c build/dsp/bench_data.c -lm
$B/tx_check_host > $B/host.raw
OPT="-mv6740 --abi=eabi --c99 --mem_model:data=far --preinclude=dsp/ti_compat.h -O3 --opt_for_speed=5 --fp_mode=relaxed -q --include_path=$CGT/include --diag_suppress=179,552,1311,238,191"
for f in dsp/tx_check.c src/fv_voc_own.c build/dsp/bench_data.c; do $CGT/bin/cl6x $OPT -fr=$B -fs=$B -c $f; done
$CGT/bin/cl6x -mv6740 --abi=eabi -q -z -c -i$CGT/lib -o $B/tx_check.out -m $B/tx_check.map dsp/lnk.cmd \
    $B/tx_check.obj $B/fv_voc_own.obj $B/bench_data.obj -l rts6740_elf.lib
$RUN -n 2000000000000 $B/tx_check.out > $B/dsp.raw
python3 dsp/tx_check.py $B host dsp
