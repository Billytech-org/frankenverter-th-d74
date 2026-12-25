#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Build the Frank Mode DSP module (dsp/hook) as an ELF overlay for the TH-D74 DSP program:
#   dsp/hook/build.sh          -> build/hook/fv_hook.out (+ .map, .dis)
# Load it in the emulator with `dsprun -X build/hook/fv_hook.out ...` (TH-D74 repo; the module stays here).
set -e
cd "$(dirname "$0")/../.."
CGT=${CGT:-/opt/ti/ti-cgt-c6000_8.5.0.LTS}
# FVCW=1 builds the CW measurement module (docs/CW.md section 6.1): fv_dbg then holds 0.5 s of the SPEAKER
# stream instead of transmit voice. It is a measurement, not a release, and the owner flashes it on purpose.
#
# It goes to its OWN directory. If it shared build/hook with the release module, the next `make` that found
# flash.dsp.bin newer than its sources would package a measurement module into an image called release, and
# nothing downstream would notice: the two differ by one #if and a few hundred bytes of .text.
#
# FVCWRX=1 builds the CW RECEIVER - the feature, not the measurement: the Goertzel tone detector on entry 6,
# the slicer and the Morse decoder, publishing the decoded line in struct fvc_pub (src/fv_pick.h). It gets its
# own directory for the same reason, and it is NOT the same build as FVCW=1: one measures the stream, the other
# decodes it, and only one of them can fit in FVDDR at a time.
CW=""; B=build/hook
# FV_NO_AMBE2=1 (or the three franken/vox_ambe2*.h headers absent) builds the module without the AMBE+2 coder
# (US 8,359,197, docs/PUBLIC.md): P25 and M17 keep voice, DMR / YSF / NXDN keep signalling only.
NOA=""; if [ "${FV_NO_AMBE2:-0}" = 1 ] || [ ! -f franken/vox_ambe2.h ]; then NOA="-DFV_NO_AMBE2=1"; fi
if [ "${FVCW:-0}" = 1 ]; then CW="-DFV_CWTAP=1"; B=build/hook-cwtap; fi
if [ "${FVCWRX:-0}" = 1 ]; then CW="-DFV_CW=1"; B=build/hook-cw; fi
# FV_NO_AMBE2=1 (or the three franken/vox_ambe2*.h headers absent) builds the module without the AMBE+2 coder
# (US 8,359,197, docs/PUBLIC.md): P25 and M17 keep voice, DMR / YSF / NXDN keep signalling only.
NOA=""; if [ "${FV_NO_AMBE2:-0}" = 1 ] || [ ! -f franken/vox_ambe2.h ]; then NOA="-DFV_NO_AMBE2=1"; fi
if [ "${FVCW:-0}" = 1 ] && [ "${FVCWRX:-0}" = 1 ]; then echo "FVCW and FVCWRX are different builds; pick one"; exit 1; fi
mkdir -p $B
# --symdebug:none: no DWARF. With it (cl6x's default) every object recorded the directory it was built in and the
# compiler's include path, ~140 copies of the build directory in the shipped module (docs/LESSONS.md 2026-12-24). The
# loader (tools/fvseg.py, web/py/fvweb.py) takes only the SHF_ALLOC sections, and those are byte-identical with
# and without it; the symbol table and the .map stay. TI's own rts6740 objects still carry their build paths.
DBG="--symdebug:none"
OPT="$DBG -mv6740 --abi=eabi --c99 --mem_model:data=far --preinclude=dsp/ti_compat.h -O3 --opt_for_speed=5 --fp_mode=relaxed -q --include_path=$CGT/include --diag_suppress=179,552,1311,238,191 $CW $NOA"
for f in dsp/hook/fv_hook.c src/fv_voc_own.c; do $CGT/bin/cl6x $OPT -fr=$B -fs=$B -c $f; done
$CGT/bin/cl6x $DBG -mv6740 --abi=eabi --no_compress -q -fr=$B -c dsp/hook/fv_entry.asm
# The linker writes one DWARF unit of its own (__TI_internal) whose comp_dir is the directory it runs in, even with
# every object built --symdebug:none: link from / (absolute paths in) so that directory says nothing.
R=$(pwd)
(cd / && $CGT/bin/cl6x -mv6740 --abi=eabi -q -z --ram_model -e fv_entry -i$CGT/lib -o $R/$B/fv_hook.out -m $R/$B/fv_hook.map \
    $R/dsp/hook/lnk_hook.cmd $R/$B/fv_entry.obj $R/$B/fv_hook.obj $R/$B/fv_voc_own.obj -l rts6740_elf.lib)
# ... and prove it: no build path in the shipped module. TI's own rts6740 objects keep theirs (/scratch/build_jenkins/...).
if strings -a $B/fv_hook.out | grep -v "^/scratch/build_jenkins/" | grep -q "$R\|$CGT\|/home/"; then
  echo "fv_hook.out carries a build path:"; strings -a $B/fv_hook.out | grep -v "^/scratch/build_jenkins/" | grep "$R\|$CGT\|/home/" | sort | uniq -c; exit 1
fi
$CGT/bin/dis6x $B/fv_hook.out > $B/fv_hook.dis
# fv_stat must stay at the address the ARM's FK CAT command reads (arm/patch/fv_cat.c FV_STAT_ADDR). It used to
# live in .fardata and moved with every build; lnk_hook.cmd's FVSTAT region pins it, and this proves it.
a=$(awk '$2 == "fv_stat" { print $1; exit }' $B/fv_hook.map)
[ "$a" = "c209fd80" ] || { echo "fv_stat at 0x$a, want 0xc209fd80 (arm/patch/fv_cat.c must agree)"; exit 1; }
n=$((0x$(awk '$1 == ".fvstat" { print $4; exit }' $B/fv_hook.map)))   # mawk has no strtonum: convert in the shell
[ "$((n / 4))" = "96" ] || { echo "fv_stat is $n bytes = $((n / 4)) words, FV_STAT_WORDS says 96"; exit 1; }

# the stubs must be 8 plain 32-bit words each (no fetch-packet header, no compact instructions)
for a in 118077e0 8000be80 1181fb60 11815120 1181fc60; do
  e=$(printf '%08x' $((0x$a + 32)))
  n=$(awk -v a=$a -v e=$e '$1 ~ /^[0-9a-f]+$/ && length($1) == 8 && ($1 "") >= (a "") && ($1 "") < (e "") && $2 ~ /^[0-9a-f]+$/ && length($2) == 8' $B/fv_hook.dis | wc -l)
  [ "$n" = 8 ] || { echo "stub at $a: $n plain words, want 8"; exit 1; }
done
# the work-runner trampoline (0x1181FC60): its two constant words must be MVKL/MVKH to B10
n=$(awk '($1 == "1181fc64" || $1 == "1181fc68") && length($2) == 8 && /MVKH?\.S2 / && /,B10$/' $B/fv_hook.dis | wc -l)
[ "$n" = 2 ] || { echo "work-runner stub: $n good words, want 2"; exit 1; }
# the type-2 / type-4 table words: each must hold its wrapper's address
for t in 8000d0fc:fv_t2_01 8000d108:fv_t2_04 8000d180:fv_t2_22 8000d27c:fv_t4_01; do
  w=$(awk -v a=${t%%:*} '$1 == a {print $2; exit}' $B/fv_hook.dis); f=$(awk -v s=${t##*:} '$2 == s {print $1; exit}' $B/fv_hook.map)
  [ -n "$w" ] && [ "$w" = "$f" ] || { echo "table word ${t%%:*}: '$w', want ${t##*:} = '$f'"; exit 1; }
done
# part B: the DSP -> ARM structure at its fixed address (src/fv_pick.h FVP_PUB_ADDR; the ARM patch reads it there)
a=$(awk '$2 == "fv_pub" {print $1; exit}' $B/fv_hook.map)
[ "$a" = "c209ff00" ] || { echo "fv_pub at '$a', want c209ff00"; exit 1; }
# ... and FVPUB holds exactly what this build is supposed to put there, nothing but .fvpub. A release build is
# fv_pub's 0x20 bytes alone. A CW receiver build (FVCWRX=1) adds struct fvc_pub immediately after it - 0x54
# bytes, so 0x74 - which is deliberate: the two share one 128-byte line so a single write-back carries both,
# and fvc_pub's placement at 0xC209FF20 is what the ARM reader expects (src/fv_pick.h FVC_PUB_ADDR). The number
# is pinned per build rather than relaxed to "0x20 or more", because the point of the check is that nothing
# arrives in this region unnoticed.
WANT=00000020; [ "${FVCWRX:-0}" = 1 ] && WANT=00000074
u=$(awk '$1 == "FVPUB" {print $4; exit}' $B/fv_hook.map)
[ "$u" = "$WANT" ] || { echo "FVPUB uses '$u' bytes, want $WANT"; exit 1; }
if [ "${FVCWRX:-0}" = 1 ]; then
  a=$(awk '$2 == "fvc_pub" {print $1; exit}' $B/fv_hook.map)
  [ "$a" = "c209ff20" ] || { echo "fvc_pub at '$a', want c209ff20 (src/fv_pick.h FVC_PUB_ADDR)"; exit 1; }
fi
o=$(sed -n '/SECTION ALLOCATION MAP/,/GLOBAL SYMBOLS/p' $B/fv_hook.map | awk '{for (i = 1; i <= NF; i++) if ($i ~ /^c209ff[0-7][0-9a-f]$/) {print; break}}' | grep -v "\.fvpub" || true)
[ -z "$o" ] || { echo "FVPUB holds more than .fvpub: $o"; exit 1; }
# near data would go through B14, the Kenwood program's data pointer: refuse
if grep -E "^ +\.(bss|neardata|rodata) +[0-9]+ +[0-9a-f]+ +[0-9a-f]*[1-9a-f]" $B/fv_hook.map; then echo "near data in the module"; exit 1; fi
if grep -qE "\*\+?B14|\*\+DP|B14\]" $B/fv_hook.dis; then echo "B14-relative access in the module"; grep -nE "B14" $B/fv_hook.dis | head; exit 1; fi
sed -n '/SEGMENT ALLOCATION MAP/,/SECTION ALLOCATION MAP/p' $B/fv_hook.map | grep -E "^ +[0-9a-f]{8}" || true
