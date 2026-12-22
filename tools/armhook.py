#!/usr/bin/env python3
"""armhook.py - Thumb BL hooks for the TH-D74 ARM program (ARMv5TE, ARM926EJ-S).

A BL is two 16-bit halfwords, little-endian: 0xF000 | hi11, 0xF800 | lo11, with offset = target - (site + 4),
even, -4 MiB .. +4 MiB-2. (BLX, 0xE800 as the second halfword, is not a BL here.)

Hooks file (JSON): {"hooks": [...]}, each entry {"name": C identifier, "type": ...}:
  "bl"    "site", "call": the Thumb BL at site calls the ELF function `call`; orig_<name> = the original target.
          The stock bytes at "site" must decode as a Thumb BL. The original target is exported to the C code as
          orig_<name> (address | 1, a Thumb address) through .thumb_set, not --defsym: --defsym makes a NOTYPE
          absolute symbol, and the linker then reaches the stock Thumb code in ARM state through a bx glue stub.
          armbuild refuses any other NOTYPE absolute symbol (abs_notype), because under --use-blx a Thumb call to
          one becomes a BLX into ARM state. The hooked instruction must be a real AAPCS call: the stub may clobber
          r0-r3, r12 and lr, and must return. A BL used as a far jump, or to a __call_via_rX veneer, is not valid.
  "word"  "site" (4-aligned), "stock" (number), "value" (ELF symbol), optional "ptr": "func" | "data": the word at
          site becomes the symbol's address. "func" (the default when stock is odd): a Thumb function pointer, value
          must be a Thumb function (FUNC, bit 0 set), orig_<name> = the stock function. "data" (the default when
          stock is even): value must be a data object (OBJECT). Give "ptr": "data" for an odd stock word that is not
          a pointer (the first word of a table the patch relocates, overwritten with the copy's address for an
          adr -> ldr change). The symbol must lie inside the patch image; NOTYPE / ABS symbols are refused.
  "bytes" "site" (even), "stock", "new" (hex strings, same length, at most 64 bytes): an instruction-level change
          (a bound, adr -> ldr). The builder only checks the stock bytes; the plan proves the new ones.
  "copy"  "from", "len" (multiple of 4): the stock bytes are copied into the image as the data object
          fv_copy_<name> (section .rodata.fv_tab_<name>.0); C code may append fv_<name>_extra in section
          .rodata.fv_tab_<name>.1, which must land right after the copy (checked). A copy changes nothing in the
          stock program (its source may also be a site, and does not count for the overlap check). The source
          range must lie inside FIRMWARE.
Every site's stock bytes must match, or nothing is written (armpatch). No two changed sites may overlap.

    origsyms(hooks, seg)           assembly text defining orig_<name> as Thumb function symbols (assemble and link it)
    sites(hooks, seg, symbols)     manifest sites (after linking); symbols = read_symbols(elf)
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import armfw  # noqa: E402

BL_MIN, BL_MAX = -0x400000, 0x3FFFFE
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def fail(msg):
    raise SystemExit(f"armhook: REFUSED: {msg}")


def bl_encode(site, target):
    """The 4 bytes of a Thumb BL at site that calls target."""
    if site & 1 or target & 1:
        fail(f"BL site 0x{site:08X} / target 0x{target:08X} must be even")
    off = target - (site + 4)
    if not BL_MIN <= off <= BL_MAX:
        fail(f"BL at 0x{site:08X} cannot reach 0x{target:08X} (offset {off}, range +-4 MiB)")
    hw1 = 0xF000 | ((off >> 12) & 0x7FF)
    hw2 = 0xF800 | ((off >> 1) & 0x7FF)
    return hw1.to_bytes(2, "little") + hw2.to_bytes(2, "little")


def bl_decode(site, b4):
    """The target of the Thumb BL in b4 at site, or None when b4 is not a BL."""
    if len(b4) != 4:
        return None
    hw1 = int.from_bytes(b4[0:2], "little")
    hw2 = int.from_bytes(b4[2:4], "little")
    if hw1 & 0xF800 != 0xF000 or hw2 & 0xF800 != 0xF800:
        return None
    hi = hw1 & 0x7FF
    if hi & 0x400:
        hi -= 0x800
    return site + 4 + ((hi << 12) | ((hw2 & 0x7FF) << 1))


TYPES = ("bl", "word", "bytes", "copy")


def _num(v, what):
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    try:
        return int(v, 0)
    except (TypeError, ValueError):
        fail(f"{what}: {v!r} is not a number")


def _check(hooks):
    """Validated hooks: dicts with name, type, site, span (bytes changed in the stock program; 0 for a copy)."""
    if not isinstance(hooks, list):
        fail("hooks is not a list")
    seen, out = set(), []
    for h in hooks:
        if not isinstance(h, dict):
            fail(f"bad hook entry {h!r}")
        name, typ = h.get("name"), h.get("type")
        if not (isinstance(name, str) and NAME.match(name)):
            fail(f"hook name {name!r} is not a C identifier")
        if name in seen:
            fail(f"hook name {name} appears twice")
        seen.add(name)
        if typ not in TYPES:
            fail(f"hook {name}: unknown type {typ!r}")
        e = {"name": name, "type": typ}
        if typ == "copy":
            e["site"] = _num(h.get("from"), f"hook {name}: from")
            e["len"] = _num(h.get("len"), f"hook {name}: len")
            if not 0 < e["len"] <= 0x10000 or e["len"] % 4:
                fail(f"hook {name}: len {e['len']} must be a positive multiple of 4, at most 0x10000")
            e["span"], extent = 0, e["len"]
            extra = h.get("extra", True)
            if extra not in (True, False, 0, 1) or isinstance(extra, str):
                fail(f"hook {name}: extra must be true (default) or 0 / false for a copy with no extra entries")
            e["extra"] = bool(extra)
        else:
            e["site"] = _num(h.get("site"), f"hook {name}: site")
            if typ == "bl":
                e["call"] = h.get("call")
                if not (isinstance(e["call"], str) and NAME.match(e["call"])):
                    fail(f"hook {name}: call {e['call']!r} is not a symbol name")
                e["span"] = 4
            elif typ == "word":
                e["stock"] = _num(h.get("stock"), f"hook {name}: stock")
                e["value"] = h.get("value")
                if not (isinstance(e["value"], str) and NAME.match(e["value"])):
                    fail(f"hook {name}: value {e['value']!r} is not a symbol name")
                if e["site"] % 4:
                    fail(f"hook {name}: word site 0x{e['site']:08X} is not 4-aligned")
                if not 0 <= e["stock"] <= 0xFFFFFFFF:
                    fail(f"hook {name}: stock 0x{e['stock']:X} is not a 32-bit value")
                e["ptr"] = h.get("ptr", "func" if e["stock"] & 1 else "data")
                if e["ptr"] not in ("func", "data") or (e["ptr"] == "func" and not e["stock"] & 1):
                    fail(f"hook {name}: ptr {e['ptr']!r} must be 'func' (odd stock word) or 'data'")
                e["span"] = 4
            else:
                try:
                    if not all(re.fullmatch(r"(?:[0-9a-fA-F]{2})*", h[k]) for k in ("stock", "new")):
                        raise ValueError
                    e["stock"], e["new"] = bytes.fromhex(h["stock"]), bytes.fromhex(h["new"])
                except (KeyError, TypeError, ValueError):
                    fail(f"hook {name}: stock / new must be hex strings (pairs of hex digits, no spaces)")
                if not e["stock"] or len(e["stock"]) != len(e["new"]) or len(e["stock"]) > 64:
                    fail(f"hook {name}: stock and new must be 1-64 bytes, the same length")
                e["span"] = len(e["stock"])
            extent = e["span"]
        if e["site"] & 1 or not (armfw.DDR_BASE + 0x100 <= e["site"]
                                 and e["site"] + extent <= armfw.DDR_BASE + armfw.FW_LEN):
            fail(f"hook {name}: {'from' if typ == 'copy' else 'site'} 0x{e['site']:08X} is odd or outside FIRMWARE")
        out.append(e)
    spans = sorted((e["site"], e["span"], e["name"]) for e in out if e["span"])
    end, last = 0, None
    for a, n, nm in spans:                  # a long site may cover several later ones: track the furthest end
        if a < end:
            fail(f"hook {nm} (0x{a:08X}) overlaps hook {last[2]} (0x{last[0]:08X}, 0x{last[1]:X} bytes)")
        if a + n > end:
            end, last = a + n, (a, n, nm)
    return out


def _bytes(site, n, seg):
    off = armfw.ddr_to_seg(site, n)
    return bytes(seg[off:off + n])


def _stock(site, seg):
    stock = _bytes(site, 4, seg)
    target = bl_decode(site, stock)
    if target is None:
        fail(f"site 0x{site:08X}: stock bytes {stock.hex()} are not a Thumb BL")
    return stock, target


def _stock_word(e, seg):
    got = int.from_bytes(_bytes(e["site"], 4, seg), "little")
    if got != e["stock"]:
        fail(f"hook {e['name']}: word at 0x{e['site']:08X} is 0x{got:08X}, not the stock 0x{e['stock']:08X}")


def _stock_bytes(e, seg):
    got = _bytes(e["site"], len(e["stock"]), seg)
    if got != e["stock"]:
        fail(f"hook {e['name']}: bytes at 0x{e['site']:08X} are {got.hex()}, not the stock {e['stock'].hex()}")


def needed_symbols(hooks):
    """ELF symbols the hooks point at (armbuild keeps them with --undefined)."""
    out = []
    for e in _check(hooks):
        out.append({"bl": e.get("call"), "word": e.get("value"), "copy": f"fv_copy_{e['name']}"}.get(e["type"]))
    return [x for x in out if x]


def origsyms(hooks, seg):
    """Assembly source: orig_<name> Thumb function symbols (bl, function-pointer words) and the copied tables."""
    lines = ["@ generated by armhook.origsyms", ".syntax unified", ".thumb"]
    data = []
    for e in _check(hooks):
        n = e["name"]
        if e["type"] == "bl":
            lines += [f".global orig_{n}", f".thumb_set orig_{n}, 0x{_stock(e['site'], seg)[1]:08X}"]
        elif e["type"] == "word":
            _stock_word(e, seg)
            if e["ptr"] == "func":
                lines += [f".global orig_{n}", f".thumb_set orig_{n}, 0x{e['stock'] & ~1:08X}"]
        elif e["type"] == "bytes":
            _stock_bytes(e, seg)
        else:
            b = _bytes(e["site"], e["len"], seg)
            data += [f'.section .rodata.fv_tab_{n}.0,"a",%progbits', ".balign 4", f".global fv_copy_{n}",
                     f".type fv_copy_{n}, %object", f"fv_copy_{n}:"]
            data += [".byte " + ",".join(f"0x{x:02X}" for x in b[i:i + 16]) for i in range(0, len(b), 16)]
            data += [f".size fv_copy_{n}, {e['len']}"]
    return "\n".join(lines + data) + "\n"


def sites(hooks, seg, symbols):
    """Manifest site dicts. symbols: {name: (value, type)} as read_symbols() gives (needs __patch_start / _end)."""
    out = []
    lo, hi = symbols["__patch_start"][0], symbols["__patch_end"][0]

    def sym(n, s):
        if s not in symbols:
            fail(f"hook {n}: symbol {s} is not in the ELF")
        if len(symbols[s]) > 2 and symbols[s][2] == "LOCAL":
            fail(f"hook {n}: symbol {s} is local (static); it must be global")
        value, typ = symbols[s][:2]
        if not lo <= value & ~1 < hi:
            fail(f"hook {n}: {s} (0x{value:08X}) is outside the patch image 0x{lo:08X}-0x{hi:08X}")
        return value, typ

    for e in _check(hooks):
        n, site = e["name"], e["site"]
        if e["type"] == "bl":
            stock, _ = _stock(site, seg)
            value, typ = sym(n, e["call"])
            if typ != "FUNC" or not value & 1:
                fail(f"hook {n}: {e['call']} is not a Thumb function (type {typ}, value 0x{value:X})")
            out.append({"addr": f"0x{site:08X}", "stock": stock.hex(), "new": bl_encode(site, value & ~1).hex()})
        elif e["type"] == "word":
            _stock_word(e, seg)
            value, typ = sym(n, e["value"])
            if e["ptr"] == "func" and (typ != "FUNC" or not value & 1):
                fail(f"hook {n}: the stock word is a Thumb function pointer; {e['value']} is not a Thumb function "
                     f"(type {typ}, value 0x{value:X})")
            if e["ptr"] == "data" and typ != "OBJECT":
                fail(f"hook {n}: the word becomes a data pointer; {e['value']} is not a data object (type {typ})")
            out.append({"addr": f"0x{site:08X}", "stock": e["stock"].to_bytes(4, "little").hex(),
                        "new": value.to_bytes(4, "little").hex()})
        elif e["type"] == "bytes":
            _stock_bytes(e, seg)
            out.append({"addr": f"0x{site:08X}", "stock": e["stock"].hex(), "new": e["new"].hex()})
        else:
            first, _ = sym(n, f"fv_copy_{n}")
            en = f"fv_{n}_extra"
            if not e["extra"]:
                if en in symbols:
                    fail(f"hook {n}: the entry says extra 0 but {en} exists")
                continue
            if en not in symbols:
                fail(f"hook {n}: {en} is not in the ELF (misspelled? add extra 0 to the hook if the copy has none)")
            if len(symbols[en]) > 2 and symbols[en][2] == "LOCAL":
                fail(f"hook {n}: {en} is local (static); it must be global so that its place can be checked")
            if symbols[en][0] != first + e["len"]:
                fail(f"hook {n}: {en} is at 0x{symbols[en][0]:08X}, not right after the copy "
                     f"(0x{first + e['len']:08X})")
    return out


def read_symbols(elf, readelf="arm-none-eabi-readelf", with_local=False):
    """{name: (st_value, type)} of the GLOBAL / WEAK symbols, from readelf -s --wide (FUNC values carry bit 0
    for Thumb)."""
    r = subprocess.run([readelf, "-s", "--wide", elf], capture_output=True, text=True)
    if r.returncode:
        fail(f"readelf failed: {r.stderr.strip()}")
    syms = {}
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) >= 8 and p[0].endswith(":") and p[0][:-1].isdigit() and p[4] in ("GLOBAL", "WEAK"):
            syms[p[7]] = (int(p[1], 16), p[3])
    if with_local:      # LOCAL symbols as (value, type, "LOCAL"); a global of the same name wins
        for line in r.stdout.splitlines():
            p = line.split()
            if len(p) >= 8 and p[0].endswith(":") and p[0][:-1].isdigit() and p[4] == "LOCAL" \
                    and p[7] not in syms and p[3] in ("OBJECT", "FUNC", "NOTYPE"):
                syms[p[7]] = (int(p[1], 16), p[3], "LOCAL")
    return syms


def abs_notype(elf, readelf="arm-none-eabi-readelf"):
    """Names of NOTYPE absolute symbols other than the __patch_* markers (stock addresses must be thumb_set)."""
    r = subprocess.run([readelf, "-s", "--wide", elf], capture_output=True, text=True)
    if r.returncode:
        fail(f"readelf failed: {r.stderr.strip()}")
    out = []
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) >= 8 and p[0].endswith(":") and p[0][:-1].isdigit() and p[3] == "NOTYPE" and p[6] == "ABS" \
                and not p[7].startswith("__patch_"):
            out.append(p[7])
    return out
