#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# air_rx.sh - the receiver against REAL off-air transmitters, not against our own modulator.
#
# Why this exists: the selftest feeds fv_tx's modulation into fv_rx, so any convention that is
# wrong on BOTH sides - polarity, scale, the sign of the frequency axis - passes every check and
# still fails against every radio on earth. On 2026-12-13 the radio transmitted YSF the hotspot
# decoded at 0.0 % BER and decoded nothing on receive, and the whole emulator suite was green.
#
# The fixtures are 2.6 s of 48 kHz discriminator audio recovered from RTL-SDR captures taken at
# the hotspot on 2026-12-14 (demodulated with tools/iq2disc.py), one from a Yaesu FT2D and one from
# the hotspot's own MMDVM modem.
#
# NOT DISTRIBUTED: the three YSF/DMR fixtures (tests/data/air_ysf_ft2d.pcm, air_ysf_mmdvm.pcm,
# air_dmr_mmdvm.pcm) are off-air recordings of a licensed operator's own transmissions and carry his
# call sign in their headers, so they are not part of the public tree. Every check that needs one
# SKIPS with a message when it is absent. Drop your own recordings in under those names (48 kHz s16le
# discriminator audio) to run them; the expected counts below are those of the original captures.
# The POCSAG fixture at the bottom is public domain (tests/data/PROVENANCE.md) and always runs.
set -e
H=${1:-build/fv_host}
fail=0
skip() { echo "SKIP $1: tests/data/$2 is not distributed (off-air recording, see tests/data/PROVENANCE.md)"; }
for f in ft2d mmdvm; do
    if [ ! -f tests/data/air_ysf_$f.pcm ]; then skip air_ysf_$f air_ysf_$f.pcm; continue; fi
    out=$($H rx tests/data/air_ysf_$f.pcm /dev/null 2>&1 || true)
    got=$(printf '%s' "$out" | grep -oE 'frames [0-9]+ lost [0-9]+' | head -1)
    n=$(printf '%s' "$got" | awk '{print $2}')
    lost=$(printf '%s' "$got" | awk '{print $4}')
    if [ -z "$n" ] || [ "$n" -lt 20 ] || [ "$lost" -gt 1 ]; then
        echo "FAIL air_ysf_$f: ${got:-no decode at all} (want >= 20 frames, <= 1 lost)"
        fail=1
    else
        echo "ok   air_ysf_$f: $got"
    fi
done


# DMR, off the air from the same hotspot (2026-12-14). The fixture is 8.1 s of MMDVMHost's own simplex DMR
# transmission: about 0.6 s before any burst is DMR-shaped at all, then 8 voice LC headers, then ~6.84 s of voice
# = ~342 vocoder frames at 20 ms. That is the denominator - NOT the 400 an 8 s seed would suggest, because
# MMDVMHost spends 1.45 s of the transmission on preamble and headers. Decoding 330+ of those in ONE call with no
# lost bursts is the check: it is what exonerated the DMR decoder when the radio was reading 0 to 326 and the easy
# conclusion was a decoder fault.
if [ ! -f tests/data/air_dmr_mmdvm.pcm ]; then
    skip 'air_dmr_mmdvm, air_dmr_midcall, air_dmr_pol' air_dmr_mmdvm.pcm
else
out=$($H rx tests/data/air_dmr_mmdvm.pcm /dev/null 2>&1 || true)
n=$(printf '%s' "$out" | grep -oE 'frames [0-9]+ lost [0-9]+' | head -1 | awk '{print $2}')
lost=$(printf '%s' "$out" | grep -oE 'frames [0-9]+ lost [0-9]+' | head -1 | awk '{print $4}')
ncall=$(printf '%s' "$out" | grep -c 'call \[DMR\]' || true)
vf=$(printf '%s' "$out" | grep -oE '[0-9]+ voice frames' | awk '{print $1}')
if [ -z "$n" ] || [ "$n" -lt 110 ] || [ "$lost" -gt 0 ] || [ "$ncall" -ne 1 ] || [ "${vf:-0}" -lt 320 ]; then
    echo "FAIL air_dmr_mmdvm: bursts ${n:-none} lost ${lost:-?} calls ${ncall:-0} voice ${vf:-0}" \
         "(want >= 110 bursts, 0 lost, exactly 1 call, >= 320 voice frames)"
    fail=1
else
    echo "ok   air_dmr_mmdvm: bursts $n lost $lost calls $ncall voice $vf"
fi


# DMR MID-CALL ACQUISITION, and what polarity as configuration buys (m49/m50, 2026-12-14).
#
# m46 found that a receive window opened mid-call decodes NOTHING, EVER, and could not say why. It is the runtime
# polarity inference: dv_rx.h only ever committed DMR polarity on a FEC-bearing burst, and between the voice-LC
# header and the terminator there are none. Trim the fixture past the header train (the headers run 0.976-1.396 s,
# and the fixture is 48 kHz) and the receiver can never acquire again - 0 voice frames at every start point.
# With polarity CONFIGURED instead of inferred (fv_config.rx_invert, FV_RX_INVERT here) it acquires every time.
#
# This fixture's signal is at rx_invert = -1. That is a property of THIS capture's path, not of the radio: the
# value the TH-D74 needs must be measured on the radio, not read off here.
T=$(mktemp -d)
python3 - "$T" <<'PYEOF'
import numpy as np, sys
x = np.fromfile('tests/data/air_dmr_mmdvm.pcm', dtype='<i2')
for t in (1.4, 3.0, 5.0):
    x[int(t * 48000):].tofile('%s/mid_%s.pcm' % (sys.argv[1], t))
PYEOF
# What a joined call must decode: 90 % of the voice left in the fixture (it ends at 8.158 s, 20 ms frames) after
# one superframe (6 bursts = 18 frames) spent finding burst A. Until 2026-12-18 this asked for 60, which the
# receiver passed while keeping ONE burst in six: bursts B-F were all received clean and all rejected, because the
# colour code they are checked against was only ever learned from a data burst, and a call joined mid-way has
# none (dv_rx.h, dmr_cc_ok). Joining at 4 s read "frames 24 lost 56" - the 70 % loss in STATE.md.
want_mid() { python3 -c "print(int(((8.158 - $1) / 0.020 - 18) * 0.9))"; }
for t in 1.4 3.0 5.0; do
    inferred=$($H rx "$T/mid_$t.pcm" /dev/null 2>&1 | grep -oE '^[0-9]+ voice' | awk '{print $1}')
    pinned=$(FV_RX_INVERT=-1 $H rx "$T/mid_$t.pcm" /dev/null 2>&1 | grep -oE '^[0-9]+ voice' | awk '{print $1}')
    if [ "${inferred:-0}" -ne 0 ]; then
        echo "FAIL air_dmr_midcall $t s: inferred polarity decoded ${inferred} frames, expected 0."
        echo "     If this now passes, the polarity inference was fixed - update this test and m50."
        fail=1
    elif [ "${pinned:-0}" -lt "$(want_mid $t)" ]; then
        echo "FAIL air_dmr_midcall $t s: pinned polarity decoded ${pinned:-0} frames (want >= $(want_mid $t):" \
             "90 % of the voice left after one superframe to acquire on)"
        fail=1
    else
        echo "ok   air_dmr_midcall $t s: inferred $inferred, pinned $pinned voice frames"
    fi
done
rm -rf "$T"

# Pinning polarity must not change the normal case at all: same bursts, same losses, same call count.
for pol in 0 -1; do
    out=$(FV_RX_INVERT=$pol $H rx tests/data/air_dmr_mmdvm.pcm /dev/null 2>&1 || true)
    g=$(printf '%s' "$out" | grep -oE 'frames [0-9]+ lost [0-9]+' | head -1)
    vf=$(printf '%s' "$out" | grep -oE '[0-9]+ voice frames' | awk '{print $1}')
    if [ "$g" != "frames 120 lost 0" ] || [ "${vf:-0}" -ne 336 ]; then
        echo "FAIL air_dmr_pol$pol: ${g:-no decode} voice ${vf:-0} (want frames 120 lost 0, 336 voice)"
        fail=1
    else
        echo "ok   air_dmr_pol$pol: $g voice $vf"
    fi
done
fi

# POCSAG, off the air, from somebody else's transmitter entirely.
#
# tests/data/pocsag_1200_commons.pcm is "POCSAG sample - 1200 bps" from Wikimedia Commons, PUBLIC DOMAIN
# (https://commons.wikimedia.org/wiki/File:POCSAG_sample_-_1200_bps.flac, sha256 of the original FLAC
# 4f9c0a644aec9ded6f6843b9b18030007ef1412deefc73c8ecc21152a45618f0, fetched 2026-12-14), resampled from its
# 22050 Hz mono to the 48 kHz the engine's discriminator input wants. 2.49 s: about 1.55 s of preamble
# reversals, then one complete batch, then the carrier goes.
#
# This is the ONLY POCSAG check here that is not ultimately our own reading of the standard talking to itself
# (docs/HEADERS.md section 1). Everything the decode asserts was produced by a paging transmitter that has no
# idea this repository exists: RIC 273040, function bits 3 (alphanumeric), thirteen message codewords, and a
# text that reads as a real network's time broadcast. Every one of the seventeen codewords of the batch
# decodes with zero BCH corrections, which is also how we know the bit order and the generator polynomial.
out=$($H pocsag tests/data/pocsag_1200_commons.pcm 2>&1 || true)
want='page RIC 273040 func 3 alpha chars 37 cw 13: "+++TIME=0008300324+++TIME=0008300324"'
got=$(printf '%s' "$out" | grep '^page ' | head -1)
cwn=$(printf '%s' "$out" | grep -oE 'codewords [0-9]+' | awk '{print $2}')
stray=$(printf '%s' "$out" | grep -oE 'stray [0-9]+' | awk '{print $2}')
if [ "$got" != "$want" ] || [ "${cwn:-0}" -ne 17 ] || [ "${stray:-1}" -ne 0 ]; then
    echo "FAIL air_pocsag_commons:"
    echo "     want: $want  (codewords 17, stray 0)"
    echo "     got : ${got:-no page at all}  (codewords ${cwn:-0}, stray ${stray:-?})"
    fail=1
else
    echo "ok   air_pocsag_commons: $got (codewords $cwn)"
fi

[ $fail -eq 0 ] && echo "air_rx: PASSED" || { echo "air_rx: FAILED"; exit 1; }
