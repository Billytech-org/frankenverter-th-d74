#!/usr/bin/env python3
"""armpatch.py - apply a Frank Mode ARM patch manifest to the TH-D74 FIRMWARE.

    armpatch.py FLASH.bin MANIFEST.json OUT.bin    patch a copy of a 32 MiB flash image (FIRMWARE at 0x200000)

Manifest (JSON): "fw_ca" / "fw_cb" bind it to one firmware version (the stock CA / CB), and a non-empty "firmware"
must be the version text at segment offset 0xA0 (V1.11: "V1.11.000"); "sites" change bytes in
place and must find their "stock" bytes; a blob's optional "sha256" must match its file; "blobs" are files placed only inside "code_space" windows, onto 0xFF bytes.
Every window lies inside FIRMWARE in DDR (0xC0000100-0xC027FFFF); nothing outside FIRMWARE can be carried by an
update.
Windows and blobs never touch the first 0x100 segment bytes; the flash CLI rewrites FC (0x62) from the new CB.
tools/fvupdater.py requires its --fw file to equal apply(stock, m, banner); check_diff() is a second guard (length,
header, windows, code-space changes only on stock 0xFF) and does not check site contents.
The CLI refuses an OUT that is the flash image, the manifest or a blob file, and writes OUT via a temporary file
in its directory and a rename.
Outputs contain Kenwood's firmware: keep them in build/, never commit them.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import armfw  # noqa: E402

HEADER_END = armfw.DDR_BASE + 0x100
VERSION_OFF = 0xA0          # FIRMWARE header VS: the version text ("V1.11.000      ")


def fail(msg):
    raise SystemExit(f"armpatch: REFUSED: {msg}")


def same_file(a, b):
    """True when a and b name the same file (same absolute path, or samefile when both exist; True if unsure)."""
    if os.path.abspath(a) == os.path.abspath(b):
        return True
    try:
        return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return True


def write_atomic(path, data, prefix):
    """Write data to path via a new temporary file in its directory and os.replace; the temporary file is removed
    on any failure. Raises OSError."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=prefix, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)     # mkstemp makes 0600; give the output the usual permissions
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None and os.path.lexists(tmp):
            os.remove(tmp)


def _int(v):
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise ValueError(f"not a number: {v!r}")
    return v if isinstance(v, int) else int(v, 0)


def _hex(v):
    if not isinstance(v, str):
        raise ValueError(f"not a hex string: {v!r}")
    return bytes.fromhex(v)


def blob_path(file, base):
    """Where a blob "file" entry points: absolute as given, otherwise relative to base."""
    return file if os.path.isabs(file) else os.path.join(base, file)


def blob_paths(path, base=None):
    """Resolved blob file paths a manifest names, without validating it (what can be read; [] if nothing).

    Lets a caller keep its output away from every file load() would read, before load() runs.
    """
    base = base or os.path.dirname(os.path.abspath(path))
    try:
        with open(path) as f:
            m = json.load(f)
        return [blob_path(b["file"], base) for b in m.get("blobs", [])
                if isinstance(b, dict) and isinstance(b.get("file"), str)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def _parse(path, base):
    with open(path) as f:
        m = json.load(f)
    if not isinstance(m, dict):
        raise ValueError("manifest is not a JSON object")
    out = {"fw_ca": _int(m["fw_ca"]), "fw_cb": _int(m["fw_cb"]), "firmware": str(m.get("firmware", "")),
           "code_space": [], "sites": [], "blobs": []}
    for a, n in m.get("code_space", []):
        a, n = _int(a), _int(n)
        if a < 0 or n < 1:
            raise ValueError(f"code_space window 0x{a:X}+{n}: address must be >= 0 and length >= 1")
        out["code_space"].append((a, n))
    for s in m.get("sites", []):
        stock, new, a = _hex(s["stock"]), _hex(s["new"]), _int(s["addr"])
        if a < 0 or len(stock) != len(new) or not stock:
            raise ValueError(f"site 0x{a:X}: address must be >= 0, stock and new the same, non-zero length")
        out["sites"].append((a, stock, new))
    for b in m.get("blobs", []):
        if not isinstance(b["file"], str):
            raise ValueError("blob file is not a string")
        f = blob_path(b["file"], base)
        a = _int(b["addr"])
        with open(f, "rb") as fh:
            data = fh.read()
        if a < 0 or not data:
            raise ValueError(f"blob {b['file']}: address must be >= 0 and the file non-empty")
        if "sha256" in b and (not isinstance(b["sha256"], str)
                              or hashlib.sha256(data).hexdigest() != b["sha256"].lower()):
            raise ValueError(f"blob {b['file']}: sha256 does not match")
        out["blobs"].append((a, data))
    return out


def load(path, base=None):
    """Manifest with numbers parsed and blob files read (relative to base, default the manifest's directory)."""
    base = base or os.path.dirname(os.path.abspath(path))
    try:
        out = _parse(path, base)
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as e:
        fail(f"bad manifest {path}: {type(e).__name__}: {e}")
    for addr, n in windows(out):
        if not (HEADER_END <= addr and addr + n <= armfw.DDR_BASE + armfw.FW_LEN):
            fail(f"window 0x{addr:08X}+0x{n:X} is not inside FIRMWARE after its header (0x{HEADER_END:08X}-)")
    for addr, data in out["blobs"]:
        if not (HEADER_END <= addr and addr + len(data) <= armfw.DDR_BASE + armfw.FW_LEN):
            fail(f"blob 0x{addr:08X}+0x{len(data):X} is not inside FIRMWARE after its header")
    spans = sorted((a, len(st)) for a, st, _ in out["sites"])
    for (a1, n1), (a2, _) in zip(spans, spans[1:]):
        if a1 + n1 > a2:
            fail(f"sites at 0x{a1:08X} and 0x{a2:08X} overlap")
    return out


def windows(m):
    return [(a, len(st)) for a, st, _ in m["sites"]] + list(m["code_space"])


def _mask(wins):
    mask = bytearray(armfw.FW_LEN)
    for a, n in wins:
        off = armfw.ddr_to_seg(a, n)
        mask[off:off + n] = b"\x01" * n
    return mask


def allowed_mask(m):
    """1 for every segment offset inside a site span or a code-space window (adjacent windows join)."""
    return _mask(windows(m))


def apply(seg, m, banner):
    """New FIRMWARE segment bytes; the input is not changed."""
    if len(seg) != armfw.FW_LEN:
        fail("FIRMWARE segment must be 0x280000 bytes")
    if armfw.sums(seg, banner) != (m["fw_ca"], m["fw_cb"]):
        fail(f"the input FIRMWARE is not the manifest's {m['firmware'] or 'version'} (CA / CB differ)")
    if m["firmware"]:
        want = m["firmware"].encode("utf-8")
        got = bytes(seg[VERSION_OFF:VERSION_OFF + len(want)])
        if got != want:
            fail(f"the input FIRMWARE's version text at 0x{VERSION_OFF:X} is {got!r}, not the manifest's "
                 f"{m['firmware']!r}")
    new = bytearray(seg)
    code = _mask(m["code_space"])
    taken = []
    for addr, stock, data in m["sites"]:
        off = armfw.ddr_to_seg(addr, len(stock))
        if bytes(seg[off:off + len(stock)]) != stock:
            fail(f"site 0x{addr:08X}: stock bytes differ")
        new[off:off + len(data)] = data
        taken.append((addr, len(data)))
    for addr, data in m["blobs"]:
        off = armfw.ddr_to_seg(addr, len(data))
        if not all(code[off:off + len(data)]):
            fail(f"blob 0x{addr:08X}+0x{len(data):X} is not entirely inside the code space")
        if any(a < addr + len(data) and addr < a + k for a, k in taken):
            fail(f"blob 0x{addr:08X} overlaps another change")
        if any(b != 0xFF for b in seg[off:off + len(data)]):
            fail(f"blob 0x{addr:08X} would overwrite bytes that are not 0xFF")
        new[off:off + len(data)] = data
        taken.append((addr, len(data)))
    check_diff(seg, new, m)
    return new


def check_diff(stock, new, m):
    """Second guard (length, header, windows, code-space changes only on stock 0xFF); does not check site contents.

    Windows and blobs never touch the first 0x100 segment bytes. tools/fvupdater.py requires its --fw file to equal
    apply(stock, m, banner); this check does not replace that.
    """
    if len(stock) != armfw.FW_LEN or len(new) != armfw.FW_LEN:
        fail("FIRMWARE segments must be 0x280000 bytes")
    allowed = allowed_mask(m)
    site = _mask([(a, len(st)) for a, st, _ in m["sites"]])
    for i in [i for i, (x, y) in enumerate(zip(stock, new)) if x != y]:
        addr = armfw.DDR_BASE + i
        if i < 0x100:
            fail(f"FIRMWARE changes at 0x{addr:08X}, inside the segment header")
        if not allowed[i]:
            fail(f"FIRMWARE changes at 0x{addr:08X}, outside the manifest's windows")
        if not site[i] and stock[i] != 0xFF:
            fail(f"FIRMWARE changes at 0x{addr:08X}, code space that was not 0xFF")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("flash", help="32 MiB flash image (input, not changed)")
    ap.add_argument("manifest")
    ap.add_argument("out")
    a = ap.parse_args()
    for x in [a.flash, a.manifest] + blob_paths(a.manifest):
        if same_file(a.out, x):
            fail(f"the output {a.out} is the input {x}")
    try:
        if not os.path.isfile(a.flash):
            fail(f"flash image {a.flash} does not exist")
    except OSError as e:
        fail(f"cannot check {a.flash}: {e}")
    try:
        with open(a.flash, "rb") as f:
            img = bytearray(f.read())
    except OSError as e:
        fail(f"cannot read {a.flash}: {e}")
    if len(img) != 0x2000000:
        fail("the flash image must be exactly 32 MiB")
    m = load(a.manifest)
    seg = armfw.segment_from_flash(img)
    banner = armfw.banner_from_flash(img)
    new = apply(seg, m, banner)
    changed = 0
    for i, (x, y) in enumerate(zip(seg, new)):
        if x != y:
            img[armfw.FW_FLASH + i] = y
            changed += 1
    ca, cb = armfw.sums(new, banner)
    fco = armfw.FW_FLASH + armfw.CHECK_OFF
    fc = img[fco] | (img[fco + 1] << 8)
    if fc == 0xFFFF:
        fail("the stock FC check bytes are 0xFFFF")
    fc_new = (fc - m["fw_cb"] + cb) & 0xFFFF
    img[fco], img[fco + 1] = fc_new & 0xFF, fc_new >> 8
    try:
        write_atomic(a.out, img, ".armpatch-")
    except OSError as e:
        fail(f"cannot write {a.out}: {e}")
    print(f"{changed} bytes changed in FIRMWARE; CA 0x{m['fw_ca']:04X} -> 0x{ca:04X}, "
          f"CB 0x{m['fw_cb']:04X} -> 0x{cb:04X}; FC 0x{fc:04X} -> 0x{fc_new:04X}; wrote {a.out}")


if __name__ == "__main__":
    main()
