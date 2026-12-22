#!/usr/bin/env python3
"""Build a **synthetic** TH-D74-shaped firmware updater, for testing the web patcher.

No Kenwood code is involved and none is needed. The file this writes is a container with the marker
`TH-D74 Firmware Updater`, a length, and a resource of obfuscated text lines in exactly the format
`tools/fvupdater.py` decodes - the format is described in that tool's own module docstring, which is
where every detail here comes from.

The segments are made to satisfy the real checks, so the real chain runs end to end on it:

* FIRMWARE (0x60200000, 0x280000 bytes) is 0xFF everywhere except the version text at 0xA0, the 78
  byte-patterns the ARM manifest's "sites" look for, and one two-byte word tuned so that the segment's
  16-bit word sum is the manifest's `fw_ca`. The banner carries a second tuning word for `fw_cb`.
  **Those site patterns come out of the manifest we are testing, not out of Kenwood's firmware** - the
  fixture is built to match whatever the manifest asks for, which is the opposite direction.
* DSP (0x60E00000, 1 MiB) is pseudo-random in the two RAM pieces and zero in the DDR piece, which is what
  `tools/fvseg.py` requires: it refuses to overwrite a non-zero byte outside a stub.
* the check-byte, banner, IMAGE DATA and one spare segment are present so the guards that compare them
  before and after have something to compare.

    make_fixture.py OUT.exe [--record-bytes N] [--manifest patch.json] [--break WHAT]

`--break` makes a deliberately bad fixture, to check that the refusal says the right thing:

    version     FIRMWARE version text V1.10.000 and a word sum to match     -> armpatch names the version
    otherver    a different version entirely: other text AND other sums     -> "CA / CB differ", plus the
                                                                               web layer names both versions
    sites       one manifest site's stock bytes replaced                    -> armpatch names the address
    codespace   a non-0xFF byte where the ARM blob has to go                -> armpatch names the blob
    fc          the #FC line does not follow CB + CA + CA                   -> fvupdater refuses the input
    chk         the check-byte record is not FC                             -> fvupdater refuses the input
    dspsum      the DSP CB/CA are not the segment's word sum                -> fvupdater refuses the input
    fwsum       the FIRMWARE CA/CB do not follow the word-sum rule          -> fvupdater refuses the input
    nonzero     a non-zero byte in the DSP module window                    -> fvseg refuses to overwrite
    lowseg      a segment below flash 0x200000                              -> fvupdater refuses the input
    noresource  the marker and length are absent                           -> "not a TH-D74 updater"
    nodsp       no segment at 0x60E00000                                    -> "no segment at ..."

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "payload", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))

import armfw        # noqa: E402
import armpatch     # noqa: E402
import fvseg        # noqa: E402
import fvupdater    # noqa: E402

MARK = b"TH-D74 Firmware Updater"
TUNE_OFF = 0x200                 # a FIRMWARE offset outside every site span and outside the code space


# --------------------------------------------------------------------------- the obfuscated resource

def enc_tokens(lines):
    """lines: [(first char, plain bytes)] -> the resource bytes, with one running key for the stream."""
    c = d = 39
    out = []
    for first, p in lines:
        s = [first]
        for k, b in enumerate(p, 1):
            s.append("%02X" % (((b + c) & 0xFF) ^ ((k & 1) * 0xFF)))
            c = (c + d) & 0xFF
        out.append("".join(s))
    return ("\r\n".join(out) + "\r\n").encode("ascii")


def hdr(key, value):
    return ("$", f"${key}={value}".encode("latin1"))


def records(data, nbytes):
    """Type-04 block records and type-00 data records covering every byte of data."""
    out, block = [], None
    for off in range(0, len(data), nbytes):
        b = off >> 16
        if b != block:
            out.append(("0", fvupdater.hexrec(struct.pack(">H", b), 0, 4)))
            block = b
        n = min(nbytes, len(data) - off, 0x10000 - (off & 0xFFFF))
        out.append(("0", fvupdater.hexrec(data[off:off + n], off & 0xFFFF, 0)))
    out.append(("0", fvupdater.hexrec(b"", 0, 1)))
    return out


def segment(sa, et, data, cl, cb, ca, nbytes, va='""'):
    lines = [("$", b"$ST"),
             hdr("SA", f"0x{sa:08X}"), hdr("DU", f"0x{len(data):08X}"), hdr("DC", f"0x{len(data):08X}"),
             hdr("TT", '"0F 00 00 00 00 00 00 00"'), hdr("CS", "0x00000000"),
             hdr("VS", "0x000000A0"), hdr("VL", "0x000F"),
             hdr("DL", f"0x{len(data):08X}"), hdr("EL", f"0x{len(data):08X}"), hdr("ET", str(et)),
             hdr("EM", "23"), hdr("CT", "10"), hdr("CL", f"0x{cl:08X}"),
             hdr("CB", f"0x{cb:04X}"), hdr("CA", f"0x{ca:04X}"), hdr("VA", va)]
    lines += records(data, nbytes)
    lines.append(("$", b"$ED"))
    return lines


# ------------------------------------------------------------------------------------ the segments

def firmware_segment(m, break_what):
    """0x280000 bytes that the manifest accepts (or, with --break, deliberately does not)."""
    seg = bytearray(b"\xff" * armfw.FW_LEN)
    version = "V1.10.000" if break_what in ("version", "otherver") else (m["firmware"] or "V1.11.000")
    seg[armpatch.VERSION_OFF:armpatch.VERSION_OFF + len(version)] = version.encode()
    spans = []
    for addr, stock, _new in m["sites"]:
        off = armfw.ddr_to_seg(addr, len(stock))
        seg[off:off + len(stock)] = stock
        spans.append((off, len(stock)))
    if break_what == "sites":
        off, n = sorted(spans)[0]
        seg[off:off + n] = bytes((b ^ 0x5A) for b in seg[off:off + n])
    if break_what == "codespace":
        a, n = m["code_space"][0]
        seg[armfw.ddr_to_seg(a, 1)] = 0x00
    for off, n in spans:
        if off <= TUNE_OFF < off + n or off <= TUNE_OFF + 1 < off + n:
            raise SystemExit(f"make_fixture: the tuning word at 0x{TUNE_OFF:X} collides with a site")
    for a, n in m["code_space"]:
        o = armfw.ddr_to_seg(a, n)
        if o <= TUNE_OFF < o + n:
            raise SystemExit(f"make_fixture: the tuning word at 0x{TUNE_OFF:X} is inside the code space")
    # CA = word sum of the segment: solve for the tuning word
    want_ca, want_cb = m["fw_ca"], m["fw_cb"]
    if break_what == "otherver":
        want_ca, want_cb = (want_ca ^ 0x1234) & 0xFFFF, (want_cb ^ 0x1234) & 0xFFFF
    seg[TUNE_OFF:TUNE_OFF + 2] = b"\x00\x00"
    ca0 = armfw.sum16(seg)
    struct.pack_into("<H", seg, TUNE_OFF, (want_ca - ca0) & 0xFFFF)
    assert armfw.sum16(seg) == want_ca
    # CB = the same with the banner in place: solve for a tuning word in the banner
    banner = bytearray(b"FrankenVerter test fixture\x00\x00\x00\x00\x00\x00")
    assert len(banner) == armfw.BANNER_LEN
    banner[-2:] = b"\x00\x00"
    cb0 = armfw.sums(bytes(seg), bytes(banner))[1]
    struct.pack_into("<H", banner, armfw.BANNER_LEN - 2, (want_cb - cb0) & 0xFFFF)
    ca, cb = armfw.sums(bytes(seg), bytes(banner))
    assert (ca, cb) == (want_ca, want_cb), f"0x{ca:04X}/0x{cb:04X} != 0x{want_ca:04X}/0x{want_cb:04X}"
    return bytes(seg), bytes(banner)


def dsp_segment(break_what):
    """1 MiB: pseudo-random in the two RAM pieces, zero in the DDR piece fvseg puts the module in."""
    rnd = random.Random(0x74D7)
    seg = bytearray(rnd.randbytes(0x60000) + bytes(0xA0000))
    assert len(seg) == fvseg.SEG2_LEN
    if break_what == "nonzero":
        seg[fvseg.seg_off(0xC2025AA0, 1)] = 0x01
    return bytes(seg)


def build(manifest_path, nbytes, break_what):
    m = armpatch.load(manifest_path)
    fw, banner = firmware_segment(m, break_what)
    dsp = dsp_segment(break_what)
    img = bytes(random.Random(1).randbytes(0x1000))
    spare = bytes(random.Random(2).randbytes(0x800))

    fw_ca, fw_cb = armfw.sums(fw, banner)
    dsp_sum = fvupdater.sum16(dsp, fvseg.SEG2_LEN)
    img_ca = fvupdater.sum16(img, len(img))
    fc = (fw_cb + img_ca + dsp_sum) & 0xFFFF
    if break_what == "fc":
        fc = (fc + 1) & 0xFFFF
    fcb = struct.pack("<H", (fc + 1) & 0xFFFF if break_what == "chk" else fc)
    chk_sum = fvupdater.sum16(fcb, 0x10000)
    if break_what == "fwsum":
        fw_ca = (fw_ca + 1) & 0xFFFF
    if break_what == "dspsum":
        dsp_sum = (dsp_sum + 1) & 0xFFFF

    lines = [("$", b"#HV=0"), ("$", b"#TU=1"), ("$", b"#AF=1"),
             ("$", f"#FC=0x{fc:04X}".encode()), ("$", b'#FV="synthetic fixture"'), ("$", b"#ED"), ("$", b";")]
    va = f'"{(m["firmware"] or "V1.11.000"):<15}"'
    lines += segment(fvupdater.FW_SA, 6, fw, armfw.FW_LEN, fw_cb, fw_ca, nbytes, va)
    lines += segment(fvupdater.IMG_SA, 1, img, len(img), img_ca, img_ca, nbytes)
    if break_what != "nodsp":
        lines += segment(fvupdater.DSP_SA, 3, dsp, fvseg.SEG2_LEN, dsp_sum, dsp_sum, nbytes)
    lines += segment(0x61000000, 5, spare, len(spare), fvupdater.sum16(spare, len(spare)),
                     fvupdater.sum16(spare, len(spare)), nbytes)
    if break_what == "lowseg":
        lines += segment(0x60100000, 5, spare, len(spare), fvupdater.sum16(spare, len(spare)),
                         fvupdater.sum16(spare, len(spare)), nbytes)
    lines += segment(fvupdater.CHK_SA, 0, fcb, 0, chk_sum, chk_sum, nbytes)
    lines += segment(fvupdater.BANNER_SA, 0, banner, 0, fvupdater.sum16(banner, 0x10000),
                     fvupdater.sum16(banner, 0x10000), nbytes)

    res = enc_tokens(lines)
    head = b"MZ synthetic container, not an executable. " + b"\x00" * 64
    if break_what == "noresource":
        return head + b"no firmware resource here" + res[:1000]
    return head + MARK + b" " + struct.pack("<I", len(res)) + res + b"TAIL" * 16


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--record-bytes", type=int, default=128,
                    help="data bytes per record; Kenwood uses 16, which makes a much bigger file")
    ap.add_argument("--manifest", default=os.path.join(HERE, "..", "payload", "patch.json"))
    ap.add_argument("--break", dest="break_what", default=None, help="see the module docstring")
    a = ap.parse_args()
    if not 1 <= a.record_bytes <= 255:
        raise SystemExit("make_fixture: --record-bytes must be 1..255")
    data = build(os.path.abspath(a.manifest), a.record_bytes, a.break_what)
    with open(a.out, "wb") as f:
        f.write(data)
    print(f"wrote {a.out}: {len(data):,} bytes"
          f"{', broken: ' + a.break_what if a.break_what else ''}")


if __name__ == "__main__":
    main()
