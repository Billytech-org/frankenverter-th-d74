#!/usr/bin/env python3
"""armbuild.py - build the Frank Mode ARM patch and its armpatch manifest.

    armbuild.py [--allow-no-hooks] FLASH.bin HOOKS.json OUTDIR

Compiles arm/patch/*.c and *.S (Thumb, ARM926EJ-S), links them with arm/patch/patch.ld at DDR 0xC016E000 (the code space),
and writes OUTDIR/patch.bin, patch.json (a tools/armpatch.py manifest tied to FLASH's firmware version, CA / CB),
patch.map and patch.elf. Hook sites come from HOOKS.json (see tools/armhook.py). The original BL targets reach the C code as
orig_<name> Thumb function symbols from a generated assembly file; the new BL bytes come from the linked symbols.
OUTDIR must be outside the git-tracked tree, or under <repo>/build/arm/. The manifest is then loaded and applied to
the firmware in memory as a self-check. Outputs hold none of Kenwood's code, but the manifest is tied to the firmware.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import glob
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import armfw  # noqa: E402
import armhook
import armpatch  # noqa: E402
import fvbadge  # noqa: E402
import fvcs  # noqa: E402

PATCH_DIR = os.path.join(HERE, "..", "arm", "patch")
CODE_BASE = 0xC016E000
CODE_LEN = 0x112000
TAIL = 0xC027FF00                              # audit T13: the tail canary (arm/patch/patch.ld)
CC = "arm-none-eabi-gcc"
CFLAGS = ["-mthumb", "-mcpu=arm926ej-s", "-Os", "-ffreestanding", "-nostdlib", "-fno-builtin",
          "-ffunction-sections", "-fdata-sections", "-Wall", "-Werror", "-mno-unaligned-access",
          "-Wstack-usage=256",                                   # audit B18: no frame above 256 bytes
          "-I" + os.path.join(HERE, "..", "src")]                # the shared headers fv_pick.h / fv_route.h

SHT_NOBITS, SHF_ALLOC = 8, 0x2
LOCAL_RAM = (0xFFFF0000, 0xFFFF2000)          # ARM local RAM; 0xFFFF1FFF is the boot-mode mailbox (RR)
FORBIDDEN_CALLS = {0xC0062868: "stores a boot mode in 0xFFFF1FFF, then resets (RR)"}


def fail(msg):
    raise SystemExit(f"armbuild: REFUSED: {msg}")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        fail(f"{cmd[0]} failed:\n{r.stdout}{r.stderr}")


def alloc_nobits(elf):
    """Names of allocated NOBITS sections with a size in an ELF32 little-endian file. objcopy -O binary drops their
    bytes, so their variables would start as erased flash (0xFF), not zero (RR)."""
    with open(elf, "rb") as f:
        d = f.read()
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)

    def sh(i):
        return struct.unpack_from("<10I", d, shoff + i * shentsize)
    strtab = sh(shstrndx)[4]
    out = []
    for i in range(shnum):
        name, typ, flags, _addr, _off, size = sh(i)[:6]
        if typ == SHT_NOBITS and flags & SHF_ALLOC and size:
            out.append(d[strtab + name:d.index(b"\0", strtab + name)].decode())
    return out


def in_local_ram(w):
    return LOCAL_RAM[0] <= w < LOCAL_RAM[1]


def local_ram_words(data):
    """Lint: offsets of aligned image words that point into ARM local RAM, directly or once shifted left by 1-8 bits
    (a base the compiler scales at run time: 0xFFFF1F00 + 16*b compiles to the literal 0x0FFFF1F0, an add and
    lsls #4; a 32-byte stride gives 0x07FFF8F8 and lsls #5; strides up to 256 bytes need up to 8). A shift counts
    only when it drops no set bits (w >> (32 - s) == 0): a scaled base never overflows, while
    a plain negative number such as -32768 (0xFFFF8000 << 1 = 0xFFFF0000) would. It cannot see an address built from
    two or more instructions; a hit may also be a plain number."""
    def hit(w):
        return in_local_ram(w) or any(w >> (32 - s) == 0 and in_local_ram((w << s) & 0xFFFFFFFF) for s in range(1, 9))
    return [i for i in range(0, len(data) - 3, 4) if hit(struct.unpack_from("<I", data, i)[0])]


def forbidden_symbols(syms, addr):
    """Names of the symbols (global or local, read_symbols(with_local=True)) whose value is addr (Thumb bit ignored)."""
    return [n for n, v in syms.items() if v[0] & ~1 == addr]


def site_branches(site, b):
    """Targets of the Thumb BL / BLX pairs in the bytes b at site (every halfword offset; a BLX target is ARM, so
    word-aligned)."""
    out = []
    for i in range(0, len(b) - 3, 2):
        hw1, hw2 = struct.unpack_from("<HH", b, i)
        if hw1 & 0xF800 == 0xF000 and hw2 & 0xE800 == 0xE800:
            hi = hw1 & 0x7FF
            if hi & 0x400:
                hi -= 0x800
            t = site + i + 4 + ((hi << 12) | ((hw2 & 0x7FF) << 1))
            out.append(t if hw2 & 0x1000 else t & ~3)
    return out


def big_frames(dis, limit=256):
    """(address, bytes) of every `sub sp, #N` / `sub sp, sp, #N` above limit in an objdump -d text: -Wstack-usage
    covers C only, this covers .S files too (review M3). A frame built through a register is not seen."""
    out = []
    for m in re.finditer(r"^\s*([0-9a-f]+):.*?\tsubs?(?:\.w)?\s+sp, (?:sp, )?#(0x[0-9a-f]+|\d+)", dis, re.M):
        n = int(m.group(2), 0)
        if n > limit:
            out.append((int(m.group(1), 16), n))
    return out


def check_outdir(outdir):
    """Refuse an OUTDIR inside a git work tree unless it is under <top>/build/arm."""
    real = os.path.realpath(outdir)
    probe = real
    while not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    try:
        r = subprocess.run(["git", "-C", probe, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    except OSError as e:
        fail(f"cannot run git to check OUTDIR: {e}")
    if r.returncode:
        return                      # not in a git work tree
    top = os.path.realpath(r.stdout.strip())
    allowed = os.path.join(top, "build", "arm")
    if (real == top or real.startswith(top + os.sep)) and not real.startswith(allowed + os.sep) and real != allowed:
        fail(f"OUTDIR {outdir} is inside the git tree {top}; use {allowed}/...")


def read_version(seg):
    raw = bytes(seg[armpatch.VERSION_OFF:armpatch.VERSION_OFF + 16]).split(b"\0")[0].rstrip(b" ")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        fail(f"the version text at 0x{armpatch.VERSION_OFF:X} is not ASCII: {raw!r}")
    if not re.fullmatch(r"V\d+\.\d+\.\d+", text):
        fail(f"the version text at 0x{armpatch.VERSION_OFF:X} is {text!r}, not like V1.11.000")
    return text


def build(flash_path, hooks_path, outdir, extra_src=(), allow_no_hooks=False, patch_dir=PATCH_DIR):
    """Build the patch; extra_src: more directories whose *.c / *.S are compiled in (tests); patch_dir: the
    directory with the base sources and patch.ld."""
    check_outdir(outdir)
    stale = os.path.join(outdir, "patch.json")
    if os.path.lexists(stale):
        os.remove(stale)            # never leave an old manifest next to a new (or failed) build
    with open(flash_path, "rb") as f:
        flash = f.read()
    if len(flash) != 0x2000000:
        fail("the flash image must be exactly 32 MiB")
    seg = armfw.segment_from_flash(flash)
    banner = armfw.banner_from_flash(flash)
    ca, cb = armfw.sums(seg, banner)
    firmware = read_version(seg)
    try:
        with open(hooks_path) as f:
            hooks = json.load(f)["hooks"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        fail(f"bad hooks file {hooks_path}: {type(e).__name__}: {e}")
    if not hooks and not allow_no_hooks:
        fail(f"{hooks_path} has no hooks (use --allow-no-hooks to build the image anyway)")
    sky = os.environ.get("FV_SKYCMD") == "1"                   # Sky Command prototype (design notes):
    if sky:                                                    # off, nothing below differs from a release build
        sky_dir = os.path.join(os.path.dirname(os.path.abspath(patch_dir)), "skycmd")
        with open(os.path.join(sky_dir, "hooks.json")) as f:
            sky_hooks = json.load(f)["hooks"]
        # a Sky hook with a release hook's name REPLACES it (the menu walker's bound/wrap for items 657-659)
        over = {h["name"]: h for h in sky_hooks if any(b["name"] == h["name"] for b in hooks)}
        hooks = [over.get(h["name"], h) for h in hooks] + [h for h in sky_hooks if h["name"] not in over]
        if over:
            print(f"armbuild: FV_SKYCMD=1 overrides {sorted(over)}")
        extra_src = (*extra_src, sky_dir)
        print("armbuild: FV_SKYCMD=1 - Sky Command prototype compiled in (NOT a release build)")
    asm = armhook.origsyms(hooks, seg)
    calls = armhook.needed_symbols(hooks)
    sources = []
    for d in (patch_dir, *extra_src):
        sources += sorted(glob.glob(os.path.join(d, "*.c")) + glob.glob(os.path.join(d, "*.S")))
    if not sources:
        fail(f"no sources in {patch_dir}")
    with tempfile.TemporaryDirectory(prefix="armbuild-") as tmp:
        gen = os.path.join(tmp, "gen")                         # generated headers, never in the source tree
        os.makedirs(gen)
        with open(os.path.join(gen, "fv_badge_data.h"), "w") as f:
            f.write(fvbadge.header())                          # the mode badges (Task 9)
        cs_src = fvcs.source()                                 # the call sign table (caller ID step d): the
        cs_text, cs_t, cs_sha = fvcs.header(cs_src)            # fixture unless FV_CS_CSV names the download
        nx_src = fvcs.nx_source()                              # and the NXDN one: the NXDN fixture unless
        nx_text, nx_t, nx_sha = fvcs.nx_header(nx_src)         # FV_NXDN_CSV names the download (or 'none')
        with open(os.path.join(gen, "fv_cs_data.h"), "w") as f:
            f.write(cs_text + nx_text)
        print(f"armbuild: call sign table {os.path.basename(cs_src)} sha256 {cs_sha[:16]}: "
              f"{cs_t['stats']['count']} call signs, {cs_t['stats']['bytes']} bytes")
        print(f"armbuild: NXDN call sign table {os.path.basename(nx_src)} sha256 {nx_sha[:16]}: "
              f"{nx_t['stats']['count']} call signs, {nx_t['stats']['bytes']} bytes")
        cflags = CFLAGS + ["-I", gen] + (["-DFV_SKYCMD", "-I", patch_dir] if sky else [])
        origs = os.path.join(tmp, "orig.s")
        with open(origs, "w") as f:
            f.write(asm)
        objs = []
        for i, src in enumerate(sources + [origs]):
            obj = os.path.join(tmp, f"{i}.o")
            run([CC] + cflags + ["-c", src, "-o", obj])
            objs.append(obj)
        elf = os.path.join(tmp, "patch.elf")
        mp = os.path.join(tmp, "patch.map")
        run([CC] + cflags + ["-Wl,-T," + os.path.join(patch_dir, "patch.ld"), "-Wl,--gc-sections", "-Wl,--use-blx",
                             "-Wl,--orphan-handling=error", "-Wl,--fatal-warnings", "-Wl,-Map," + mp]
            + [f"-Wl,--undefined={c}" for c in calls] + objs + ["-lgcc", "-o", elf])
        binf = os.path.join(tmp, "patch.bin")
        run(["arm-none-eabi-objcopy", "-O", "binary", "--gap-fill", "0xff", elf, binf])
        bad = armhook.abs_notype(elf)
        if bad:
            fail(f"NOTYPE absolute symbols {bad}: declare stock addresses only through .thumb_set (see armhook.py)")
        nob = alloc_nobits(elf)
        if nob:
            fail(f"NOBITS section(s) {nob} in the patch: objcopy drops them and the variables would start as erased "
                 f"flash (0xFF). patch.ld must keep .data PROGBITS (LONG(0) at its start)")
        syms_all = armhook.read_symbols(elf, with_local=True)
        for addr, why in FORBIDDEN_CALLS.items():
            names = forbidden_symbols(syms_all, addr)
            if names:
                fail(f"symbol(s) {names} name 0x{addr:08X}, which the patch must never call: {why}")
        dis = subprocess.run(["arm-none-eabi-objdump", "-d", elf], capture_output=True, text=True).stdout
        for addr, why in FORBIDDEN_CALLS.items():
            if re.search(r"\bblx?\s+%x\b" % addr, dis):
                fail(f"a branch to 0x{addr:08X}, which the patch must never call: {why}")
        big = big_frames(dis)
        if big:
            fail(f"stack frame(s) above 256 bytes ({', '.join(f'{n} B at 0x{a:08X}' for a, n in big[:8])}): the "
                 f"stack usage limit (audit B18) applies to assembly too")
        syms = armhook.read_symbols(elf, with_local=True)
        start = syms.get("__patch_start", (0,))[0]
        if start != CODE_BASE:
            fail(f"image starts at 0x{start:X}, not 0x{CODE_BASE:X}")
        with open(binf, "rb") as f:
            data = f.read()
        lr = local_ram_words(data)
        if lr:
            fail(f"image words at {[hex(CODE_BASE + i) for i in lr[:8]]} point (directly or shifted left by 1-8 bits) into ARM local RAM "
                 f"0x{LOCAL_RAM[0]:08X}-0x{LOCAL_RAM[1] - 1:08X} (boot-mode mailbox 0xFFFF1FFF, RR); if one is a number, "
                 f"not an address, compute it at run time")
        for addr in FORBIDDEN_CALLS:
            for w in (addr, addr | 1):
                if struct.pack("<I", w) in data:
                    fail(f"the image holds the word 0x{w:08X} (a pointer to 0x{addr:08X}): {FORBIDDEN_CALLS[addr]}")
        if not data or len(data) > CODE_LEN:
            fail(f"image size 0x{len(data):X} is empty or exceeds the code space 0x{CODE_LEN:X}")
        if syms["__patch_end"][0] - CODE_BASE != len(data):
            fail("image size does not match __patch_start..__patch_end")
        code = syms["__code_end"][0] - CODE_BASE                  # audit T13: the tail canary
        if code <= 0 or code > TAIL - CODE_BASE:
            fail(f"code and data 0x{code:X} bytes run into the tail canary at 0x{TAIL:08X}")
        if data[TAIL - CODE_BASE:TAIL - CODE_BASE + 4] != b"FVT1":
            fail("tail canary missing at 0x%08X" % TAIL)
        print(f"armbuild: code 0x{code:X} bytes, image 0x{len(data):X} bytes (tail canary at 0x{TAIL:08X})")
        site_list = armhook.sites(hooks, seg, syms)
        for s in site_list:                                       # review M2: new site bytes (bytes hooks above all)
            addr, new = int(s["addr"], 16), bytes.fromhex(s["new"])
            for t in site_branches(addr, new):
                if t & ~1 in FORBIDDEN_CALLS:
                    fail(f"the new bytes at site 0x{addr:08X} branch to 0x{t & ~1:08X}: {FORBIDDEN_CALLS[t & ~1]}")
            for i in range(len(new) - 3):
                w = struct.unpack_from("<I", new, i)[0]
                if in_local_ram(w):
                    fail(f"the new bytes at site 0x{addr:08X} hold the word 0x{w:08X}, which points into ARM local "
                         f"RAM (boot-mode mailbox 0xFFFF1FFF, RR)")
        manifest = {"firmware": firmware, "fw_ca": f"0x{ca:04X}", "fw_cb": f"0x{cb:04X}",
                    "code_space": [[f"0x{CODE_BASE:08X}", f"0x{CODE_LEN:X}"]],
                    "sites": site_list,
                    "blobs": [{"addr": f"0x{CODE_BASE:08X}", "file": "patch.bin",
                               "sha256": hashlib.sha256(data).hexdigest()}]}
        mdata = (json.dumps(manifest, indent=2) + "\n").encode()
        with open(mp, "rb") as f:
            mapdata = f.read()
        with open(elf, "rb") as f:
            elfdata = f.read()
        # self-check on the staged files, before anything reaches OUTDIR
        with open(binf, "wb") as f:
            f.write(data)
        with open(os.path.join(tmp, "patch.json"), "wb") as f:
            f.write(mdata)
        armpatch.apply(seg, armpatch.load(os.path.join(tmp, "patch.json")), banner)
    try:
        os.makedirs(outdir, exist_ok=True)
        for n, d in (("patch.bin", data), ("patch.map", mapdata), ("patch.elf", elfdata), ("patch.json", mdata)):
            armpatch.write_atomic(os.path.join(outdir, n), d, ".armbuild-")      # manifest last
    except OSError as e:
        fail(f"cannot write {outdir}: {e}")
    print(f"{firmware}: patch.bin 0x{len(data):X} bytes at 0x{CODE_BASE:08X}, {len(hooks)} hook(s), {len(manifest['sites'])} site(s); "
          f"CA 0x{ca:04X} CB 0x{cb:04X}; wrote {outdir}")
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("flash")
    ap.add_argument("hooks")
    ap.add_argument("outdir")
    ap.add_argument("--allow-no-hooks", action="store_true", help="build even when HOOKS.json lists no hooks")
    a = ap.parse_args()
    build(a.flash, a.hooks, a.outdir, allow_no_hooks=a.allow_no_hooks)


if __name__ == "__main__":
    main()
