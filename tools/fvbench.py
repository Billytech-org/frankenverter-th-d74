#!/usr/bin/env python3
"""fvbench.py - where the bench is. The hardware tools (postflash, nightrun, iq*, *sweep, txscale, destrun,
frankdest, waitradio) read every host, key and port from here, so none is written into the source.

Set these in the environment (all optional; the defaults are placeholders, not anybody's network):

  FV_HOTSPOT        ssh target of the MMDVM hotspot (Pi-Star / WPSD)          default pi-star@pi-star.local
  FV_HOTSPOT_KEY    ssh identity file for the hotspot                           default: ssh's own choice
  FV_HOTSPOT_KNOWN  known_hosts file for the hotspot                            default: ssh's own
  FV_CAT_PORT       the radio's CAT port as tools/fkcat.py accepts it: a local serial device (/dev/ttyACM0,
                    COM3), HOST:PORT of a running tools/catbridge.py, or "pipe:COMMAND"
                                                                                default 127.0.0.1:5590
  FV_BENCH_HOST     ssh target of the PC the radio is plugged into (catbridge.py runs there)  default bench
  FV_BENCH_COM      the radio's serial port on that PC                          default COM3
  FV_SSH_CONFIG     an ssh config file to pass with -F                          default: ssh's own

Host keys are checked (BatchMode, no StrictHostKeyChecking=no): add the hotspot to known_hosts first.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""
import os

HOTSPOT = os.environ.get("FV_HOTSPOT", "pi-star@pi-star.local")
HOTSPOT_KEY = os.environ.get("FV_HOTSPOT_KEY", "")
HOTSPOT_KNOWN = os.environ.get("FV_HOTSPOT_KNOWN", "")
CAT_PORT = os.environ.get("FV_CAT_PORT", "127.0.0.1:5590")
BENCH_HOST = os.environ.get("FV_BENCH_HOST", "bench")
BENCH_COM = os.environ.get("FV_BENCH_COM", "COM3")
SSH_CONFIG = os.environ.get("FV_SSH_CONFIG", "")


def _hotspot_opts(timeout):
    a = []
    if HOTSPOT_KEY:
        a += ["-i", os.path.expanduser(HOTSPOT_KEY)]
    if HOTSPOT_KNOWN:
        a += ["-o", "UserKnownHostsFile=" + os.path.expanduser(HOTSPOT_KNOWN)]
    if SSH_CONFIG:
        a += ["-F", os.path.expanduser(SSH_CONFIG)]
    return a + ["-o", "BatchMode=yes", "-o", "ConnectTimeout=%d" % timeout]


def hotspot_ssh(timeout=20):
    """argv prefix that runs a command on the hotspot: HOT + ["cmd"]."""
    return ["ssh"] + _hotspot_opts(timeout) + [HOTSPOT]


def hotspot_scp(remote, local, timeout=20):
    """argv that copies REMOTE from the hotspot to LOCAL."""
    return ["scp"] + _hotspot_opts(timeout) + ["%s:%s" % (HOTSPOT, remote), local]


def bench_ssh():
    """argv prefix that runs a command on the bench PC."""
    return ["ssh"] + (["-F", os.path.expanduser(SSH_CONFIG)] if SSH_CONFIG else []) + [BENCH_HOST]


def bench_scp(local, remote):
    """argv that copies LOCAL to REMOTE (a path relative to the bench PC's home) on the bench PC."""
    return ["scp"] + (["-F", os.path.expanduser(SSH_CONFIG)] if SSH_CONFIG else []) + \
        [local, "%s:%s" % (BENCH_HOST, remote)]
