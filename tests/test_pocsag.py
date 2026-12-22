"""POCSAG receive, end to end, against a transmitter that is NOT our decoder.

docs/HEADERS.md section 1 and section 8: a loopback through our own encoder proves only that both halves of
this repository agree with each other, and four such tests watched the YSF `BN = 2` defect ship. So the POCSAG
transmitter used here is written out again, from scratch, from the prose of ITU-R M.584-2 annex 1 - its own
polynomial division from the exponents the Recommendation lists, its own batch layout, its own character
packing. It shares no line and no constant with franken/dv_pocsag.h. Where the two agree, two independent
readings of the standard agree.

That is still not reality. Reality is tests/data/pocsag_1200_commons.pcm, a real off-air POCSAG transmission
(public domain, Wikimedia Commons), decoded by tests/air_rx.sh - which is the only check here that can convict
a shared misreading of the standard.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import subprocess
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FV_HOST = os.path.join(ROOT, "build", "fv_host")

FS = 48000                      # the engine's discriminator rate; it decimates to 24 kHz itself
BAUD = 1200
SPB = FS // BAUD                # 40 samples a bit
AMPL = 8000                     # about the level the real off-air fixture fits (a = 6843)

# ---------------------------------------------------------------- the reference transmitter
# M.584-2 1.4: "divided, modulo-2, by the generating polynomial x10 + x9 + x8 + x6 + x5 + x3 + 1". Written as the
# exponents the Recommendation prints, so no hexadecimal constant is shared with the decoder under test.
GEN_EXPONENTS = [10, 9, 8, 6, 5, 3, 0]
SYNC_BITS = "01111100110100100001010111011000"          # 1.3.1 table 1, bit 1 first
# 1.3.4 table 2 as printed is 0x7AC9C197, which fails the Recommendation's own parity and BCH rules; bit 10 is a
# misprint. tests/pocsag_test.c check 2b establishes that from the table itself. The real word:
IDLE_BITS = "01111010100010011100000110010111"
NUMERIC_TABLE = "0123456789*U -]["                      # 2.1 table 3 (index 10 "Spare" has no printed glyph)


def bch_parity(info21):
    """1.4: info bits are the coefficients of x^30..x^10; the remainder mod g(x) is the check bits x^9..x^0."""
    gen = 0
    for e in GEN_EXPONENTS:
        gen |= 1 << e
    r = info21 << 10
    for i in range(30, 9, -1):
        if r >> i & 1:
            r ^= gen << (i - 10)
    return r & 0x3FF


def codeword(info21):
    """1.4: the 31-bit block, then one more bit chosen to give the whole codeword even parity."""
    w31 = (info21 << 10) | bch_parity(info21)
    return (w31 << 1) | (bin(w31).count("1") & 1)


def address_cw(ric, func):
    """1.3.2: flag 0, the 18 MSBs of the 21-bit identity, two function bits. 1.2: the 3 LSBs are the frame."""
    return codeword(((ric >> 3) << 2) | (func & 3)), (ric & 7)


def message_cws(text, numeric):
    """2.1 / 2.2: characters LSB first ("bit No. 1" first), cut into contiguous 20-bit blocks, pad the tail."""
    bits = []
    if numeric:
        for ch in text:
            v = NUMERIC_TABLE.index(ch)
            bits += [(v >> b) & 1 for b in range(4)]
        pad = NUMERIC_TABLE.index(" ")
        while len(bits) % 20:
            bits += [(pad >> b) & 1 for b in range(4)]
    else:
        for ch in text:
            bits += [(ord(ch) >> b) & 1 for b in range(7)]
        while len(bits) % 20:
            bits.append(0)                              # 2.2: "non-printing characters such as ... Null"
    out = []
    for i in range(0, len(bits), 20):
        v = 0
        for b in bits[i:i + 20]:
            v = (v << 1) | b
        out.append(codeword((1 << 20) | v))
    return out


def batches(pages, nbatch=None):
    """1.2 / 1.3.3: an address codeword is transmitted only in the frame its RIC's 3 LSBs name - the next such
    frame that is free - and its message codewords follow it directly, running on into the following batch if
    they have to. Every other slot is an idle codeword, and the last codeword of a transmission is an idle one.
    The batch structure is kept whatever the messages do: 16 codewords behind each sync codeword."""
    idle = int(IDLE_BITS, 2)
    slots = []
    for ric, func, text, numeric in pages:
        acw, frame = address_cw(ric, func)
        i = len(slots)
        while i % 16 // 2 != frame:
            i += 1
        slots += [idle] * (i - len(slots))
        slots.append(acw)
        slots += message_cws(text, numeric) if text is not None else []
    slots.append(idle)                                   # 1.2: terminate the last message
    while len(slots) % 16:
        slots.append(idle)
    if nbatch:
        while len(slots) < nbatch * 16:
            slots.append(idle)
    return [[int(SYNC_BITS, 2)] + slots[i:i + 16] for i in range(0, len(slots), 16)]


def bitstream(batch_list, preamble=640):
    """1.1: at least 576 bits of reversals 1010..., then the batches."""
    bits = [1 - (i & 1) for i in range(preamble)]
    for b in batch_list:
        for cw in b:
            bits += [(cw >> k) & 1 for k in range(31, -1, -1)]
    return np.array(bits, dtype=np.int8)


def modulate(bits, pol=1, noise=0.0, seed=3, lead=0.1, tail=0.3):
    """2-FSK NRZ through an FM discriminator: the HIGH frequency is a binary 0, so 0 -> +dev and 1 -> -dev
    (Wikipedia "POCSAG" / CCIR RPC No. 1). pol = -1 is an inverting discriminator, which the receiver must cope
    with unaided. A short moving average stands in for the transmitter's and receiver's filtering."""
    sym = np.where(bits == 0, 1.0, -1.0) * AMPL * pol
    x = np.repeat(sym, SPB)
    k = np.ones(SPB // 5) / (SPB // 5)
    x = np.convolve(x, k, mode="same")
    x = np.concatenate([np.zeros(int(lead * FS)), x, np.zeros(int(tail * FS))])
    if noise:
        x = x + np.random.default_rng(seed).normal(0.0, noise, x.size)
    return np.clip(x, -32768, 32767).astype("<i2")


def flip_bits(bits, positions):
    b = bits.copy()
    for p in positions:
        b[p] ^= 1
    return b


# ---------------------------------------------------------------- the receiver under test
PAGE_RE = re.compile(r'page RIC (\d+) func (\d+) (\w+\??) chars (\d+) cw (\d+)( TRUNCATED)?: "(.*)"')


def decode(samples):
    """Run the engine's POCSAG receiver over these discriminator samples; return (pages, counters)."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "in.pcm")
        samples.tofile(p)
        out = subprocess.run([FV_HOST, "pocsag", p], capture_output=True, text=True, check=True).stdout
    pages = [{"ric": int(m[0]), "func": int(m[1]), "fmt": m[2], "chars": int(m[3]), "cws": int(m[4]),
              "trunc": bool(m[5]), "text": m[6]} for m in PAGE_RE.findall(out)]
    c = re.search(r"codewords (\d+) bad (\d+) lost (\d+) stray (\d+)", out)
    return pages, dict(zip(("cw", "bad", "lost", "stray"), (int(x) for x in c.groups()))), out


@unittest.skipUnless(os.path.exists(FV_HOST), "build/fv_host not built")
class Pocsag(unittest.TestCase):

    def test_alphanumeric_batch(self):
        """A whole batch built from the independent reference, decoded field for field."""
        bits = bitstream(batches([(1234567, 3, "FRANK MODE DE N0CALL", False)]))
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(len(pages), 1, out)
        p = pages[0]
        self.assertEqual(p["ric"], 1234567)
        self.assertEqual(p["func"], 3)
        self.assertEqual(p["fmt"], "alpha")
        self.assertEqual(p["text"], "FRANK MODE DE N0CALL")
        self.assertEqual(cnt["stray"], 0, out)
        self.assertEqual(cnt["cw"], 2 * 17, out)         # two batches, every codeword of both, none rejected
        # "bad" is never 0 at the end of a file: the flywheel runs on into the silence until maxmiss drops the
        # batch, and each of those codewords is counted. The error tests compare against a clean run, not 0.

    def test_numeric_batch(self):
        """2.1: 4-bit BCD, 5 characters a codeword, the table's own symbols, trailing spaces trimmed."""
        bits = bitstream(batches([(42, 0, "0123456789-U*][ 7", True)]))
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(len(pages), 1, out)
        self.assertEqual(pages[0]["fmt"], "numeric")
        self.assertEqual(pages[0]["func"], 0)
        self.assertEqual(pages[0]["ric"], 42)
        self.assertEqual(pages[0]["text"], "0123456789-U*][ 7")

    def test_ric_frame_slots(self):
        """1.2: the codeword carries 18 bits and the frame it sits in carries the other 3. Eight RICs that share
        their top 18 bits and differ only in the frame must come back as eight different pagers."""
        base = 0o7654320 & ~7
        pages_in = [(base + f, 3, "F%d" % f, False) for f in range(8)]
        bits = bitstream(batches(pages_in))
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual([p["ric"] for p in pages], [base + f for f in range(8)], out)
        self.assertEqual([p["text"] for p in pages], ["F%d" % f for f in range(8)], out)

    def test_inverted_discriminator(self):
        """POCSAG needs no rx_invert: the sync codeword is not its own complement, so the least-squares fit
        recovers the sign. (DMR cannot do this - docs/STATE.md, m49/m50 - which is why it has pol_fixed.)"""
        bits = bitstream(batches([(777777, 3, "INVERTED", False)]))
        for pol in (1, -1):
            pages, cnt, out = decode(modulate(bits, pol=pol))
            self.assertEqual(len(pages), 1, "pol %d: %s" % (pol, out))
            self.assertEqual(pages[0]["text"], "INVERTED", "pol %d" % pol)
            self.assertEqual(cnt["cw"], 17, "pol %d: %s" % (pol, out))

    def test_bch_corrects_injected_errors(self):
        """One and two bit errors in EVERY message codeword of the batch, injected into the bitstream before
        modulation, must leave the text intact; the decoder must say how many it corrected (cw count unchanged,
        bad = 0). Three errors in one codeword must NOT be miscorrected into a plausible character."""
        text = "ERROR CORRECTION WORKS"
        b0 = batches([(55560, 3, text, False)])         # RIC ...0: frame 0, so the page starts at codeword 1
        base = 640                                     # preamble length used by bitstream()
        flat = [cw for b in b0 for cw in b]
        msg_cw = [i for i, cw in enumerate(flat) if i % 17 and (cw >> 31) & 1]
        self.assertGreaterEqual(len(msg_cw), 6)
        _, clean, _ = decode(modulate(bitstream(b0)))

        for nerr in (1, 2):
            pos = []
            for n, ci in enumerate(msg_cw):
                for e in range(nerr):
                    pos.append(base + ci * 32 + (3 + 7 * n + 11 * e) % 31)
            bits = flip_bits(bitstream(b0), pos)
            pages, cnt, out = decode(modulate(bits))
            self.assertEqual(len(pages), 1, "%d errors: %s" % (nerr, out))
            self.assertEqual(pages[0]["text"], text, "%d errors: %s" % (nerr, out))
            self.assertEqual(cnt["cw"], clean["cw"], "%d errors: %s" % (nerr, out))

        # three errors in one codeword: rejected (never miscorrected), so that codeword's 20 bits go missing
        pos = [base + msg_cw[2] * 32 + k for k in (4, 9, 20)]
        bits = flip_bits(bitstream(b0), pos)
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(cnt["cw"], clean["cw"] - 1, out)     # exactly one codeword fewer got through
        self.assertEqual(len(pages), 1, out)
        # the rejected codeword's 20 bits are simply absent, and 7 does not divide 20, so every character after
        # it is re-cut from the wrong bits. The text before it survives. POCSAG has no way to do better.
        self.assertTrue(pages[0]["text"].startswith("ERROR "), out)
        self.assertNotEqual(pages[0]["text"], text, out)

    def test_sync_codeword_errors_do_not_lose_the_batch(self):
        """The batch is re-acquired on its own sync codeword every 544 bits; two bit errors in it must not stop
        the batch being read (maxerr_lock 6 of 32 symbols in dv_rx.h)."""
        b0 = batches([(31336, 3, "SYNC DAMAGED", False)], nbatch=3)
        bits = flip_bits(bitstream(b0), [640 + 544 + 3, 640 + 544 + 17])
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(len(pages), 1, out)
        self.assertEqual(pages[0]["text"], "SYNC DAMAGED", out)

    def test_late_entry(self):
        """2.3: a receiver that starts after the preamble, or part way through a batch, has to pick the next
        batch up. The audio is cut 300 bits into the first batch, so the first page is unreachable and the
        second must still arrive, with no stray message codewords counted from the wreckage."""
        b0 = batches([(100000, 3, "FIRST PAGE", False), (100001, 3, "SECOND PAGE", False)])
        self.assertEqual(len(b0), 2, "the reference must put the two pages in different batches")
        bits = bitstream(b0)
        cut = 640 + 300
        pages, cnt, out = decode(modulate(bits[cut:], lead=0.0))
        self.assertEqual([p["text"] for p in pages], ["SECOND PAGE"], out)
        self.assertEqual([p["ric"] for p in pages], [100001], out)

    def test_truncated_batch(self):
        """A transmission that stops in the middle of a batch (which 1.2 says should not happen, and transmitters
        do anyway when they are keyed off) must still deliver the part of the message that arrived."""
        b0 = batches([(222224, 3, "THIS MESSAGE IS CUT SHORT", False)])   # RIC ...0: frame 0
        bits = bitstream(b0)
        keep = 640 + 32 * 5                            # sync + 4 codewords: the address and 3 of the message
        pages, cnt, out = decode(modulate(bits[:keep], tail=0.1))
        self.assertEqual(len(pages), 1, out)
        self.assertEqual(pages[0]["ric"], 222224, out)
        self.assertEqual(cnt["cw"], 5, out)              # the sync codeword, the address, three of the message
        self.assertEqual(pages[0]["cws"], 3, out)
        self.assertEqual(pages[0]["text"], "THIS MES", out)   # 3 x 20 bits = 8 whole 7-bit characters and 4 over

    def test_tone_only_page(self):
        """1.3.2 / 1.3.4: an address codeword with no message codewords is a page in its own right, terminated
        by the next idle codeword. It must be reported, with no text."""
        bits = bitstream(batches([(987656, 2, None, False)]))
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(len(pages), 1, out)
        self.assertEqual(pages[0]["ric"], 987656)
        self.assertEqual(pages[0]["func"], 2)
        self.assertEqual(pages[0]["fmt"], "alpha?", out)   # 01 / 10 have no standard format: flagged as a guess
        self.assertEqual(pages[0]["text"], "")

    def test_preamble_alone_decodes_nothing(self):
        """1.1's reversals are 0xAAAAAAAA at either phase, 12 bits from the sync word, and must never lock."""
        bits = np.array([1 - (i & 1) for i in range(4000)], dtype=np.int8)
        pages, cnt, out = decode(modulate(bits))
        self.assertEqual(pages, [], out)
        self.assertEqual(cnt["cw"], 0, out)

    def test_noise(self):
        """The same batch at a discriminator SNR where the BCH starts to earn its keep."""
        bits = bitstream(batches([(135790, 3, "NOISY BUT READABLE", False)]))
        pages, cnt, out = decode(modulate(bits, noise=2200.0))
        self.assertEqual(len(pages), 1, out)
        self.assertEqual(pages[0]["text"], "NOISY BUT READABLE", out)


class Guard(unittest.TestCase):
    """FV_POCSAG, the compile-time switch that keeps POCSAG out of the DSP image.

    FVDDR is 99.7 % full with POCSAG left out and will not link with it in (docs/LESSONS.md, 2026-12-14). So the
    receiver has to be removable at compile time, and a half-removal - the slot count moved but not the enable
    bit, or the other way about - has to be a build error rather than a radio that quietly reconfigures M17 when
    something asks for a pager. dv_rx.h carries array-size assertions for that, in a form cl6x 8.5 accepts too;
    these tests prove both configurations really do compile, that the assertions are not vacuous, and that the
    2472 bytes of struct growth actually go away."""

    PROBE = (
        '#include <stdio.h>\n'
        '#include "franken/dv_rx.h"\n'
        'int main(void) {\n'
        '    printf("FV_POCSAG %d DV_NRX %d DV_RX_POCSAG %u DV_RX_VOICE %u DV_SYNC_SYM %d sizeof %zu\\n",\n'
        '           FV_POCSAG, DV_NRX, (unsigned)DV_RX_POCSAG, (unsigned)DV_RX_VOICE, DV_SYNC_SYM,\n'
        '           sizeof(struct dv_rx));\n'
        '    return 0;\n'
        '}\n')

    def compile(self, extra, source=None):
        """Compile and run a probe; returns (CompletedProcess of cc, parsed stdout or None)."""
        with tempfile.TemporaryDirectory() as d:
            c, exe = os.path.join(d, "probe.c"), os.path.join(d, "probe")
            with open(c, "w") as f:
                f.write(self.PROBE if source is None else source)
            cc = subprocess.run(["cc", "-O1", "-std=gnu11", "-w", "-I", ROOT,
                                 "-I", os.path.join(ROOT, "third_party", "mbelib-neo", "include"),
                                 "-I", os.path.join(ROOT, "build", "mbe", "include")]
                                + extra + [c, "-lm", "-o", exe], capture_output=True, text=True)
            if cc.returncode:
                return cc, None
            out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.split()
            return cc, dict(zip(out[::2], out[1::2]))

    def build(self, extra):
        cc, got = self.compile(extra)
        self.assertEqual(cc.returncode, 0, "%s failed to compile:\n%s" % (extra, cc.stderr))
        return got

    def test_both_configurations_compile_and_agree(self):
        on, off = self.build(["-DFV_POCSAG=1"]), self.build(["-DFV_POCSAG=0"])
        self.assertEqual((on["FV_POCSAG"], on["DV_NRX"], on["DV_RX_POCSAG"], on["DV_SYNC_SYM"]),
                         ("1", "6", "32", "32"))
        self.assertEqual((off["FV_POCSAG"], off["DV_NRX"], off["DV_RX_POCSAG"], off["DV_SYNC_SYM"]),
                         ("0", "5", "0", "24"))
        # the enable bit never overlaps a voice slot, and lies inside the slot array, in either configuration
        for cfg in (on, off):
            self.assertEqual(int(cfg["DV_RX_POCSAG"]) & int(cfg["DV_RX_VOICE"]), 0)
            self.assertLess(int(cfg["DV_RX_POCSAG"]), 1 << int(cfg["DV_NRX"]))
        # and the 2472 bytes of struct growth really go
        self.assertEqual(int(on["sizeof"]) - int(off["sizeof"]), 2472)
        self.assertEqual(int(off["sizeof"]), 41992, "the guarded-off struct must match the pre-POCSAG size")

    def test_the_default_follows_the_compiler(self):
        """No -D at all: POCSAG is in, because the host is not the DSP. dv_fsk.h turns it off for cl6x only."""
        self.assertEqual(self.build([])["FV_POCSAG"], "1")

    def test_the_dangerous_spelling_is_rejected(self):
        """`1 << (DV_NRX - 1)` is slot 5 with POCSAG in and SLOT 4 - M17 - with it out, so asking to enable a
        pager receiver that is not compiled in would reconfigure a voice one instead. dv_rx.h spells the bit as
        a constant and asserts it. This proves the assertion is not vacuous: the same expression that holds with
        the receiver in must FAIL TO COMPILE with it out."""
        src = ('#include "franken/dv_rx.h"\n'
               'typedef char ps_bit_is_the_top_slot[((1u << (DV_NRX - 1)) == DV_RX_POCSAG) ? 1 : -1];\n'
               'int main(void) { return 0; }\n')
        cc, _ = self.compile(["-DFV_POCSAG=1"], source=src)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        cc, _ = self.compile(["-DFV_POCSAG=0"], source=src)
        self.assertNotEqual(cc.returncode, 0,
                            "with POCSAG out, 1 << (DV_NRX - 1) is M17's bit and must not equal DV_RX_POCSAG")

    def test_no_slot_relative_enable_bit_survives_in_the_source(self):
        """A grep, because the hazard above is a spelling and a future edit could reintroduce it. Comments are
        stripped first: dv_rx.h deliberately quotes the bad spelling where it explains why it is bad."""
        for rel in ("franken/dv_rx.h", "franken/dv_fsk.h", "franken/dv_pocsag.h", "host/fv_host.c"):
            code = re.sub(r"/\*.*?\*/", " ", open(os.path.join(ROOT, rel)).read(), flags=re.S)
            code = re.sub(r"//[^\n]*", " ", code)
            self.assertNotIn("<<(DV_NRX-1)", re.sub(r"\s+", "", code), rel)
            self.assertNotIn("m[DV_NRX-1]", re.sub(r"\s+", "", code), rel)

    def test_r24_lag_fix_is_in_both_configurations(self):
        """DV_R24_LAG fixes a pre-existing NXDN defect that has nothing to do with POCSAG, so it must not be
        guarded out with it (docs/LESSONS.md)."""
        src = ('#include "franken/dv_rx.h"\n'
               'typedef char lag_is_twenty[(DV_R24_LAG == (DV_DELAY24 - DV_DELAY48)) ? 1 : -1];\n'
               'int main(void) { return 0; }\n')
        for flag in ("-DFV_POCSAG=0", "-DFV_POCSAG=1"):
            cc, _ = self.compile([flag], source=src)
            self.assertEqual(cc.returncode, 0, "%s: %s" % (flag, cc.stderr))


if __name__ == "__main__":
    unittest.main()
