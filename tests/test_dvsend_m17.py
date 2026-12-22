#!/usr/bin/env python3
"""tests for the M17 network seeder: tools/dv_send.py m17 and build/fv_dvnet m17.

The datagram layout these check is the one MMDVMHost was MEASURED to accept (docs/ONAIR_20261215_m17.md); its
own source is GPL-2.0 and was not read. So these tests are not a derivation - they are a tripwire: if the
wrapping ever drifts from the bytes the hotspot answered "M17, received network voice transmission from N0CALL
to ALL" to, they fail here instead of silently on the air.

Everything the tests compare against is reimplemented here independently of the tools - base-40 from M17 spec
appendix A, the CRC from spec 2.5.1 and its four published test vectors - so a shared mistake cannot pass.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import socket
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
DV_SEND = os.path.join(ROOT, "tools", "dv_send.py")
FV_DVNET = os.path.join(ROOT, "build", "fv_dvnet")
WAV = os.path.join(HERE, "data", "speech_joe_radio.wav")

ALPH = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."


def crc16(data):
    """M17 spec 2.5.1, written from the specification: poly 0x5935, init 0xFFFF, MSB first, no final xor."""
    r = 0xFFFF
    for b in data:
        for k in range(7, -1, -1):
            fb = ((r >> 15) & 1) ^ ((b >> k) & 1)
            r = (r << 1) & 0xFFFF
            if fb:
                r ^= 0x5935
    return r


def call_encode(c):
    """M17 spec appendix A: base-40, first character in the least significant bits, 6 bytes big-endian."""
    if c.upper() in ("ALL", "@ALL"):
        return b"\xff\xff\xff\xff\xff\xff"
    v = 0
    for ch in reversed(c.upper()):
        v = v * 40 + ALPH.index(ch)
    return v.to_bytes(6, "big")


def lsf28(src="N0CALL", dst="ALL", can=0, meta=bytes(14)):
    t = 0x0005 | ((can & 15) << 7)          # bit 0 stream, bits 1-2 voice, bits 7-10 CAN
    return call_encode(dst) + call_encode(src) + t.to_bytes(2, "big") + meta


def write_frames(path, nframes, lsf=None):
    """fv_dvnet's container: u8 type | u16be nbits | ceil(nbits/8) bytes. M17 records are 46 bytes = 368 bits."""
    L = lsf if lsf is not None else lsf28()
    with open(path, "wb") as f:
        for k in range(nframes):
            rec = L + struct.pack(">H", k & 0x7FFF) + bytes((k + i) & 0xFF for i in range(16))
            assert len(rec) == 46
            f.write(bytes([1]) + struct.pack(">H", 368) + rec)


def free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run_seeder(frames, secs, count=1, gap=0.1, timeout=20.0):
    """Run tools/dv_send.py m17 against a loopback listener; return the datagrams and the source port."""
    local = free_udp_port()
    gw = free_udp_port()
    r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    r.bind(("127.0.0.1", local))
    r.settimeout(3.0)
    env = dict(os.environ, M17_GW_PORT=str(gw), M17_LOCAL_PORT=str(local))
    p = subprocess.Popen([sys.executable, DV_SEND, "m17", frames, "N0CALL", "ALL", str(secs), str(count), str(gap)],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    pkts, ports = [], set()
    try:
        while True:
            d, a = r.recvfrom(4096)
            pkts.append(d)
            ports.add(a[1])
    except socket.timeout:
        pass
    out = p.communicate(timeout=timeout)[0]
    r.close()
    return pkts, ports, gw, out


class CRCVectors(unittest.TestCase):
    """The one field that did not need measuring, because the specification publishes its own test vectors."""

    def test_spec_vectors(self):
        self.assertEqual(crc16(b""), 0xFFFF)
        self.assertEqual(crc16(b"A"), 0x206E)
        self.assertEqual(crc16(b"123456789"), 0x772B)
        self.assertEqual(crc16(bytes(range(256))), 0x1C31)

    def test_dv_send_agrees(self):
        """tools/dv_send.py carries its own copy (it is scp'd to the hotspot as one file); hold them together."""
        with open(DV_SEND) as f:
            src = f.read()
        ns = {}
        exec(src[src.index("def m17_crc("):src.index("def m17(")], ns)
        for v in (b"", b"A", b"123456789", bytes(range(256)), lsf28()):
            self.assertEqual(ns["m17_crc"](v), crc16(v))


class Base40(unittest.TestCase):
    def test_spec_worked_example(self):
        """M17 spec appendix A: AB1CD = ((((4 x 40 + 3) x 40 + 28) x 40 + 2) x 40 + 1) = 0x9FDD51."""
        self.assertEqual(call_encode("AB1CD"), (0x9FDD51).to_bytes(6, "big"))

    def test_broadcast(self):
        self.assertEqual(call_encode("ALL"), b"\xff" * 6)

    def test_n0call(self):
        self.assertEqual(call_encode("N0CALL").hex(), "00004b13d106")


class Datagram(unittest.TestCase):
    """The layout measured against MMDVMHost: 'M17 ' | sid(2) | LSF(28) | FN(2) | payload(16) | CRC(2)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = self.td.name
        self.addCleanup(self.td.cleanup)
        self.frames = os.path.join(self.tmp, "m17.frames")
        write_frames(self.frames, 60)

    def test_one_call(self):
        pkts, ports, gw, out = run_seeder(self.frames, 1.0)
        self.assertEqual(len(pkts), 25, out)                       # 1.0 s / 40 ms
        self.assertEqual(ports, {gw}, "MMDVMHost checks the SOURCE port, so the seeder must bind it")
        L = lsf28()
        sid = pkts[0][4:6]
        for k, d in enumerate(pkts):
            self.assertEqual(len(d), 54)
            self.assertEqual(d[0:4], b"M17 ")                      # with the trailing space
            self.assertEqual(d[4:6], sid, "one stream id for the whole call")
            self.assertEqual(d[6:12], call_encode("ALL"))          # destination
            self.assertEqual(d[12:18], call_encode("N0CALL"))      # source
            self.assertEqual(d[18:20], b"\x00\x05")                # TYPE: stream + voice, CAN 0
            self.assertEqual(d[20:34], bytes(14))                  # META
            self.assertEqual(d[6:34], L)
            fn = struct.unpack(">H", d[34:36])[0]
            self.assertEqual(fn & 0x7FFF, k)
            self.assertEqual(fn >> 15, 1 if k == len(pkts) - 1 else 0, "end of stream only on the last frame")
            self.assertEqual(d[36:52], bytes((k + i) & 0xFF for i in range(16)))
            self.assertEqual(struct.unpack(">H", d[52:54])[0], crc16(d[0:52]))

    def test_stream_id_is_fresh_per_call(self):
        """The DMR lesson: a repeated stream id makes MMDVMHost drop the second call as a continuation."""
        pkts, _, _, out = run_seeder(self.frames, 0.2, count=3)
        self.assertEqual(len(pkts), 15, out)
        sids = {pkts[0][4:6], pkts[5][4:6], pkts[10][4:6]}
        self.assertEqual(len(sids), 3, "a fresh 16-bit stream id per call")
        for c in range(3):
            self.assertEqual(len(set(d[4:6] for d in pkts[5 * c:5 * c + 5])), 1)
            self.assertEqual(struct.unpack(">H", pkts[5 * c + 4][34:36])[0] >> 15, 1)

    def test_rejects_a_callsign_that_is_not_in_the_frames(self):
        """The LSF is in the file, so SRC and DST on the command line build nothing - they must be checked."""
        p = subprocess.run([sys.executable, DV_SEND, "m17", self.frames, "W1AW", "ALL", "0.1"],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("holds a call from N0CALL to ALL, not from W1AW to ALL", p.stdout + p.stderr)

    def test_rejects_other_modes_frames(self):
        """A DMR or NXDN frames file is 264 bits a record; sending it as M17 must stop, not go out mangled."""
        bad = os.path.join(self.tmp, "bad.frames")
        with open(bad, "wb") as f:
            f.write(bytes([1]) + struct.pack(">H", 264) + bytes(33))
        p = subprocess.run([sys.executable, DV_SEND, "m17", bad, "N0CALL", "ALL", "0.2"],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not M17 stream records", p.stdout + p.stderr)


@unittest.skipUnless(os.path.exists(FV_DVNET) and os.path.exists(WAV), "build/fv_dvnet not built")
class Generator(unittest.TestCase):
    """build/fv_dvnet m17: the records, and that its LSF is the same base-40 the specification describes."""

    def test_records(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        out = os.path.join(td.name, "m17.frames")
        p = subprocess.run([FV_DVNET, "m17", WAV, "N0CALL", "ALL", out], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("Codec 2 3200", p.stdout)
        with open(out, "rb") as f:
            raw = f.read()
        recs, i = [], 0
        while i < len(raw):
            ty, nb = raw[i], raw[i + 1] << 8 | raw[i + 2]
            nby = (nb + 7) // 8
            recs.append((ty, nb, raw[i + 3:i + 3 + nby]))
            i += 3 + nby
        self.assertGreater(len(recs), 100)
        self.assertEqual(set((t, n, len(b)) for t, n, b in recs), {(1, 368, 46)},
                         "M17 has no setup or release record: the LSF rides in every packet")
        self.assertEqual(len(set(b[:28] for _, _, b in recs)), 1, "the same LSF in every record")
        self.assertEqual(recs[0][2][:28], lsf28(), "dv_m17.h's LSF = the specification's own encoding")
        for k, (_, _, b) in enumerate(recs):
            self.assertEqual(struct.unpack(">H", b[28:30])[0], k & 0x7FFF)   # and bit 15 clear: dv_send sets it
        self.assertGreater(len(set(b[30:46] for _, _, b in recs)), 10, "the payload is speech, not a constant")

    def test_callsign_src_dst_order(self):
        """fv_dvnet m17 SRC DST: destination first in the LSF, source second - the order MMDVMHost read back."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        out = os.path.join(td.name, "m17.frames")
        p = subprocess.run([FV_DVNET, "m17", WAV, "N0CALL", "M17-M17", out], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(out, "rb") as f:
            rec = f.read()[3:49]
        self.assertEqual(rec[0:6], call_encode("M17-M17"))
        self.assertEqual(rec[6:12], call_encode("N0CALL"))


if __name__ == "__main__":
    unittest.main()
