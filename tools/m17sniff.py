#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Listen where M17Gateway would, and take apart whatever MMDVMHost sends there.

    m17sniff.py [SECONDS] [GW_PORT]          default 60 s on [M17 Network] GatewayPort (17011)

Run it on the hotspot with M17Gateway stopped, then key an M17 transmission into the hotspot. MMDVMHost sends
the RF it decoded to the gateway, so this shows its OWN datagrams - the one direction that answers the two
questions the seeder could not settle by sending (docs/ONAIR_20261215_m17.md):

  * whether the 16 payload bytes really sit at offset 36..51, which MMDVMHost never logs anything about on the
    receiving side, and
  * what the trailing CRC-16 actually covers. MMDVMHost does not check it on a packet it receives - a stream
    packet with CRC 0x0000 was accepted - so sending cannot distinguish the conventions. This prints which of
    them matches, if any.

It never transmits: it binds the gateway port and reads. Nothing here keys anything.
"""
import socket
import sys
import time

ALPH = ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/.'


def crc16(data):
    """M17 spec 2.5.1: poly 0x5935, init 0xFFFF, MSB first, no final xor."""
    r = 0xFFFF
    for b in data:
        for k in range(7, -1, -1):
            fb = ((r >> 15) & 1) ^ ((b >> k) & 1)
            r = (r << 1) & 0xFFFF
            if fb:
                r ^= 0x5935
    return r


def call_decode(a6):
    """M17 spec appendix A: base-40, 6 bytes big-endian, first character in the least significant bits."""
    v = int.from_bytes(a6, 'big')
    if v == 0xFFFFFFFFFFFF:
        return 'ALL'
    if v == 0 or v >= 40 ** 9:
        return '(reserved %012X)' % v
    out = ''
    while v:
        out += ALPH[v % 40]
        v //= 40
    return out


secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
port = int(sys.argv[2]) if len(sys.argv) > 2 else 17011

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('127.0.0.1', port))
s.settimeout(1.0)
print('listening on 127.0.0.1:%d for %.0f s' % (port, secs), flush=True)

end = time.monotonic() + secs
n = 0
while time.monotonic() < end:
    try:
        d, a = s.recvfrom(4096)
    except socket.timeout:
        continue
    n += 1
    print('%s  %s:%d  %d bytes  %s' % (time.strftime('%H:%M:%S', time.gmtime()), a[0], a[1], len(d), d[:4]), flush=True)
    if d[:4] == b'M17 ' and len(d) >= 54:
        fn = int.from_bytes(d[34:36], 'big')
        print('   sid %04X  dst %-9s src %-9s TYPE %04X  META %s' %
              (int.from_bytes(d[4:6], 'big'), call_decode(d[6:12]), call_decode(d[12:18]),
               int.from_bytes(d[18:20], 'big'), d[20:34].hex()), flush=True)
        print('   FN %5d  eos %d  payload %s %s  CRC %04X' %
              (fn & 0x7FFF, fn >> 15, d[36:44].hex(), d[44:52].hex(), int.from_bytes(d[52:54], 'big')), flush=True)
        got = int.from_bytes(d[52:54], 'big')
        which = [name for name, want in (('bytes 0..51 (magic included)', crc16(d[0:52])),
                                         ('bytes 4..51 (magic excluded)', crc16(d[4:52])),
                                         ('bytes 6..51 (LSF onwards)', crc16(d[6:52])),
                                         ('whole packet, CRC field zero', crc16(d[0:52] + b'\x00\x00')))
                 if want == got]
        print('   CRC matches: %s' % (', '.join(which) or 'NONE of the four conventions tried'), flush=True)
    else:
        print('   %s' % d.hex(), flush=True)
print('%d datagrams' % n)
