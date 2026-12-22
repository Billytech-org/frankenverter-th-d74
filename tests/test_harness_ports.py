"""The ports the post-flash harness sends from and talks through - checked on this host's loopback.

  * tools/ysf_send.py must seed YSF while DGIdGateway holds MMDVMHost's GatewayPort (127.0.0.1:4200 on the
    hotspot since 2026-12-17). A plain bind() died with EADDRINUSE there; DGIdGateway's socket has SO_REUSEADDR,
    so the seeder sets it as well and binds beside it. MMDVMHost checks the SOURCE port, so the test checks that
    every frame arrives from the gateway port while a stand-in holder is still bound to it.
  * a holder without SO_REUSEADDR must be reported in one line, not as a traceback.
  * fkcat's pipe transport must say WHY the far end went away (catpipe.py could not open COM13 because a
    leftover catbridge.py held it, 2026-12-18), not raise a bare BrokenPipeError.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import fkcat  # noqa: E402

SYNC = bytes.fromhex("D471C9634D")


def frames_file(d, n=3, name="probe8s.ysf"):
    path = os.path.join(d, name)
    with open(path, "wb") as fh:
        for i in range(n):
            fh.write(SYNC + bytes([i]) * 115)
    return path


def udp(reuse):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if reuse:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return s


class YsfSend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.mmdvm = udp(False)                          # stand-in MMDVMHost, on its LocalPort
        self.mmdvm.bind(("127.0.0.1", 0))
        self.mmdvm.settimeout(3.0)
        self.socks = [self.mmdvm]

    def tearDown(self):
        for s in self.socks:
            s.close()

    def holder(self, reuse):
        """Stand-in DGIdGateway on the gateway port."""
        h = udp(reuse)
        h.bind(("127.0.0.1", 0))
        self.socks.append(h)
        return h

    def conf(self, gw_port):
        path = os.path.join(self.tmp, "mmdvmhost")
        with open(path, "w") as fh:
            fh.write("[System Fusion]\nEnable=1\n\n[System Fusion Network]\nEnable=1\nLocalAddress=127.0.0.1\n"
                     "LocalPort=%d\nGatewayAddress=127.0.0.1\nGatewayPort=%d\n" % (self.mmdvm.getsockname()[1], gw_port))
        return path

    def run_send(self, gw_port, argv=None):
        env = dict(os.environ, MMDVMHOST_CONF=self.conf(gw_port))
        cmd = argv or [sys.executable, os.path.join(TOOLS, "ysf_send.py"), frames_file(self.tmp), "N0CALL", "ALL",
                       "1", "0"]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env, cwd=self.tmp)

    def test_sends_from_the_gateway_port_while_dgidgateway_holds_it(self):
        h = self.holder(reuse=True)
        gw = h.getsockname()[1]
        r = self.run_send(gw)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = [self.mmdvm.recvfrom(256) for _ in range(3)]
        self.assertEqual({src for _, src in got}, {("127.0.0.1", gw)})      # MMDVMHost's source check passes
        self.assertTrue(all(len(p) == 155 and p[:4] == b"YSFD" for p, _ in got))
        self.assertEqual(got[-1][0][34] & 1, 1)                             # end of transmission on the last
        self.assertIn("gateway port %d" % gw, r.stdout)
        # ...and the holder still owns the port afterwards: the seeder closed its socket and nothing was stopped
        h.settimeout(1.0)
        poll = udp(False)
        self.socks.append(poll)
        poll.sendto(b"poll", ("127.0.0.1", gw))
        self.assertEqual(h.recv(16), b"poll")

    def test_a_holder_without_reuseaddr_is_one_line_not_a_traceback(self):
        h = self.holder(reuse=False)
        r = self.run_send(h.getsockname()[1])
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("127.0.0.1:%d is held" % h.getsockname()[1], r.stderr)

    def test_postflash_ships_this_trees_seeder_inline_and_it_runs(self):
        """What postflash actually runs on the hotspot, run here: `python3 -c "$(echo B64 | base64 -d)" ARGS` from
        the directory holding probe8s.ysf. Proves the inline form is the file in this tree and that its arguments
        survive the trip."""
        import postflash
        cmd = postflash.seed_cmd("ysf")
        self.assertNotIn("python3 ysf_send.py", cmd)              # not the hotspot's copy
        h = self.holder(reuse=True)
        frames_file(self.tmp)
        r = self.run_send(h.getsockname()[1], argv=["bash", "-c", cmd])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.mmdvm.recvfrom(256)[1], ("127.0.0.1", h.getsockname()[1]))


class PipeTransport(unittest.TestCase):
    def test_a_far_end_that_exits_says_why(self):
        p = fkcat._PipePort("echo 'catpipe: cannot open COM13: Access is denied' >&2; exit 2", 0.5)
        try:
            p.p.wait(5)
            with self.assertRaises(BrokenPipeError) as cm:
                for _ in range(50):                     # the first write can land in the pipe buffer
                    p.write(b"FK\r" * 1000)
                    p.flush()
            self.assertIn("Access is denied", str(cm.exception))
            self.assertIn("rc 2", str(cm.exception))
            self.assertIsInstance(cm.exception, OSError)  # callers that relink on OSError still do
        finally:
            p.close()


if __name__ == "__main__":
    unittest.main()
