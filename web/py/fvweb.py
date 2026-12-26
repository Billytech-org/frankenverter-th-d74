#!/usr/bin/env python3
"""fvweb.py - the web patcher's orchestration layer.

It runs `tools/fvupdater.py`, `tools/fvseg.py` and `tools/armpatch.py` **verbatim**: the modules are
imported unchanged and their `main()` entry points are called with a constructed `sys.argv`, exactly as
`tools/mkupdaters.sh` calls them from a shell. Nothing here re-implements a check, and nothing here
decides whether a file is acceptable - every verdict is a tool's own `REFUSED:` line, passed through
with its wording intact. See `docs/WEBPATCH.md`.

The one thing this layer does that a shell does not is *extract*: the user gives us a stock updater, and
`fvseg.py` wants a 1 MiB segment-2 file while `armpatch.apply()` wants a FIRMWARE segment. Both are
pulled out of the user's own file with `fvupdater`'s own `resource()` / `decode()` / `segments()` /
`image()` functions, so even the extraction is the tool's code. Where this layer has to speak before any
tool has run (a file with no firmware resource at all, so there is nothing to extract), it says so and
quotes the refusal `fvupdater` itself would give.

Chain, which is `tools/mkupdaters.sh`'s chain with the user's file in place of the owner's:

    fvseg.py      SEG2.stock.bin  fv_hook.out  SEG2.frank.bin
    armpatch.apply(FIRMWARE segment, patch.json, banner)   ->  FW.bin
    fvupdater.py  --fw FW.bin --manifest patch.json  STOCK.exe  SEG2.frank.bin  OUT.exe

`fvupdater.py` then re-derives FW.bin from the manifest itself and refuses if ours is not byte-identical,
so the one step taken as a function call rather than a subprocess is still checked by the tool that
matters.

Runs under CPython for the tests and under Pyodide in the browser; it must stay free of anything Pyodide
does not have (no subprocess, no threads, no network).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import hashlib
import io
import contextlib
import json
import os
import struct
import sys
import time

TOOLS = "/fv/tools"          # fvupdater.py, fvseg.py, armpatch.py, armfw.py
PAYLOAD = "/fv/payload"      # fv_hook.out, patch.json, patch.bin  - all our own code
WORK = "/fv/work"            # scratch; the user's firmware lives here and nowhere else


class Refused(Exception):
    """A refusal to hand back an updater. `stage` names the tool; `message` is its own text."""

    def __init__(self, stage, message, hint=""):
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.hint = hint

    def as_dict(self):
        return {"ok": False, "stage": self.stage, "message": self.message, "hint": self.hint}


def setup(tools=TOOLS, payload=PAYLOAD, work=WORK):
    """Make the tools importable and the work directory exist. Returns the module table."""
    global TOOLS, PAYLOAD, WORK
    TOOLS, PAYLOAD, WORK = tools, payload, work
    os.makedirs(WORK, exist_ok=True)
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import armfw                 # noqa: F401
    import armpatch              # noqa: F401
    import fvseg                 # noqa: F401
    import fvupdater             # noqa: F401
    return {"armfw": armfw, "armpatch": armpatch, "fvseg": fvseg, "fvupdater": fvupdater}


def _tool(name):
    return sys.modules[name]


def run_tool(stage, main, argv):
    """Call a tool's main() with argv, capturing its output. A SystemExit becomes a Refused."""
    old, out = sys.argv, io.StringIO()
    sys.argv = list(argv)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            main()
    except SystemExit as e:
        text = (out.getvalue() + "\n" + str(e or "")).strip()
        code = e.code
        if code not in (0, None):
            raise Refused(stage, _clean(str(e or "") or text) or f"{stage} exited {code}", out.getvalue().strip())
    finally:
        sys.argv = old
    return out.getvalue()


def _clean(msg):
    """Drop a tool's own prefix once; the stage already says which tool spoke."""
    for p in ("fvupdater: REFUSED: ", "armpatch: REFUSED: ", "fvupdater: ", "armpatch: ", "fvseg: "):
        if msg.startswith(p):
            return msg[len(p):]
    return msg


def _call(stage, fn, *args):
    """Call a tool function directly; its SystemExit refusal becomes ours."""
    try:
        return fn(*args)
    except SystemExit as e:
        raise Refused(stage, _clean(str(e or "")) or f"{stage} refused")


# --------------------------------------------------------------------------------------- inspection

def inspect(exe_bytes, progress=None):
    """What the user's file is, read with fvupdater's own parser. Raises Refused if it is not an updater.

    Returns a dict with the decoded tokens, the segment table, and the two segments the chain needs.
    """
    say = progress or (lambda *_: None)
    fvupdater, armfw = _tool("fvupdater"), _tool("armfw")
    exe = bytearray(exe_bytes)
    say("reading the updater resource")
    try:
        r0, rn = fvupdater.resource(exe)
    except (ValueError, IndexError, struct.error):   # the same pair fvupdater.main() catches
        raise Refused("fvupdater", f"this file is not a TH-D74 firmware updater (no resource after "
                                   f"{fvupdater.MARK.decode()!r})",
                      "Kenwood's updater is the TH-D74_Vxxx_e.exe from the firmware download - not the .zip "
                      "it arrives in, not the installer, and not a file this page produced earlier.")
    say(f"decoding {rn:,} bytes of firmware records (this is the slow part)")
    t0 = time.time()
    tokens = fvupdater.decode(bytes(exe[r0:r0 + rn]))
    segs = fvupdater.segments(tokens)
    say(f"decoded {len(tokens):,} records in {time.time() - t0:.0f} s")
    by_sa = {}
    for s in segs:
        try:
            by_sa[int(s["hdr"]["SA"], 16)] = s
        except (KeyError, ValueError):
            raise Refused("fvupdater", "a firmware segment in this file has no usable start address (SA)")
    for sa, what in ((fvupdater.FW_SA, "FIRMWARE"), (fvupdater.DSP_SA, "DSP"),
                     (fvupdater.BANNER_SA, "banner")):
        if sa not in by_sa:
            raise Refused("fvupdater", f"no segment at 0x{sa:08X}: this updater has no {what} segment",
                          "fvupdater.py refuses this file for the same reason. It is an updater, but not "
                          "one with the segments the TH-D74 V1.11 updater has.")
    images = {sa: fvupdater.image(tokens, s) for sa, s in by_sa.items()}
    fw_seg = bytes(images[fvupdater.FW_SA])
    banner = bytes(images[fvupdater.BANNER_SA][:armfw.BANNER_LEN])
    ver = ""
    if len(fw_seg) > 0xB0:
        import armpatch
        raw = bytes(fw_seg[armpatch.VERSION_OFF:armpatch.VERSION_OFF + 16])
        ver = raw.split(b"\xff")[0].decode("latin1").strip()
    return {
        "exe": exe_bytes, "tokens": tokens, "by_sa": by_sa, "images": images,
        "seg2": bytes(images[fvupdater.DSP_SA]), "fw_seg": fw_seg, "banner": banner,
        "version": ver,
        "table": [{"sa": sa, "et": s["hdr"].get("ET", "?"), "dl": s["hdr"].get("DL", "?"),
                   "records": len(s["data"])} for sa, s in sorted(by_sa.items())],
    }


# ------------------------------------------------------------------------------------------- patch

def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def patch(exe_bytes, rx_only=False, progress=None, waiver_log=None, sky=False):
    """The whole chain. `sky` takes the ARM patch with Sky Command (payload/sky/) instead of the standard one; the DSP
    module and every check are the same. Returns {"ok": True, "exe": bytes, "sha256": ..., "log": ...} or raises Refused."""
    say = progress or (lambda *_: None)
    fvupdater, fvseg, armpatch = _tool("fvupdater"), _tool("fvseg"), _tool("armpatch")
    log = []

    def note(line):
        log.append(line)
        say(line)

    info = inspect(exe_bytes, progress=say)
    note(f"input: {len(exe_bytes):,} bytes, FIRMWARE version text {info['version'] or '(none)'}, "
         f"{len(info['table'])} segments")
    note("input sha256 " + hashlib.sha256(bytes(exe_bytes)).hexdigest())

    if sky and rx_only:
        raise Refused("options", "Receive only and Sky Command cannot be combined",
                      "Sky Command works by transmitting commands to your HF station. Untick one of the two.")
    manifest = os.path.join(PAYLOAD, "sky", "patch.json") if sky else os.path.join(PAYLOAD, "patch.json")
    module = os.path.join(PAYLOAD, "fv_hook.out")
    for p in (manifest, module):
        if not os.path.isfile(p):
            raise Refused("payload", f"the patch payload is incomplete: {p} is missing",
                          "Reload the page. If it keeps happening the payload did not download.")

    note("option: Sky Command " + ("INCLUDED (experimental)" if sky else "not included"))

    # 1. the ARM program, from the user's own FIRMWARE segment. This is also the version gate: apply()
    #    refuses a FIRMWARE whose CA/CB or version text are not the manifest's, and says which.
    say("checking the firmware version against the patch manifest")
    m = _call("armpatch", armpatch.load, manifest)
    try:
        newfw = bytes(_call("armpatch", armpatch.apply, info["fw_seg"], m, info["banner"]))
    except Refused as e:
        # the likeliest failure by far is the wrong updater version, and armpatch's CA/CB message cannot
        # name the version the user actually gave us. We can, because we read it out of their file.
        raise Refused(e.stage, e.message,
                      f"Your file's FIRMWARE says {info['version'] or '(no version text)'}; this patch is "
                      f"built for {m['firmware'] or 'another version'} (word sums CA 0x{m['fw_ca']:04X} / "
                      f"CB 0x{m['fw_cb']:04X}). Nothing was changed and no download was produced. Use the "
                      f"{m['firmware'] or 'matching'} updater, or wait for a patch built for yours - the "
                      f"tool refuses rather than guessing at a firmware it does not know, which is what "
                      f"keeps a radio out of trouble.")
    note(f"ARM: manifest {m['firmware']} CA 0x{m['fw_ca']:04X} CB 0x{m['fw_cb']:04X} accepted this FIRMWARE; "
         f"{sum(1 for a, b in zip(info['fw_seg'], newfw) if a != b):,} bytes changed")

    # 2. the DSP segment, from the user's own segment 2 - fvseg.py's CLI, verbatim
    stock2 = _write(os.path.join(WORK, "seg2.stock.bin"), info["seg2"])
    out2 = os.path.join(WORK, "seg2.frank.bin")
    argv = ["fvseg.py"] + (["--rx-only"] if rx_only else []) + [stock2, module, out2]
    say("inserting the Frank Mode DSP module into segment 2")
    note("$ " + " ".join(argv))
    for line in run_tool("fvseg", fvseg.main, argv).strip().splitlines():
        note("  " + line)

    # 3. the updater itself - fvupdater.py's CLI, verbatim. It re-derives FW.bin from the manifest and
    #    refuses if step 1's output is not byte-identical, then decodes its own output and checks it.
    fwfile = _write(os.path.join(WORK, "fw.bin"), newfw)
    stock_exe = _write(os.path.join(WORK, "stock.exe"), bytes(exe_bytes))
    out_exe = os.path.join(WORK, "TH-D74_FRANK.exe")
    argv = ["fvupdater.py"] + (["--rx-only"] if rx_only else []) + \
           ["--fw", fwfile, "--manifest", manifest, stock_exe, out2, out_exe]
    say("building the updater and verifying every segment of it (the slow part again)")
    note("$ " + " ".join(argv))
    for line in run_tool("fvupdater", fvupdater.main, argv).strip().splitlines():
        note("  " + line)

    with open(out_exe, "rb") as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()
    note(f"output: {len(data):,} bytes, sha256 {digest}")
    # the intermediates do not outlive the run; the output stays for the caller to collect
    for p in (stock_exe, stock2, out2, fwfile):
        try:
            os.remove(p)
        except OSError:
            pass
    record = _logfile(log, info, digest, len(data), rx_only, waiver_log, sky)
    with open(os.path.join(WORK, "build-record.txt"), "w") as f:
        f.write(record)
    return {"ok": True, "exe": data, "sha256": digest, "version": info["version"],
            "log": record, "out_path": out_exe,
            "log_path": os.path.join(WORK, "build-record.txt")}


def _logfile(log, info, digest, size, rx_only, waiver_log, sky=False):
    """The text file the user keeps: what was built, from what, and which waivers were accepted."""
    head = [
        "FrankenVerter web patcher - build record",
        "=" * 72,
        "",
        "This file is the record of one patch run. It was written in your browser.",
        "Your firmware was never uploaded: this page has no upload endpoint and makes no",
        "network request once it has loaded.",
        "",
    ]
    if waiver_log:
        head.append("Waivers accepted")
        head.append("-" * 72)
        head += waiver_log
        head.append("")
    head += [
        "Build",
        "-" * 72,
        f"stock FIRMWARE version text : {info['version'] or '(none)'}",
        f"mode                        : {'receive only (--rx-only)' if rx_only else 'full (receive and transmit)'}",
        f"Sky Command                 : {'included (experimental, Menus 657-659)' if sky else 'not included'}",
        f"output size                 : {size} bytes",
        f"output sha256               : {digest}",
        "",
        "Segments of your input, as fvupdater.py decoded them",
        "-" * 72,
    ]
    for s in info["table"]:
        head.append(f"  0x{s['sa']:08X}  ET={str(s['et']):>3}  DL={s['dl']}  {s['records']} records")
    head += ["", "Tool output", "-" * 72]
    return "\n".join(head + list(log)) + "\n"


# ------------------------------------------------------------------------------ the JS entry points


def js_setup(tools=TOOLS, payload=PAYLOAD, work=WORK):
    setup(tools, payload, work)
    with open(os.path.join(payload, "patch.json")) as f:
        m = json.load(f)
    blob = os.path.join(payload, "patch.bin")
    sha = ""
    if os.path.isfile(blob):
        with open(blob, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(payload, "fv_hook.out"), "rb") as f:
        hook_sha = hashlib.sha256(f.read()).hexdigest()
    sky = {}
    sj, sb = os.path.join(payload, "sky", "patch.json"), os.path.join(payload, "sky", "patch.bin")
    if os.path.isfile(sj) and os.path.isfile(sb):
        with open(sj) as f:
            ms = json.load(f)
        with open(sb, "rb") as f:
            sky = {"sites": len(ms.get("sites", [])), "patch_bin_sha256": hashlib.sha256(f.read()).hexdigest()}
    rec = {}
    rp = os.path.join(payload, "BUILD.json")
    if os.path.isfile(rp):
        with open(rp) as f:
            rec = json.load(f)
    return json.dumps({"python": sys.version.split()[0], "firmware": m.get("firmware", ""),
                       "fw_ca": m.get("fw_ca"), "fw_cb": m.get("fw_cb"),
                       "patch_bin_sha256": sha, "fv_hook_sha256": hook_sha,
                       "sites": len(m.get("sites", [])),
                       "commit": rec.get("commit", ""), "tree_clean": rec.get("tree_clean"),
                       "ambe2": rec.get("ambe2"), "callsigns": rec.get("callsigns", ""),
                       "sky": sky or None,
                       "dsp_variant": rec.get("dsp_variant", "")})


def js_patch(buf, rx_only=False, progress=None, waivers=None, sky=False):
    """Called from the worker. `buf` is a JS Uint8Array; the result is left in the work directory for
    the worker to read with Pyodide's FS, so no large object has to cross the language boundary."""
    data = bytes(buf.to_py()) if hasattr(buf, "to_py") else bytes(buf)
    say = (lambda s: progress(s)) if progress is not None else None
    try:
        r = patch(data, rx_only=bool(rx_only), progress=say,
                  waiver_log=list(waivers) if waivers else None, sky=bool(sky))
    except Refused as e:
        return json.dumps(e.as_dict())
    except MemoryError:
        return json.dumps({"ok": False, "stage": "browser",
                           "message": "the browser ran out of memory while patching",
                           "hint": "Close other tabs and try again; patching needs roughly a gigabyte of "
                                   "free memory and a 64-bit desktop browser."})
    return json.dumps({"ok": True, "sha256": r["sha256"], "size": len(r["exe"]), "version": r["version"],
                       "out_path": r["out_path"], "log_path": r["log_path"]})


def js_cleanup():
    """Remove everything left in the work directory."""
    n = 0
    for name in os.listdir(WORK):
        try:
            os.remove(os.path.join(WORK, name))
            n += 1
        except OSError:
            pass
    return n


# ------------------------------------------------------------------------------------------- CLI

def main():
    import argparse
    ap = argparse.ArgumentParser(description="Run the web patcher's chain outside a browser (for tests).")
    ap.add_argument("--tools", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                                    "payload", "tools"))
    ap.add_argument("--payload", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                                     "payload"))
    ap.add_argument("--work", default=None)
    ap.add_argument("--rx-only", action="store_true")
    ap.add_argument("--sky", action="store_true", help="the ARM patch with Sky Command (payload/sky/)")
    ap.add_argument("--log", help="write the build record here")
    ap.add_argument("stock")
    ap.add_argument("out")
    a = ap.parse_args()
    work = a.work or os.path.join(os.path.dirname(os.path.abspath(a.out)) or ".", ".fvweb-work")
    setup(os.path.abspath(a.tools), os.path.abspath(a.payload), os.path.abspath(work))
    with open(a.stock, "rb") as f:
        data = f.read()
    try:
        r = patch(data, rx_only=a.rx_only, progress=lambda s: print(f"[{time.strftime('%H:%M:%S')}] {s}"),
                  waiver_log=["  (CLI run: no waivers were presented)"], sky=a.sky)
    except Refused as e:
        print(f"REFUSED ({e.stage}): {e.message}")
        if e.hint:
            print(f"  {e.hint}")
        return 1
    _write(a.out, r["exe"])
    if a.log:
        with open(a.log, "w") as f:
            f.write(r["log"])
    print(f"wrote {a.out}  sha256 {r['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
