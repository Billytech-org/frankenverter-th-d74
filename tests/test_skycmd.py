"""Sky Command II: the C Commander (src/fv_sky.h, build/sky_test --script) against the Python Transporter and
TS-480 of tools/skyrelay.py, frame by frame. Two independent implementations of the D72's protocol have to agree:
the C builds the frames the radio would send, Python parses them, the simulated rig answers, the C parses that.
design notes. Test calls only."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import skyrelay as sr  # noqa: E402

BIN = os.path.join(ROOT, "build", "sky_test")
K = dict(SYNC=0, PWR=1, RX=2, MODE=3, RIT=4, XIT=5, CLR=6, SPLIT=7, VFO=8, AB=9, UP=10, DOWN=11,
         DIAL_UP=12, DIAL_DN=13, FAST=14, ENTER=15)


class Link:
    """The C Commander and the Python Transporter, wired frame to frame; time is simulated."""

    def __init__(self, cmdr="N0CALL", trp="N0CALL-1", d72form=False):
        if not os.path.exists(BIN):
            subprocess.run(["make", "-s", "-C", ROOT, "build/sky_test"], check=True)
        self.p = subprocess.Popen([BIN, "--script", cmdr, trp], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, bufsize=1)
        self.t = 1000
        self.rig = sr.Ts480()
        self.air = []                                   # every frame on the air, (who, bytes)
        self.pending = []
        self.trp = sr.Transporter(cmdr, trp, self.rig.text, self.pending.append, now=lambda: self.t / 1000.0,
                                  d72form=d72form)

    def cmd(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        out = []
        while True:                                     # the script answers every line with tx lines, then nothing:
            self.p.stdin.write("show\n")                # a 'show' marks the end
            self.p.stdin.flush()
            while True:
                r = self.p.stdout.readline().strip()
                if r.startswith("show "):
                    return out, dict(kv.split("=") for kv in r[5:].split())
                if r.startswith("tx "):
                    out.append(bytes.fromhex(r[3:]))

    def press(self, key, hz=0, answer=True):
        """A key; every frame the Commander sends goes to the Transporter; its answers come back."""
        frames, st = self.cmd(f"key {K[key]} {hz}")
        for _ in range(6):
            if not frames:
                break
            nxt = []
            for f in frames:
                self.air.append(("cmdr", f))
                self.t += 600
                _, st = self.cmd(f"sent {self.t}")
                if answer:
                    self.trp.frame(f)
                for a in self.pending:
                    self.air.append(("trp", a))
                    more, st = self.cmd("rx " + a.hex())
                    nxt += more
                self.pending.clear()
            frames = nxt
        return st

    def close(self):
        self.p.stdin.write("quit\n")
        self.p.stdin.close()
        self.p.wait(5)


def text(f):
    return sr.ui_parse(f)[2].decode()


class TestFrames(unittest.TestCase):
    def test_python_and_c_build_the_same_frame(self):
        l = Link()
        frames, _ = l.cmd(f"key {K['SYNC']}")
        l.close()
        self.assertEqual(frames, [sr.ui_build("N0CALL", "SC2", "PS;")])
        self.assertEqual(sr.ui_parse(frames[0]), ("N0CALL", "SC2", b"PS;"))

    def test_kiss_round_trip(self):
        f = sr.ui_build("N0CALL-1", "SC2", b"AB\xc0\xdbCD")     # FEND and FESC inside the frame
        r = sr.KissReader()
        got = r.feed(b"junk" + sr.kiss_wrap(f) + sr.kiss_wrap(f)[:5])
        self.assertEqual(got, [f])
        self.assertEqual(r.feed(sr.kiss_wrap(f)[5:]), [f])

    def test_ts480_if_is_38(self):
        rig = sr.Ts480()
        self.assertEqual(len(rig.if_answer()), 38)
        self.assertEqual(rig.text("AI0;ID;IF;FT;"), "ID020;" + rig.if_answer() + "FT0;")


class TestSession(unittest.TestCase):
    def setUp(self):
        self.l = Link()

    def tearDown(self):
        self.l.close()

    def test_sync_shows_the_rig(self):
        st = self.l.press("SYNC")
        self.assertEqual([text(f) for w, f in self.l.air if w == "cmdr"], ["PS;", "AI0;ID;IF;FT;"])
        self.assertEqual((st["state"], st["freq"], st["mode"], st["id"], st["power"]), ("4", "14.195.00", "USB", "20", "1"))
        self.assertIn("AI0", self.l.rig.log)

    def test_keys_reach_the_rig(self):
        self.l.press("SYNC")
        st = self.l.press("MODE")
        self.assertEqual((st["mode"], self.l.rig.mode), ("CW", 3))      # D72 E19 sweep: USB -> CW
        self.l.press("RIT")
        st = self.l.press("UP")
        self.assertEqual((st["rit"], st["off"], self.l.rig.off), ("1", "10", 10))
        st = self.l.press("CLR")
        self.assertEqual(st["off"], "0")
        st = self.l.press("ENTER", 7074000)
        self.assertEqual((st["freq"], self.l.rig.vfo_hz[0]), ("7.074.00", 7074000))
        self.l.press("FAST")
        st = self.l.press("DIAL_UP")
        self.assertEqual(st["freq"], "7.075.00")       # FAST on: 1 kHz in SSB
        st = self.l.press("SPLIT")
        self.assertEqual((st["split"], self.l.rig.ft), ("1", 1))
        st = self.l.press("AB")
        self.assertEqual((st["vfo"], self.l.rig.fr), ("1", 1))

    def test_relay_is_local(self):
        self.l.press("SYNC")
        n = len(self.l.rig.log)
        st = self.l.press("RX")
        self.assertEqual((st["relay"], self.l.trp.relay), ("1", 1))
        self.assertEqual(len(self.l.rig.log), n, "MO never reaches the rig")

    def test_power_off_then_on(self):
        self.l.press("SYNC")
        st = self.l.press("PWR")
        self.assertEqual(self.l.rig.power, 0)
        self.l.t += 10000
        frames, st = self.l.cmd(f"tick {self.l.t}")
        self.assertEqual([text(f) for f in frames], ["PS;"])
        self.l.trp.frame(frames[0])
        _, st = self.l.cmd("rx " + self.l.pending.pop().hex())
        self.assertEqual(st["state"], "6")              # FVS_RIG_OFF
        self.l.press("PWR")                             # PS1; - the rig answers nothing to a setter
        self.assertEqual(self.l.rig.power, 1)
        self.l.t += 10000
        frames, st = self.l.cmd(f"tick {self.l.t}")
        self.assertEqual([text(f) for f in frames], ["PS;"])
        self.l.cmd(f"sent {self.l.t}")
        self.l.trp.frame(frames[0])
        more, st = self.l.cmd("rx " + self.l.pending.pop().hex())
        self.assertEqual([text(f) for f in more], ["AI0;ID;IF;FT;"])

    def test_no_transporter_retries_then_lost(self):
        st = self.l.press("SYNC", answer=False)
        sent = 1
        for _ in range(3):
            self.l.t += 5000
            frames, st = self.l.cmd(f"tick {self.l.t}")
            if frames:
                sent += 1
                self.assertEqual(text(frames[0]), "PS;")
                self.l.t += 600
                self.l.cmd(f"sent {self.l.t}")
        self.assertEqual((sent, st["state"]), (3, "8"))   # three tries, FVS_LOST

    def test_foreign_station_cannot_answer(self):
        self.l.cmd(f"key {K['SYNC']}")
        fake = sr.ui_build("N0TEST", "SC2", "PS1;")
        frames, st = self.l.cmd("rx " + fake.hex())
        self.assertEqual((frames, st["state"]), ([], "2"))

    def test_transporter_ignores_strangers_and_ids(self):
        tr = self.l.trp
        tr.frame(sr.ui_build("N0TEST", "SC2", "PS0;"))
        self.assertEqual((tr.ignored, self.l.rig.power), (1, 1))
        tr.tick()
        self.assertEqual(tr.ids, 0, "no CW ID while the HF-audio relay is off (D72 E16: state F3 only)")
        tr.frame(sr.ui_build("N0CALL", "SC2", "MO1;"))
        tr.tick()
        self.assertEqual(self.l.rig.keyed, [" DE N0CALL" + " " * 15])   # 24-char field, no SSID (D72 0xD1B70, E16)
        self.assertEqual(self.l.rig.log[-2:], ["KS020", "KY DE N0CALL" + " " * 15])
        tr.tick()
        self.assertEqual(tr.ids, 1)
        self.l.t += 600000
        tr.tick()
        self.assertEqual(tr.ids, 2)


class TestSessionD72Form(TestSession):
    """The same session against a Transporter that answers as a real TH-D72 does: one frame per rig answer, no ';'
    (found the Commander dropped every such answer)."""

    def setUp(self):
        self.l = Link(d72form=True)

    def test_answers_travel_without_semicolons(self):
        self.l.press("SYNC")
        back = [text(f) for w, f in self.l.air if w == "trp"]
        self.assertIn("PS1", back)
        self.assertTrue(all(";" not in t for t in back), back)


class TestInhibitHook(unittest.TestCase):
    """S2b (source check): the hook on the stock TX-refused pop-up (fv_sky_inhibit, 0xC002625C) sees every reason-2
    refusal, Frank's own gate refusals included (fv_tx_gate_c sets fv_once.msg and returns 1). It may drop only the
    Commander's own pending text; dropping any text made a Frank refusal draw stock "TX Inhibit!" in Sky builds."""

    def test_only_the_commanders_text_is_dropped(self):
        src = open(os.path.join(ROOT, "arm", "skycmd", "fv_sky.c")).read()
        i = src.index("void fv_sky_inhibit(int idx)")
        body = src[i:src.index("\n}", i)]
        lines = [l.strip() for l in body.splitlines()]
        self.assertNotIn("fv_once.msg = 0;", lines, body)
        self.assertIn("if (fv_once.msg == sky_pp) fv_once.msg = 0;", lines, body)
        gate = open(os.path.join(ROOT, "arm", "patch", "fv_gate.c")).read()
        self.assertIn("fv_once.msg = fvp_need_text(d.need);", gate)   # the refusal text the hook must keep


if __name__ == "__main__":
    unittest.main()
