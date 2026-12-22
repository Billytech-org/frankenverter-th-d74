#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later  (imports third_party/mmdvm-nxdn, which is GPL-2.0-or-later)
"""NXDN-1: the frames a Frank NXDN key-up puts on the air, read by a decoder that is not ours.

`docs/HEADERS.md` section 8 is the list of four green tests that watched a YSF defect ship.  Every one of them
compared our transmitter against our own receiver, or against bytes our own transmitter had chosen.  This test
refuses that: `build/nxdn_dump` writes the air bits, and `third_party/mmdvm-nxdn/mmdvmnxdn.py` - a transcription
of MMDVMHost's own NXDN receive path, GPL-2.0-or-later, nothing of ours in it - says what the hotspot would make
of them.  The field values asserted here are quoted from the published specification, clause by clause:

  * NXDN TS 1-A Ver. 1.3 table 5.2-1 "Configuration of LICH" - RF channel type, USC type, steal flag, direction.
  * TS 1-A 4.2.1 and 4.3.1.3 - **RDCH** is the RF Direct Channel of a *conventional* system.  RTCH is a trunked
    system's traffic channel, and that is what we used to claim to be.
  * TS 1-A 4.3.2.2 / figure 4.3-8 "SACCH Channel Mapping" - a superframe structure in a 4-frame unit during
    transmission, and **non-superframe structure in a single frame unit at the beginning and end**.
  * TS 1-A 4.5.3 (2) - the LICH carries 1 bit of even parity over its 4 most significant bits.
  * TS 1-A 6.3.1 table 6.3-2 - the SACCH's 2-bit Structure field: 0 0 is "4/4 SACCH (last) or single SACCH",
    1 1 is "1/4 SACCH (head)".
  * TS 1-A 6.3.3 - for the SACCH *without* superframe structure "the bit length of the message is substantively
    18 bits but not 72 bits".
  * TS 1-A table 6.4-1 and table 6.4-12 - VCALL is 00 0001 on SA or FA1; TX_REL is 00 1000 and rides FA1 or FA2,
    never a SACCH; IDLE is 01 0000 and is one octet (figure 6.4-41), so it is the one call-control message that
    fits 18 bits.
  * TS 1-A 9.1 - a spare field transmits the null pattern.

What this is NOT: an off-air capture of somebody else's NXDN radio.  No such fixture exists in this repo and none
was obtainable; see the report in docs/HEADERS.md section 5.
"""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FV = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(FV, "third_party", "mmdvm-nxdn"))
import mmdvmnxdn as mm  # noqa: E402

DUMP = os.path.join(FV, "build", "nxdn_dump")
RAN, SRC, DST, NVOICE = 1, 1234, 91, 8


def lich_byte(rfct, usc, steal, direction):
    """Assemble a LICH octet from table 5.2-1's fields and 4.5.3's even parity over the 4 MSBs."""
    v = (rfct << 6) | (usc << 4) | (steal << 2) | (direction << 1)
    return v | (bin(v >> 4).count("1") & 1)


# Table 5.2-2 lists the inbound (SU -> TR) setting for the announce / release frame as `0 1 0 0 0 0 0` - RTCH,
# SACCH non-superframe, both halves FACCH1, inbound - and the voice frame as `0 1 1 0 1 1 0`.  On a conventional
# channel the RF channel type is RDCH (1 0) rather than RTCH (0 1); the other fields are unchanged.
LICH_ANNOUNCE = lich_byte(mm.RFCT_RDCH, mm.USC_SACCH_NS, mm.STEAL_FACCH, mm.DIR_INBOUND)
LICH_VOICE = lich_byte(mm.RFCT_RDCH, mm.USC_SACCH_SS, mm.STEAL_NONE, mm.DIR_INBOUND)


def frames(nhdr=1, nterm=1):
    subprocess.run(["make", "-s", os.path.relpath(DUMP, FV)], cwd=FV, check=True,
                   stdout=subprocess.DEVNULL)
    blob = subprocess.run([DUMP, str(RAN), str(SRC), str(DST), str(NVOICE), str(nhdr), str(nterm)],
                          check=True, stdout=subprocess.PIPE).stdout
    assert len(blob) % mm.FRAME_BITS == 0, len(blob)
    return [list(blob[i:i + mm.FRAME_BITS]) for i in range(0, len(blob), mm.FRAME_BITS)]


def descramble(frame):
    return [b ^ ((mm.SCRAMBLER[i >> 3] >> (7 - (i & 7))) & 1) for i, b in enumerate(frame)]


class Sanity(unittest.TestCase):
    """The instrument before the measurement: a decoder that accepts anything proves nothing."""

    def test_literals_match_the_tables(self):
        # table 5.2-2, with RDCH substituted for RTCH: 1000000 + parity 1, and 1010110 + parity 0
        self.assertEqual(LICH_ANNOUNCE, 0x81)
        self.assertEqual(LICH_VOICE, 0xAC)
        # 4.5.3(2) even parity, and MMDVM's hard-coded switch, must agree on everything we transmit
        for b in (LICH_ANNOUNCE, LICH_VOICE):
            self.assertEqual(mm.lich_parity_ts1a(b), b & 1, "%02X fails TS 1-A 4.5.3" % b)
            self.assertEqual(mm.lich_parity_mmdvm(b), b & 1, "%02X fails MMDVMHost's parity check" % b)

    def test_the_decoder_rejects_a_damaged_frame(self):
        f = frames()[0]
        bad = list(f)
        for i in range(96, 140):                                  # chew up the first FACCH1 half
            bad[i] ^= 1
        for i in range(240, 284):                                 # and the second
            bad[i] ^= 1
        host = mm.Host(ran=RAN)
        host.frame(bad)
        self.assertEqual(host.call_opened(), [], "a decoder that opens a call on noise is not a check")

    def test_the_decoder_rejects_the_wrong_ran(self):
        host = mm.Host(ran=(RAN + 1) % 64)
        host.frame(frames()[0])
        self.assertEqual(host.call_opened(), [])


class Announce(unittest.TestCase):
    """The first and last frame of a transmission: TS 1-A 4.3.2.2's single, non-superframe SACCH."""

    def setUp(self):
        self.f = frames()
        self.assertEqual(len(self.f), NVOICE + 2)

    def test_lich_is_the_table_5_2_2_setting(self):
        for i in (0, len(self.f) - 1):
            lich = mm.LICH(descramble(self.f[i]))
            self.assertEqual(lich.raw, LICH_ANNOUNCE, "frame %d LICH %02X" % (i, lich.raw))
            self.assertEqual(lich.rfct, mm.RFCT_RDCH)             # conventional, not a trunked traffic channel
            self.assertEqual(lich.fct, mm.USC_SACCH_NS)           # the defect: this used to say SACCH superframe
            self.assertEqual(lich.option, mm.STEAL_FACCH)
            self.assertEqual(lich.direction, mm.DIR_INBOUND)
            self.assertTrue(lich.valid_ts1a and lich.valid_mmdvm)

    def test_sacch_is_a_single_18_bit_message(self):
        for i in (0, len(self.f) - 1):
            sacch = mm.SACCH(descramble(self.f[i]))
            self.assertTrue(sacch.valid, "frame %d SACCH CRC-6" % i)
            self.assertEqual(sacch.structure, mm.SR_SINGLE)       # 6.3.1 table 6.3-2, not a quarter of anything
            self.assertEqual(sacch.ran, RAN)
            self.assertEqual(len(sacch.message), 18)              # 6.3.3: substantively 18 bits, not 72
            self.assertEqual(mm._bits_val(sacch.message, 0, 8), mm.MT_IDLE)    # table 6.4-12: 01 0000
            self.assertEqual(mm._bits_val(sacch.message, 8, 10), 0)            # 9.1: spare = null pattern

    def test_the_layer_3_message_rides_both_facch1_halves(self):
        want = {0: mm.MT_VCALL, len(self.f) - 1: mm.MT_TX_REL}
        for i, mt in want.items():
            de = descramble(self.f[i])
            for offset in (mm.FSW_BITS + mm.LICH_BITS + mm.SACCH_BITS,
                           mm.FSW_BITS + mm.LICH_BITS + mm.SACCH_BITS + mm.FACCH1_BITS):
                facch = mm.FACCH1(de, offset)
                self.assertTrue(facch.valid, "frame %d FACCH1 CRC-12 at %d" % (i, offset))
                l3 = mm.Layer3(facch.message)
                self.assertEqual(l3.message_type, mt)
                self.assertEqual(l3.source, SRC)
                self.assertEqual(l3.destination, DST)
                self.assertTrue(l3.is_group)


class Superframe(unittest.TestCase):
    """The voice frames in between: the four-frame SACCH superframe, 1/4 first."""

    def setUp(self):
        self.f = frames()

    def test_voice_lich(self):
        for i in range(1, len(self.f) - 1):
            lich = mm.LICH(descramble(self.f[i]))
            self.assertEqual(lich.raw, LICH_VOICE, "frame %d LICH %02X" % (i, lich.raw))
            self.assertEqual(lich.fct, mm.USC_SACCH_SS)
            self.assertEqual(lich.option, mm.STEAL_NONE)

    def test_structure_counts_down_from_the_head(self):
        got = [mm.SACCH(descramble(self.f[i])).structure for i in range(1, len(self.f) - 1)]
        want = [[mm.SR_1_4, mm.SR_2_4, mm.SR_3_4, mm.SR_4_4][i % 4] for i in range(len(got))]
        self.assertEqual(got, want)                               # 1/4 head, 2/4, 3/4, 4/4 - table 6.3-2

    def test_the_superframe_reassembles_into_the_same_call(self):
        l3 = mm.Layer3()
        for i in range(1, 5):
            sacch = mm.SACCH(descramble(self.f[i]))
            self.assertTrue(sacch.valid)
            l3.put(sacch.message, 18 * (mm.SR_1_4 - sacch.structure))
        self.assertEqual(l3.message_type, mm.MT_VCALL)
        self.assertEqual((l3.source, l3.destination), (SRC, DST))


class WhatTheHotspotWouldDo(unittest.TestCase):
    """MMDVMHost's own `processVoice` dispatch, run over the whole transmission."""

    def test_header_then_voice_then_end_of_transmission(self):
        host = mm.Host(ran=RAN)
        f = frames()
        for frame in f:
            host.frame(frame)
        kinds = [e[0] for e in host.events]
        self.assertEqual(kinds[0], "received RF header",
                         "the first frame must be a header, not a late entry: %r" % (host.events[0],))
        self.assertEqual(kinds[-1], "end of transmission",
                         "TX_REL must end the call rather than leave it to time out: %r" % (host.events[-1],))
        self.assertEqual(kinds[1:-1], ["voice"] * NVOICE)
        self.assertEqual(host.events[0][1], "from %u to TG %u" % (SRC, DST))

    def test_no_frame_is_ever_dropped(self):
        host = mm.Host(ran=RAN)
        for frame in frames():
            host.frame(frame)
        self.assertEqual([e for e in host.events if e[0] == "dropped"], [])

    def test_the_engines_repeated_setup_and_release_still_work(self):
        """`src/fv_engine.h` sends FV_HDR_NXDN = 4 VCALL frames and FV_TRM_REP = 2 TX_REL frames, to cover the
        transmitter's ramp-up gap. Figure 4.3-8 draws one of each; repeating a single-SACCH frame is a departure
        from the figure, so check what the repeats do rather than assuming they are free."""
        host = mm.Host(ran=RAN)
        for frame in frames(nhdr=4, nterm=2):
            host.frame(frame)
        kinds = [e[0] for e in host.events]
        self.assertEqual(kinds[0], "received RF header")
        self.assertEqual(kinds.count("received RF header"), 4)       # idempotent: no second call is opened
        self.assertEqual(kinds.count("received RF late entry"), 0)
        self.assertEqual(kinds.count("end of transmission"), 1)      # the first TX_REL ends it
        self.assertEqual(kinds[-1], "dropped")                       # ...and the second is harmlessly ignored
        self.assertEqual(host.events[-1][1], "TX_REL with no call open")
        self.assertEqual([e for e in host.events[:-1] if e[0] == "dropped"], [])


if __name__ == "__main__":
    unittest.main()
