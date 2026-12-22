#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Send a file of 120-byte YSF air frames to MMDVMHost as YSFD network packets, in place of YSFGateway.
usage: ysf_send.py FRAMES.ysf CALL [TO] [COUNT] [GAP_S] [GW_PORT]
MMDVMHost listens on its [System Fusion Network] LocalPort and checks the sender's address AND port against
GatewayAddress / GatewayPort, so YSFGateway must be stopped while this runs. One frame per 100 ms. COUNT calls
with GAP_S seconds between them.

The ports are READ FROM /etc/mmdvmhost when it is there (this normally runs on the hotspot itself), because they
are not fixed: this file hard-coded the gateway port as 4200 and WPSD's config says 42012, so on 2026-12-14 every
packet of an otherwise perfect YSF seed was answered with "YSF, packet received from an invalid source" and the
hotspot never keyed. Give GW_PORT to override. dv_send.py has always read its ports from the same place.
MMDVMHOST_CONF in the environment names another config to read them from (the host tests use it).

DGIdGateway OWNS THE GATEWAY PORT, and that is allowed for. Since 2026-12-17 GatewayPort is 4200 and DGIdGateway is
bound to 127.0.0.1:4200, so a plain bind() failed with EADDRINUSE and no YSF seed could run while it was up
(docs/YSF_ROUTING.md, 2026-12-20). DGIdGateway opens that socket with SO_REUSEADDR, so this sets it too and binds
the same address beside it - stopping nothing on the hotspot. While both are bound the kernel hands datagrams for
the port to the newer socket, i.e. to this one, which never reads them: DGIdGateway misses MMDVMHost's polls for
the length of the seed. So the socket is bound immediately before the first frame and closed right after the last.
A holder WITHOUT SO_REUSEADDR still refuses the bind; that is reported in one line, naming the port."""
import errno, os, re, socket, sys, time

frames_path, call = sys.argv[1], sys.argv[2]
to = sys.argv[3] if len(sys.argv) > 3 else 'ALL'
count = int(sys.argv[4]) if len(sys.argv) > 4 else 1
gap = float(sys.argv[5]) if len(sys.argv) > 5 else 5.0
data = open(frames_path, 'rb').read()
assert len(data) % 120 == 0
frames = [data[i:i + 120] for i in range(0, len(data), 120)]
assert all(f[:5] == bytes.fromhex('D471C9634D') for f in frames), 'not YSF frames'
f10 = lambda s: s.encode()[:10].ljust(10, b' ')

def mmdvm_ports(path='/etc/mmdvmhost', section='[System Fusion Network]'):
    """(gateway port, MMDVMHost's local port) from the config, or the WPSD defaults if it is not here."""
    gw, local, sec = 42012, 3200, None
    try:
        for line in open(path):
            t = line.strip()
            if t.startswith('[') and t.endswith(']'):
                sec = t
            elif sec == section:
                m = re.match(r'(GatewayPort|LocalPort)=(\d+)$', t)
                if m:
                    gw, local = (int(m.group(2)), local) if m.group(1) == 'GatewayPort' else (gw, int(m.group(2)))
    except OSError:
        pass
    return gw, local

GW_PORT, HOST_PORT = mmdvm_ports(os.environ.get('MMDVMHOST_CONF', '/etc/mmdvmhost'))
if len(sys.argv) > 6:
    GW_PORT = int(sys.argv[6])
print('gateway port %d -> MMDVMHost %d' % (GW_PORT, HOST_PORT), flush=True)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(('127.0.0.1', GW_PORT))
except OSError as e:
    if e.errno != errno.EADDRINUSE:
        raise
    sys.exit('ysf_send: 127.0.0.1:%d is held by a process that did not set SO_REUSEADDR (`sudo ss -ulnp | grep %d`); '
             'MMDVMHost only accepts frames from that port, so nothing was sent' % (GW_PORT, GW_PORT))
dst = ('127.0.0.1', HOST_PORT)
for c in range(count):
    t0 = time.monotonic()
    print(time.strftime('%H:%M:%S', time.gmtime()), 'call', c + 1, 'start', len(frames), 'frames', flush=True)
    for i, fr in enumerate(frames):
        eot = 1 if i == len(frames) - 1 else 0
        pkt = b'YSFD' + f10(call) + f10(call) + f10(to) + bytes([((i & 0x7F) << 1) | eot]) + fr
        assert len(pkt) == 155
        s.sendto(pkt, dst)
        nxt = t0 + 0.1 * (i + 1)
        time.sleep(max(0, nxt - time.monotonic()))
    print(time.strftime('%H:%M:%S', time.gmtime()), 'call', c + 1, 'end', flush=True)
    if c + 1 < count:
        time.sleep(gap)
s.close()
