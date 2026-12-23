#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Build a TH-D74 firmware updater that carries the Frank Mode DSP program and, optionally, a patched ARM program.

Kenwood's updater (TH-D74_Vxxx_e.exe, a .NET program) embeds its firmware as text lines in a resource that follows
the string "TH-D74 Firmware Updater". TH-D74 emulator chapter 30 decoded all of it:

* Every line is obfuscated with one running key for the whole stream: c = d = 39 at the start, and for byte k of a
  line (from 1) the stored value is ((plain + c) & 0xFF) ^ (0xFF if k is odd), then c += d. The first character
  of a line is not part of the data ('$' for a header line, a padding digit otherwise).
* '#' / '$' lines are text: per segment SA (address), DL / CL (sizes), ET (segment id), CB / CA (checks), VA
  (version), and #FC, the final check bytes. Other lines are Intel HEX records, 16 data bytes each.
* CA = 16-bit little-endian word sum of the segment, padded with 0xFF to CL (to 64 KiB for the two short final
  writes). CB = CA except for FIRMWARE, where the 32-byte banner later written at 0x200040 is included.
  FC = CB(FIRMWARE) + CA(IMAGE DATA) + CA(DSP), written little-endian at 0x200062.

This tool swaps the DSP segment (DATA 00E0, flash 0xE00000) for a new 1 MiB image (tools/fvseg.py, or 'stock' to keep
Kenwood's) and, with --fw, the FIRMWARE segment (ARM program, flash 0x200000) for a new 0x280000-byte one built by
tools/armpatch.py, and with --img the IMAGE DATA segment (picture bank, flash 0x600000) for a new 0x60000-byte one
in which only the power-on splash, picture 592, differs (tools/fvlogo.py, docs/BOOTLOGO.md). It recomputes the
changed segments' CB / CA, FC, the check-byte record and its CB / CA,
re-encrypts with the same key stream (same length: every line keeps its length) and writes a copy of the updater with
the resource replaced in place. It then decodes the copy again and checks every segment: the DSP (and with --fw the
FIRMWARE, with --img the IMAGE DATA) must equal the new image, everything else must be unchanged.

    fvupdater.py [--rx-only] [--fw FW.bin --manifest M.json] [--img SEG1.bin] STOCK.exe SEG2.bin|stock OUT.exe

Guards (nothing is written unless all pass):
* every segment of the copy has the same address, sizes and id as the stock one, and all addresses are at or above
  flash 0x200000: the boot program and the settings area below it are never part of an update;
* the stock file satisfies the check formulas (DSP CA = its word sum; FC = CB + CA + CA; check record = FC), so a
  different updater version with other rules is refused instead of guessed at;
* the new DSP image differs from the stock one only at the stub addresses and in the module window
  0xC2025AA0-0xC209FFE0 (tools/fvseg.py);
* --rx-only: the transmit stubs must be stock;
* --fw: the stock FIRMWARE must follow CA / CB = word sum (banner in CB); the new FIRMWARE must equal the manifest
  (tools/armpatch.py) applied to the stock one, and check_diff must pass; its CA / CB and FC are recomputed. The
  banner records (own segment, non-standard checksums) are never rewritten;
* --img: the stock IMAGE DATA must follow CB = CA = word sum; the new one must be exactly as long as the stock
  segment, must pass tools/fvlogo.py's verify (header, both tables, every picture a complete 8-bit PNG with
  correct CRCs and an inflatable IDAT, 0xFF slot padding, erased tail), must have the same table words, and may
  differ from the stock segment only inside picture 592's slot - the diff is one picture wide (BOOTLOGO section 4);
  its picture 592 must keep the stock width and height. Its CB / CA and FC are recomputed;
* only the DSP data records, the check-byte record, their CB / CA and #FC change (with --fw also the FIRMWARE data
  records and its CB / CA, with --img the IMAGE DATA records and its CB / CA); the exe changes nowhere else;
* the copy decodes back to exactly the intended segments, and FC, the check-byte record and the DSP and check-byte
  CB / CA, recomputed only from the decoded copy, follow the check formulas;
* OUT is none of the input files (the manifest's blob files included); an old OUT is removed first, and OUT is
  written via a new temporary file in its directory and a rename, so a refused run leaves no OUT;
* a missing or unreadable input is refused.

The output contains Kenwood's firmware: keep it local, never commit it. The boot program is never written by an
update, so the stock updater can always put the stock firmware back.
"""
import argparse
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fvseg  # noqa: E402
import fvlogo  # noqa: E402
import armfw  # noqa: E402
import armpatch  # noqa: E402
from armpatch import same_file  # noqa: E402

MARK = b"TH-D74 Firmware Updater"
DSP_SA = 0x60E00000
IMG_SA = 0x60600000
FW_SA = 0x60000000 + armfw.FW_FLASH
BANNER_SA = FW_SA + armfw.BANNER_OFF
CHK_SA = FW_SA + armfw.CHECK_OFF
FLASH_FIRST = 0x60200000     # lowest address an update may write (0x60000000 + flash offset 0x200000)
MODULE_WINDOW = (0xC2025AA0, 0xC209FFE0)
SPLASH = fvlogo.SPLASH       # picture 592, the power-on splash: the one picture --img may change


def fail(msg):
    raise SystemExit(f"fvupdater: REFUSED: {msg}")


def via_armpatch(fn, *args):
    """Call an armpatch function; its refusals become ours (one prefix, not two)."""
    try:
        return fn(*args)
    except SystemExit as e:
        msg, prefix = str(e), "armpatch: REFUSED: "
        fail(msg[len(prefix):] if msg.startswith(prefix) else msg)


def dsp_diff(stock, new):
    """Changed bytes of the DSP image, as (CPU address, length) runs; each must be a stub or in the module window."""
    runs, i = [], 0
    while i < len(new):
        if new[i] != stock[i]:
            j = i
            while j < len(new) and new[j] != stock[j]:
                j += 1
            runs.append((i, j - i))
            i = j
        else:
            i += 1
    out = []
    for off, n in runs:
        for poff, size, base in fvseg.PIECES:
            if poff <= off < poff + size:
                if off + n > poff + size:
                    fail(f"a change crosses seg2 piece boundary at 0x{off:05X}")
                out.append((base + off - poff, n))
    for addr, n in out:
        if not (fvseg.is_stub(addr, n) or MODULE_WINDOW[0] <= addr and addr + n <= MODULE_WINDOW[1]):
            fail(f"DSP change at 0x{addr:08X}+0x{n:X} is neither a stub nor in the module window")
    return out


def via_fvlogo(fn, *args):
    """Call a tools/fvlogo.py function; its refusals become ours."""
    try:
        return fn(*args)
    except SystemExit as e:
        msg = str(e)
        fail(msg[len("fvlogo: "):] if msg.startswith("fvlogo: ") else msg)


def img_sound(data, what):
    """The bank must parse and pass everything tools/fvlogo.py verify checks; returns the parsed bank."""
    b = via_fvlogo(fvlogo.Bank, bytes(data), 0, what)
    bad = via_fvlogo(fvlogo.problems, b)
    if bad:
        fail(f"{what} is not a valid bank (fvlogo verify): {'; '.join(bad[:3])}"
             f"{f' (+{len(bad) - 3} more)' if len(bad) > 3 else ''}")
    return b


def img_diff(stock, new):
    """Check a new IMAGE DATA segment against the stock one; return (slot start, slot end, bytes changed).

    The new segment must be a sound bank by tools/fvlogo.py's own verify, the same length, and differ from the
    stock one only inside picture 592's slot. Every offset in the bank is absolute, so a change anywhere else (a
    table word, another picture, the palettes, the erased tail) would mean something moved: refused."""
    if len(new) != len(stock):
        fail(f"the IMAGE DATA file is {len(new)} bytes; the stock segment is {len(stock)}")
    sb = via_fvlogo(fvlogo.Bank, bytes(stock), 0, "the stock IMAGE DATA")
    nb = img_sound(new, "the new IMAGE DATA")
    si, ni = via_fvlogo(sb.info, SPLASH), via_fvlogo(nb.info, SPLASH)
    if (sb.used, sb.one, sb.itab, sb.ptab, sb.images, sb.palettes) != \
            (nb.used, nb.one, nb.itab, nb.ptab, nb.images, nb.palettes):
        fail("the new IMAGE DATA's header words or tables differ from the stock ones")
    off, end = sb.slot(SPLASH)
    diff = [i for i in range(len(new)) if new[i] != stock[i]] if new != stock else []
    if diff and (diff[0] < off or diff[-1] >= end):
        out = [i for i in diff if not off <= i < end]
        fail(f"the new IMAGE DATA differs from the stock outside picture {SPLASH}'s slot "
             f"0x{off:05X}-0x{end:05X} (first at 0x{out[0]:05X}, {len(out)} bytes)")
    if (ni["w"], ni["h"]) != (si["w"], si["h"]):
        fail(f"picture {SPLASH} is {ni['w']}x{ni['h']}; the stock one is {si['w']}x{si['h']}")
    return off, end, len(diff)


def resource(exe):
    off = exe.index(MARK) + len(MARK) + 1
    n, = struct.unpack_from("<I", exe, off)
    return off + 4, n


def decode(stream):
    """Tokens of the resource as (start, text, plain bytes)."""
    c = d = 39
    out = []
    for m in re.finditer(rb"\S+", stream):
        t = m.group().decode("ascii")
        p = bytearray()
        for k in range(1, (len(t) - 1) // 2 + 1):
            v = int(t[2 * k - 1:2 * k + 1], 16) ^ ((k & 1) * 0xFF)
            p.append((v - c) & 0xFF)
            c = (c + d) & 0xFF
        out.append((m.start(), t, bytes(p)))
    return out


def encode(tokens, plains):
    """Re-encrypt: same first characters, same lengths, same key stream."""
    c = d = 39
    out = []
    for (start, t, _), p in zip(tokens, plains):
        s = [t[0]]
        for k, b in enumerate(p, 1):
            s.append("%02X" % (((b + c) & 0xFF) ^ ((k & 1) * 0xFF)))
            c = (c + d) & 0xFF
        s = "".join(s)
        if len(s) != len(t):
            raise SystemExit("fvupdater: a line changed length")
        out.append((start, s))
    return out


def sum16(b, size):
    b = bytes(b) + b"\xff" * (size - len(b))
    return sum(struct.unpack(f"<{size // 2}H", b[:size])) & 0xFFFF


def hexrec(payload, addr, typ):
    body = bytes([len(payload), addr >> 8, addr & 0xFF, typ]) + payload
    return body + bytes([(-sum(body)) & 0xFF])


def segments(tokens):
    """Header records and data records of each segment, in stream order."""
    segs, cur = [], None
    for i, (_, t, p) in enumerate(tokens):
        if t[0] == "$":
            s = p.decode("latin1")
            if s == "$ST":
                cur = {"hdr": {}, "hidx": {}, "data": []}
                segs.append(cur)
            elif cur is not None and "=" in s:
                k, v = s[1:].split("=", 1)
                cur["hdr"][k] = v
                cur["hidx"][k] = i
        elif t[0] not in "#;" and cur is not None and p[:1] != b"":
            cur["data"].append(i)
    return segs


def image(tokens, seg, strict=False):
    """Flat image of a segment from its records (type 04 sets the 64 KiB block). strict: check every data
    record's checksum (the stock check-byte and banner records do not all pass: Kenwood's generator)."""
    size = int(seg["hdr"]["DL"], 16)
    img = bytearray(b"\xff" * size)
    block = 0
    for i in seg["data"]:
        p = tokens[i][2]
        n, a, typ = p[0], p[1] << 8 | p[2], p[3]
        if strict and typ == 0 and (sum(p) & 0xFF) != 0:
            raise SystemExit(f"fvupdater: record checksum error at token {i}")
        if typ == 4:   # the two short final segments' type-04 records carry checksum 7a (as if over 0x6020): stock
            block = p[4] << 8 | p[5]
        elif typ == 0:
            img[block * 0x10000 + a:block * 0x10000 + a + n] = p[4:4 + n]
    return img


def main():
    ap = argparse.ArgumentParser(description="Build a TH-D74 updater with a new DSP segment and, with --fw, a new "
                                             "FIRMWARE segment (see the module doc).")
    ap.add_argument("--rx-only", action="store_true", help="refuse unless the transmit stubs are stock")
    ap.add_argument("stock")
    ap.add_argument("--fw", help="new FIRMWARE segment (0x280000 bytes); needs --manifest")
    ap.add_argument("--manifest", help="ARM patch manifest the new FIRMWARE must be built from")
    ap.add_argument("--img", help="new IMAGE DATA segment (0x60000 bytes; only picture 592, the power-on splash, "
                                  "may differ from stock - tools/fvlogo.py replace)")
    ap.add_argument("seg2", help="new DSP segment 2 file, or 'stock' to keep Kenwood's")
    ap.add_argument("out")
    args = ap.parse_args()

    # OUT must not be any input (the manifest's blob files included); then a stale OUT is removed before anything
    # else, so a refused run leaves no OUT
    if not args.out:
        fail("empty out path")
    inputs = [args.stock] + [x for x in (args.fw, args.manifest, args.img) if x is not None]
    if args.seg2 != "stock":
        inputs.append(args.seg2)
    if args.manifest:
        inputs += armpatch.blob_paths(args.manifest)
    for x in inputs:
        if same_file(args.out, x):
            fail(f"the output {args.out} is the input {x}")
    if os.path.lexists(args.out):
        try:
            os.remove(args.out)
        except OSError as e:
            fail(f"cannot remove the old {args.out}: {e}")
    for name in ("stock", "seg2", "fw", "manifest", "img"):
        v = getattr(args, name)
        if v is not None and not v:
            fail(f"empty {name} path")

    def read_input(path, what):
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError as e:
            fail(f"cannot read the {what} {path}: {e}")

    # read and check every input before the (slow) decode
    if (args.fw is None) != (args.manifest is None):
        fail("--fw and --manifest go together")
    exe0 = read_input(args.stock, "stock updater")
    seg2_in = None if args.seg2 == "stock" else read_input(args.seg2, "DSP segment")
    newfw = m = None
    if args.fw is not None:
        newfw = read_input(args.fw, "FIRMWARE file")
        if len(newfw) != armfw.FW_LEN:
            fail("the FIRMWARE file must be exactly 0x280000 bytes")
        m = via_armpatch(armpatch.load, args.manifest)
    newimg = None
    if args.img is not None:
        newimg = read_input(args.img, "IMAGE DATA file")
        if len(newimg) != fvlogo.SEG_LEN:
            fail(f"the IMAGE DATA file must be exactly 0x{fvlogo.SEG_LEN:X} bytes, not 0x{len(newimg):X}")
        img_sound(newimg, "the new IMAGE DATA")                 # before the slow decode; again against stock below

    exe = bytearray(exe0)
    try:
        r0, rn = resource(exe)
    except (ValueError, struct.error):
        fail(f"{args.stock} is not a TH-D74 firmware updater (no resource after {MARK.decode()!r})")
    tokens = decode(bytes(exe[r0:r0 + rn]))
    segs = segments(tokens)
    by_sa = {int(s["hdr"]["SA"], 16): s for s in segs}
    if len(by_sa) != len(segs):
        fail("two segments share an address")
    for sa in by_sa:
        if sa < FLASH_FIRST:
            fail(f"the stock file writes below flash 0x200000 (0x{sa:08X}): not an updater this tool knows")
    for sa in (FW_SA, IMG_SA, DSP_SA, CHK_SA, BANNER_SA):
        if sa not in by_sa:
            fail(f"no segment at 0x{sa:08X}")
    fw, img_seg, dsp, chk = by_sa[FW_SA], by_sa[IMG_SA], by_sa[DSP_SA], by_sa[CHK_SA]
    stock = {sa: image(tokens, s) for sa, s in by_sa.items()}
    new = bytes(stock[DSP_SA]) if seg2_in is None else seg2_in
    if len(new) != int(dsp["hdr"]["DL"], 16):
        fail("the DSP image must be exactly DL bytes")
    if int(fw["hdr"]["DL"], 16) != armfw.FW_LEN or int(by_sa[BANNER_SA]["hdr"]["DL"], 16) != armfw.BANNER_LEN:
        fail("the FIRMWARE segment is not 0x280000 bytes or the banner segment not 0x20 bytes")

    # the stock file must follow the rules this tool relies on
    fc_tok = [i for i, (_, _, p) in enumerate(tokens) if p.startswith(b"#FC=")]
    if len(fc_tok) != 1:
        fail("expected one #FC line")
    fc0 = int(tokens[fc_tok[0]][2][4:].decode(), 16)
    dsp0 = sum16(stock[DSP_SA], int(dsp["hdr"]["CL"], 16))
    if dsp0 != int(dsp["hdr"]["CA"], 16) or dsp0 != int(dsp["hdr"]["CB"], 16):
        fail("stock DSP CB/CA is not the word sum")
    if (int(fw["hdr"]["CB"], 16) + int(img_seg["hdr"]["CA"], 16) + dsp0) & 0xFFFF != fc0:
        fail("stock FC is not CB(FIRMWARE) + CA(IMAGE) + CA(DSP)")
    if bytes(stock[CHK_SA][:2]) != struct.pack("<H", fc0):
        fail("stock check-byte record is not FC")
    img_cl = int(img_seg["hdr"]["CL"], 16)
    img0 = sum16(stock[IMG_SA], img_cl)
    if args.img is not None and (img0 != int(img_seg["hdr"]["CA"], 16) or img0 != int(img_seg["hdr"]["CB"], 16)):
        fail("stock IMAGE DATA CB/CA is not the word sum")
    # V1.11 says DL = 0x58000 for IMAGE DATA, but its records cover the whole 0x60000 (CL = EL), which is the
    # bank's own size: every byte of a new bank has a record to travel in.
    if args.img is not None and (img_cl != fvlogo.SEG_LEN or len(stock[IMG_SA]) != fvlogo.SEG_LEN):
        fail(f"the stock IMAGE DATA records do not cover exactly 0x{fvlogo.SEG_LEN:X} bytes")
    if args.img is None:
        newimg = bytes(stock[IMG_SA])
        img_change = None
    else:
        img_change = img_diff(bytes(stock[IMG_SA]), newimg)
    banner = bytes(stock[BANNER_SA][:armfw.BANNER_LEN])
    if armfw.sums(bytes(stock[FW_SA]), banner) != (int(fw["hdr"]["CA"], 16), int(fw["hdr"]["CB"], 16)):
        fail("stock FIRMWARE CA / CB do not follow the word-sum rule (banner in CB)")
    if args.fw is None:
        newfw = bytes(stock[FW_SA])
    else:
        if (m["fw_ca"], m["fw_cb"]) != (int(fw["hdr"]["CA"], 16), int(fw["hdr"]["CB"], 16)):
            fail("the manifest is for another firmware version")
        via_armpatch(armpatch.check_diff, bytes(stock[FW_SA]), newfw, m)
        if newfw != bytes(via_armpatch(armpatch.apply, bytes(stock[FW_SA]), m, banner)):
            fail("the FIRMWARE file is not exactly the manifest applied to the stock FIRMWARE")

    changes = dsp_diff(stock[DSP_SA], new)
    tx_ranges = [(t, n) for t, n in fvseg.STUBS if t in fvseg.TX_STUBS]
    tx = [(ad, n) for ad, n in changes if any(t <= ad < t + ln for t, ln in tx_ranges)]
    if args.rx_only and tx:
        fail("--rx-only, but transmit stubs differ from stock: " + ", ".join(f"0x{ad:08X}" for ad, _ in tx))

    plains = [p for _, _, p in tokens]

    def set_hdr(seg, key, value):
        i = seg["hidx"][key]
        old = plains[i].decode("latin1")
        s = f"${key}={value}"
        if len(s) != len(old):
            raise SystemExit(f"fvupdater: {key} would change length")
        plains[i] = s.encode("latin1")

    def put_records(seg, data):
        """Rewrite a segment's existing data records from a flat image (records are never added)."""
        block = 0
        for i in seg["data"]:
            p = plains[i]
            n, a, typ = p[0], p[1] << 8 | p[2], p[3]
            if typ == 4:
                block = p[4] << 8 | p[5]
            elif typ == 0:
                o = block * 0x10000 + a
                plains[i] = hexrec(data[o:o + n], a, 0)

    put_records(dsp, new)
    dsp_sum = sum16(new, int(dsp["hdr"]["CL"], 16))
    set_hdr(dsp, "CB", f"0x{dsp_sum:04X}")
    set_hdr(dsp, "CA", f"0x{dsp_sum:04X}")

    fw_ca, fw_cb = int(fw["hdr"]["CA"], 16), int(fw["hdr"]["CB"], 16)
    if args.fw is not None:
        put_records(fw, newfw)
        fw_ca, fw_cb = armfw.sums(newfw, banner)
        set_hdr(fw, "CA", f"0x{fw_ca:04X}")
        set_hdr(fw, "CB", f"0x{fw_cb:04X}")

    img_ca = int(img_seg["hdr"]["CA"], 16)
    if args.img is not None:
        put_records(img_seg, newimg)
        img_ca = sum16(newimg, img_cl)
        set_hdr(img_seg, "CB", f"0x{img_ca:04X}")
        set_hdr(img_seg, "CA", f"0x{img_ca:04X}")

    fc = (fw_cb + img_ca + dsp_sum) & 0xFFFF
    for i, p in enumerate(plains):
        if p.startswith(b"#FC="):
            plains[i] = f"#FC=0x{fc:04X}".encode()
    fcb = struct.pack("<H", fc)
    for i in chk["data"]:
        p = plains[i]
        if p[3] == 0:
            plains[i] = hexrec(fcb, p[1] << 8 | p[2], 0)
    chk_sum = sum16(fcb, 0x10000)
    set_hdr(chk, "CB", f"0x{chk_sum:04X}")
    set_hdr(chk, "CA", f"0x{chk_sum:04X}")

    allowed = set(dsp["data"]) | set(chk["data"]) | set(fc_tok)
    allowed |= {dsp["hidx"]["CB"], dsp["hidx"]["CA"], chk["hidx"]["CB"], chk["hidx"]["CA"]}
    if args.fw is not None:
        allowed |= set(fw["data"]) | {fw["hidx"]["CA"], fw["hidx"]["CB"]}
    if args.img is not None:
        allowed |= set(img_seg["data"]) | {img_seg["hidx"]["CA"], img_seg["hidx"]["CB"]}
    for i, (_, _, p) in enumerate(tokens):
        if plains[i] != p and i not in allowed:
            fail(f"token {i} would change and is not a DSP / check-byte (with --fw: FIRMWARE, with --img: IMAGE "
                 f"DATA) record or header")

    for start, s in encode(tokens, plains):
        exe[r0 + start:r0 + start + len(s)] = s.encode("ascii")
    if len(exe) != len(exe0) or exe[:r0] != exe0[:r0] or exe[r0 + rn:] != exe0[r0 + rn:]:
        fail("the exe changed outside the firmware resource")

    # check the copy from scratch, before writing anything
    t2 = decode(bytes(exe[r0:r0 + rn]))
    segs2 = segments(t2)
    s2 = {int(s["hdr"]["SA"], 16): s for s in segs2}
    if len(segs2) != len(segs) or set(s2) != set(by_sa):
        fail("the copy's segment list differs")
    lines = []
    for sa, s in s2.items():
        for k in ("DL", "CL", "EL", "ET", "DU", "DC"):
            if s["hdr"].get(k) != by_sa[sa]["hdr"].get(k):
                fail(f"segment 0x{sa:08X} header {k} changed")
        got = image(t2, s, strict=sa in (DSP_SA, FW_SA) or (sa == IMG_SA and args.img is not None))
        want = {DSP_SA: new, CHK_SA: fcb, FW_SA: newfw, IMG_SA: newimg}.get(sa, stock[sa])
        if bytes(got[:len(want)]) != bytes(want):
            fail(f"segment 0x{sa:08X} does not decode to the intended bytes")
        fresh = sa == CHK_SA or (sa == DSP_SA and new != bytes(stock[DSP_SA])) or \
            (sa == FW_SA and args.fw is not None) or (sa == IMG_SA and newimg != bytes(stock[IMG_SA]))
        lines.append(f"0x{sa:08X} ET={s['hdr']['ET']:>2} CB={s['hdr']['CB']} CA={s['hdr']['CA']} ok"
                     f"{' (new)' if fresh else ' (stock, unchanged)'}")
    if args.fw is not None and (int(s2[FW_SA]["hdr"]["CA"], 16), int(s2[FW_SA]["hdr"]["CB"], 16)) != \
            armfw.sums(bytes(image(t2, s2[FW_SA])), bytes(image(t2, s2[BANNER_SA])[:armfw.BANNER_LEN])):
        fail("the copy's FIRMWARE CA / CB do not match its bytes")

    # independent final check: the check formulas, recomputed only from the decoded copy
    def hv(sa, key):
        return int(s2[sa]["hdr"][key], 16)

    fc2 = (hv(FW_SA, "CB") + hv(IMG_SA, "CA") + hv(DSP_SA, "CA")) & 0xFFFF
    fc_lines = [p for _, _, p in t2 if p.startswith(b"#FC=")]
    if len(fc_lines) != 1 or int(fc_lines[0][4:].decode(), 16) != fc2:
        fail("the copy's #FC line is not CB(FIRMWARE) + CA(IMAGE) + CA(DSP)")
    if bytes(image(t2, s2[CHK_SA])[:2]) != struct.pack("<H", fc2):
        fail("the copy's check-byte record is not its FC")
    dsp2 = sum16(image(t2, s2[DSP_SA]), hv(DSP_SA, "CL"))
    if hv(DSP_SA, "CA") != dsp2 or hv(DSP_SA, "CB") != dsp2:
        fail("the copy's DSP CA / CB are not its word sum")
    if args.img is not None:
        img2 = image(t2, s2[IMG_SA])
        if bytes(img2) != newimg or hv(IMG_SA, "CA") != sum16(img2, hv(IMG_SA, "CL")) or \
                hv(IMG_SA, "CB") != hv(IMG_SA, "CA"):
            fail("the copy's IMAGE DATA CA / CB are not its word sum")
        img_diff(bytes(stock[IMG_SA]), bytes(img2))            # the decoded copy, checked again from scratch
    chk2 = sum16(struct.pack("<H", fc2), 0x10000)
    if hv(CHK_SA, "CA") != chk2 or hv(CHK_SA, "CB") != chk2:
        fail("the copy's check-byte CA / CB are not the word sum of its FC")

    try:
        armpatch.write_atomic(args.out, exe, ".fvupdater-")
    except OSError as e:
        fail(f"cannot write {args.out}: {e}")
    print("\n".join(lines))
    print(f"DSP changes: {len(changes)} runs, {sum(n for _, n in changes)} bytes; transmit stubs "
          f"{'FRANK' if tx else 'stock'}")
    if img_change is not None:
        off, end, n = img_change
        print(f"IMAGE DATA: picture {SPLASH} (slot 0x{off:05X}-0x{end:05X}), {n} bytes changed, nothing outside "
              f"the slot; sum 0x{img_ca:04X} (stock 0x{img0:04X})")
    print(f"FC 0x{fc:04X} (stock 0x{fc0:04X}), DSP sum 0x{dsp_sum:04X}; wrote {args.out}")

if __name__ == "__main__":
    main()
