#!/usr/bin/env python3
"""fkkeys.py - press the real radio's keys over USB, the way the emulator presses them.

    tools/fkkeys.py HOST:5590 F MHZ DOWN DOWN ENT      navigate to a destination and choose it
    tools/fkkeys.py COM13 --hold AB --secs 1.6                   a long press (Clear in the text editor)
    tools/fkkeys.py COM13 --gap 1.2 MODE MODE MODE               slower, for screens that animate

WHY. Every navigation test in this repo pressed keys in the EMULATOR - tests/emu/bemu.py pokes QEMU's key
matrix - and nothing could press a key on the owner's own radio, so the two halves of a test lived on
different machines: the emulator proved the navigation and the radio proved the air, and no single run proved
both. This closes that, using the firmware's own path rather than a back door: FK Y / FK U call 0xC00C24C4,
which builds the keypad driver's 0x14-byte message and posts it to the UI task. The radio cannot tell the
difference between this and a finger, because downstream of that post there is no difference.

It CANNOT transmit. PTT is not on the key matrix (docs/journey/07-keys-and-ptt.md): it is a GPIO the sub-MPU
reports on its own line, so no key sequence sent from here reaches the transmitter.

Key names are the emulator's, which are the matrix codes the firmware's table at 0xC004AF1C understands. A
name the radio does not use comes back refused rather than silently doing nothing.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat  # noqa: E402

# tests/emu/bemu.py Radio.KEYCODES, verbatim - one vocabulary for the emulator and the radio.
KEYCODES = {"MENU": 0x32, "ENT": 0x14, "AB": 0x31, "UP": 0x43, "DOWN": 0x42, "LEFT": 0x41, "RIGHT": 0x40,
            "F": 0x30, "MODE": 0x33, "MONI": 0x04, "MHZ": 0x00, "MARK": 0x10, "HASH": 0x20,
            "1": 0x03, "2": 0x13, "3": 0x23, "4": 0x02, "5": 0x12, "6": 0x22, "7": 0x01, "8": 0x11,
            "9": 0x21, "0": 0x10}


def send(r, op, code, name):
    rep = r.ask("FK %s%02X" % (op, code))
    if not rep.startswith("FK %s%02X" % (op, code)):
        raise SystemExit("FK %s answered %r - is an image with key injection flashed?" % (op, rep))
    if rep[6:8].upper() == "FF":
        raise SystemExit("the radio does not use matrix code %02X (%s)" % (code, name))
    return int(rep[6:8], 16)


def tap(r, name, down=0.08, gap=0.6):
    code = KEYCODES.get(name.upper())
    if code is None:
        raise SystemExit("no key called %r - one of: %s" % (name, " ".join(sorted(KEYCODES))))
    key = send(r, "Y", code, name)
    time.sleep(down)
    send(r, "U", code, name)
    time.sleep(gap)
    return key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("keys", nargs="*", help="key names to tap, in order")
    ap.add_argument("--hold", help="press and hold this key instead")
    ap.add_argument("--secs", type=float, default=1.6, help="how long --hold holds it")
    ap.add_argument("--down", type=float, default=0.08, help="how long a tap holds the key")
    ap.add_argument("--gap", type=float, default=0.6, help="pause after each key, for the screen to settle")
    a = ap.parse_args()

    r = fkcat.Radio(a.port)
    hello = r.ask("FK")
    if not hello.startswith("FK "):
        raise SystemExit("FK answered %r - is the patch flashed?" % hello)

    if a.hold:
        name = a.hold.upper()
        code = KEYCODES.get(name)
        if code is None:
            raise SystemExit("no key called %r" % a.hold)
        key = send(r, "Y", code, name)
        time.sleep(a.secs)
        send(r, "U", code, name)
        print("held %s (matrix %02X, key %02X) for %.1fs" % (name, code, key, a.secs))
        return 0

    if not a.keys:
        ap.error("give some key names, or --hold")
    for name in a.keys:
        key = tap(r, name, a.down, a.gap)
        print("%-6s matrix %02X -> key %02X" % (name.upper(), KEYCODES[name.upper()], key))
    return 0


if __name__ == "__main__":
    sys.exit(main())
