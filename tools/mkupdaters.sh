#!/bin/bash
# Build a Frank Mode updater for YOUR radio from the current sources, and verify it.
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
#
# WHAT YOU MUST SUPPLY (none of it is distributed with this project; see README "Building a radio image"):
#   TH_D74           a checkout of the TH-D74 emulator/research tree, or set the four paths below one by one
#   FV_STOCK_FLASH   the stock V1.11 firmware flash image          (default $TH_D74/emu/build/flash.k.bin)
#   FV_CALL_FLASH    the same image as the DSP segment source      (default $TH_D74/emu/build/flash.k.call.bin)
#   FV_UPDATER       Kenwood's own V1.11 updater, TH-D74_V111_e.exe (default $TH_D74/firmware/updater_v111/...)
#   FV_EXTRACT       an updater segment extractor                  (default $TH_D74/tools/extract_updater.py)
#   CGT              the TI C6000 code generation tools 8.5        (see dsp/hook/build.sh)
#   build/cid/raw/user.csv (or FV_CS_CSV) your own download of RadioID.net's user.csv, for caller-ID call signs.
#                    Without it the build STOPS; pass --no-callsigns to build an image whose call-sign table is
#                    empty (callers then show their DMR/P25 id number instead of a call sign).
# The result stays in build/radio/. It contains Kenwood firmware: never redistribute it.  Runs `make arm-patch`, so it must
# never run while an emulator test is reading build/arm/patch/patch.elf.
#
# The receive-only updater is no longer built by default (owner's decision, 2026-12-13: "We no longer need the
# RX, only the full software"). It existed as the brick-risk hedge of Phase R, for flashing a radio whose
# transmitter was not trusted yet; the transmitter has now been measured on the air and is sound. Pass --rx to
# build it as well. Nothing else is removed: tools/fvseg.py --rx-only and fvupdater.py --rx-only still work, and
# tests/emu/b_dsp.py's rx session still exercises the receive-only DSP image.
set -eu
RX=0; CWTAP=0; CWRX=0; NOCS=0
for a in "$@"; do
  case "$a" in
    --rx) RX=1 ;;
    # The CW tap build (docs/CW.md section 6.1): the same image, except that fv_dbg holds 0.5 s of the SPEAKER
    # stream instead of transmit voice. It answers whether the stock DSP puts CW audio on the stream Frank's
    # hook already sees - the one measurement the whole CW feature rests on, and one the emulator cannot make.
    # It is a measurement, not a release: it is written to its own file name so it can never be confused with
    # the updater the owner flashes to use the radio.
    --cwtap) CWTAP=1 ;;
    # The CW RECEIVER (docs/CW.md section 6.0): the Goertzel tone detector in the module, publishing 4 ms
    # window powers in struct fvc_pub, with the slicer and the Morse decoder in the ARM patch. This is the
    # feature, not the measurement, and it is a DIFFERENT build from --cwtap: one records the stream and the
    # other decodes it, and only one of them fits in FVDDR at a time.
    --cwrx) CWRX=1 ;;
    # Build with an EMPTY caller-ID call-sign table instead of one generated from your RadioID download.
    --no-callsigns) NOCS=1 ;;
    *) echo "usage: mkupdaters.sh [--rx] [--cwtap] [--cwrx] [--no-callsigns]"; exit 2 ;;
  esac
done
if [ "$CWTAP" = 1 ] && [ "$CWRX" = 1 ]; then echo "--cwtap and --cwrx are different builds; pick one"; exit 2; fi
FV=$(cd "$(dirname "$0")/.." && pwd)
TH=${TH_D74:-$FV/../TH-D74}
STOCK_FLASH=${FV_STOCK_FLASH:-$TH/emu/build/flash.k.bin}
CALL_FLASH=${FV_CALL_FLASH:-$TH/emu/build/flash.k.call.bin}
UPDATER=${FV_UPDATER:-$TH/firmware/updater_v111/TH-D74_V111_e.exe}
EXTRACT=${FV_EXTRACT:-$TH/tools/extract_updater.py}
cd "$FV"
for need in "$STOCK_FLASH" "$CALL_FLASH" "$UPDATER" "$EXTRACT"; do
  [ -f "$need" ] || { echo "mkupdaters: missing $need - this file is not distributed with FrankenVerter;" \
                           "supply your own and set TH_D74 or the FV_* variable for it (see the top of this script)"; exit 1; }
done
mkdir -p build/radio build/arm
if pgrep -f "^\S*qemu-system-arm\S*\s.*-M thd74" >/dev/null; then
  echo "a TH-D74 emulator is running; refusing to rebuild under it"; exit 1
fi
python3 - "$CALL_FLASH" <<'E'
import sys
f = open(sys.argv[1], 'rb').read()
open('build/radio/seg2.stock.bin', 'wb').write(f[0xE00000:0xF00000])
E
# The module build's own guards report on stdout and then exit 1. Sending that to /dev/null means a guard can
# fire and leave nothing behind but a missing file: on 2026-12-15 the FVPUB size check refused the first CW
# receiver build and this line ate the reason, so the log held one linker warning and no updater. Keep it, and
# print it only when it matters.
if ! FVCW=$CWTAP FVCWRX=$CWRX dsp/hook/build.sh > build/radio/dsp_build.log 2>&1; then
  echo "the DSP module build refused this build:"; cat build/radio/dsp_build.log; exit 1
fi
HOOK=build/hook                                                # each variant has its OWN directory, so that a
[ "$CWTAP" = 1 ] && HOOK=build/hook-cwtap                      # stale flash.dsp.bin can never be packaged into
[ "$CWRX" = 1 ] && HOOK=build/hook-cw                          # an image of a different kind unnoticed
python3 tools/fvseg.py build/radio/seg2.stock.bin $HOOK/fv_hook.out build/radio/seg2.b.bin
[ "$RX" = 1 ] && python3 tools/fvseg.py --rx-only build/radio/seg2.stock.bin $HOOK/fv_hook.out build/radio/seg2.brx.bin
# The caller ID call sign table (docs/CALLERID.md 6.1). RadioID.net's terms do not allow its list to be
# re-published, so this project ships NO RadioID data: each user downloads their own user.csv and the table is
# generated here, locally, into the image they flash themselves. Never the synthetic test fixture (its N0...
# call signs would be shown for real callers), and never silently empty: no download, no build, unless
# --no-callsigns says an empty table is what you want.
CS="${FV_CS_CSV:-$FV/build/cid/raw/user.csv}"
if [ "$NOCS" = 1 ]; then
  echo "mkupdaters: --no-callsigns: the call-sign table is EMPTY; callers will show their id number"
  export FV_CS_CSV=none
elif [ -f "$CS" ]; then
  export FV_CS_CSV="$CS"
else
  echo "mkupdaters: no RadioID user database at $CS"
  echo "  Caller ID call signs need YOUR OWN copy of RadioID.net's user.csv (it is not distributed with this"
  echo "  project). Download it from RadioID.net and save it as build/cid/raw/user.csv (or set FV_CS_CSV),"
  echo "  or run again with --no-callsigns to build an image with an empty call-sign table. See README."
  exit 1
fi
make arm-patch FLASH="$STOCK_FLASH"
python3 tools/armpatch.py "$STOCK_FLASH" build/arm/patch/patch.json build/arm/flash.b.radio.bin
python3 - <<'E'
import sys; sys.path.insert(0, 'tools'); import armfw
fl = open('build/arm/flash.b.radio.bin', 'rb').read()
open('build/arm/fw.b.bin', 'wb').write(armfw.segment_from_flash(fl))
E
NAME=FRANK_B; [ "$CWTAP" = 1 ] && NAME=FRANK_B_CWTAP; [ "$CWRX" = 1 ] && NAME=FRANK_B_CWRX
python3 tools/fvupdater.py --fw build/arm/fw.b.bin --manifest build/arm/patch/patch.json \
    "$UPDATER" build/radio/seg2.b.bin "build/radio/TH-D74_V111_$NAME.exe"
if [ "$RX" = 1 ]; then
  python3 tools/fvupdater.py --rx-only --fw build/arm/fw.b.bin --manifest build/arm/patch/patch.json \
      "$UPDATER" build/radio/seg2.brx.bin build/radio/TH-D74_V111_FRANK_B_RX.exe
fi
LIST="$NAME"; [ "$RX" = 1 ] && LIST="$NAME FRANK_B_RX"
for x in $LIST; do
  python3 "$EXTRACT" "build/radio/TH-D74_V111_$x.exe" "build/radio/ext_$x" > /dev/null
done
# Every segment of BOTH files, not one of each. On 2026-12-11 the RX updater's FIRMWARE segment was the one
# thing neither line checked, and it was the file that was flashed - so "FIRMWARE-OK DSP-OK DSP-RX-OK" was
# reported for a pair of files of which one half had never been compared to anything.
cmp "build/radio/ext_$NAME/seg0_FIRMWARE_00200000.bin"  build/arm/fw.b.bin       && echo FIRMWARE-OK
cmp "build/radio/ext_$NAME/seg2_DATA_00E0_00e00000.bin" build/radio/seg2.b.bin   && echo DSP-OK
if [ "$RX" = 1 ]; then
  cmp build/radio/ext_FRANK_B_RX/seg0_FIRMWARE_00200000.bin  build/arm/fw.b.bin        && echo FIRMWARE-RX-OK
  cmp build/radio/ext_FRANK_B_RX/seg2_DATA_00E0_00e00000.bin build/radio/seg2.brx.bin  && echo DSP-RX-OK
fi
FVEXT="build/radio/ext_$NAME" python3 - <<'E'
import os, hashlib
fw = open('build/arm/fw.b.bin', 'rb').read()
print("tail canary in FIRMWARE:", fw[0x27FF00:0x27FF04] == b"FVT1")
for x in ("FRANK_B", "FRANK_B_CWTAP", "FRANK_B_CWRX", "FRANK_B_RX"):
    p = f"build/radio/TH-D74_V111_{x}.exe"
    if not os.path.exists(p):           # --rx not given: the receive-only updater was not built
        continue
    d = open(p, 'rb').read()
    print(f"{p}: {len(d)} bytes, sha256 {hashlib.sha256(d).hexdigest()}")
# the three segments the updaters must leave alone, against the stock updater's own extraction
import glob
for seg in sorted(glob.glob(os.environ.get('FVEXT', 'build/radio/ext_FRANK_B') + '/seg*.bin')):
    name = os.path.basename(seg)
    if name.startswith('seg0_FIRMWARE') or name.startswith('seg2_DATA'):
        continue
    ref = os.path.join('build/radio/ext_stock', name)
    if os.path.exists(ref):
        same = open(seg, 'rb').read() == open(ref, 'rb').read()
        print(f"{name}: {'unchanged' if same else 'CHANGED'}")
    else:
        print(f"{name}: no stock copy at {ref}")
E
