#!/bin/bash
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Refill web/payload/ from the repo: the four tool scripts, verbatim, and the two built artifacts that
# are the whole patch payload (plus sky/, the ARM patch with Sky Command). Nothing here is committed - web/payload/ and web/vendor/ are ignored -
# so run this after a fresh clone and after any rebuild of the DSP module or the ARM patch.
#
#   web/tools/sync-payload.sh [--check]
#
# --check only reports whether payload/ matches the repo, and does not copy.
#
# `patch.json` carries 262 bytes of Kenwood's own instructions, as the "stock" bytes its 78 sites must
# find before they will patch anything. That is one more reason payload/ stays out of git.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
WEB="$(dirname "$HERE")"
REPO="$(dirname "$WEB")"
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

# The patcher runs the first five (fvupdater.py imports fvlogo.py since the --img splash work); the radio panel, the wizard's backup file and step 7's USB write (web/radio-worker.js) the last eight.
TOOLS="fvupdater.py fvseg.py armpatch.py armfw.py fvlogo.py fkcat.py fvmenu.py frankcfg.py fvfav.py fvread.py fvd74.py fvwrite.py fvstore.py"
# The DSP module is the RELEASE build - the CW receiver build (FVCWRX=1, build/hook-cw) that tools/mkupdaters.sh
# --cwrx packages - not the plain build/hook. Build the whole payload with `make web-payload`, which also builds the
# ARM patch with EMPTY call-sign tables (FV_CS_CSV=none FV_NXDN_CSV=none): RadioID data is the user's to supply and never ships.
HOOK="${FV_WEB_HOOK:-build/hook-cw}"
declare -A ART=(
  [fv_hook.out]="$HOOK/fv_hook.out"
  [patch.json]="build/arm/patch/patch.json"
  [patch.bin]="build/arm/patch/patch.bin"
  [sky/patch.json]="build/arm/patch-sky/patch.json"     # the opt-in variant with Sky Command
  [sky/patch.bin]="build/arm/patch-sky/patch.bin"
)

rc=0
# Copy mode checks the BUILD before it copies anything: the record must exist, describe a distributable payload
# (empty call-sign table, release DSP module) and match the build files byte for byte. Copying first and checking
# after once put an image with a real RadioID table into web/payload/ before the refusal (2026-12-22).
REC="$REPO/build/web/BUILD.json"
if [ "$CHECK" = 0 ]; then
  if [ ! -f "$REC" ]; then
    echo "REFUSED: no build/web/BUILD.json - build the payload with 'make web-payload'; nothing copied"; exit 1
  fi
  if ! python3 - "$REC" "fv_hook.out=$REPO/${ART[fv_hook.out]}" "patch.json=$REPO/${ART[patch.json]}" \
       "patch.bin=$REPO/${ART[patch.bin]}" "sky/patch.json=$REPO/${ART[sky/patch.json]}" \
       "sky/patch.bin=$REPO/${ART[sky/patch.bin]}" <<'PY'
import hashlib, json, os, sys
rec = json.load(open(sys.argv[1])); bad = []
for pair in sys.argv[2:]:
    f, p = pair.split("=", 1)
    got = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else "missing"
    if got != rec["sha256"].get(f): bad.append("%s: build %s, record %s (rebuilt since the record?)" % (f, got[:16], str(rec["sha256"].get(f))[:16]))
if rec.get("callsigns") != "none": bad.append("call-sign table is %r, a distributed payload must be 'none'" % rec.get("callsigns"))
if rec.get("sky_callsigns") != "none": bad.append("Sky variant: call-sign table is %r, must be 'none'" % rec.get("sky_callsigns"))
if rec.get("dsp_variant") != "cwrx": bad.append("DSP module variant %r, the release is 'cwrx'" % rec.get("dsp_variant"))
for b in bad: print("REFUSED:", b)
sys.exit(1 if bad else 0)
PY
  then echo "nothing copied - run 'make web-payload'"; exit 1; fi
fi
mkdir -p "$WEB/payload/tools" "$WEB/payload/sky"
for f in $TOOLS; do
  src="$REPO/tools/$f"; dst="$WEB/payload/tools/$f"
  if [ "$CHECK" = 1 ]; then
    cmp -s "$src" "$dst" || { echo "DIFFERS: payload/tools/$f"; rc=1; }
  else
    cp "$src" "$dst"; echo "tools/$f"
  fi
done
for f in "${!ART[@]}"; do
  src="$REPO/${ART[$f]}"; dst="$WEB/payload/$f"
  if [ ! -f "$src" ]; then
    echo "MISSING: ${ART[$f]} - build it first (dsp/hook/build.sh, make arm-patch)"; rc=1; continue
  fi
  if [ "$CHECK" = 1 ]; then
    cmp -s "$src" "$dst" || { echo "DIFFERS: payload/$f"; rc=1; }
  else
    cp "$src" "$dst"; echo "$f  $(sha256sum "$dst" | cut -c1-16)…"
  fi
done

# BUILD.json: what the payload is, so the page can say it and --check can prove it. make web-payload writes
# build/web/BUILD.json while it builds; a payload copied from anything else has no record and is refused.
if [ ! -f "$REC" ]; then
  echo "MISSING: build/web/BUILD.json - build the payload with 'make web-payload', not piecemeal"; rc=1
elif ! python3 - "$REC" "$WEB/payload" <<'PY'
import hashlib, json, os, sys
rec = json.load(open(sys.argv[1])); pay = sys.argv[2]; bad = []
for f, want in rec["sha256"].items():
    p = os.path.join(pay, f)
    got = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else "missing"
    if got != want: bad.append("%s: payload %s, record %s" % (f, got[:16], want[:16]))
if rec.get("callsigns") != "none": bad.append("call-sign table is %r, a distributed payload must be 'none'" % rec.get("callsigns"))
if rec.get("sky_callsigns") != "none": bad.append("Sky variant: call-sign table is %r, must be 'none'" % rec.get("sky_callsigns"))
if rec.get("dsp_variant") != "cwrx": bad.append("DSP module variant %r, the release is 'cwrx'" % rec.get("dsp_variant"))
for b in bad: print("RECORD:", b)
sys.exit(1 if bad else 0)
PY
then rc=1
elif [ "$CHECK" = 0 ]; then
  cp "$REC" "$WEB/payload/BUILD.json"; echo "BUILD.json"
else
  cmp -s "$REC" "$WEB/payload/BUILD.json" || { echo "DIFFERS: payload/BUILD.json"; rc=1; }
fi

if [ ! -f "$WEB/vendor/pyodide/pyodide.mjs" ]; then
  echo
  echo "web/vendor/pyodide/ is empty. Pyodide is not committed either; fetch it with:"
  echo "    cd \$(mktemp -d) && npm pack pyodide && tar xzf pyodide-*.tgz"
  echo "    cp package/{pyodide.mjs,pyodide.asm.mjs,pyodide.asm.wasm,python_stdlib.zip,pyodide-lock.json,package.json} \\"
  echo "       $WEB/vendor/pyodide/"
  rc=1
fi
exit $rc
