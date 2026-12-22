#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Send a file of air frames from build/fv_dvnet to MMDVMHost, in place of the mode's gateway.

    dv_send.py dmr|p25|nxdn|m17 FRAMES SRC DST [SECONDS] [COUNT] [GAP_S]
        (m17: SRC and DST are CALLSIGNS, e.g. N0CALL ALL)

YSF was the only mode a seeder could reach, because YSF is the one mode whose network packet carries a whole air
frame (tools/ysf_send.py). Every other mode needed its own wrapper, and without one there was no way to make the
hotspot transmit DMR, P25 or NXDN - which is what Frank's mode selection needs before any per-mode measurement can
be taken from here at all (docs/journey/raw/m43).

DMR: MMDVMHost with [DMR Network] Type=Gateway does NOT do the Homebrew login - probed 2026-12-14, it announces
itself with a single DMRC packet and then simply exchanges DMRD. So a seeder is just DMRD framing:

    0-3 'DMRD' | 4 seq | 5-7 src | 8-10 dst | 11-14 repeater id | 15 flags | 16-19 stream id | 20-52 the burst

flags bit 7 slot (we use slot 2: /etc/mmdvmhost has Slot1=0, Slot2=1), bit 6 private, bits 5-4 frame type
(1 = voice sync, 0 = voice, 2 = data sync), bits 3-0 the voice sequence A-F or the ETSI data type (1 voice LC
header, 2 terminator with LC). The 33 bytes are a whole 264-bit burst, which is exactly what the engine's
dv_tx_dmr_* build, so nothing has to be re-cut. MMDVMHost regenerates the middle 48 bits (sync or EMB) itself.

NXDN: MMDVMHost rebuilds the air frame from a 33-byte network form, which fv_dvnet emits for this mode instead of
air frames. The transport is the Icom one ([NXDN Network] Protocol=Icom): a fixed 102-byte packet, 'ICOM' then
01 01 08 E0, a three-byte message-type marker at offset 37 (23 1C 21 for a voice header or trailer, 23 10 21 for a
voice body), and the 33 bytes at offset 40. MMDVMHost drops anything that is not exactly 102 bytes or does not
begin 'ICOM'.

P25: MMDVMHost's network is a SEQUENCE OF RECORDS, one UDP datagram each - 0x62..0x6A for an LDU1, 0x6B..0x73 for
an LDU2, 0x80 to end - which CP25Network passes through untouched for P25Control to parse. fv_dvnet emits the
records; this just adds the datagram boundaries and the pacing, 180 ms per LDU (9 IMBE frames of 20 ms), with the
records of one LDU sent back to back. A new LDU begins at every 0x62 or 0x6B.

M17: one 54-byte datagram per 40 ms stream frame, and there is no separate link setup packet at all - the LSF
rides in every one of them. The layout was established by MEASUREMENT against MMDVMHost's own log, because its
M17Network is GPL-2.0 and must not be read into this tree (docs/ONAIR_20261215_m17.md has every probe and the
line MMDVMHost answered with):

    0-3 'M17 ' (with the trailing space) | 4-5 stream id | 6-33 the LSF without its own CRC
    (6-11 destination, 12-17 source, both base-40 big-endian; 18-19 TYPE; 20-33 META)
    | 34-35 frame number, bit 15 = end of stream | 36-51 two Codec 2 3200 frames | 52-53 CRC-16 (0x5935)

Measured, not assumed, and the surprises are worth keeping: MMDVMHost does NOT check the trailing CRC on a
stream packet (a packet with CRC 0x0000 was accepted), does NOT enforce the length (10 and 204 byte packets were
both parsed, reading past the end of the short one), and does NOT check the CAN on the network side. So an
accepted packet is weaker evidence than it looks: what proves the layout is which FIELD MMDVMHost read, not that
it took the packet. fv_dvnet emits bytes 6-51 with the end-of-stream bit clear; this adds the transport and sets
that bit on the last frame it actually sends, because SECONDS trims the call.

MMDVMHost checks the sender's address AND port against the mode's gateway address and port, so this binds it.
"""
import os, re, socket, struct, sys, time

MODE = sys.argv[1]
frames_path = sys.argv[2]
# M17 addresses are callsigns; every other mode's are numeric ids, and int("N0CALL", 0) would raise
src_s, dst_s = sys.argv[3], sys.argv[4]
src = 0 if MODE == 'm17' else int(src_s, 0)
dst = 0 if MODE == 'm17' else int(dst_s, 0)
secs = float(sys.argv[5]) if len(sys.argv) > 5 else 8.0        # voice seconds to send (the rest is trimmed)
count = int(sys.argv[6]) if len(sys.argv) > 6 else 1
gap = float(sys.argv[7]) if len(sys.argv) > 7 else 5.0

M17_ALPH = ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/.'                 # M17 spec appendix A


def m17_call(c):
    """base-40, first character in the least significant bits, 6 bytes big-endian; 'ALL' is the broadcast address."""
    if c.upper() in ('ALL', '@ALL'):
        return b'\xff' * 6
    v = 0
    for ch in reversed(c.upper()[:9]):
        v = v * 40 + (M17_ALPH.index(ch) if ch in M17_ALPH else 0)
    return v.to_bytes(6, 'big')


def m17_uncall(a6):
    v = int.from_bytes(a6, 'big')
    if v == 0xFFFFFFFFFFFF:
        return 'ALL'
    out = ''
    while v:
        out += M17_ALPH[v % 40]
        v //= 40
    return out.rstrip() or '(empty)'


# the container fv_dvnet writes: u8 type | u16be nbits | ceil(nbits/8) bytes
raw = open(frames_path, 'rb').read()
frames, i = [], 0
while i < len(raw):
    ty = raw[i]; nb = raw[i+1] << 8 | raw[i+2]; nby = (nb + 7) // 8
    frames.append((ty, nb, raw[i+3:i+3+nby])); i += 3 + nby
hdr = [f for f in frames if f[0] == 0]
voice = [f for f in frames if f[0] == 1]
term = [f for f in frames if f[0] == 2]

def mmdvm_ports(section, gw_default, local_default, path='/etc/mmdvmhost'):
    """(gateway port, MMDVMHost's local port) for one [* Network] section, or the defaults if it is not here.

    These are NOT fixed and this file learned it twice. ysf_send.py hard-coded 4200 against WPSD's 42012 and
    every packet of an otherwise perfect seed came back "received from an invalid source"; this file then
    hard-coded P25's gateway port as 42020 and on 2026-12-15 the hotspot's config said 42011 - because
    frankmode.sh points GatewayPort at WPSD's parrot when it arms a mode with one - and every packet of a
    perfect P25 seed came back exactly the same way. MMDVMHost checks the sender's address AND port.
    Read them; do not remember them.
    """
    gw, local, sec = gw_default, local_default, None
    try:
        for line in open(path):
            t = line.strip()
            if t.startswith('[') and t.endswith(']'):
                sec = t
            elif sec == section:
                m = re.match(r'(GatewayPort|LocalPort)=(\d+)$', t)
                if m:
                    if m.group(1) == 'GatewayPort':
                        gw = int(m.group(2))
                    else:
                        local = int(m.group(2))
    except OSError:
        pass
    return gw, local


if MODE == 'dmr':
    MS_PER = 60.0                                              # one slot of a two-slot TDMA frame
    GW_PORT, HOST_PORT = mmdvm_ports('[DMR Network]', 62031, 62032)
    assert all(nb == 264 for _, nb, _ in frames), 'not DMR bursts'
elif MODE == 'p25':
    MS_PER = 180.0                                             # one LDU: 9 IMBE frames of 20 ms
    GW_PORT, HOST_PORT = mmdvm_ports('[P25 Network]', 42020, 32010)
    assert all(nb % 8 == 0 for _, nb, _ in frames), 'not P25 records (run fv_dvnet p25)'
elif MODE == 'nxdn':
    MS_PER = 80.0                                              # one NXDN frame: 384 bits at 4800 symbols/s
    GW_PORT, HOST_PORT = mmdvm_ports('[NXDN Network]', 42021, 14021)
    assert all(nb == 264 for _, nb, _ in frames), 'not NXDN network frames (run fv_dvnet nxdn)'
elif MODE == 'm17':
    MS_PER = 40.0                                              # one M17 stream frame: 384 bits at 4800 symbols/s
    # The ports are not fixed. ysf_send.py hard-coded 4200 against WPSD's 42012 and every packet of an otherwise
    # perfect seed came back "received from an invalid source"; these two are the WPSD defaults, overridable from
    # the environment so the tests can run a loopback.
    GW_PORT, HOST_PORT = mmdvm_ports('[M17 Network]', 17011, 17010)
    GW_PORT = int(os.environ.get('M17_GW_PORT', GW_PORT))       # [M17 Network] GatewayPort - the source port
    HOST_PORT = int(os.environ.get('M17_LOCAL_PORT', HOST_PORT))  # [M17 Network] LocalPort - MMDVMHost's own
    assert all(nb == 368 for _, nb, _ in frames), 'not M17 stream records (run fv_dvnet m17)'
    # The LSF is in the frames file, so SRC and DST here are not used to build anything. Check them against it
    # rather than ignore them: otherwise a sweep that regenerates frames for one callsign and sends with another
    # on the command line goes out under the wrong identity and nothing says so.
    _lsf = frames[0][2]
    assert _lsf[0:6] == m17_call(dst_s) and _lsf[6:12] == m17_call(src_s), (
        '%s holds a call from %s to %s, not from %s to %s - rerun fv_dvnet m17'
        % (frames_path, m17_uncall(_lsf[6:12]), m17_uncall(_lsf[0:6]), src_s.upper(), dst_s.upper()))
else:
    sys.exit('implemented: dmr, nxdn, p25, m17')

nv = max(1, int(round(secs * 1000.0 / MS_PER)))
if MODE == 'p25':
    # trim whole LDUs, and keep LDU1/LDU2 in pairs - P25Control needs both halves for the link control
    starts = [i for i, (_, _, b) in enumerate(voice) if b[0] in (0x62, 0x6B)]
    nldu = min(len(starts), nv - (nv % 2) or 2)
    voice = voice[:starts[nldu]] if nldu < len(starts) else voice
else:
    voice = voice[:nv]
nunit = len([1 for _, _, b in voice if b[0] in (0x62, 0x6B)]) if MODE == 'p25' else len(voice)
print(f"{MODE}: {len(hdr)} setup + {len(voice)} voice + {len(term)} release frames "
      f"= {nunit} units x {MS_PER:.0f} ms = {nunit*MS_PER/1000.0:.1f} s of voice", flush=True)
# Printed because a wrong gateway port is invisible from here - MMDVMHost rejects the packets at its end and
# says so in ITS log, while this process reports a perfect send. ysf_send.py prints the same line.
print(f"gateway port {GW_PORT} -> MMDVMHost {HOST_PORT}", flush=True)

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('127.0.0.1', GW_PORT))
dstaddr = ('127.0.0.1', HOST_PORT)

def dmrd(seq, flags, burst, stream):
    return (b'DMRD' + bytes([seq & 0xFF])
            + src.to_bytes(3, 'big') + dst.to_bytes(3, 'big')
            + (1234567).to_bytes(4, 'big')                     # repeater id, as [DMR] Id in /etc/mmdvmhost
            + bytes([flags]) + struct.pack('>I', stream) + burst)

def m17_crc(data):
    """M17 spec 2.5.1: CRC-16 poly 0x5935, init 0xFFFF, MSB first, no final xor. Checked against all four of the
    specification's own test vectors in tests/test_dvsend_m17.py ('' 0xFFFF, 'A' 0x206E, '123456789' 0x772B,
    0x00..0xFF 0x1C31), which is why this is the one field here that did not need measuring."""
    r = 0xFFFF
    for b in data:
        for k in range(7, -1, -1):
            fb = ((r >> 15) & 1) ^ ((b >> k) & 1)
            r = (r << 1) & 0xFFFF
            if fb:
                r ^= 0x5935
    return r


def m17(sid, rec46, last):
    """One M17 stream datagram. rec46 is fv_dvnet's record: LSF(28) | FN(2) | two Codec 2 frames(16)."""
    rec = bytearray(rec46)
    if last:
        rec[28] |= 0x80                                        # end of stream: FN bit 15, measured (probe J)
    body = b'M17 ' + sid.to_bytes(2, 'big') + bytes(rec)
    return body + m17_crc(body).to_bytes(2, 'big')


def icom(ty, n33):
    """The Icom NXDN transport: a fixed 102-byte packet. MMDVMHost drops anything shorter, longer, or not 'ICOM'."""
    b = bytearray(102)
    b[0:4] = b'ICOM'
    b[4], b[5], b[6], b[7] = 0x01, 0x01, 0x08, 0xE0
    b[37], b[38], b[39] = (0x23, 0x10, 0x21) if ty == 1 else (0x23, 0x1C, 0x21)
    b[40:73] = n33
    return bytes(b)

SLOT2 = 0x80
# A FRESH stream id per call, and never a fixed one. First version numbered them 0x5A000001 upwards from each
# invocation, so every run of a sweep sent the same id: MMDVMHost accepted the first transmission and dropped the
# next as a continuation of one that had already ended (measured - 83 frames decoded then 0).
base = int.from_bytes(os.urandom(3), 'big') << 8
for c in range(count):
    stream = base | ((c + 1) & 0xFF)
    seq = 0
    seqv = 0
    t0 = time.monotonic()
    print(time.strftime('%H:%M:%S', time.gmtime()), 'call', c + 1, 'start', flush=True)
    if MODE == 'dmr':
        # DMR_HDR_REPEAT lengthens the voice-LC header train. A DMR lock can only be taken on a FEC-bearing
        # burst, and between header and terminator there are none, so the header train is the whole acquisition
        # window. Making it longer is the experiment that tells acquisition timing apart from an input fault.
        plan = ([(0x20 | 1, b) for _, _, b in hdr] * int(os.environ.get('DMR_HDR_REPEAT', '1'))
                + [((0x10 if (k % 6) == 0 else (k % 6)), b) for k, (_, _, b) in enumerate(voice)]
                + [(0x20 | 2, b) for _, _, b in term])         # data sync, DT_TERMINATOR_WITH_LC
    else:
        plan = ([(0, b) for _, _, b in hdr] + [(1, b) for _, _, b in voice]
                + [(2, b) for _, _, b in term])
    unit = 0
    for k, (fl, b) in enumerate(plan):
        if MODE == 'p25':
            s.sendto(bytes(b), dstaddr)
            if b[0] in (0x62, 0x6B):                           # a new LDU: pace on these, not on every record
                unit += 1
                nxt = t0 + (MS_PER / 1000.0) * unit
                time.sleep(max(0, nxt - time.monotonic()))
            continue
        if MODE == 'm17':
            pkt = m17(stream & 0xFFFF, b, k == len(plan) - 1)   # the stream id is 16 bits in M17
            assert len(pkt) == 54, len(pkt)
        else:
            pkt = dmrd(seq, SLOT2 | fl, b, stream) if MODE == 'dmr' else icom(fl, b)
            assert len(pkt) == (53 if MODE == 'dmr' else 102), len(pkt)
        s.sendto(pkt, dstaddr)
        seq = (seq + 1) & 0xFF
        nxt = t0 + (MS_PER / 1000.0) * (k + 1)
        time.sleep(max(0, nxt - time.monotonic()))
    print(time.strftime('%H:%M:%S', time.gmtime()), 'call', c + 1, 'end', flush=True)
    if c + 1 < count:
        time.sleep(gap)
