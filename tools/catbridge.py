#!/usr/bin/env python3
"""catbridge.py - expose a TH-D74's CAT port over TCP, so the tests can run somewhere else.

Run it on the machine the radio is plugged into:

    python catbridge.py COM13 5590

and then point fkcat.py / nightrun.py at <that host>:5590. An optional third argument is a TAG that does nothing but
sit in the process's command line, so whoever started this bridge can later find and stop exactly this one and no
other (tools/postflash.py does: `python catbridge.py COM13 5590 pf-<id>`). One client at a time; the next one
takes over, so a test that died does not lock the port out.

DTR is asserted for the whole life of the bridge: the TH-D74's CDC endpoint does not drain without it, and every
"the semaphore timeout period has expired" before 2026-12-14 was that and nothing else.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import socket
import sys
import threading

import serial

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
port, tcp = sys.argv[1], int(sys.argv[2])
tag = sys.argv[3] if len(sys.argv) == 4 else ""
s = serial.Serial(port, 9600, timeout=0.05)
s.dtr = True
print("bridge: %s <-> 0.0.0.0:%d, DTR asserted%s" % (port, tcp, (", tag " + tag) if tag else ""), flush=True)

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", tcp))
srv.listen(1)
cur = [None]


def pump(c):
    try:
        while True:
            d = s.read(256)
            if d and cur[0] is c:
                c.sendall(d)
            elif cur[0] is not c:
                return
    except OSError:
        pass


while True:
    c, a = srv.accept()
    print("bridge: client %s" % (a,), flush=True)
    old = cur[0]
    cur[0] = c
    if old:
        try:
            old.close()
        except OSError:
            pass
    threading.Thread(target=pump, args=(c,), daemon=True).start()
    try:
        while True:
            d = c.recv(256)
            if not d:
                break
            s.write(d)
            s.flush()
    except OSError:
        pass
    finally:
        if cur[0] is c:
            cur[0] = None
        try:
            c.close()
        except OSError:
            pass
        print("bridge: client gone", flush=True)
