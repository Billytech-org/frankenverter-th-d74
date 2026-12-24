#!/usr/bin/env python3
"""postflash.py - everything that must be checked after the owner flashes, in one command.

    tools/postflash.py --all                         the whole battery, release build
    tools/postflash.py --all --cwtap                 ... when the CW TAP measurement build is flashed
    tools/postflash.py --stages hello stat stock gate         bench-only checks, no RF, no hotspot
    tools/postflash.py --stages rx tx --modes ysf dmr          just the air work

Written because the post-flash battery had been run by hand three times (docs/ONAIR_20261214_postflash.md is the
long form) and by hand is how a check gets skipped. Every stage below was a step of that session; this file is
that session as a program, so "the owner flashed, run the tests" is one command and the answer is a table.

Stages, in order. Each is independent and reports ok / FAIL / skipped; none of them aborts the rest unless
--stop-on-fail is given.

    wait     the COM port is back and no updater is running, and has been for --settle seconds.
             This NEVER OPENS the port: the updater talks over the same port, and opening it mid-flash is the one
             thing that can make a flash fail. It only reads the Windows device tree (tools/waitradio.py).
    bridge   a fresh tools/catbridge.py on the bench laptop, holding DTR - the TH-D74's CDC endpoint does not
             drain without it. Any stale bridge is killed first: after a flash the radio re-enumerates and the old
             bridge's handle is dead, which on 2026-12-14 looked exactly like a radio that would not answer.
    hello    FK answers, and its word count matches THIS source tree. 96 words where the source says 96 is the
             cheapest possible proof that the image in the radio is the image we just built.
    stat     fv_stat sanity: magic, inited, arm_present, ext_ok, the settings block, and the DSP block counters
             advancing between two reads taken a second apart - which is the only check here that the DSP is
             actually running rather than merely present.
    stock    the stock CAT commands still answer (ID, FV, MD, FA, BC). The patch must not break the radio's own
             control protocol; this is the check that it has not.
    gate     the PTT gate arms and disarms WITHOUT KEYING. No RF is emitted by this stage.
    cwtap    --cwtap only: the speaker capture arms and fills, read back as a WAV with a keying trace
             (docs/CW.md section 6.1). Needs the owner to let the radio hear something.
    rx       seeded receive, per mode: the hotspot transmits, the radio decodes, and fv_stat says how much.
    tx       keyed transmit, per mode, through the gate, read back out of MMDVMHost's log: BER, header, end of
             transmission. Delegated to tools/nightrun.py, which also catches the parrot's echo where there is one.
    restore  the hotspot back to the config this run found, its parrots restarted, and the gate disarmed. Runs by
             itself at the end of any run that touched the hotspot without asking for it (`--stages rx tx`, an
             early stop, Ctrl-C, SIGTERM).

When the run ends, the catbridge it started - and only that one, found by the tag in its command line - is killed
on the bench laptop, so COM13 is free for the next tool and the next updater.

The radio's own 5 ms tick ends any key-up at the 10 s ceiling or after 2 s of our silence, so killing this
script cannot leave the transmitter up. It still sends FK R / FK Z in a finally.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import base64
import re
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BENCH = None                                 # the bench PC, set below from tools/fvbench.py
import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
HOT = fvbench.hotspot_ssh(10)
BENCH = fvbench.bench_ssh()
STAGES = ("wait", "bridge", "hello", "stat", "stock", "gate", "cwtap", "rx", "tx", "restore")
# The counters incremented BY the code that writes fv_dbg, which is what makes the tap's readout ambiguous:
# fv_voc_cmd's decode path writes the buffer and then bumps voc_ours (dsp/hook/fv_hook.c:802), and fv__tx_voc
# writes it and then bumps mic_n (:707). Those two are the whole list.
#
# `vframes` and `tx_voices` are deliberately NOT here. vframes counts frames ARRIVING, upstream of the vocoder,
# and writes nothing: on 2026-12-15 the radio read vframes 6 with voc_ours 0, so six frames had been received
# and none decoded, and a guard that watched vframes refused a buffer no voice could have touched.
VOICE = ("voc_ours", "mic_n")
# Band B's mode cycle, as the radio reports it to `MD 1`.
MODE_NAMES = {"0": "FM", "1": "DV", "2": "AM", "3": "LSB", "4": "USB", "5": "CW"}
# What fv_stat's first word says about which module is in the radio (dsp/hook/fv_hook.c).
MAGIC_REL, MAGIC_TAP = "FKH3", "FKT3"
DBG_N = 4000                              # FV_DBG_N in dsp/hook/fv_hook.c; fv_stat.dbg_cap reports it too
NAME_OF = {MAGIC_REL: "RELEASE", MAGIC_TAP: "CW TAP measurement"}
# Where the CW tap stage remembers its last look at fv_dbg, so a later run can tell "voice has run at some point
# in this power cycle" (unknowable, refuse) from "the buffer was empty at 11:25 and the counters have not moved
# since" (knowable, and the samples cannot be voice). Run-independent, unlike --out.
BASELINE = os.path.join(os.path.dirname(HERE), "build", ".cwtap_baseline.json")
MODES = ("ysf", "dmr", "p25", "nxdn", "m17")

# Arming and seeding, per mode, exactly as tools/rxsweep.py does it - which is the path that has actually put
# every mode on the air (docs/journey/raw/m46). Two things here were learned the hard way and neither is
# obvious from the outside:
#
#  * `armmode.py SECTION`, NOT `frankmode.sh MODE`. frankmode.sh starts WPSD's parrot for the modes that have
#    one, and the parrot binds the very gateway port the seeder has to send FROM - MMDVMHost checks the
#    sender's address AND port - so every packet of a perfect seed is answered with "packet received from an
#    invalid source" and the hotspot never keys. That is exactly what the first run of this stage produced:
#    five modes, 0 frames, and a log full of invalid-source lines. frankmode.sh is right for the TRANSMIT
#    stage, where the parrot is the point.
#  * `MD 0,1` first. Band A must be in DV or Frank's receive path is not running at all, and a radio that has
#    been used between runs is not necessarily still in it.
#
# SRC/DST are the TEST identity - 3112345 and TG 9, never the owner's own DMR ID - so nothing this script
# prints or puts on the air can carry it into a chapter.
ARM = {"ysf": "System Fusion", "dmr": "DMR", "p25": "P25", "nxdn": "NXDN", "m17": "M17"}
# The YSF seed and DGIdGateway. ysf_send.py must send FROM MMDVMHost's GatewayPort, because MMDVMHost drops network
# frames from any other source - and since 2026-12-17 that port is 127.0.0.1:4200, which DGIdGateway binds
# (docs/YSF_ROUTING.md). Until 2026-12-21 the seed died there with EADDRINUSE and the YSF receive row could not pass.
# The other ways in were each closed: stopping dgidgateway drops every DG-ID's link and the Wires-X room's; posing
# as YSFGateway behind DG-ID 0 means stopping it, and WPSD's ysfgateway stop also stops DGIdGateway; posing as the
# parrot behind DG-ID 9 finds no socket, because DGIdGateway opens a non-static DG-ID's socket unbound and only
# links it when the radio keys that DG-ID. What works: DGIdGateway opens 4200 with SO_REUSEADDR, so ysf_send.py
# sets it too and binds the same address beside it, for the 8 s of the seed only. Nothing on the hotspot is stopped.
# The cost: while both are bound, Linux hands MMDVMHost's datagrams for 4200 (its 5 s polls) to the newer socket,
# which drops them; DGIdGateway misses one or two polls, far inside its link timeout.
#
# The seeder is SHIPPED with the command (INLINE), not run from /home/pi-star: the hotspot's copy is whatever was
# last scp'd there, and a stale copy is how 2026-12-14's YSF seed sent from the wrong port all session.
INLINE = {"ysf": "ysf_send.py"}
SEED = {
    "ysf":  "timeout 25 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0",
    "dmr":  "timeout 25 python3 dv_send.py dmr  probe_dmr.frames  3112345 9 8 1",
    "p25":  "timeout 25 python3 dv_send.py p25  probe_p25.frames  3112345 9 8 1",
    "nxdn": "timeout 25 python3 dv_send.py nxdn probe_nxdn.frames 3112345 9 8 1",
    "m17":  "timeout 25 python3 dv_send.py m17  n0call.frames N0CALL ALL 8",
}
# The hotspot's parrots. Every stage that arms the hotspot stops all of them (the seed must own the gateway port a
# parrot holds), so the restore stage starts again EXACTLY the units that were active when the run took its
# snapshot - no more (a parrot the owner had stopped stays stopped), no fewer (2026-12-20: DG-ID 9 and the P25
# parrot were left dead after a run, and were restarted by hand).


def seed_cmd(m):
    """SEED[m], with the seeder this tree carries sent inline when INLINE names one: `env FV_SEEDER=x.py python3 -c
    "$(echo B64 | base64 -d)" ARGS`. One line, nothing written on the hotspot, and argv[1:] is exactly what the
    file would see."""
    cmd = SEED[m]
    script = INLINE.get(m)
    if script:
        with open(os.path.join(HERE, script), "rb") as fh:
            src = fh.read()
        b64 = base64.b64encode(src).decode()
        # FV_SEEDER names the script in `ps` and in the logs, where a 4 KB base64 blob names nothing.
        inline = 'env FV_SEEDER=%s python3 -c "$(echo %s | base64 -d)"' % (script, b64)
        cmd = cmd.replace("python3 %s" % script, inline, 1)
        assert b64 in cmd, "SEED[%r] does not run %s" % (m, script)
    return cmd


PARROTS = ("ysfparrot", "p25parrot", "nxdnparrot", "m17parrot", "dstarparrot")
PARROT_PROBE = ("for u in %s; do for k in service timer; do systemctl is-active --quiet $u.$k && echo PARROT $u.$k; "
                "done; done" % " ".join(PARROTS))


def parse_parrots(out):
    """The units PARROT_PROBE printed as active, in its order: ['ysfparrot.service', ...]."""
    units = []
    for line in out.splitlines():
        m = re.match(r"^PARROT ((?:%s)\.(?:service|timer))\s*$" % "|".join(PARROTS), line.strip())
        if m and m.group(1) not in units:
            units.append(m.group(1))
    return units


def parrot_restart_cmd(units):
    """Shell for the restore: start the recorded units, then report each one's state as `PSTATE unit state`."""
    if not units:
        return ""
    names = " ".join(units)
    return ("for u in %s; do sudo systemctl start $u; done; sleep 1; "
            "for u in %s; do echo PSTATE $u $(systemctl is-active $u); done; " % (names, names))


# One 8 s seed is about 400 20 ms voice frames in every mode, which is what makes the counts comparable:
# YSF 80 frames x 5, DMR 133 bursts x 3, P25 44 LDUs x 9, NXDN 100 frames x 4.
SEED_FRAMES = 400

PS_PORTS = r"""
$ports = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -like '*(COM*' } | ForEach-Object { $_.Name })
foreach ($p in $ports) { Write-Output ("PORT " + $p) }
$up = @(Get-Process | Where-Object { $_.ProcessName -match 'TH-D74|MCP-D74|Firmware|Updater' } |
        ForEach-Object { $_.ProcessName })
foreach ($u in $up) { Write-Output ("PROC " + $u) }
Write-Output "END"
"""

# Kill the bridge whose command line carries this run's tag, then count what is left. Name filter first: the query's
# own powershell.exe has the tag in its command line and must not match.
BRIDGE_KILL = ("$m = { Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
               "$_.CommandLine -like '*catbridge.py*%(tag)s*' } }; "
               "& $m | ForEach-Object { Write-Output ('KILLED ' + $_.ProcessId); "
               "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
               "Start-Sleep -Milliseconds 500; Write-Output ('LEFT ' + @(& $m).Count)")


def sh(cmd, secs=120):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=secs)
        return r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return "TIMEOUT"


def ps(script, secs=120):
    return sh(BENCH + [script], secs)


def hot(cmd, secs=120):
    return sh(HOT + [cmd], secs)


def device_tree(com):
    """(the port is in the Windows device tree, the updater processes running). NEVER opens the port."""
    out = ps(PS_PORTS)
    ports = [l[5:].strip() for l in out.splitlines() if l.startswith("PORT ")]
    procs = [l[5:].strip() for l in out.splitlines() if l.startswith("PROC ")]
    return (("(" + com.upper() + ")") in " ".join(ports)), procs, ports


class Run:
    PORT_STAGES = ("bridge", "hello", "stat", "stock", "gate", "cwtap", "rx", "tx")

    def __init__(self, a):
        self.a = a
        self.rows = []
        self.radio = None
        self.bridge = None            # the ssh child holding the serial bridge up, killed when the run ends
        self.hotspot_snap = ""        # /etc/mmdvmhost copied aside before the first stage that edits it
        self.parrots = []             # the parrot units that were active at that snapshot (restore starts them)
        self.radio_freq = ""          # band A's frequency on arrival, put back by restore
        self.radio_bc = ""            # the PTT band on arrival (BC 0/1), put back by restore
        self.hard_stop = ""           # set by `bridge` when an updater is alive: nothing may touch the port
        self.bridge_tag = ""          # in the command line of the bridge THIS run started, and only that one
        self.bridge_stop = {}         # what stop_bridge() did, for the report

    def add(self, stage, ok, detail, note=""):
        self.rows.append({"stage": stage, "ok": ok, "note": note, "detail": detail})
        mark = "ok  " if ok is True else ("SKIP" if ok is None else "FAIL")
        print("[%s] %-8s %s" % (mark, stage, note), flush=True)
        if ok is False and self.a.stop_on_fail:
            raise SystemExit("stopped: %s failed" % stage)
        return ok

    # ---------------------------------------------------------------- stages

    def st_wait(self):
        """The port is back, nothing is flashing, and both have been true for --settle. Never opens the port."""
        want = self.a.com.upper()
        t0, since = time.time(), None
        here, procs, ports = False, [], []
        while time.time() - t0 < self.a.wait_max:
            here, procs, ports = device_tree(want)
            if here and not procs:
                since = since or time.time()
                if time.time() - since >= self.a.settle:
                    return self.add("wait", True, {"ports": ports},
                                    "%s present, no updater running, settled %ds" % (want, self.a.settle))
            else:
                since = None
                if procs:
                    print("    an updater is running (%s) - waiting, and NOT touching %s"
                          % (", ".join(procs), want), flush=True)
            time.sleep(5)
        return self.add("wait", False, {"ports": ports, "updaters": procs},
                        ("%s did not settle within %ds" % (want, self.a.wait_max))
                        + (" - an updater is still running: " + ", ".join(procs) if procs else
                           ("" if here else " - the port is not in the device tree at all")))

    def st_bridge(self):
        """A fresh catbridge on the bench laptop. The stale-handle case is the whole reason this is a stage."""
        here, procs, ports = device_tree(self.a.com)
        if procs:
            # The updater talks to the radio over this very port. Opening it now is the one thing that can turn a
            # flash into a brick, and on 2026-12-15 the first run of this file tried to: `wait` had already said
            # no and the next stage went ahead anyway because nothing stopped it. Nothing downstream of here may
            # touch the port while an updater is alive, whatever the caller asked for.
            self.hard_stop = "an updater is running on the bench laptop: " + ", ".join(procs)
            return self.add("bridge", False, {"updaters": procs},
                            "REFUSED: " + self.hard_stop + " - the port is left alone")
        if not here:
            return self.add("bridge", False, {"ports": ports}, "%s is not in the device tree" % self.a.com)
        # Python processes only: the pattern is in the PowerShell's own command line, so without the name filter
        # the query matched, reported and killed its own shell (docs/LESSONS.md, 2026-12-16).
        killed = ps("Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
                    "$_.CommandLine -like '*catbridge*' } | "
                    "ForEach-Object { Write-Output ('kill ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force }")
        ps("New-Item -ItemType Directory -Force -Path $env:USERPROFILE\\thd74 | Out-Null")
        cp = sh(fvbench.bench_scp(os.path.join(HERE, "catbridge.py"), "thd74/catbridge.py"), 120)
        # Held open by THIS ssh connection rather than detached with Start-Process. A detached bridge outlives
        # the run, holds COM13 against the next updater, and cannot be told the run is over; and on 2026-12-15
        # Start-Process silently started nothing at all. A child of the ssh session dies when the session does,
        # which is exactly the lifetime wanted: the bridge exists for the tests and not one second longer.
        # The tag is how stop_bridge() finds THIS bridge and no other: hanging up the ssh does not kill the
        # Windows python (docs/LESSONS.md, 2026-12-16), so it has to be killed by its command line.
        self.bridge_tag = "pf-%d-%s" % (os.getpid(), time.strftime("%Y%m%d%H%M%S"))
        self.bridge = subprocess.Popen(BENCH + ["python thd74\\catbridge.py %s %d %s"
                                                 % (self.a.com, self.a.tcp, self.bridge_tag)],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        host, _, port = self.a.port.rpartition(":")
        for _ in range(20):
            time.sleep(1.0)
            try:
                s = socket.create_connection((host, int(port)), 3.0)
                s.close()
                return self.add("bridge", True, {"killed": killed.split(), "scp": cp.strip()},
                                "%s <-> %s, DTR asserted" % (self.a.com, self.a.port))
            except OSError:
                if self.bridge.poll() is not None:
                    out = self.bridge.stdout.read() if self.bridge.stdout else ""
                    return self.add("bridge", False, {"killed": killed.split(), "exit": self.bridge.returncode,
                                                      "output": out.strip().splitlines()[-6:]},
                                    "the bridge died: " + (out.strip().splitlines() or ["(no output)"])[-1])
        return self.add("bridge", False, {"killed": killed.split(), "scp": cp.strip()},
                        "nothing listening on %s after 20 s" % self.a.port)

    def stop_bridge(self):
        """Stop the bridge this run started - and only it - so COM13 goes back to the owner and the next tool.

        Terminating the local ssh is not enough: the Windows python child outlives it and keeps COM13 open
        (docs/LESSONS.md, 2026-12-16). On 2026-12-18 that leftover also stopped answering, and the first two
        attempts at the next run keyed nothing; the direct catpipe got BrokenPipe until the bridge was gone. So it
        is killed by the tag in its command line, python processes only (the PowerShell running the query has the
        tag in ITS command line too), and then looked for again: `left` must be 0."""
        if not self.bridge_tag:
            return {}
        if self.bridge is not None and self.bridge.poll() is None:
            self.bridge.terminate()
            try:
                self.bridge.wait(10)
            except subprocess.TimeoutExpired:
                self.bridge.kill()
        out = ps(BRIDGE_KILL % {"tag": self.bridge_tag}, secs=60)
        killed = re.findall(r"^KILLED (\d+)", out, re.M)
        left = re.search(r"^LEFT (\d+)", out, re.M)
        self.bridge_stop = {"tag": self.bridge_tag, "killed": killed,
                            "left": int(left.group(1)) if left else None}
        if left and left.group(1) == "0":
            print("    bridge %s stopped (%s); %s is free" % (self.bridge_tag, " ".join(killed) or "had already exited",
                                                             self.a.com), flush=True)
        else:
            print("    WARNING: could not confirm bridge %s is gone (%r) - it may still hold %s"
                  % (self.bridge_tag, out.strip()[-200:], self.a.com), flush=True)
        self.bridge_tag = ""
        return self.bridge_stop

    def open_radio(self):
        """The bridge serves one client at a time and takes a moment to come back round to accept() after the
        probe connection in `bridge` closes. The first run lost `hello` to exactly that race and then connected
        fine for every stage after it, which is the signature of a race rather than a dead bridge."""
        if self.radio is None:
            last = None
            for _ in range(10):
                try:
                    self.radio = fkcat.Radio(self.a.port)
                    break
                except OSError as e:
                    last = e
                    time.sleep(1.0)
            else:
                raise last
        return self.radio

    def relink(self):
        """Drop the link and open a fresh one. The bridge drops a connection now and then and every later read
        raises BrokenPipeError - rxsweep.py has carried this note since 2026-12-14, when twenty minutes of a
        sweep were lost to it. Reconnecting costs a second."""
        if self.radio is not None:
            try:
                self.radio.close()
            except OSError:
                pass
            self.radio = None
        return self.open_radio()

    def read(self, first, n, tries=4):
        """fv_stat words, surviving a bridge that went half-open under us."""
        last = None
        for _ in range(tries):
            try:
                return self.open_radio().words(first, n)
            except (OSError, RuntimeError) as e:
                last = e
                self.relink()
        raise last

    def st_hello(self):
        r = self.open_radio()
        h = r.ask("FK")
        if not h.startswith("FK "):
            return self.add("hello", False, {"reply": h}, "FK answered %r - is the patch flashed?" % h)
        body = h[3:]
        magic, words, mod = body[:8], int(body[8:10], 16), body[10:11]
        txt = bytes.fromhex(magic)[::-1].decode("latin1", "replace")
        # The magic says WHICH image is in the radio, and that is the whole reason it has two values. On
        # 2026-12-15 the release updater was flashed by mistake - the file names differ by one word and a stale
        # Desktop folder held the wrong one - and an hour of CW measurement ran against an image with no speaker
        # tap in it. Every reading was honest and every one was meaningless. A run that asks for the tap must
        # refuse a release image HERE, before it spends the one-per-power-cycle buffer proving nothing.
        want = MAGIC_TAP if self.a.cwtap else MAGIC_REL
        ok = (words == fkcat.NWORDS and txt == want)
        why = ""
        if txt != want:
            why = ("  ** this is the %s image; --cwtap wants the measurement build (%s). Flash "
                   "TH-D74_V111_FRANK_B_CWTAP.exe." % (NAME_OF.get(txt, "unknown (%r)" % txt), MAGIC_TAP)
                   if self.a.cwtap else
                   "  ** this is the CW TAP MEASUREMENT image (%s): fv_dbg holds speaker audio, so transmit "
                   "telemetry in it means nothing. Flash the release build for normal use." % txt)
        return self.add("hello", ok, {"reply": h, "magic": txt, "words": words, "module": mod, "want": want},
                        "magic %r, words %d (source says %d), module present %s%s"
                        % (txt, words, fkcat.NWORDS, mod, why))

    def st_stat(self):
        r = self.open_radio()
        f = {n: i for n, i, _, _ in fkcat.LAYOUT}
        t0 = time.time()
        w0 = r.words(0, fkcat.NWORDS)
        time.sleep(1.2)
        w1 = r.words(0, fkcat.NWORDS)
        dt = max(time.time() - t0, 0.001)      # a 96-word read is ~100 CAT round trips: the sleep is not the gap
        d = {n: w1[f[n]] for n in ("inited", "arm_present", "ext_ok", "set_state", "set_slot", "set_id",
                                   "set_reads", "dmr_pol", "dmr_locked", "mod_starve", "in24_lost", "vq_lost",
                                   "vframes", "last_mode", "gate_state", "dbg_n", "dbg_cap")}
        d["magic"] = w1[f["magic"]].to_bytes(4, "little").decode("latin1", "replace")
        d["blocks_a_rate"] = int((w1[f["blocks_a"]] - w0[f["blocks_a"]]) / dt)
        d["blocks_b_rate"] = int((w1[f["blocks_b"]] - w0[f["blocks_b"]]) / dt)
        d["interval_s"] = round(dt, 1)
        d["dmr_pol"] = fkcat.signed(w1[f["dmr_pol"]])
        d["my_call"] = fkcat.text(w1[f["my_call"]:f["my_call"] + 3])
        # EITHER band, not band B. The first real run read A 27,306 and B 0 and called a healthy radio dead:
        # band B's counter only advances while band B has a stream, and a radio sitting on band A has none.
        ok = (d["magic"] in (MAGIC_REL, MAGIC_TAP) and d["inited"] == 1 and d["arm_present"] == 1 and d["ext_ok"] == 1
              and (d["blocks_a_rate"] > 0 or d["blocks_b_rate"] > 0))
        with open(os.path.join(self.a.out, "fv_stat.txt"), "w") as fh:
            old = sys.stdout
            sys.stdout = fh
            try:
                fkcat.show(w1)
            finally:
                sys.stdout = old
        return self.add("stat", ok, d,
                        "magic %r inited %d arm_present %d ext_ok %d set_state %d set_id %d dmr_pol %d | "
                        "DSP blocks/s A %d B %d (nominal 2000)"
                        % (d["magic"], d["inited"], d["arm_present"], d["ext_ok"], d["set_state"], d["set_id"],
                           d["dmr_pol"], d["blocks_a_rate"], d["blocks_b_rate"]))

    def st_stock(self):
        """The radio's own CAT must be untouched by the patch."""
        r = self.open_radio()
        got, ok = {}, True
        # The TH-D74's own set, not an HF rig's: `FA` is a Kenwood HF VFO command and this radio answers `?`
        # to it, which the first run reported as the patch having broken stock CAT. It had not; the test was
        # asking the wrong question.
        for c in ("ID", "FV", "MD 0", "BC"):
            a = r.ask(c, want=c.split()[0])
            got[c] = a
            if not a or a == "?":
                ok = False
        return self.add("stock", ok, got, "  ".join("%s -> %s" % (k, v or "(nothing)") for k, v in got.items()))

    def st_gate(self):
        """Arm and disarm. NO KEY-UP, so no RF: this is the bench check that the gate still answers."""
        r = self.open_radio()
        w0 = r.ask("FK W", want="FK W")
        arm = r.ask("FK A")
        dis = r.ask("FK Z")
        w1 = r.ask("FK W", want="FK W")
        ok = arm.startswith("FK A") and dis.startswith("FK Z")
        return self.add("gate", ok, {"w_before": w0, "arm": arm, "disarm": dis, "w_after": w1},
                        "arm %r disarm %r watchdog %s" % (arm, dis, w1))

    def st_cwtap(self):
        """The speaker capture (a -DFV_CWTAP=1 module only). Needs the radio to hear something."""
        if not self.a.cwtap:
            return self.add("cwtap", None, {}, "not a CW tap build (pass --cwtap when that image is flashed)")
        r = self.open_radio()
        f = {n: i for n, i, _, _ in fkcat.LAYOUT}
        # fv_dbg is SHARED. In a tap build the speaker tap writes it, but so do fv__tx_voc (the transmit mic) and
        # fv__voc_dec (every frame Frank's own vocoder DECODES) - the `#if` only ADDS the tap, it does not remove
        # them - and they arm at a sample of 100 where the tap arms at 2,000. So the question is never "has voice
        # happened" but "could what is in the buffer have come from voice":
        #
        #   * something in it already AND voice has run       -> ambiguous: refuse, power-cycle.
        #   * empty, whatever voice has done before now       -> fine. It is empty; what arms it next is ours.
        #   * it fills while voice runs in the SAME window    -> ambiguous: refuse.
        #
        # The middle case is why this is not `if vframes: refuse`. The real radio read vframes 6 with dbg_n 0 on
        # 2026-12-15 - six frames of near-silence that armed nothing - and the first version of this check sent
        # the owner off to power-cycle for no reason at all.
        w = self.read(0, fkcat.NWORDS)
        v0 = {k: w[f[k]] for k in VOICE}
        ran = {k: v for k, v in v0.items() if v}
        n = w[f["dbg_n"]]
        base = self.cw_baseline(v0, n)
        if n and ran and not base:
            return self.add("cwtap", False, {"spoiled_by": ran, "dbg_n": n},
                            "fv_dbg holds %d samples and voice has run this power cycle (%s), so they may be "
                            "decoded or mic audio rather than the speaker tap. Power-cycle the radio and take "
                            "this capture FIRST." % (n, ", ".join("%s %d" % kv for kv in ran.items())))
        if n and ran and base:
            print("    fv_dbg holds %d samples and voice has run (%s), but it was EMPTY at %s with the same "
                  "counters,\n    so everything in it arrived after the last voice frame: it is the tap."
                  % (n, ", ".join("%s %d" % kv for kv in ran.items()), base), flush=True)
        # Even with an empty buffer, a DV call arriving DURING the wait would arm it first - fv__voc_dec writes
        # at a sample of 100 where the tap needs 2,000 - so band A comes out of DV for the duration and the
        # vocoder cannot run at all. Squelch keeps FM quiet, so the speaker carries only what band B puts there.
        self.band_a_mode = ""
        was = r.ask("MD 0", want="MD")
        if "," in was and was.split(",")[1].strip() not in ("0", ""):
            self.band_a_mode = was.split(",")[1].strip()
            r.ask("MD 0,0", tries=3)
            print("    band A out of mode %s into FM for the capture, so the vocoder cannot write fv_dbg"
                  % self.band_a_mode, flush=True)
        # What band B is doing IS part of the measurement: the tap captures speaker audio, so a band B in FM with
        # the squelch shut, or parked on a dead frequency, gives exactly the same silence as a broken tap.
        bmode = r.ask("MD 1", want="MD")
        bfreq = r.ask("FQ 1", want="FQ")
        bm = bmode.split(",")[1].strip() if "," in bmode else "?"
        bf = bfreq.split(",")[1].strip() if "," in bfreq else "?"
        print("    band B: mode %s (%s), %s" % (bm, MODE_NAMES.get(bm, "?"), bf), flush=True)
        if bm not in ("5", "?"):
            print("    NOTE: band B is not in CW. The tap will capture whatever the speaker carries, but a CW\n"
                  "    pitch measurement wants CW mode and Menu 170 set to the sidetone/offset being measured.",
                  flush=True)
        if ran and n == 0:
            print("    note: voice has run this power cycle (%s) but dbg_n is 0, so the buffer is EMPTY and what "
                  "arms it next is what gets captured." % ", ".join("%s %d" % kv for kv in ran.items()),
                  flush=True)
        if n == 0:
            print("    the capture has not armed. Let the radio hear something on band B - a CW tone, or open the\n"
                  "    squelch - the first sample over the threshold arms it. Waiting up to %ds."
                  % self.a.cw_wait, flush=True)
            t0 = time.time()
            said = 0
            while time.time() - t0 < self.a.cw_wait and n == 0:
                time.sleep(2.0)
                n = self.read(f["dbg_n"], 1)[0]
                if time.time() - t0 > said + 60:               # so a long wait is visibly a wait, not a hang
                    said = time.time() - t0
                    # A tap build publishes two level meters in transmit-only words, so a wait that never arms
                    # is still a measurement: `level` is |entry 6| decaying over ~128 ms, `peak` the loudest
                    # sample since power-on. A wait that shows level 0 / peak 0 is a silent stream, which is a
                    # different fault from a stream that is merely quieter than the threshold.
                    lvl, pk = self.cw_meters()
                    print("    still waiting, %d s of %d (dbg_n 0, level %d, peak since power-on %d, arms at "
                          "a run above the threshold)" % (said, self.a.cw_wait, lvl, pk), flush=True)
        if n == 0:
            self.restore_band_a()
            lvl, pk = self.cw_meters()
            return self.add("cwtap", False, {"dbg_n": 0, "level": lvl, "peak": pk},
                            "the capture never armed in %ds: level %d, loudest sample since power-on %d of "
                            "32768.%s" % (self.a.cw_wait, lvl, pk,
                                          "  ** the stream is SILENT - nothing is reaching entry 6 at all"
                                          if pk == 0 else
                                          "  ** audio IS on the stream but never held above the arming "
                                          "threshold" if pk else ""))
        print("    the capture armed (dbg_n %d) - reading it back" % n, flush=True)
        # Did voice run WHILE it was filling? Then the buffer is a mixture and the readout below would put a
        # confident pitch on audio that is partly decoded speech - which is worse than no measurement.
        w = self.read(0, fkcat.NWORDS)
        during = {k: w[f[k]] - v0[k] for k in VOICE if w[f[k]] > v0[k]}
        if during:
            self.restore_band_a()
            return self.add("cwtap", False, {"voice_during": during, "dbg_n": n},
                            "voice ran while the capture was filling (%s), so fv_dbg is a mixture. Park band A "
                            "somewhere dead, power-cycle, and take it again."
                            % ", ".join("%s +%d" % kv for kv in during.items()))
        # Band A stays in FM until the 250 round trips of the readout are done: a partly-filled buffer would
        # otherwise take decoded voice onto the end of the CW while it is being read out.
        wav = os.path.join(self.a.out, "cwtap.wav")
        # A fresh link for the 250 round trips, AND the reconnect callback - fkcat.tap has had the retry since
        # the first attempt died on chunk 9, but this call was not passing it, so the drop still killed the run.
        try:
            rc = fkcat.tap(self.relink(), wav, self.a.pitch, relink=self.relink)
        finally:
            # In a `finally` because the 11:43 run died here, skipped the restore, and left band A in FM - where
            # Frank's receive path is not running at all, so every receive test after it would have read zero.
            self.restore_band_a()
        cap = w[f["dbg_cap"]]
        return self.add("cwtap", rc == 0, {"dbg_n": n, "dbg_cap": cap, "wav": wav},
                        "%d of %d samples captured -> %s" % (n, cap, wav))

    def cw_meters(self):
        """The tap build's two level meters, from the TAIL of fv_dbg (dsp/hook/fv_hook.c).

        They are there so that a capture which never arms is still a measurement: a silent stream and a stream
        quieter than the arming threshold look identical in dbg_n, and telling them apart is the difference
        between "the audio path is wrong" and "turn it up".
        """
        try:
            k = (DBG_N - 16) // 16            # the last chunk: samples 3984..3999, the meters are its last two
            a = self.open_radio().ask("FK D%02X" % k, want="FK D")
            h = a[6:]
            vs = [int(h[4 * i:4 * i + 4], 16) for i in range(16)]
            vs = [v - 65536 if v >= 32768 else v for v in vs]
            return (vs[14], vs[15])
        except (OSError, RuntimeError, ValueError, IndexError):
            return (-1, -1)

    def cw_baseline(self, v0, n):
        """Was fv_dbg seen EMPTY, with these same voice counters, earlier in this power cycle?

        "Voice has run at some point since power-on" is the wrong question and it cost two runs to see why. On
        2026-12-15 the stage read vframes 6 / dbg_n 0 at 11:25 and vframes 6 / dbg_n 4000 at 11:39: the buffer
        filled with no new decoded frame in between, so the 4,000 samples cannot be decoded voice - and the
        guard refused them anyway. What makes that provable is the earlier look, so the earlier look is kept.

        Returns the timestamp of a qualifying observation, or "" when there is none.
        """
        path = getattr(self.a, "baseline", "") or BASELINE
        was = {}
        try:
            with open(path) as fh:
                was = json.load(fh)
        except (OSError, ValueError):
            pass
        ok = ""
        if was.get("dbg_n") == 0 and was.get("voice") == v0:
            ok = was.get("at", "an earlier run")
            return ok           # keep the empty reading: it is the proof, and a full one would erase it
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "dbg_n": n, "voice": v0}, fh)
        except OSError:
            pass
        return ok

    def restore_band_a(self):
        """Put band A back in the mode the capture took it out of."""
        if getattr(self, "band_a_mode", ""):
            try:
                self.open_radio().ask("MD 0,%s" % self.band_a_mode, tries=3)
                print("    band A back to mode %s" % self.band_a_mode, flush=True)
            except OSError:
                pass
            self.band_a_mode = ""

    def snap_hotspot(self):
        """Copy /etc/mmdvmhost aside before anything edits it, once per run.

        This exists because `frankmode.sh restore` - which the restore stage used to call - puts back
        /home/pi-star/frank_backup_20261212, a snapshot taken on 2026-12-12 and three days stale. Running it on
        2026-12-15 silently reverted RXOffset and TXOffset from the -700 the hotspot needs to hear this radio
        back to 0, and the next run's transmit stage then reported that the radio could not be heard in any
        mode. The radio was fine. Putting back what was actually there is the only restore that cannot do that.
        """
        if self.hotspot_snap:
            return self.hotspot_snap
        path = "/etc/mmdvmhost.postflash.%s" % time.strftime("%Y%m%d_%H%M%S")
        out = hot("sudo rpi-rw >/dev/null 2>&1; sudo cp /etc/mmdvmhost %s && echo SNAPPED; %s" % (path, PARROT_PROBE),
                  secs=60)
        if "SNAPPED" in out:
            self.hotspot_snap = path
            self.parrots = parse_parrots(out)        # recorded BEFORE any stage stops them
            print("    hotspot config saved to %s; parrots running: %s"
                  % (path, " ".join(self.parrots) or "none"), flush=True)
        else:
            print("    WARNING: could not save the hotspot config; restore will have nothing to put back",
                  flush=True)
        return self.hotspot_snap

    def tune_to_hotspot(self):
        """Put band A on the frequency the hotspot actually transmits on, and prove it took.

        This is not housekeeping, it is the measurement. The first two full air runs of 2026-12-15 reported 0
        frames in every mode with the hotspot logging "0% packet loss, BER: 0.0%" for every seed it sent: the
        radio was sitting on 446.000, left there by m50's mid-call experiment, while the hotspot transmitted on
        446.550. Nothing in fv_stat can say that - a radio tuned 550 kHz away and a radio with a broken receiver
        produce the same zero. The target is read from the hotspot's own TXFrequency so the two cannot disagree.
        """
        # The PTT band first. Every key-up goes out on the band BC selects: on 2026-12-24 the owner's radio sat on
        # BC 1 (band B), so all four tx key-ups went out FM on band B and the gate rightly said "not DV" (why 3) -
        # a fully working image reported as "0 of 4 heard". Band A is where Frank lives, so select it for the run
        # and put the owner's choice back in restore.
        r0 = self.open_radio()
        bc = r0.ask("BC", want="BC")
        if not self.radio_bc and bc.startswith("BC "):
            self.radio_bc = bc.split()[1].strip()
        if not bc.startswith("BC 0"):
            r0.ask("BC 0", want="BC")
            print("    PTT band was %s: band A selected for the run (restore puts it back)" % (bc or "?"), flush=True)
        # Parse the TXFrequency LINE, not "the digits after the last =". hot() returns stdout+stderr and the
        # hotspot's shell prints `setlocale: ... (en_US.UTF-8)` on every login, so the loose version harvested
        # the 8 out of UTF-8 and asked the radio for 4465500008 Hz. The radio accepted it and clamped itself to
        # 170.530 MHz - which the read-back caught, exactly as it is there to.
        out = hot("grep -E '^TXFrequency=' /etc/mmdvmhost", secs=60)
        m = re.search(r"^TXFrequency=(\d+)", out, re.M)
        if not m or len(m.group(1)) < 8:
            return (False, "could not read the hotspot's TXFrequency (%r)" % out.strip())
        want = m.group(1).zfill(10)
        if len(want) != 10:
            return (False, "the hotspot's TXFrequency is not a 10-digit Hz value: %r" % m.group(1))
        r = self.open_radio()
        was = r.ask("FQ 0", want="FQ")
        if not self.radio_freq and "," in was:
            self.radio_freq = was.split(",")[1].strip()
        r.ask("FQ 0,%s" % want, want="FQ")
        now = r.ask("FQ 0", want="FQ")
        ok = want in now
        return (ok, "band A %s -> %s (hotspot TX %s)%s"
                % (self.radio_freq or "?", now.split(",")[-1] if "," in now else now, want,
                   "" if ok else "  ** THE RADIO DID NOT TAKE IT"))

    def st_rx(self):
        """Seeded receive: the hotspot transmits a real call in each mode and fv_stat says what arrived."""
        self.snap_hotspot()
        tuned, how = self.tune_to_hotspot()
        print("    " + how, flush=True)
        if not tuned:
            return self.add("rx", False, {"tune": how}, "not run: " + how)
        rows, ok_all = [], True
        for m in self.a.modes:
            # Stop every parrot first. armmode.py only edits the config; a parrot left running by an earlier
            # frankmode.sh still holds the gateway port the seeder must bind, and then this stage fails for a
            # reason that happened in a previous run. Found live: nxdnparrot from 10:28 was still on 42021.
            arm = hot("sudo rpi-rw >/dev/null 2>&1; "
                      "for u in ysfparrot p25parrot nxdnparrot m17parrot dstarparrot; do "
                      "sudo systemctl stop $u.timer 2>/dev/null; sudo systemctl stop $u.service 2>/dev/null; done; "
                      "sudo python3 /home/pi-star/armmode.py '%s'; "
                      "sudo systemctl restart mmdvmhost; "
                      "for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 3; "
                      "echo ARMED" % ARM[m], secs=240)
            if "ARMED" not in arm:
                rows.append({"mode": m, "armed": False, "arm_output": arm.strip().splitlines()[-3:]})
                ok_all = False
                print("    %-4s the hotspot would not arm" % m, flush=True)
                continue
            # A fresh link per mode: the bridge goes half-open across a long hotspot restart, and a held one
            # then raises on the first read (rxsweep.py lost twenty minutes to exactly this on 2026-12-14).
            if self.radio is not None:
                try:
                    self.radio.close()
                except OSError:
                    pass
                self.radio = None
            r = self.open_radio()
            r.ask("MD 0,1", tries=3)                  # band A in DV, or Frank's receive path is not running
            time.sleep(1.0)
            f = {n: i for n, i, _, _ in fkcat.LAYOUT}
            before = r.words(0, fkcat.NWORDS)
            seed = hot("cd /home/pi-star && %s 2>&1 | tail -3; sleep 1" % seed_cmd(m), secs=120)
            after = r.words(0, fkcat.NWORDS)
            row = {"mode": m, "armed": True,
                   "vframes": after[f["vframes"]] - before[f["vframes"]],
                   "pres_calls": after[f["pres_calls"]] - before[f["pres_calls"]],
                   "in24_lost": after[f["in24_lost"]] - before[f["in24_lost"]],
                   "vq_lost": after[f["vq_lost"]] - before[f["vq_lost"]],
                   "mod_starve": after[f["mod_starve"]],
                   "last_mode": fkcat.MODES[after[f["last_mode"]]] if after[f["last_mode"]] < len(fkcat.MODES)
                   else "?",
                   "src": after[f["src"]], "dst": after[f["dst"]],
                   "src_call": fkcat.text(after[f["src_call"]:f["src_call"] + 3]),
                   "seed_tail": seed.strip().splitlines()[-2:]}
            row["pct"] = round(100.0 * row["vframes"] / SEED_FRAMES)
            row["ok"] = (row["vframes"] >= self.a.min_frames and row["in24_lost"] == 0 and row["vq_lost"] == 0
                         and row["last_mode"].lower() == m)
            ok_all = ok_all and row["ok"]
            rows.append(row)
            print("    %-4s frames %-4d (%3d%% of ~%d)  lost %d/%d  mode %-5s src %-8s call %-8s %s"
                  % (m, row["vframes"], row["pct"], SEED_FRAMES, row["in24_lost"], row["vq_lost"],
                     row["last_mode"], row["src"], row["src_call"], "ok" if row["ok"] else "FAIL"), flush=True)
        return self.add("rx", ok_all, rows, "%d of %d modes decoded %d+ of the ~%d frames in a seed, no losses"
                        % (sum(1 for x in rows if x.get("ok")), len(rows), self.a.min_frames, SEED_FRAMES))

    def st_tx(self):
        """Keyed transmit, per mode, through the gate - and SEEDED FIRST, which is the whole trick.

        Frank takes its transmit mode from recency: the mode it most recently HEARD outranks the mode lock
        (`fvp_choose` checks `rec` before `lock_mode`), and the flashed patch has no mode-set op. So keying a
        hotspot that has merely been armed for YSF transmits whatever mode was last decoded - which on
        2026-12-15 was NXDN from the last receive seed, and the YSF-armed hotspot logged nothing for two modes
        running. Nothing was wrong with the transmitter.

        The sequence that works is the one docs/ONAIR_20261214_postflash.md used: arm, seed the mode so it is
        the most recently heard call, then key inside the 10 s FV_RECENT window. The seed doubles as proof that
        the hotspot and the link are working before the radio is asked to key at all, so a failure here can
        only be the transmit path.
        """
        self.snap_hotspot()
        tuned, how = self.tune_to_hotspot()
        print("    " + how, flush=True)
        if not tuned:
            return self.add("tx", False, {"tune": how}, "not run: " + how)
        import nightrun                                     # its log reader: marks by BYTE OFFSET, not timestamp
        r = self.open_radio()
        rows, ok_all = [], True
        for m in self.a.modes:
            if m not in SEED:
                rows.append({"mode": m, "ok": None, "why": "no seeder"})
                continue
            hot("sudo rpi-rw >/dev/null 2>&1; "
                "for u in ysfparrot p25parrot nxdnparrot m17parrot dstarparrot; do "
                "sudo systemctl stop $u.timer 2>/dev/null; sudo systemctl stop $u.service 2>/dev/null; done; "
                "sudo python3 /home/pi-star/armmode.py '%s'; sudo systemctl restart mmdvmhost; "
                "for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 3"
                % ARM[m], secs=240)
            r.ask("MD 0,1", tries=3)
            f = {n: i for n, i, _, _ in fkcat.LAYOUT}
            before = r.words(0, fkcat.NWORDS)
            seed = hot("cd /home/pi-star && %s 2>&1 | tail -2" % seed_cmd(m), secs=120)
            after = r.words(0, fkcat.NWORDS)
            # Did the seed actually make this mode the recent one? The whole method rests on it, and the radio
            # decoding the seed is NOT guaranteed - receive counts swing between runs. If the radio did not
            # decode it, recency stays on whatever it was, Frank transmits THAT mode, and a hotspot armed for
            # this one logs nothing. Reporting that as "transmit failed" is the same error as reporting a
            # negative from a receiver that was not listening (docs/LESSONS.md), so it is reported as what it
            # is: the mode was never armed IN THE RADIO and the key-up tested nothing.
            heard = after[f["vframes"]] - before[f["vframes"]]
            # What the guard may read, and what it may not. `ch_recent` LOOKS like the live recency and is not:
            # fv_stat.ch_recent is written only inside fv__tx_choice (dsp/hook/fv_hook.c:637), which runs only at
            # key-up, so before the first key-up of a session it is always "none". Guarding on it refused every
            # mode on 2026-12-16 while the radio was decoding 273-376 frames of every seed, and the refusal said
            # "the radio did not decode the seed (365 frames)" - a sentence that contradicts itself. The live
            # recency is published to the ARM instead (fv__publish's v[2]) and is not in fv_stat at all.
            #
            # What IS live and readable: `last_mode`, the mode of the last call the receiver presented. With a
            # frame delta from THIS seed it answers the only question the guard needs - is the mode the radio
            # most recently heard the one about to be keyed - and it tracked the armed mode exactly in both air
            # runs of 2026-12-16. ch_recent is still recorded below, where it means something: after the key-up
            # it says which mode fvp_choose actually picked.
            last = after[f["last_mode"]]
            last_name = fkcat.MODES[last] if last < len(fkcat.MODES) else "?"
            if heard < self.a.min_frames or last_name.lower() != m:
                rows.append({"mode": m, "ok": None, "seed_frames": heard, "last_mode": last_name,
                             "why": "the radio decoded %d frames of the seed and last heard %s, not %s - a "
                                    "key-up here would transmit %s and test nothing"
                                    % (heard, last_name, m, last_name)})
                print("    %-4s NOT TESTED: seed decoded %d frames, last heard %s"
                      % (m, heard, last_name), flush=True)
                continue
            mark = nightrun.log_end()
            # Inside FV_RECENT (10 s) of the seed ending, or the mode has already decayed back to Auto's
            # previous pick. Everything from here is the transmit path and nothing else.
            r.ask("FK A")
            r.ask("FK T", want="FK T")
            t0 = time.time()
            try:
                while time.time() - t0 < self.a.secs:
                    time.sleep(0.4)
                    r.ask("FK K")
            finally:
                r.ask("FK R")
                r.ask("FK Z")
            time.sleep(2.5)
            lines, _ = nightrun.log_lines(mark)
            rf = [l for l in lines if re.search(r"received RF", l)]
            ber = re.findall(r"BER:\s*([0-9.]+)%", "\n".join(rf))
            # RSSI is the one number in this whole battery that says anything about the PHYSICAL link, and it
            # is the first place to look when receive counts swing between runs while transmit stays clean:
            # a handheld a foot from a hotspot can sit at -47 dBm, which is a front end being overloaded, not
            # a decoder being wrong. Captured per mode so the swing can be correlated with it later.
            rssi = re.findall(r"RSSI:\s*(-?\d+)/(-?\d+)/(-?\d+)", "\n".join(rf))
            row = {"mode": m, "keyed_s": round(time.time() - t0, 1),
                   "seed_tail": seed.strip().splitlines()[-2:],
                   "rf": [l[-110:] for l in rf[-4:]],
                   "tx_decoded": bool(rf),
                   "tx_end_of_tx": any("end of" in l or "transmission lost" in l for l in rf),
                   "tx_ber": float(ber[-1]) if ber else None,
                   "seed_frames": heard, "last_mode": last_name,
                   # read AFTER the key-up, which is the only time fv__tx_choice writes it: the mode fvp_choose
                   # picked, and so the proof that the transmission went out in the mode that was seeded.
                   "ch_recent": (lambda v: fkcat.MODES[v] if v < len(fkcat.MODES) else "?")(
                       r.words(f["ch_recent"], 1)[0]),
                   "rssi_dbm": [int(x) for x in rssi[-1]] if rssi else None,
                   "watchdog": r.ask("FK W", want="FK W")}
            row["ok"] = row["tx_decoded"]
            ok_all = ok_all and row["ok"]
            rows.append(row)
            print("    %-4s heard:%-5s end:%-5s ber:%-6s rssi:%-12s %s  %s"
                  % (m, row["tx_decoded"], row["tx_end_of_tx"], row["tx_ber"],
                     "/".join(str(x) for x in row["rssi_dbm"]) if row["rssi_dbm"] else "-",
                     row["watchdog"], "ok" if row["ok"] else "FAIL"), flush=True)
            if rf:
                print("         " + rf[-1][-100:], flush=True)
        with open(os.path.join(self.a.out, "tx.jsonl"), "w") as fh:
            for x in rows:
                fh.write(json.dumps(x) + "\n")
        done = [x for x in rows if x.get("ok") is not None]
        # EVERY MODE SKIPPED IS NOT A PASS. ok_all starts True and `all` of nothing is True, so a run in which
        # no mode could be tested used to print "[ok  ] tx  0 of 0 modes heard by the hotspot" - a green row in
        # a table of green rows, for a stage that did not key once. 2026-12-16: receive was dead because the
        # hotspot was not radiating, every mode skipped for want of a seed, and that is what it reported.
        if not done:
            why = "; ".join(x.get("why", "no seed heard").split(" - ")[0] for x in rows)
            return self.add("tx", None, rows,
                            "SKIPPED: no mode could be tested - " + (why or "no modes requested"))
        return self.add("tx", ok_all, rows, "%d of %d modes heard by the hotspot%s"
                        % (sum(1 for x in done if x["ok"]), len(done),
                           "" if len(done) == len(rows) else " (%d skipped)" % (len(rows) - len(done))))

    def st_restore(self):
        """Put back exactly the config this run found, and disarm the gate. Never `frankmode.sh restore`."""
        back = ""
        # The radio first, but a dead link must not stop the hotspot from being put back: that half matters more.
        try:
            if self.radio is not None:
                self.radio.ask("FK R")
                self.radio.ask("FK Z")
            if self.radio_freq and self.radio is not None:
                self.radio.ask("FQ 0,%s" % self.radio_freq, want="FQ")
                back = " band A back to %s." % self.radio_freq
            if self.radio_bc and self.radio_bc != "0" and self.radio is not None:
                self.radio.ask("BC %s" % self.radio_bc, want="BC")
                back += " PTT band back to BC %s." % self.radio_bc
        except OSError as e:
            back = " the radio did not answer (%r): band A NOT put back to %s." % (e, self.radio_freq or "?")
        if not self.hotspot_snap:
            return self.add("restore", None, {"freq": self.radio_freq},
                            ("nothing to restore on the hotspot: no hotspot stage ran." + back).strip())
        out = hot("sudo rpi-rw >/dev/null 2>&1; sudo cp %s /etc/mmdvmhost && sudo systemctl restart mmdvmhost; "
                  "for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 2; %s"
                  "grep -E '^(RXOffset|TXOffset)=' /etc/mmdvmhost; systemctl is-active mmdvmhost"
                  % (self.hotspot_snap, parrot_restart_cmd(self.parrots)), secs=180)
        # "active" on a line of its own: `"active" in out` was also true of "inactive"
        mm_ok = any(l.strip() == "active" for l in out.splitlines())
        pstate = dict(re.findall(r"^PSTATE (\S+) (\S+)", out, re.M))
        dead = [u for u in self.parrots if pstate.get(u) != "active"]
        ok = mm_ok and not dead
        return self.add("restore", ok, {"from": self.hotspot_snap, "freq": self.radio_freq,
                                        "parrots": {u: pstate.get(u, "?") for u in self.parrots},
                                        "tail": out.strip().splitlines()[-4:]},
                        "hotspot back to the config this run found (%s); parrots restarted: %s%s.%s"
                        % (" ".join(l for l in out.split() if l.startswith(("RXOffset", "TXOffset"))),
                           " ".join(self.parrots) or "none were running",
                           (" - NOT ACTIVE: " + " ".join(dead)) if dead else "", back))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="every stage")
    ap.add_argument("--stages", nargs="*", default=[], choices=list(STAGES))
    ap.add_argument("--modes", nargs="*", default=list(MODES))
    ap.add_argument("--cwtap", action="store_true", help="the flashed image is the CW TAP measurement build")
    ap.add_argument("--port", default=fvbench.CAT_PORT, help="host:port of the catbridge, or a local COM port")
    ap.add_argument("--com", default=fvbench.BENCH_COM, help="the port on the bench PC")
    ap.add_argument("--tcp", type=int, default=5590)
    ap.add_argument("--settle", type=int, default=20)
    ap.add_argument("--wait-max", type=int, default=600)
    ap.add_argument("--cw-wait", type=int, default=120)
    ap.add_argument("--pitch", type=float, default=800.0)
    ap.add_argument("--secs", type=float, default=3.0, help="key-up length; the radio's ceiling is 10 s")
    ap.add_argument("--min-frames", type=int, default=200)
    ap.add_argument("--stop-on-fail", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.secs > 9:
        sys.exit("the radio's ceiling is 10 s; ask for less")
    want = list(STAGES) if a.all or not a.stages else [s for s in STAGES if s in a.stages]
    a.out = a.out or os.path.join(REPO, "build", "postflash-" + time.strftime("%Y%m%d-%H%M"))
    os.makedirs(a.out, exist_ok=True)

    run = Run(a)
    # A plain `kill` would skip the finally below - leaving the bridge on COM13 and the hotspot armed for one mode
    # with its parrots stopped. As SystemExit it runs the same cleanup as Ctrl-C.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    print("# postflash %s  stages: %s  modes: %s  -> %s"
          % (time.strftime("%Y-%m-%d %H:%M"), " ".join(want), " ".join(a.modes), a.out), flush=True)
    try:
        for s in want:
            if run.hard_stop and s in Run.PORT_STAGES:
                run.add(s, None, {}, "skipped: " + run.hard_stop)
                continue
            try:
                getattr(run, "st_" + s)()
            except SystemExit:
                raise
            except Exception as e:                     # one stage's exception must not lose the others' results
                run.add(s, False, {"exception": repr(e)}, "raised %r" % e)
    finally:
        try:
            if run.radio is not None:
                run.radio.ask("FK R")
                run.radio.ask("FK Z")
        except Exception:
            pass
        # A run that touched the hotspot puts it back even when `restore` was not asked for (`--stages rx tx`),
        # or the run stopped early (--stop-on-fail, Ctrl-C, SIGTERM): those runs stopped the parrots and armed
        # MMDVMHost for one mode, and nothing else would ever undo it. After the radio's FK R / FK Z above and
        # BEFORE the bridge goes, because restore also puts band A's frequency back over CAT.
        if run.hotspot_snap and not any(x["stage"] == "restore" for x in run.rows):
            print("    the run touched the hotspot and did not restore it: restoring now", flush=True)
            try:
                run.st_restore()
            except BaseException as e:                 # noqa: B902 - the report must still be written
                run.rows.append({"stage": "restore", "ok": False, "note": "raised %r" % e,
                                 "detail": {"exception": repr(e)}})
        try:
            if run.radio is not None:
                run.radio.close()
        except Exception:
            pass
        try:
            run.stop_bridge()                           # the port goes back to the owner, and to the next updater
        except Exception as e:
            print("    WARNING: stopping the bridge raised %r" % e, flush=True)
        with open(os.path.join(a.out, "report.json"), "w") as fh:
            json.dump({"when": time.strftime("%Y-%m-%d %H:%M:%S"), "args": vars(a), "rows": run.rows,
                       "bridge_stop": run.bridge_stop}, fh, indent=1)
        bad = [x["stage"] for x in run.rows if x["ok"] is False]
        print("\n# %d stages, %d failed%s\n# report: %s"
              % (len(run.rows), len(bad), (": " + " ".join(bad)) if bad else "",
                 os.path.join(a.out, "report.json")), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
