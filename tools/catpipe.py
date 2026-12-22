#!/usr/bin/env python3
"""catpipe.py - the TH-D74's CAT port as this process's stdin/stdout, for tools/fkcat.py's `pipe:` transport.

Why this and not catbridge.py: OpenSSH on Windows puts a session's children in a job object and kills them when
the session closes, so a bridge started over ssh is dead before the next command runs - it prints its banner
(which comes before bind) and vanishes, leaving "connection was refused" from an overlay network that is perfectly fine.
Measured 2026-12-17. A relay on stdio has no lifetime problem to solve: it lives exactly as long as the ssh that
carries it, and when the client goes away the port is released.

    fkcat.py "pipe:ssh -T BENCHPC python thd74/catpipe.py COM3"

DTR is asserted: the TH-D74's CDC endpoint does not drain without it.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import sys
import threading

import serial

if len(sys.argv) != 2:
    sys.exit(__doc__)

if os.name == "nt":                       # or Windows rewrites CR in both directions and every reply is wrong
    import msvcrt
    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

try:
    s = serial.Serial(sys.argv[1], 9600, timeout=0.05)
except serial.SerialException as e:
    # Said in one line on stderr, which fkcat's pipe transport reports, instead of a traceback nobody sees and a
    # BrokenPipeError on the far end. "Access is denied" here has meant, every time so far, a catbridge.py left
    # holding the port (2026-12-16, 2026-12-18) - not a radio that went away.
    sys.stderr.write("catpipe: cannot open %s: %s - if access is denied, look for a leftover catbridge.py holding "
                     "it (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
                     "$_.CommandLine -like '*catbridge*' })\n" % (sys.argv[1], e))
    sys.exit(2)
s.dtr = True
stop = threading.Event()


def radio_to_us():
    while not stop.is_set():
        try:
            b = s.read(256)
        except Exception:
            break
        if b:
            try:
                sys.stdout.buffer.write(b)
                sys.stdout.buffer.flush()
            except Exception:
                break
    stop.set()


threading.Thread(target=radio_to_us, daemon=True).start()
try:
    while not stop.is_set():
        b = sys.stdin.buffer.read1(256)
        if not b:
            break
        s.write(b)
except Exception:
    pass
stop.set()
s.close()
