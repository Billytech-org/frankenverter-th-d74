# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import armbuild  # noqa: E402
import armfw  # noqa: E402
import armhook  # noqa: E402
import armpatch  # noqa: E402

HAVE_GCC = shutil.which("arm-none-eabi-gcc") is not None
SITE = 0xC0001000
TARGET = 0xC0002000
CODE = 0xC016E000
REAL_FLASH = os.path.join(os.environ.get("TH_D74", "../TH-D74"), "emu/build/flash.k.bin")  # stock firmware: user-supplied


def make_flash(path, version=b"V9.99.000", code_dirty=False):
    img = bytearray(b"\xff" * 0x2000000)
    img[armfw.FW_FLASH:armfw.FW_FLASH + 0x100] = bytes(0x100)
    base = armfw.FW_FLASH
    img[base + 0xA0:base + 0xAE] = version.ljust(14, b" ")
    img[base + armfw.BANNER_OFF:base + armfw.BANNER_OFF + 32] = b"TEST BANNER".ljust(32, b" ")
    img[base + 0x1000:base + 0x1000 + 0x1000] = bytes(0x1000)
    img[base + 0x1000:base + 0x1004] = armhook.bl_encode(SITE, TARGET)
    if code_dirty:
        img[armfw.FW_FLASH + (CODE - armfw.DDR_BASE)] = 0
    with open(path, "wb") as f:
        f.write(img)


def tool(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def sizes(elf):
    """{name: size} from readelf (all symbols)."""
    out = {}
    for line in tool("arm-none-eabi-readelf", "-s", "--wide", elf).splitlines():
        p = line.split()
        if len(p) >= 8 and p[0].endswith(":") and p[0][:-1].isdigit():
            out[p[7]] = int(p[2], 0)
    return out


@unittest.skipUnless(HAVE_GCC, "arm-none-eabi-gcc not installed")
class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.flash = os.path.join(self.tmp, "flash.bin")
        make_flash(self.flash)
        self.hooks = os.path.join(self.tmp, "hooks.json")
        self.write_hooks("fv_patch_probe")
        self.out = os.path.join(self.tmp, "out")
        self.patch_dir = os.path.join(self.tmp, "patch")
        os.makedirs(self.patch_dir)
        for n in ("patch.ld", "frank.c", "fv_cache.c", "fv_libc.c", "fv_kw.h", "fv_stock.S"):
            shutil.copy(os.path.join(armbuild.PATCH_DIR, n), self.patch_dir)
        # patch.ld asserts that .data.fv_cwcfg lands at 0xC016E100 - the ARM -> DSP CW filter handoff, which
        # the DSP reads whether or not the ARM filled it. In the real patch arm/patch/fv_cw.c defines it; that
        # file cannot be copied here because its includes reach back into src/. So the minimal patch supplies
        # the pin itself, which is what the script's contract asks of any patch linked with it. Without this
        # every test in this file fails at the linker, which is exactly what happened for a day in December
        # 2026 - see the comment on the assert.
        with open(os.path.join(self.patch_dir, "fv_pins.c"), "w") as f:
            f.write("#include <stdint.h>\n"
                    "__attribute__((section(\".data.fv_cwcfg\"), aligned(4), used))\n"
                    "volatile uint8_t fv_cwcfg[44];\n"
                    # ... and the caller ID call sign block at 0xC016E180 (arm/patch/fv_csign.c), same contract
                    "__attribute__((section(\".data.fv_csb\"), aligned(32), used))\n"
                    "volatile uint8_t fv_csb[32];\n"
                    # ... and the WIRES-X blocks at 0xC016E200 / 0xC016E600 (arm/patch/fv_wx.c), same contract
                    "__attribute__((section(\".data.fv_wxtx\"), aligned(128), used))\n"
                    "volatile uint8_t fv_wxtx[992];\n"
                    "__attribute__((section(\".data.fv_wxrx\"), aligned(128), used))\n"
                    "volatile uint8_t fv_wxrx[640];\n")

    def write_hooks(self, call, site=SITE):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": [{"name": "probe", "type": "bl", "site": hex(site), "call": call}]}, f)

    def extra(self, name, code):
        d = os.path.join(self.tmp, "extra_" + name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".c"), "w") as f:
            f.write(code)
        return [d]

    def elf(self, out=None):
        return os.path.join(out or self.out, "patch.elf")

    def test_end_to_end(self):
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        for n in ("patch.bin", "patch.json", "patch.map", "patch.elf"):
            self.assertTrue(os.path.isfile(os.path.join(self.out, n)), n)
        syms = armhook.read_symbols(self.elf())
        self.assertEqual(syms["__patch_start"][0], CODE)
        self.assertGreater(syms["__patch_end"][0], CODE)
        self.assertEqual(os.path.getsize(os.path.join(self.out, "patch.bin")), syms["__patch_end"][0] - CODE)
        self.assertEqual(syms["orig_probe"], (TARGET | 1, "FUNC"))
        probe = syms["fv_patch_probe"][0]
        self.assertEqual(probe & 1, 1)
        m = armpatch.load(os.path.join(self.out, "patch.json"))
        self.assertEqual(m["firmware"], "V9.99.000")
        self.assertEqual(m["code_space"], [(CODE, 0x112000)])
        self.assertEqual(m["blobs"][0][0], CODE)
        (addr, stock, new), = m["sites"]
        self.assertEqual(addr, SITE)
        self.assertEqual(armhook.bl_decode(SITE, new), probe & ~1)
        with open(os.path.join(self.out, "patch.json")) as f:
            self.assertEqual(json.load(f)["blobs"][0]["sha256"], hashlib.sha256(m["blobs"][0][1]).hexdigest())
        with open(self.flash, "rb") as f:
            img = f.read()
        seg = armfw.segment_from_flash(img)
        out = armpatch.apply(seg, m, armfw.banner_from_flash(img))
        self.assertEqual(bytes(out[SITE - armfw.DDR_BASE:SITE - armfw.DDR_BASE + 4]), new)
        self.assertEqual(bytes(out[CODE - armfw.DDR_BASE:CODE - armfw.DDR_BASE + len(m["blobs"][0][1])]),
                         m["blobs"][0][1])

    def test_fv_rt_in_blob_and_line_isolated(self):
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf())
        rt = syms["fv_rt"][0]
        self.assertEqual(rt % 32, 0)
        self.assertEqual(sizes(self.elf())["fv_rt"], 32)
        with open(os.path.join(self.out, "patch.bin"), "rb") as f:
            data = f.read()
        self.assertEqual(data[rt - CODE:rt - CODE + 32], bytes(32))
        self.assertEqual(syms["__patch_end"][0] % 4, 0)

    def test_orig_is_thumb_func_and_direct_call(self):
        extra = self.extra("stub", """extern int orig_probe(int);
int fv_stub(int x) { return orig_probe(x) + 1; }
__attribute__((target("arm"))) int fv_arm_stub(int x) { return orig_probe(x) + 2; }
""")
        self.write_hooks("fv_stub")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        self.assertNotRegex(tool("arm-none-eabi-readelf", "-s", "--wide", self.elf()), r"_from_thumb")
        syms = armhook.read_symbols(self.elf())
        self.assertEqual(syms["orig_probe"], (TARGET | 1, "FUNC"))
        with open(os.path.join(self.out, "patch.bin"), "rb") as f:
            data = f.read()
        stub = syms["fv_stub"][0] & ~1
        found = [a for a in range(stub, stub + 32, 2)
                 if armhook.bl_decode(a, data[a - CODE:a - CODE + 4]) == TARGET]
        self.assertTrue(found, "fv_stub has no BL straight to the stock target")
        dis = tool("arm-none-eabi-objdump", "-d", self.elf())
        self.assertRegex(dis, r"bl\s+c0002000 ")
        arm = re.search(r"<fv_arm_stub>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1)
        self.assertNotRegex(arm, r"\tbl\s+c0002000")             # an ARM-state BL would run Thumb code as ARM
        self.assertTrue(re.search(r"\tblx\s+c0002000 ", arm) or "_from_arm" in arm, arm)

    def test_libgcc_division_and_switch(self):
        extra = self.extra("math", """
int fv_math(int a, int b, unsigned c)
{
    int r = a / b + a % b;
    switch (c) {
    case 0: r += 3; break;
    case 1: r ^= 5; break;
    case 2: r -= 7; break;
    case 3: r *= 11; break;
    case 4: r |= 13; break;
    case 5: r &= 17; break;
    case 6: r += a; break;
    default: r = -r;
    }
    return r;
}
""")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf())
        lo, hi = syms["__patch_start"][0], syms["__patch_end"][0]
        self.assertLessEqual(hi, CODE + 0x112000)
        names = [n for n in tool("arm-none-eabi-nm", self.elf()).split() if "idiv" in n or "divsi3" in n]
        self.assertTrue(names, "no libgcc division routine linked")
        for line in tool("arm-none-eabi-nm", self.elf()).splitlines():
            p = line.split()
            if len(p) == 3 and p[1].lower() in "tdbr":
                self.assertTrue(lo <= int(p[0], 16) <= hi, line)

    def test_libc_struct_copy_and_zero_init(self):
        extra = self.extra("copy", """
struct big { int a[40]; };
int fv_copy(struct big *d, const struct big *s)
{
    *d = *s;
    return d->a[3] + __builtin_memcmp(d, s, 8);
}

void fv_zero(struct big *d)
{
    struct big z = {{0}};
    *d = z;
}
""")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        nm = tool("arm-none-eabi-nm", self.elf())
        self.assertRegex(nm, r" T memcpy")
        self.assertRegex(nm, r" T memset")

    def test_cache_helpers_interworking(self):
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf())
        self.assertEqual(syms["fv_dclean"][1], "FUNC")
        self.assertEqual(syms["fv_dclean"][0] & 1, 0)           # ARM state
        self.assertEqual(syms["fv_patch_sync"][0] & 1, 1)       # Thumb caller
        dis = tool("arm-none-eabi-objdump", "-d", self.elf())

        def func(name):
            m = re.search(r"<%s>:\n(.*?)(?:\n\n|\n?\Z)" % name, dis, re.S)
            self.assertTrue(m, name)
            return m.group(1)
        caller = func("fv_patch_sync")
        self.assertRegex(caller, r"blx\s+[0-9a-f]+ <fv_dclean>")        # direct BLX, no bx-pc veneer
        self.assertNotRegex(dis, r"_from_thumb")
        self.assertRegex(func("fv_dclean"), r"mcr\s+15, 0, \w+, cr7, cr10, \{1\}")
        self.assertRegex(func("fv_dclean"), r"mcr\s+15, 0, \w+, cr7, cr10, \{4\}")
        inval = func("fv_dinval")
        self.assertRegex(inval, r"mcr\s+15, 0, \w+, cr7, cr6, \{1\}")       # whole lines: invalidate
        self.assertRegex(inval, r"mcr\s+15, 0, \w+, cr7, cr14, \{1\}")      # partial lines: clean + invalidate
        self.assertRegex(inval, r"mcr\s+15, 0, \w+, cr7, cr10, \{4\}")      # drain

    def test_abs_notype_symbol_refused(self):
        d = os.path.join(self.tmp, "extra_abs")
        os.makedirs(d)
        with open(os.path.join(d, "bad.S"), "w") as f:
            f.write(".global stock_thing\n.set stock_thing, 0xC0002000\n")
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, extra_src=[d], patch_dir=self.patch_dir)

    def test_bss_only_global_is_zero_in_image(self):
        """RR: a zero-initialised global must be file bytes (zeros), never a dropped NOBITS section."""
        extra = self.extra("bss", "int fv_bss_probe_var;\nint fv_bss_probe(void) { return fv_bss_probe_var; }\n")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf(), with_local=True)
        off = syms["fv_bss_probe_var"][0] - CODE
        with open(os.path.join(self.out, "patch.bin"), "rb") as f:
            data = f.read()
        self.assertLessEqual(off + 4, len(data))
        self.assertEqual(data[off:off + 4], bytes(4))
        self.assertEqual(armbuild.alloc_nobits(self.elf()), [])

    def test_nobits_section_refused(self):
        """Without patch.ld's LONG(0), a bss-only .data links as NOBITS: armbuild must say so."""
        ld = os.path.join(self.patch_dir, "patch.ld")
        with open(ld) as f:
            text = f.read()
        self.assertIn("LONG(0)", text)
        with open(ld, "w") as f:
            f.write(text.replace("LONG(0)", "", 1))
        extra = self.extra("bss", "int fv_bss_probe_var;\nint fv_bss_probe(void) { return fv_bss_probe_var; }\n")
        with self.assertRaises(SystemExit) as e:
            armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        self.assertIn("NOBITS", str(e.exception))

    def test_local_ram_word_refused(self):
        """RR: the patch must never address ARM local RAM (the boot-mode mailbox is 0xFFFF1FFF)."""
        extra = self.extra("lram", "volatile unsigned char *const fv_lram = (unsigned char *)0xFFFF1FFFu;\n"
                                   "int fv_lram_probe(void) { return *fv_lram; }\n")
        with self.assertRaises(SystemExit) as e:
            armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        self.assertIn("local RAM", str(e.exception))

    def test_mode_reset_setter_refused(self):
        """RR: 0xC0062868(mode, reason) stores a boot mode and resets; the patch never calls it."""
        d = os.path.join(self.tmp, "extra_setter")
        os.makedirs(d)
        with open(os.path.join(d, "s.S"), "w") as f:
            f.write(".syntax unified\n.thumb\n.global kw_mode_reset\n.thumb_set kw_mode_reset, 0xC0062869\n")
        with open(os.path.join(d, "c.c"), "w") as f:
            f.write("void kw_mode_reset(int, int);\nvoid fv_setter_probe(void) { kw_mode_reset(0, 0); }\n")
        with self.assertRaises(SystemExit) as e:
            armbuild.build(self.flash, self.hooks, self.out, extra_src=[d], patch_dir=self.patch_dir)
        self.assertIn("0xC0062868", str(e.exception))

    def test_stack_usage_limit(self):
        """Audit B18: a function with a frame above 256 bytes does not build."""
        extra = self.extra("stack", "int fv_big(int i) { volatile char b[400]; b[i] = 1; return b[0]; }\n")
        with self.assertRaises(SystemExit) as e:
            armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        self.assertIn("stack usage is", str(e.exception))              # gcc's -Wstack-usage, not the frame scan
        shutil.rmtree(extra[0])
        vla = self.extra("vla", "int fv_vla(int n) { volatile char b[n]; b[0] = 1; return b[0]; }\n")
        self.assertIn("stack usage might be unbounded", self.refused(vla))   # only the gcc flag sees this

    def asm_extra(self, name, body):
        d = os.path.join(self.tmp, "extra_" + name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".S"), "w") as f:
            f.write(".syntax unified\n" + body)
        return [d]

    def refused(self, extra=(), hooks=None):
        with self.assertRaises(SystemExit) as e:
            armbuild.build(self.flash, hooks or self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        return str(e.exception)

    def test_local_ram_shifted_literal_refused(self):
        """Review M1 (lint): 0xFFFF1F00 + 16*b compiles to the literal 0x0FFFF1F0, an add and lsls #4."""
        msg = self.refused(self.extra("lsh", "#include <stdint.h>\n"
                                             "void fv_lsh(int b) { *(volatile uint8_t *)(0xFFFF1F00u + 16u * (unsigned)b) = 3; }\n"))
        self.assertIn("local RAM", msg)
        self.assertEqual(armbuild.local_ram_words(bytes.fromhex("f0f1ff0f")), [0])
        self.assertEqual(armbuild.local_ram_words(bytes.fromhex("0000ff0f") + bytes.fromhex("00002000")), [])

    def test_local_ram_negative_number_accepted(self):
        """Review minor: a plain negative number (-32768 = 0xFFFF8000) only reaches local RAM when the shift drops
        set bits (0xFFFF8000 << 1 = 0xFFFF0000), which no compiler-scaled base does. A shift counts only when it
        drops no set bits; the shifted base 0x0FFFF1F0 (<< 4 = 0xFFFF1F00) is still refused."""
        self.assertEqual(armbuild.local_ram_words((-32768).to_bytes(4, "little", signed=True)), [])
        self.assertEqual(armbuild.local_ram_words(bytes.fromhex("0080ffff") + bytes.fromhex("f0f1ff0f")), [4])
        self.assertEqual(armbuild.local_ram_words(bytes.fromhex("0000ffff")), [0])          # unshifted: still an address

    def test_local_ram_shift_up_to_8(self):
        """Task 6 review item 7: a 32-byte stride (0xFFFF1F00 + 32*b) is the literal 0x07FFF8F8 and lsls #5; strides
        up to 256 bytes scale by up to 8 bits. Shifts 1-8 are tried, still only when they drop no set bits."""
        msg = self.refused(self.extra("lsh5", "#include <stdint.h>\n"
                                              "void fv_lsh5(int b) { *(volatile uint8_t *)(0xFFFF1F00u + 32u * (unsigned)b) = 3; }\n"))
        self.assertIn("local RAM", msg)
        w = lambda v: v.to_bytes(4, "little")
        self.assertEqual(armbuild.local_ram_words(w(0x07FFF8F8)), [0])                  # << 5 = 0xFFFF1F00
        self.assertEqual(armbuild.local_ram_words(w(0x00FFFF1F)), [0])                  # << 8 = 0xFFFF1F00
        self.assertEqual(armbuild.local_ram_words(w(0x007FFF8F)), [])                   # << 9 would be needed
        self.assertEqual(armbuild.local_ram_words(w(0xFFFFF8F8)), [])                   # << 5 drops set bits
        self.assertEqual(armbuild.local_ram_words((-32768).to_bytes(4, "little", signed=True)), [])

    def bytes_hook(self, new):
        hooks = os.path.join(self.tmp, "hooks_bytes.json")
        with open(hooks, "w") as f:
            json.dump({"hooks": [{"name": "probe", "type": "bl", "site": hex(SITE), "call": "fv_patch_probe"},
                                 {"name": "raw", "type": "bytes", "site": "0xC0001010", "stock": "00" * len(new),
                                  "new": new.hex()}]}, f)
        return hooks

    def test_bytes_hook_setter_call_refused(self):
        """Review M2: a bytes hook's new bytes may not BL / BLX 0xC0062868."""
        bl = armhook.bl_encode(0xC0001012, 0xC0062868)
        self.assertIn("0xC0062868", self.refused(hooks=self.bytes_hook(b"\xc0\x46" + bl)))
        blx = bl[:2] + bytes([bl[2], (bl[3] & 0x07) | 0xE8])                  # the same offset as BLX (ARM target)
        self.assertIn("0xC0062868", self.refused(hooks=self.bytes_hook(b"\xc0\x46" + blx)))
        armbuild.build(self.flash, self.bytes_hook(b"\xc0\x46" + armhook.bl_encode(0xC0001012, 0xC0062870)), self.out,
                       patch_dir=self.patch_dir)

    def test_bytes_hook_mailbox_word_refused(self):
        """Review M2: a bytes hook's new bytes may not hold a word into ARM local RAM."""
        self.assertIn("local RAM", self.refused(hooks=self.bytes_hook(bytes.fromhex("c046ff1fffff"))))

    def test_asm_big_frame_refused(self):
        """Review M3: -Wstack-usage does not see .S files; armbuild scans the disassembly for sub sp > 256."""
        t = self.asm_extra("bft", ".thumb\n.section .text.fv_bft,\"ax\"\n.global fv_bft\n.type fv_bft, %function\n"
                                  ".thumb_func\nfv_bft: sub sp, #260\n add sp, #260\n bx lr\n")
        self.assertIn("stack", self.refused(t))
        shutil.rmtree(t[0])
        a = self.asm_extra("bfa", ".arm\n.section .text.fv_bfa,\"ax\"\n.global fv_bfa\n.type fv_bfa, %function\n"
                                  "fv_bfa: sub sp, sp, #512\n add sp, sp, #512\n bx lr\n")
        self.assertIn("stack", self.refused(a))
        shutil.rmtree(a[0])
        ok = self.asm_extra("bfo", ".thumb\n.section .text.fv_bfo,\"ax\"\n.global fv_bfo\n.type fv_bfo, %function\n"
                                   ".thumb_func\nfv_bfo: sub sp, #256\n add sp, #256\n bx lr\n")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=ok, patch_dir=self.patch_dir)

    def test_setter_symbol_alone_refused(self):
        """Review M4, layer 1: a symbol for 0xC0062868 is refused even when nothing calls it."""
        msg = self.refused(self.asm_extra("sym", ".thumb\n.global kw_mode_reset\n.thumb_set kw_mode_reset, 0xC0062869\n"))
        self.assertIn("symbol(s) ['kw_mode_reset']", msg)

    def test_setter_branch_alone_refused(self):
        """Review M4, layer 2: with the symbol layer blinded, the objdump scan alone refuses a BL to 0xC0062868 (a BL
        encodes an offset, so the pointer-word layer cannot see it either)."""
        d = os.path.join(self.tmp, "extra_br")
        os.makedirs(d)
        with open(os.path.join(d, "s.S"), "w") as f:
            f.write(".syntax unified\n.thumb\n.global kw_mode_reset\n.thumb_set kw_mode_reset, 0xC0062869\n")
        with open(os.path.join(d, "c.c"), "w") as f:
            f.write("void kw_mode_reset(int, int);\nvoid fv_setter_probe(void) { kw_mode_reset(0, 0); }\n")
        with mock.patch.object(armbuild, "forbidden_symbols", return_value=[]):
            msg = self.refused([d])
        self.assertIn("a branch to 0xC0062868", msg)

    def test_setter_pointer_word_refused(self):
        """Review M4, layer 3: a pointer word to 0xC0062868 (an indirect call) is refused."""
        msg = self.refused(self.extra("fp", "void fv_fp(void) { ((void (*)(int, int))0xC0062869u)(0, 0); }\n"))
        self.assertIn("holds the word 0xC0062869", msg)

    def test_irq_helpers(self):
        """Review M5: the IRQ mask helpers are ARM code around msr cpsr_c."""
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf())
        dis = tool("arm-none-eabi-objdump", "-d", self.elf())
        for n in ("fv_irq_off", "fv_irq_restore"):
            self.assertEqual(syms[n][0] & 1, 0, n)                                # ARM state
        off = re.search(r"<fv_irq_off>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1)
        self.assertRegex(off, r"mrs\s+r0, CPSR")
        self.assertRegex(off, r"orr\s+r1, r0, #128")
        self.assertRegex(off, r"msr\s+CPSR_c, r1")
        self.assertRegex(re.search(r"<fv_irq_restore>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1), r"msr\s+CPSR_c, r0")

    @unittest.skipUnless(os.path.exists(REAL_FLASH), "TH-D74 emulator flash not present")
    def test_real_patch_boot_check(self):
        """Review items 1 / M5: the real patch's fv_boot_check masks IRQs around the epoch test and recomputes both
        bands' runtime bytes (two fv_on_vfo calls or their inlined loads)."""
        out = os.path.join(self.tmp, "real")
        armbuild.build(REAL_FLASH, os.path.join(armbuild.PATCH_DIR, "hooks.json"), out)
        dis = tool("arm-none-eabi-objdump", "-d", self.elf(out))
        body = re.search(r"<fv_boot_check>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1)
        self.assertRegex(body, r"blx\s+[0-9a-f]+ <fv_irq_off>")
        self.assertRegex(body, r"blx\s+[0-9a-f]+ <fv_irq_restore>")
        self.assertEqual(len(re.findall(r"bl\s+[0-9a-f]+ <fv_on_vfo>", body)), 2)

    @unittest.skipUnless(os.path.exists(REAL_FLASH), "TH-D74 emulator flash not present")
    def test_real_patch_task6_sites(self):
        """Part B Task 6 (R6b): the PTT gate at 0xC002897C, ONE route hook at 0xC001707E (the working-record copy in
        the TX route builder 0xC0017070) through a 3-instruction shim that passes r6|r7, pop-up 3's show word; the
        RX-only builder sites 0xC00EF358 / 0xC00EF388 of the first plan are not touched; the gate wrapper passes
        tx_check's return address so that only real PTT is refused."""
        out = os.path.join(self.tmp, "real6")
        armbuild.build(REAL_FLASH, os.path.join(armbuild.PATCH_DIR, "hooks.json"), out)
        syms = armhook.read_symbols(self.elf(out))
        m = armpatch.load(os.path.join(out, "patch.json"))
        sites = {a: (s, n) for a, s, n in m["sites"]}
        self.assertNotIn(0xC00EF358, sites)
        self.assertNotIn(0xC00EF388, sites)
        self.assertEqual(sites[0xC002897C][0], bytes.fromhex("fbf71cf9"))            # bl 0xC0023BB8 (R6)
        self.assertEqual(armhook.bl_decode(0xC002897C, sites[0xC002897C][1]), syms["fv_tx_gate"][0] & ~1)
        self.assertEqual(sites[0xC001707E][0], bytes.fromhex("faf7a1fd"))            # bl 0xC0011BC4 (R6b)
        self.assertEqual(armhook.bl_decode(0xC001707E, sites[0xC001707E][1]), syms["fv_route_shim"][0] & ~1)
        self.assertEqual(sites[0xC002EECC], (bytes.fromhex("b1f202c0"),
                                             (syms["fv_popup3"][0]).to_bytes(4, "little")))
        self.assertEqual(syms["orig_route_rec"][0], 0xC0011BC5)
        dis = tool("arm-none-eabi-objdump", "-d", self.elf(out))
        shim = [l for l in re.search(r"<fv_route_shim>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1).splitlines()
                if ":\t" in l]                                                # drop the "..." padding line
        self.assertEqual(len(shim), 3, shim)
        self.assertRegex(shim[0], r"(movs\s+r2, r6|adds\s+r2, r6, #0)$")          # ARMv5 Thumb: no low-low mov
        self.assertRegex(shim[1], r"orrs\s+r2, r7$")
        self.assertRegex(shim[2], r"\bb(\.n|\.w)?\s+[0-9a-f]+ <fv_route_rec>")
        # The gate tells real PTT from the pre-built payload senders (Auto Reply kind 7, data kinds 6 / 9) by
        # tx_check's return address: tx_check 0xC0028970 is `push {r4, r5, r6, lr}` and does not move sp before the
        # hooked BL, so its saved lr is [sp, #12] at the hook. Callers: 0xC0028512 (PTT, Direct Reply, Break Call;
        # returns to 0xC0028517) and 0xC00285CE (0xC002859A, the pre-built payload path).
        seg = armfw.segment_from_flash(open(REAL_FLASH, "rb").read())
        at = lambda a, n: bytes(seg[armfw.ddr_to_seg(a, n):armfw.ddr_to_seg(a, n) + n])
        self.assertEqual(at(0xC0028970, 12), bytes.fromhex("70b5040000 25e9f7cffa0600".replace(" ", "")))
        self.assertEqual(armhook.bl_decode(0xC0028512, at(0xC0028512, 4)), 0xC0028970)
        self.assertEqual(armhook.bl_decode(0xC00285CE, at(0xC00285CE, 4)), 0xC0028970)
        # Review fix 1: on the PTT path the caller is 0xC00284B4 (`push {r0, r1, r4-r7, lr}; sub sp, #0xc`, no other
        # sp change up to the call at 0xC0028512), so from tx_check's sp its saved r0 (ctx) is [sp, #28] and r1
        # (payload) [sp, #32]. It passes both to 0xC00289D8 (0xC002855E / 0xC0028560), which calls the route
        # builder with r2 / r3 = payload[0] / [1] when ctx[1] == 2 (0xC0028A46-0xC0028A58), else 0x5F / 0x5F:
        # sel == 0 (Direct Reply) is exactly ctx[1] == 2 && payload[0] == 0 && payload[1] == 0.
        self.assertEqual(at(0xC00284B4, 0x62), bytes.fromhex(
            "f3b583b016006d46e8f796fc2870002420006870287800f05bfbe87020006871029402200100297103990978a97003994978"
            "012903d00229287103d00ee0042028710be0049b03984278297828000830eef793fd012801d101206871287800f02dfa"))
        self.assertEqual(at(0xC002855C, 8), bytes.fromhex("2a780499039800f0"))           # ldrb; ldr r1,[sp,#0x10]; ldr r0,[sp,#0xc]
        self.assertEqual(armhook.bl_decode(0xC0028562, at(0xC0028562, 4)), 0xC00289D8)
        self.assertEqual(at(0xC0028A46, 0x14), bytes.fromhex("16984078022808d117984378027818a8017803a8"))
        self.assertEqual(armhook.bl_decode(0xC0028A5A, at(0xC0028A5A, 4)), 0xC0017070)
        gate = [l for l in re.search(r"<fv_tx_gate>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1).splitlines()
                if ":\t" in l]
        self.assertEqual(len(gate), 6, gate)
        self.assertRegex(gate[0], r"ldr\s+r1, \[sp, #12\]")
        self.assertRegex(gate[1], r"add\s+r2, sp, #0$")
        self.assertRegex(gate[2], r"push\s+\{r4, lr\}")
        self.assertRegex(gate[3], r"(movs\s+r0, r4|adds\s+r0, r4, #0)$")
        self.assertRegex(gate[4], r"bl\s+[0-9a-f]+ <fv_tx_gate_c>")
        self.assertRegex(gate[5], r"pop\s+\{r4, pc\}")
        gate_c = re.search(r"<fv_tx_gate_c>:\n(.*?)(?:\n\n|\n?\Z)", dis, re.S).group(1)
        self.assertRegex(gate_c, r"\.word\s+0xc0028517")                         # KW_TXC_RET_PTT

    def test_write_error_refused(self):
        os.makedirs(self.out)
        os.mkdir(os.path.join(self.out, "patch.map"))        # a directory where the map file goes
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)

    def test_two_builds_identical(self):
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        out2 = os.path.join(self.tmp, "out2")
        armbuild.build(self.flash, self.hooks, out2, patch_dir=self.patch_dir)
        for n in ("patch.bin", "patch.json"):
            with open(os.path.join(self.out, n), "rb") as a, open(os.path.join(out2, n), "rb") as b:
                self.assertEqual(a.read(), b.read(), n)

    def test_refuses_tracked_tree(self):
        here = os.path.dirname(os.path.abspath(__file__))
        bad = os.path.join(here, "..", "docs", "armbuild_out")
        self.addCleanup(shutil.rmtree, bad, True)
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, bad, patch_dir=self.patch_dir)
        self.assertFalse(os.path.exists(bad))

    def test_bad_hook_site(self):
        self.write_hooks("fv_patch_probe", 0xC0003000)
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)

    def test_missing_call_symbol(self):
        self.write_hooks("nope")
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)

    def test_call_outside_blob_refused(self):
        self.write_hooks("orig_probe")             # the stock target, not the patch
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        self.assertFalse(os.path.exists(os.path.join(self.out, "patch.json")))

    def test_self_check_failure_leaves_nothing(self):
        make_flash(self.flash, code_dirty=True)      # code space not 0xFF: apply refuses
        os.makedirs(self.out)
        stale = os.path.join(self.out, "patch.json")
        with open(stale, "w") as f:
            f.write("{}")
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        self.assertEqual(os.listdir(self.out), [])

    def test_version_text(self):
        for bad in (b"hello", b"V1.11", b"V1.11.000x", b"V1.1\xe9.000"):
            make_flash(self.flash, version=bad)
            with self.assertRaises(SystemExit, msg=bad):
                armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        make_flash(self.flash, version=b"V1.11.000")
        self.assertEqual(armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)["firmware"], "V1.11.000")

    def test_empty_hooks(self):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": []}, f)
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        armbuild.build(self.flash, self.hooks, self.out, allow_no_hooks=True, patch_dir=self.patch_dir)
        self.assertEqual(armpatch.load(os.path.join(self.out, "patch.json"))["sites"], [])

    def test_copy_extra_and_word(self):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": [
                {"name": "probe", "type": "bl", "site": hex(SITE), "call": "fv_patch_probe"},
                {"name": "tab", "type": "copy", "from": "0xC0001100", "len": 16},
                {"name": "tabptr", "type": "word", "site": "0xC0001200", "stock": "0x0", "value": "fv_copy_tab"}]}, f)
        extra = self.extra("tab", """
const unsigned char fv_tab_extra[4] __attribute__((section(".rodata.fv_tab_tab.1"), aligned(4), used)) = {1, 2, 3, 4};
""")
        m = armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        syms = armhook.read_symbols(self.elf())
        self.assertEqual(syms["fv_tab_extra"][0], syms["fv_copy_tab"][0] + 16)
        word = [s for s in m["sites"] if s["addr"] == "0xC0001200"][0]
        self.assertEqual(int.from_bytes(bytes.fromhex(word["new"]), "little"), syms["fv_copy_tab"][0])
        data = open(os.path.join(self.out, "patch.bin"), "rb").read()
        o = syms["fv_copy_tab"][0] - CODE
        self.assertEqual(data[o:o + 20], bytes(16) + b"\x01\x02\x03\x04")

    def _copy_build(self, code, **hook):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": [
                {"name": "probe", "type": "bl", "site": hex(SITE), "call": "fv_patch_probe"},
                dict({"name": "tab", "type": "copy", "from": "0xC0001100", "len": 16}, **hook)]}, f)
        extra = self.extra("tab", code)
        return armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)

    def test_copy_static_extra_refused(self):
        with self.assertRaises(SystemExit) as c:
            self._copy_build("""static const unsigned char fv_tab_extra[4]
__attribute__((section(".rodata.fv_tab_tab.1"), aligned(4), used)) = {1, 2, 3, 4};""")
        self.assertIn("local", str(c.exception))

    def test_copy_misspelled_or_missing_extra_refused(self):
        with self.assertRaises(SystemExit):
            self._copy_build("""const unsigned char fv_tabs_extra[4]
__attribute__((section(".rodata.fv_tab_tab.1"), aligned(4), used)) = {1, 2, 3, 4};""")
        with self.assertRaises(SystemExit):
            self._copy_build("int fv_nothing;")
        self.assertEqual(self._copy_build("int fv_nothing;", extra=0)["sites"][0]["addr"], hex(SITE).upper().replace("X", "x"))

    def test_copy_extra_misplaced_refused(self):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": [
                {"name": "probe", "type": "bl", "site": hex(SITE), "call": "fv_patch_probe"},
                {"name": "tab", "type": "copy", "from": "0xC0001100", "len": 16}]}, f)
        extra = self.extra("tab", """
const unsigned char fv_pad[8] __attribute__((section(".rodata.fv_tab_tab.05"), aligned(4), used)) = {9};
const unsigned char fv_tab_extra[4] __attribute__((section(".rodata.fv_tab_tab.1"), aligned(4), used)) = {1, 2, 3, 4};
""")
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        self.assertFalse(os.path.exists(os.path.join(self.out, "patch.json")))

    def test_word_to_stock_address_refused(self):
        with open(self.hooks, "w") as f:
            json.dump({"hooks": [
                {"name": "probe", "type": "bl", "site": hex(SITE), "call": "fv_patch_probe"},
                {"name": "w", "type": "word", "site": "0xC0001200", "stock": "0x0", "value": "orig_probe"}]}, f)
        with self.assertRaises(SystemExit):
            armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)


    def test_badge_header_generated(self):
        """The badge masks and colours (Task 9) are generated into the build directory, not the source tree."""
        extra = self.extra("badge", '#include "fv_badge_data.h"\n'
                                    "int fv_badge_probe(int i) { return fv_badge_fill[i & 7] + fv_badge_text[i & 7][2][1]; }\n")
        armbuild.build(self.flash, self.hooks, self.out, extra_src=extra, patch_dir=self.patch_dir)
        with open(os.path.join(self.out, "patch.bin"), "rb") as f:
            self.assertIn(bytes.fromhex("c5fc"), f.read())                     # FRNK fill 0xFCC5, little-endian
        self.assertFalse(os.path.exists(os.path.join(armbuild.PATCH_DIR, "fv_badge_data.h")))

    def test_tail_canary(self):
        """Audit T13: the canary sits at 0xC027FF00 and the gap before it is erased flash."""
        armbuild.build(self.flash, self.hooks, self.out, patch_dir=self.patch_dir)
        data = open(os.path.join(self.out, "patch.bin"), "rb").read()
        off = 0xC027FF00 - armbuild.CODE_BASE
        self.assertEqual(data[off:off + 4], b"FVT1")
        self.assertEqual(data[off - 16:off], b"\xff" * 16)                    # the gap is erased flash, not zeros
        self.assertLessEqual(len(data), armbuild.CODE_LEN)

if __name__ == "__main__":
    unittest.main()
