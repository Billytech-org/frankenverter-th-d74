"""dv_send.py's gateway/local port resolution.

This exists because the same bug has now been shipped twice in two files. `ysf_send.py` hard-coded the YSF
gateway port as 4200 against WPSD's 42012, and on 2026-12-14 every packet of an otherwise perfect seed was
answered with "YSF, packet received from an invalid source". It was fixed by reading the ports out of
/etc/mmdvmhost - and `dv_send.py`, sitting next to it, went on hard-coding P25's as 42020.

On 2026-12-15 the hotspot's config said `[P25 Network] GatewayPort=42011`, because frankmode.sh points
GatewayPort at WPSD's parrot when it arms a mode that has one. Every packet of a perfect P25 seed came back
"P25, packet received from an invalid source" and the radio decoded 0 of ~400 frames, while DMR and NXDN - whose
hard-coded ports happened to match - decoded 98% and 100% in the same run. A mode-shaped failure with no
mode-shaped cause.

dv_send.py is a script that acts on import, so the function is extracted and exec'd rather than imported.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "tools", "dv_send.py")).read()
_ns = {"re": re}
exec(SRC[SRC.index("def mmdvm_ports"):SRC.index("if MODE == 'dmr':")], _ns)
mmdvm_ports = _ns["mmdvm_ports"]

CFG = """[General]
Callsign=N0CALL

[P25 Network]
Enable=1
GatewayAddress=127.0.0.1
GatewayPort=42011
LocalPort=32010
Debug=0

[NXDN Network]
Enable=0
GatewayPort=42021
LocalPort=14021
"""


class Ports(unittest.TestCase):
    def setUp(self):
        fd, self.cfg = tempfile.mkstemp()
        os.write(fd, CFG.encode())
        os.close(fd)

    def tearDown(self):
        os.unlink(self.cfg)

    def test_the_config_wins_over_the_default(self):
        """42011, not the 42020 that was compiled in - this is the whole bug."""
        self.assertEqual(mmdvm_ports("[P25 Network]", 42020, 32010, self.cfg), (42011, 32010))

    def test_each_section_is_read_separately(self):
        """`GatewayPort=` appears in a dozen sections; a bare grep takes whichever came last."""
        self.assertEqual(mmdvm_ports("[NXDN Network]", 1, 2, self.cfg), (42021, 14021))

    def test_a_section_that_is_not_there_falls_back(self):
        """This MMDVMHost has no [M17 Network] section at all, which is why M17 is not testable from here."""
        self.assertEqual(mmdvm_ports("[M17 Network]", 17011, 17010, self.cfg), (17011, 17010))

    def test_no_config_at_all_falls_back(self):
        """The seeders also run off the hotspot, against a loopback, where /etc/mmdvmhost does not exist."""
        self.assertEqual(mmdvm_ports("[P25 Network]", 42020, 32010, "/nonexistent"), (42020, 32010))

    def test_every_mode_reads_its_own_section(self):
        """A mode that still carries a literal port is a mode waiting to fail the way P25 did."""
        for section in ("[DMR Network]", "[P25 Network]", "[NXDN Network]", "[M17 Network]"):
            self.assertIn("mmdvm_ports('%s'" % section, SRC, section)

    def test_the_ports_are_printed(self):
        """A wrong gateway port is invisible from the sender's side: it reports a perfect send and MMDVMHost
        rejects the packets in its own log. Printing them is what makes the mismatch findable in one place."""
        self.assertIn('print(f"gateway port {GW_PORT} -> MMDVMHost {HOST_PORT}"', SRC)


if __name__ == "__main__":
    unittest.main()
