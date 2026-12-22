#!/usr/bin/env python3
"""A Python transcription of MMDVMHost's NXDN receive path, used as an independent decoder for our transmitter.

Derived from **MMDVMHost** by Jonathan Naylor, G4KLX - `NXDNLICH.cpp`, `NXDNSACCH.cpp`, `NXDNFACCH1.cpp`,
`NXDNLayer3.cpp`, `NXDNCRC.cpp`, `NXDNConvolution.cpp`, the `SCRAMBLER` table and the `CNXDNControl::processVoice`
decision logic, and the constants of `NXDNDefines.h`.  Upstream: <https://github.com/g4klx/MMDVMHost>.

It is here rather than in `tools/` because it is derived work under the **GNU General Public License, version 2
or later**, and is not ours to relicense.  Nothing in `franken/` or `src/` includes or links any of it; it is a
host-side test instrument only, exactly like `third_party/mmdvm-rx/mmdvmrx.py`.

SPDX-License-Identifier: GPL-2.0-or-later

## Why it exists

`docs/HEADERS.md` section 8 is the record of four green tests that watched a defect ship: our receiver shares
every convention with our transmitter, so a loopback decode proves only that we agree with ourselves.  This is a
*second* implementation, written by somebody else, of the receiver our transmissions actually have to satisfy -
the hotspot's.  Point it at `build/nxdn_dump`'s output and it says what MMDVMHost would say.

    python3 third_party/mmdvm-nxdn/mmdvmnxdn.py frames.bits          # 384 bytes, one bit each, per frame

Trusting it: it is a transcription, not a measurement, and it is not a substitute for an off-air capture of
somebody else's NXDN radio.  What it does rule out is the whole class of faults where our encoder and our decoder
agree with each other and with nothing else.
"""
import sys

# ---- NXDNDefines.h -------------------------------------------------------------------------------------------
FSW_BITS = 20
LICH_BITS = 16
SACCH_BITS = 60
FACCH1_BITS = 144
FRAME_BITS = 384
FSW = 0xCDF59

RFCT_RCCH, RFCT_RTCH, RFCT_RDCH, RFCT_RTCH_C = 0, 1, 2, 3
USC_SACCH_NS, USC_UDCH, USC_SACCH_SS, USC_SACCH_IDLE = 0, 1, 2, 3
STEAL_FACCH, STEAL_FACCH1_1, STEAL_FACCH1_2, STEAL_NONE = 0, 1, 2, 3
DIR_INBOUND, DIR_OUTBOUND = 0, 1
SR_SINGLE = SR_4_4 = 0
SR_3_4, SR_2_4, SR_1_4 = 1, 2, 3
MT_VCALL, MT_TX_REL, MT_IDLE = 0x01, 0x08, 0x10

# CNXDNControl::SCRAMBLER - 48 bytes, the whole frame, the FSW's bytes zero
SCRAMBLER = [
    0x00, 0x00, 0x00, 0x82, 0xA0, 0x88, 0x8A, 0x00, 0xA2, 0xA8, 0x82, 0x8A, 0x82, 0x02,
    0x20, 0x08, 0x8A, 0x20, 0xAA, 0xA2, 0x82, 0x08, 0x22, 0x8A, 0xAA, 0x08, 0x28, 0x88,
    0x28, 0x28, 0x00, 0x0A, 0x02, 0x82, 0x20, 0x28, 0x82, 0x2A, 0xAA, 0x20, 0x22, 0x80,
    0xA8, 0x8A, 0x08, 0xA0, 0xAA, 0x02]

# CNXDNSACCH.cpp
SACCH_INTERLEAVE = [r + 5 * c for r in range(5) for c in range(12)]
SACCH_PUNCTURE = [5, 11, 17, 23, 29, 35, 41, 47, 53, 59, 65, 71]
# CNXDNFACCH1.cpp
FACCH1_INTERLEAVE = [r + 9 * c for r in range(9) for c in range(16)]
FACCH1_PUNCTURE = list(range(1, 192, 4))


# ---- NXDNCRC.cpp ---------------------------------------------------------------------------------------------
def _crc(bits, n, width, poly):
    top, mask = 1 << (width - 1), (1 << width) - 1
    crc = mask
    for i in range(n):
        fb = (1 if crc & top else 0) ^ bits[i]
        crc = (crc << 1) & mask
        if fb:
            crc ^= poly
    return crc


def check_crc6(bits, length):
    return _crc(bits, length, 6, 0x27) == _bits_val(bits, length, 6)


def check_crc12(bits, length):
    return _crc(bits, length, 12, 0x80F) == _bits_val(bits, length, 12)


def _bits_val(bits, off, n):
    v = 0
    for i in range(n):
        v = (v << 1) | bits[off + i]
    return v


# ---- NXDNConvolution.cpp: K = 5, G1 = 1 + D^3 + D^4, G2 = 1 + D + D^2 + D^4 -----------------------------------
BRANCH1 = [0, 0, 0, 0, 2, 2, 2, 2]
BRANCH2 = [0, 2, 2, 0, 0, 2, 2, 0]
M = 4


def conv_decode(sym):
    """sym: a flat list of 0 / 1 / 2 values, two per step (1 = punctured, 'don't know'). Returns the decisions."""
    old = [0] * 16
    decisions = []
    for k in range(0, len(sym), 2):
        s0, s1 = sym[k], sym[k + 1]
        new = [0] * 16
        d = 0
        for i in range(8):
            j = i * 2
            metric = abs(BRANCH1[i] - s0) + abs(BRANCH2[i] - s1)
            m0, m1 = old[i] + metric, old[i + 8] + (M - metric)
            dec0 = 1 if m0 >= m1 else 0
            new[j] = m1 if dec0 else m0
            m0, m1 = old[i] + (M - metric), old[i + 8] + metric
            dec1 = 1 if m0 >= m1 else 0
            new[j + 1] = m1 if dec1 else m0
            d |= (dec1 << (j + 1)) | (dec0 << j)
        decisions.append(d)
        old = new
    return decisions, old


def conv_chainback(decisions, nbits):
    out = [0] * nbits
    state = 0
    dp = len(decisions)
    n = nbits
    while n > 0:
        n -= 1
        dp -= 1
        i = state >> 4
        bit = (decisions[dp] >> i) & 1
        state = ((bit << 7) | (state >> 1)) & 0xFF
        out[n] = bit
    return out


def _channel_decode(frame, offset, nbits, interleave, puncture, steps, info_bits, crc_check):
    de = [frame[interleave[i] + offset] for i in range(nbits)]
    sym, idx, n = [], 0, 0
    for b in de:
        if idx < len(puncture) and n == puncture[idx]:
            sym.append(1)
            idx += 1
            n += 1
        sym.append(2 if b else 0)
        n += 1
    sym += [0] * 8
    # MMDVM's own temp2 ends one short of an even number of steps here (the last entry of PUNCTURE_LIST lands on
    # the slot after the final received bit, so it is never inserted) and CNXDNSACCH::decode then reads one
    # uninitialised byte.  The flushed encoder emits 0 0 for the tail, so pad with the value it would have had.
    while len(sym) % 2:
        sym.append(0)
    decisions, _ = conv_decode(sym)
    data = conv_chainback(decisions, steps)
    return data, crc_check(data, info_bits)


# ---- CNXDNLICH -----------------------------------------------------------------------------------------------
def lich_parity_mmdvm(byte):
    """CNXDNLICH::getParity - a hard-coded switch, true only for 0x80 and 0xB0."""
    return 1 if (byte & 0xF0) in (0x80, 0xB0) else 0


def lich_parity_ts1a(byte):
    """NXDN TS 1-A 4.5.3 (2): 1 bit even parity, range of parity shall be the 4 most significant bits."""
    return bin(byte >> 4).count("1") & 1


class LICH:
    def __init__(self, frame):
        v = 0
        for i in range(8):
            v = (v << 1) | frame[FSW_BITS + 2 * i]
        self.raw = v
        self.rfct = (v >> 6) & 3
        self.fct = (v >> 4) & 3
        self.option = (v >> 2) & 3
        self.direction = (v >> 1) & 1
        self.parity = v & 1
        self.valid_mmdvm = self.parity == lich_parity_mmdvm(v)
        self.valid_ts1a = self.parity == lich_parity_ts1a(v)


# ---- CNXDNSACCH / CNXDNFACCH1 / CNXDNLayer3 -------------------------------------------------------------------
class SACCH:
    def __init__(self, frame):
        self.data, self.valid = _channel_decode(
            frame, FSW_BITS + LICH_BITS, SACCH_BITS, SACCH_INTERLEAVE, SACCH_PUNCTURE, 36, 26, check_crc6)
        self.structure = _bits_val(self.data, 0, 2)
        self.ran = _bits_val(self.data, 2, 6)
        self.message = self.data[8:26]                 # the 18 message bits, SR stripped


class FACCH1:
    def __init__(self, frame, offset):
        self.data, self.valid = _channel_decode(
            frame, offset, FACCH1_BITS, FACCH1_INTERLEAVE, FACCH1_PUNCTURE, 96, 80, check_crc12)
        self.message = self.data[0:80]


class Layer3:
    """CNXDNLayer3: message type in octet 0, source in 3-4, destination in 5-6, group = octet 2 bit 7 clear."""

    def __init__(self, bits=None):
        self.bits = list(bits) + [0] * (184 - len(bits)) if bits else [0] * 184

    def put(self, bits, offset):
        for i, b in enumerate(bits):
            self.bits[offset + i] = b

    def octet(self, n):
        return _bits_val(self.bits, 8 * n, 8)

    @property
    def message_type(self):
        return self.octet(0) & 0x3F

    @property
    def source(self):
        return (self.octet(3) << 8) | self.octet(4)

    @property
    def destination(self):
        return (self.octet(5) << 8) | self.octet(6)

    @property
    def is_group(self):
        return (self.octet(2) & 0x80) != 0x80


# ---- CNXDNControl::processVoice, as a verdict rather than a repeater ------------------------------------------
class Host:
    """What MMDVMHost would do with a stream of NXDN frames, reduced to the events it would log.

    Defaults match the owner's hotspot: RAN 1, not a remote gateway, simplex, no SelfOnly.
    """

    def __init__(self, ran=1, remote_gateway=False):
        self.ran = ran
        self.remote_gateway = remote_gateway
        self.state = "LISTENING"
        self.mask = 0
        self.layer3 = Layer3()
        self.events = []
        self.last_lich = None

    def frame(self, air):
        frame = [b for b in air]
        for i in range(FRAME_BITS):                                   # CNXDNControl::scrambler
            frame[i] ^= (SCRAMBLER[i >> 3] >> (7 - (i & 7))) & 1
        lich = LICH(frame)
        if lich.valid_mmdvm:
            self.last_lich = lich
        if self.last_lich is None:
            self.events.append(("dropped", "no valid LICH has ever been seen"))
            return
        lich = self.last_lich
        want = DIR_INBOUND if self.remote_gateway else DIR_OUTBOUND
        if lich.direction == want:
            self.events.append(("dropped", "direction"))
            return
        if lich.fct == USC_UDCH:
            self.events.append(("data", "UDCH"))
            return
        return self._voice(lich, frame)

    def _voice(self, lich, frame):
        sacch = SACCH(frame)
        if sacch.valid:
            if sacch.ran != self.ran and sacch.ran != 0:
                self.events.append(("dropped", "RAN %u" % sacch.ran))
                return
        elif self.state == "LISTENING":
            self.events.append(("dropped", "SACCH CRC while listening"))
            return

        if lich.fct == USC_SACCH_NS:
            facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS)
            if not facch.valid:
                facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS + FACCH1_BITS)
            if not facch.valid:
                self.events.append(("dropped", "FACCH1 CRC on a non-superframe frame"))
                return
            layer3 = Layer3(facch.message)
            mt = layer3.message_type
            if mt == MT_TX_REL:
                if self.state != "AUDIO":
                    self.state, self.mask = "LISTENING", 0
                    self.events.append(("dropped", "TX_REL with no call open"))
                    return
                self.layer3 = layer3
                self.state = "LISTENING"
                self.events.append(("end of transmission", self._who(layer3)))
                return
            if mt != MT_VCALL:
                self.events.append(("dropped", "message type %02X" % mt))
                return
            self.layer3 = layer3
            self.state = "AUDIO"
            self.events.append(("received RF header", self._who(layer3)))
            return

        if self.state == "LISTENING":                                  # late entry
            facch = None
            if lich.option == STEAL_FACCH:
                facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS)
                if not facch.valid:
                    facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS + FACCH1_BITS)
            elif lich.option == STEAL_FACCH1_1:
                facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS)
            elif lich.option == STEAL_FACCH1_2:
                facch = FACCH1(frame, FSW_BITS + LICH_BITS + SACCH_BITS + FACCH1_BITS)
            has_info = False
            if facch is not None and facch.valid:
                layer3 = Layer3(facch.message)
                has_info = layer3.message_type == MT_VCALL
                if not has_info:
                    self.events.append(("dropped", "FACCH1 message type"))
                    return
                self.layer3 = layer3
            if not has_info:
                if sacch.structure == SR_1_4:
                    self.layer3 = Layer3()
                    self.layer3.put(sacch.message, 0)
                    self.mask = 0x01 if self.layer3.message_type == MT_VCALL else 0x00
                elif sacch.structure == SR_2_4:
                    self.mask |= 0x02
                    self.layer3.put(sacch.message, 18)
                elif sacch.structure == SR_3_4:
                    self.mask |= 0x04
                    self.layer3.put(sacch.message, 36)
                elif sacch.structure == SR_4_4:
                    self.mask |= 0x08
                    self.layer3.put(sacch.message, 54)
                if self.mask != 0x0F:
                    self.events.append(("waiting", "superframe mask %X" % self.mask))
                    return
                if self.layer3.message_type != MT_VCALL:
                    self.events.append(("dropped", "superframe message type"))
                    return
            self.state = "AUDIO"
            self.events.append(("received RF late entry", self._who(self.layer3)))
            return
        self.events.append(("voice", None))

    @staticmethod
    def _who(layer3):
        return "from %u to %s%u" % (layer3.source, "TG " if layer3.is_group else "", layer3.destination)

    def call_opened(self):
        return [e for e in self.events if e[0] in ("received RF header", "received RF late entry")]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    with open(argv[1], "rb") as f:
        blob = f.read()
    host = Host(ran=int(argv[2]) if len(argv) > 2 else 1)
    for i in range(0, len(blob) - FRAME_BITS + 1, FRAME_BITS):
        frame = list(blob[i:i + FRAME_BITS])
        n = len(host.events)
        host.frame(frame)
        de = [b for b in frame]
        for k in range(FRAME_BITS):
            de[k] ^= (SCRAMBLER[k >> 3] >> (7 - (k & 7))) & 1
        lich = LICH(de)
        sacch = SACCH(de)
        print("frame %2d  LICH %02X rfct %u usc %u steal %u dir %u parity(mmdvm %s ts1a %s)  "
              "SACCH %s sr %u ran %u  | %s"
              % (i // FRAME_BITS, lich.raw, lich.rfct, lich.fct, lich.option, lich.direction,
                 "ok" if lich.valid_mmdvm else "BAD", "ok" if lich.valid_ts1a else "BAD",
                 "ok " if sacch.valid else "BAD", sacch.structure, sacch.ran,
                 "; ".join("%s %s" % (a, b or "") for a, b in host.events[n:]) or "-"))
    print("calls opened:", host.call_opened())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
