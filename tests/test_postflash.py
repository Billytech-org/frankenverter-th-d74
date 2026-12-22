"""tools/postflash.py - the stages that can be checked without a radio on the other end.

The point of postflash.py is that the post-flash battery stops being a thing done by hand, so what matters here
is that each stage returns the right VERDICT for a given radio, not that it can talk to one. A fake radio answers
the handful of commands the stages send, and the hotspot calls are stubbed.

Four of these guard specific ways an earlier hand-run went wrong:
  * `stat` must FAIL when the DSP block counters are frozen. "Present" and "running" are different things, and a
    stat dump full of plausible zeros is what a stopped DSP looks like.
  * `hello` must FAIL on a word count that disagrees with this source tree - the cheapest proof that the image in
    the radio is the one just built (96 words, not 93, was how the 2026-12-14 flash was confirmed).
  * `gate` must never send `FK T`. It is the one stage that touches the transmitter's arming and it must emit no
    RF at all.
  * no seed command may carry the owner's real DMR ID; the test identity 3112345 is what goes on the air here.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fkcat  # noqa: E402
import postflash  # noqa: E402

AT = {nm: f for nm, f, _, _ in fkcat.LAYOUT}


class FakeRadio:
    def __init__(self, **kw):
        self.ws = [0] * fkcat.NWORDS
        for n in ("inited", "arm_present", "ext_ok", "set_state"):
            self.ws[AT[n]] = 1
        self.ws[AT["set_id"]] = 3112345
        self.ws[AT["dbg_cap"]] = 4000
        self.blocks = kw.get("blocks", 2000)          # per read, so two reads differ by this
        self.magic = kw.get("magic", b"FKH3")
        self.ws[AT["magic"]] = int.from_bytes(self.magic, "little")
        self.hello = kw.get("hello", "FK %08X%02X1" % (int.from_bytes(self.magic, "little"), fkcat.NWORDS))
        self.stock_bad = kw.get("stock_bad", ())
        self.dbg_n = kw.get("dbg_n", 0)
        self.freq = kw.get("freq", "0446000000")
        self.asked = []
        self.closed = False

    def words(self, first, n):
        self.ws[AT["blocks_a"]] += self.blocks
        self.ws[AT["blocks_b"]] += self.blocks
        self.ws[AT["dbg_n"]] = self.dbg_n
        return self.ws[first:first + n]

    def ask(self, cmd, want=None, tries=3):
        self.asked.append(cmd)
        if cmd.startswith("FQ"):
            if "," in cmd:
                self.freq = cmd.split(",")[1]
            return "FQ 0,%s" % self.freq
        if cmd == "FK":
            return self.hello
        if cmd.split()[0] in self.stock_bad or cmd in self.stock_bad:
            return "?"
        if cmd.startswith("FK"):
            return cmd + "0000"
        return cmd.split()[0] + " 1"

    def close(self):
        self.closed = True


def mkrun(tmp, radio=None, **kw):
    # The CW tap's "the buffer was empty earlier" note lives in a file; a test must never write the repo's.
    a = types.SimpleNamespace(out=tmp, cwtap=False, cw_wait=0, pitch=800.0, modes=["ysf"], min_frames=200,
                              baseline=os.path.join(tmp, "cwtap_baseline.json"),
                              stop_on_fail=False, com="COM13", tcp=5590, port="h:5590", settle=1, wait_max=1,
                              secs=3.0)
    for k, v in kw.items():
        setattr(a, k, v)
    r = postflash.Run(a)
    fake = radio if radio is not None else FakeRadio()
    r.radio = fake
    # st_rx drops and reopens the link per mode (the bridge goes half-open across a hotspot restart), so
    # open_radio has to hand the SAME fake back rather than dial a port that is not there.
    def reopen(_r=r, _f=fake):
        _r.radio = _f
        return _f
    r.open_radio = reopen
    return r


class Stages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_hello_matches_this_tree(self):
        r = mkrun(self.tmp)
        self.assertTrue(r.st_hello())
        self.assertEqual(r.rows[-1]["detail"]["magic"], "FKH3")
        self.assertEqual(r.rows[-1]["detail"]["words"], fkcat.NWORDS)

    def test_hello_rejects_a_stale_image(self):
        """93 words where the source says 96: the flash did not land, or landed from another build."""
        old = "FK %08X%02X1" % (int.from_bytes(b"FKH3", "little"), fkcat.NWORDS - 3)
        r = mkrun(self.tmp, FakeRadio(hello=old))
        self.assertFalse(r.st_hello())

    def test_hello_rejects_a_radio_without_the_patch(self):
        r = mkrun(self.tmp, FakeRadio(hello="?"))
        self.assertFalse(r.st_hello())

    def test_stat_passes_a_running_dsp(self):
        r = mkrun(self.tmp)
        self.assertTrue(r.st_stat())
        d = r.rows[-1]["detail"]
        self.assertGreater(d["blocks_b_rate"], 0)
        self.assertEqual(d["set_id"], 3112345)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "fv_stat.txt")))

    def test_stat_fails_a_stopped_dsp(self):
        """Every field plausible, the counters frozen. This is the case a stat dump hides."""
        r = mkrun(self.tmp, FakeRadio(blocks=0))
        self.assertFalse(r.st_stat())

    def test_stat_passes_with_band_b_idle(self):
        """The real radio read A 27,306 and B 0 and the first version called it dead. Band B's counter only
        advances while band B has a stream; a radio sitting on band A has none, and is perfectly healthy."""
        radio = FakeRadio()

        class OneBand(FakeRadio):
            def words(self, first, n):
                self.ws[AT["blocks_a"]] += 2000        # band A running, band B idle
                self.ws[AT["dbg_n"]] = self.dbg_n
                return self.ws[first:first + n]

        r = mkrun(self.tmp, OneBand())
        self.assertTrue(r.st_stat())
        self.assertEqual(r.rows[-1]["detail"]["blocks_b_rate"], 0)

    def test_stock_cat_still_answers(self):
        r = mkrun(self.tmp)
        self.assertTrue(r.st_stock())
        for c in ("ID", "FV", "MD 0", "BC"):
            self.assertIn(c, r.rows[-1]["detail"])
        # `FA` is an HF VFO command; the real radio answers `?` and the first run called that a broken patch.
        self.assertNotIn("FA", r.rows[-1]["detail"])

    def test_stock_cat_broken_is_a_failure(self):
        r = mkrun(self.tmp, FakeRadio(stock_bad=("FV",)))
        self.assertFalse(r.st_stock())

    def test_gate_emits_no_rf(self):
        radio = FakeRadio()
        r = mkrun(self.tmp, radio)
        self.assertTrue(r.st_gate())
        self.assertIn("FK A", radio.asked)
        self.assertIn("FK Z", radio.asked)
        self.assertNotIn("FK T", radio.asked)
        self.assertNotIn("FK K", radio.asked)

    def test_hello_refuses_the_release_image_when_the_tap_was_asked_for(self):
        """The failure that cost an hour on 2026-12-15. The release updater was flashed by mistake - one word
        apart in the file name, and a stale Desktop folder held the wrong one - so the radio had no speaker tap
        in it. The CW capture could never arm, and nothing in the telemetry said why: FK answered identically
        for both images. It does not any more, and the run stops here rather than at the one-shot buffer."""
        r = mkrun(self.tmp, FakeRadio(magic=b"FKH3"), cwtap=True)
        self.assertFalse(r.st_hello())
        self.assertIn("RELEASE", r.rows[-1]["note"])
        self.assertIn("CWTAP", r.rows[-1]["note"])

    def test_hello_accepts_the_tap_image_when_the_tap_was_asked_for(self):
        r = mkrun(self.tmp, FakeRadio(magic=b"FKT3"), cwtap=True)
        self.assertTrue(r.st_hello())
        self.assertEqual(r.rows[-1]["detail"]["magic"], "FKT3")

    def test_hello_warns_when_a_measurement_image_is_in_a_normal_run(self):
        """The other direction matters too: a tap image left in the radio makes every transmit figure a lie,
        because fv_dbg holds speaker audio instead of the voice it is supposed to."""
        r = mkrun(self.tmp, FakeRadio(magic=b"FKT3"), cwtap=False)
        self.assertFalse(r.st_hello())
        self.assertIn("MEASUREMENT", r.rows[-1]["note"])

    def test_a_wait_that_never_arms_still_reports_the_level(self):
        """The whole point of the meters. A silent stream and a stream quieter than the arming threshold are the
        same dbg_n 0, and telling them apart is the difference between "the audio path is wrong" and "turn it
        up" - a distinction that cost an hour on 2026-12-15."""
        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FK D"):
                    k = int(cmd[4:6], 16)
                    vs = [0] * 16
                    if k == (4000 - 16) // 16:
                        vs[14], vs[15] = 1234, 2119      # level, loudest since power-on
                    return "FK D%02X" % k + "".join("%04X" % (v & 0xFFFF) for v in vs)
                return FakeRadio.ask(self, cmd, want, tries)

        radio = R(dbg_n=0)
        r = mkrun(self.tmp, radio, cwtap=True, cw_wait=1, baseline=os.path.join(self.tmp, "b.json"))
        r.relink = lambda: radio
        self.assertFalse(r.st_cwtap())
        self.assertEqual(r.rows[-1]["detail"]["level"], 1234)
        self.assertEqual(r.rows[-1]["detail"]["peak"], 2119)
        self.assertIn("never held above", r.rows[-1]["note"])

    def test_a_silent_stream_says_so(self):
        """peak 0 means nothing has ever reached entry 6 - a different fault from audio that is merely quiet,
        and the one that would mean the tap is pointed at the wrong stream."""
        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FK D"):
                    return "FK D%02X" % int(cmd[4:6], 16) + "0000" * 16
                return FakeRadio.ask(self, cmd, want, tries)

        radio = R(dbg_n=0)
        r = mkrun(self.tmp, radio, cwtap=True, cw_wait=1, baseline=os.path.join(self.tmp, "b.json"))
        r.relink = lambda: radio
        self.assertFalse(r.st_cwtap())
        self.assertIn("SILENT", r.rows[-1]["note"])

    def test_cwtap_skipped_unless_that_build_is_flashed(self):
        r = mkrun(self.tmp)
        self.assertIsNone(r.st_cwtap())
        self.assertIn("not a CW tap build", r.rows[-1]["note"])

    def test_cwtap_unarmed_is_a_failure_not_a_number(self):
        r = mkrun(self.tmp, FakeRadio(dbg_n=0), cwtap=True)
        self.assertFalse(r.st_cwtap())

    def test_cwtap_refuses_a_buffer_voice_has_touched(self):
        """fv_dbg is shared: fv__voc_dec writes it for every frame Frank DECODES, and it arms at a sample of 100
        where the speaker tap arms at 2,000. One DV call since power-on and a capture would report a confident
        pitch for decoded voice. That is worse than no measurement, so it is refused."""
        radio = FakeRadio(dbg_n=4000)
        radio.ws[AT["voc_ours"]] = 595
        r = mkrun(self.tmp, radio, cwtap=True)
        self.assertFalse(r.st_cwtap())
        self.assertIn("Power-cycle", r.rows[-1]["note"])
        self.assertEqual(r.rows[-1]["detail"]["spoiled_by"]["voc_ours"], 595)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cwtap.wav")))

    def test_cwtap_proceeds_on_an_empty_buffer_whatever_voice_has_done(self):
        """The question is never "has voice happened" but "could what is in the buffer have come from voice". A
        counter that has moved with dbg_n at 0 means the frames armed nothing - six frames of near-silence did
        exactly that on the real radio on 2026-12-15 - and the buffer is empty, so what arms it next is ours.
        The first version of this guard refused here and sent the owner off to power-cycle for nothing."""
        radio = FakeRadio(dbg_n=0)
        radio.ws[AT["voc_ours"]] = 6
        r = mkrun(self.tmp, radio, cwtap=True, cw_wait=1)
        r.relink = lambda: radio
        r.st_cwtap()
        self.assertNotIn("Power-cycle", r.rows[-1]["note"])         # it got past the guard
        self.assertNotIn("spoiled_by", r.rows[-1]["detail"])

    def test_cwtap_refuses_voice_that_arrives_while_the_buffer_fills(self):
        """An empty buffer at the start is not enough: fv__voc_dec arms at 100 where the tap needs 2,000, so a DV
        call during the wait wins the race and the readout would put a confident pitch on decoded speech."""
        radio = FakeRadio(dbg_n=0)

        class Late(FakeRadio):
            reads = 0

            def words(self, first, n):
                Late.reads += 1
                if Late.reads > 1:                      # read 1 is the stage's own opening look: clean
                    self.dbg_n = 320
                    self.ws[AT["voc_ours"]] = 48         # a call landed while we waited
                return FakeRadio.words(self, first, n)

        late = Late(dbg_n=0)
        r = mkrun(self.tmp, late, cwtap=True, cw_wait=30)
        r.relink = lambda: late
        self.assertFalse(r.st_cwtap())
        self.assertIn("voice ran while the capture was filling", r.rows[-1]["note"])
        self.assertEqual(r.rows[-1]["detail"]["voice_during"]["voc_ours"], 48)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cwtap.wav")))

    def test_cwtap_accepts_a_full_buffer_that_was_empty_when_the_counters_last_moved(self):
        """The reading that cost two runs. At 11:25 on 2026-12-15 the radio read voc_ours 6 / dbg_n 0; at 11:39,
        voc_ours 6 / dbg_n 4000. Nothing decoded a frame in between, so the 4,000 samples cannot BE decoded
        voice - and "voice has run this power cycle" refused them anyway. An observation of an empty buffer with
        the same counters is what makes the later one provable, so it is kept on disk between runs."""
        import math
        xs = [int(9000 * math.sin(2 * math.pi * 600 * i / 8000.0)) for i in range(320)]

        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FK D"):
                    k = int(cmd[4:6], 16)
                    return "FK D%02X" % k + "".join("%04X" % (xs[k * 16 + i] & 0xFFFF) if k * 16 + i < len(xs)
                                                    else "0000" for i in range(16))
                return FakeRadio.ask(self, cmd, want, tries)

        base = os.path.join(self.tmp, "cwtap_baseline.json")
        with open(base, "w") as fh:
            json.dump({"at": "2026-12-15 11:25", "dbg_n": 0,
                       "voice": {"voc_ours": 6, "mic_n": 0}}, fh)
        radio = R(dbg_n=len(xs))
        radio.ws[AT["voc_ours"]] = 6
        r = mkrun(self.tmp, radio, cwtap=True, baseline=base)
        self.assertTrue(r.st_cwtap())
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "cwtap.wav")))

    def test_cwtap_still_refuses_when_the_counters_moved_since_the_empty_reading(self):
        """The baseline only proves anything while the counters stand still. If voice HAS decoded a frame since
        the buffer was last seen empty, the samples could be that frame, and it is back to a power cycle."""
        base = os.path.join(self.tmp, "cwtap_baseline.json")
        with open(base, "w") as fh:
            json.dump({"at": "2026-12-15 11:25", "dbg_n": 0,
                       "voice": {"voc_ours": 6, "mic_n": 0}}, fh)
        radio = FakeRadio(dbg_n=4000)
        radio.ws[AT["voc_ours"]] = 7                     # one frame decoded since
        r = mkrun(self.tmp, radio, cwtap=True, baseline=base)
        self.assertFalse(r.st_cwtap())
        self.assertIn("Power-cycle", r.rows[-1]["note"])

    def test_cwtap_keeps_the_empty_reading_rather_than_erasing_it_with_a_full_one(self):
        """The empty observation IS the proof. The first version overwrote it with the run that used it, so the
        readout dropping its link - which happened, on chunk 9 of 250 - left the buffer still full and the proof
        gone, and the retry refused the very samples it had just accepted."""
        base = os.path.join(self.tmp, "cwtap_baseline.json")
        rec = {"at": "2026-12-15 11:25", "dbg_n": 0,
               "voice": {"voc_ours": 6, "mic_n": 0}}
        with open(base, "w") as fh:
            json.dump(rec, fh)
        import math
        xs = [int(9000 * math.sin(2 * math.pi * 600 * i / 8000.0)) for i in range(320)]

        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FK D"):
                    k = int(cmd[4:6], 16)
                    return "FK D%02X" % k + "".join("%04X" % (xs[k * 16 + i] & 0xFFFF) if k * 16 + i < len(xs)
                                                    else "0000" for i in range(16))
                return FakeRadio.ask(self, cmd, want, tries)

        radio = R(dbg_n=len(xs))
        radio.ws[AT["voc_ours"]] = 6
        r = mkrun(self.tmp, radio, cwtap=True, baseline=base)
        self.assertTrue(r.st_cwtap())
        with open(base) as fh:
            self.assertEqual(json.load(fh), rec)       # untouched

    def test_cwtap_records_what_it_saw_for_the_next_run(self):
        base = os.path.join(self.tmp, "cwtap_baseline.json")
        radio = FakeRadio(dbg_n=0)
        radio.ws[AT["voc_ours"]] = 6
        r = mkrun(self.tmp, radio, cwtap=True, baseline=base, cw_wait=1)
        r.relink = lambda: radio
        r.st_cwtap()
        with open(base) as fh:
            saw = json.load(fh)
        self.assertEqual(saw["dbg_n"], 0)
        self.assertEqual(saw["voice"]["voc_ours"], 6)

    def test_cwtap_parks_band_a_out_of_dv_and_puts_it_back(self):
        """Refusing afterwards is a wasted capture; the cheap prevention is to take band A out of DV for the
        duration so the vocoder cannot run at all. Whatever mode it was in has to come back - and only after the
        readout, or decoded voice could land on the end of a partly-filled buffer mid-read."""
        import math
        xs = [int(9000 * math.sin(2 * math.pi * 600 * i / 8000.0)) for i in range(320)]

        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                self.asked.append(cmd)
                if cmd == "MD 0":
                    return "MD 0,1"                    # band A is in DV
                if cmd.startswith("FK D"):
                    k = int(cmd[4:6], 16)
                    return "FK D%02X" % k + "".join("%04X" % (xs[k * 16 + i] & 0xFFFF) if k * 16 + i < len(xs)
                                                    else "0000" for i in range(16))
                return FakeRadio.ask(self, cmd, want, tries)

        radio = R(dbg_n=len(xs))
        r = mkrun(self.tmp, radio, cwtap=True)
        self.assertTrue(r.st_cwtap())
        self.assertIn("MD 0,0", radio.asked)                       # parked in FM
        self.assertIn("MD 0,1", radio.asked)                       # and put back
        self.assertLess(radio.asked.index("MD 0,0"), radio.asked.index("FK D00"))
        self.assertGreater(radio.asked.index("MD 0,1"), radio.asked.index("FK D00"))

    def test_cwtap_puts_band_a_back_even_when_the_readout_dies(self):
        """The 11:43 run died in the readout, skipped the restore, and left band A in FM - and band A in FM
        means Frank's receive path is not running, so every receive test after it would have read zero and
        pointed at the radio."""
        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                self.asked.append(cmd)
                if cmd == "MD 0":
                    return "MD 0,1"
                if cmd.startswith("FK D"):
                    raise BrokenPipeError(32, "Broken pipe")
                return FakeRadio.ask(self, cmd, want, tries)

        radio = R(dbg_n=320)
        r = mkrun(self.tmp, radio, cwtap=True, baseline=os.path.join(self.tmp, "b.json"))
        r.relink = lambda: radio
        with self.assertRaises(BrokenPipeError):
            r.st_cwtap()
        self.assertIn("MD 0,1", radio.asked)           # back in DV despite the failure

    def test_cwtap_survives_a_bridge_that_drops_mid_wait(self):
        """The CW capture is the one stage that waits for MINUTES, polling dbg_n, and the bridge on the bench
        laptop drops a connection now and then - every later read then raises BrokenPipeError. The first real
        attempt died exactly there, 1,500 s of patience thrown away by one dropped socket."""
        radio = FakeRadio(dbg_n=0)
        state = {"polls": 0}

        class Flaky(FakeRadio):
            def words(self, first, n):
                state["polls"] += 1
                if state["polls"] == 2:
                    raise BrokenPipeError(32, "Broken pipe")
                if state["polls"] >= 3:
                    self.dbg_n = 320
                return FakeRadio.words(self, first, n)

        flaky = Flaky(dbg_n=0)
        r = mkrun(self.tmp, flaky, cwtap=True, cw_wait=30)
        r.relink = lambda: flaky                       # a "fresh" link is the same fake
        import math
        xs = [int(9000 * math.sin(2 * math.pi * 600 * i / 8000.0)) for i in range(320)]
        flaky.ask = lambda cmd, want=None, tries=3: (
            "FK D%02X" % int(cmd[4:6], 16) + "".join(
                "%04X" % (xs[int(cmd[4:6], 16) * 16 + i] & 0xFFFF) if int(cmd[4:6], 16) * 16 + i < len(xs)
                else "0000" for i in range(16))) if cmd.startswith("FK D") else "FK"
        self.assertTrue(r.st_cwtap())
        self.assertGreater(state["polls"], 2)          # it kept going past the drop

    def test_cwtap_reads_the_capture(self):
        import math
        xs = [int(9000 * math.sin(2 * math.pi * 800 * i / 8000.0)) for i in range(320)]

        class R(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FK D"):
                    k = int(cmd[4:6], 16)
                    return "FK D%02X" % k + "".join("%04X" % (xs[k * 16 + i] & 0xFFFF) if k * 16 + i < len(xs)
                                                    else "0000" for i in range(16))
                return FakeRadio.ask(self, cmd, want, tries)

        r = mkrun(self.tmp, R(dbg_n=len(xs)), cwtap=True)
        self.assertTrue(r.st_cwtap())
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "cwtap.wav")))

    def test_rx_counts_frames_and_losses(self):
        radio = FakeRadio()
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            if "armmode.py" in cmd:
                return "ARMED\n"
            radio.ws[AT["vframes"]] += 595          # the seed lands between the two stat reads
            radio.ws[AT["last_mode"]] = fkcat.MODES.index("YSF")
            return "sent 119 packets\n"

        old, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp, radio)
            self.assertTrue(r.st_rx())
        finally:
            postflash.hot = old
        self.assertEqual(r.rows[-1]["detail"][0]["vframes"], 595)
        self.assertTrue(any("ysf_send.py" in c for c in seen))
        # The parrot steals the gateway port the seeder must send FROM, so the seeding path must arm with
        # armmode.py and never with frankmode.sh. Five modes and 0 frames was the cost of getting this wrong.
        self.assertTrue(any("armmode.py" in c for c in seen))
        self.assertFalse(any("frankmode.sh" in c for c in seen))

    def test_rx_fails_when_nothing_decodes(self):
        def fake_hot(cmd, secs=120):
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            return "ARMED\n" if "armmode.py" in cmd else "sent\n"

        old, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            self.assertFalse(r.st_rx())
        finally:
            postflash.hot = old

    def test_rx_fails_when_the_hotspot_will_not_arm(self):
        old, postflash.hot = postflash.hot, (lambda cmd, secs=120:
            "TXFrequency=446550000\n" if "TXFrequency" in cmd else
            ("SNAPPED\n" if "echo SNAPPED" in cmd else "armmode: no such section\n"))
        try:
            r = mkrun(self.tmp)
            self.assertFalse(r.st_rx())
        finally:
            postflash.hot = old

    def test_no_seed_carries_a_real_identity(self):
        """Only the test identity (3112345 / N0CALL) goes on the air, never a real operator's DMR ID or call sign.
        Tested because a seed command is the one place in this tree where an identity is typed out next to
        something that transmits."""
        import re
        for m, cmd in postflash.SEED.items():
            for rid in re.findall(r"\b\d{7}\b", cmd):
                self.assertEqual(rid, "3112345", m)
            for call in re.findall(r"\b[A-Z0-9]{1,2}[0-9][A-Z]{1,4}\b", cmd):
                self.assertEqual(call, "N0CALL", m)

    def test_a_stage_that_raises_does_not_lose_the_others(self):
        argv = sys.argv
        sys.argv = ["postflash.py", "--stages", "hello", "stat", "--port", "nowhere:1", "--out", self.tmp]
        try:
            rc = postflash.main()
        finally:
            sys.argv = argv
        self.assertEqual(rc, 1)
        rep = json.load(open(os.path.join(self.tmp, "report.json")))
        self.assertEqual([x["stage"] for x in rep["rows"]], ["hello", "stat"])
        self.assertTrue(all(x["ok"] is False for x in rep["rows"]))

    def test_bridge_refuses_while_an_updater_is_running(self):
        """The guard that matters. The updater owns the same port; opening it mid-flash is how a flash becomes a
        brick. On 2026-12-15 the first run of postflash.py did exactly that - `wait` said no and `bridge` went
        ahead anyway, because nothing stopped it. It is now refused outright, not merely reported."""
        old = postflash.device_tree
        postflash.device_tree = lambda com: (True, ["TH-D74_V111_FRANK_B_CWTAP"], ["TH-D74 (COM13)"])
        try:
            r = mkrun(self.tmp)
            self.assertFalse(r.st_bridge())
        finally:
            postflash.device_tree = old
        self.assertIn("REFUSED", r.rows[-1]["note"])
        self.assertIn("TH-D74_V111_FRANK_B_CWTAP", r.hard_stop)

    def test_a_hard_stop_skips_every_stage_that_touches_the_port(self):
        """...and --stop-on-fail must not be what decides it: the refusal is unconditional."""
        old = postflash.device_tree
        postflash.device_tree = lambda com: (True, ["TH-D74_V111_e"], ["TH-D74 (COM13)"])
        argv = sys.argv
        sys.argv = ["postflash.py", "--stages", "bridge", "hello", "stat", "gate", "--out", self.tmp]
        try:
            postflash.main()
        finally:
            sys.argv = argv
            postflash.device_tree = old
        rep = json.load(open(os.path.join(self.tmp, "report.json")))
        by = {x["stage"]: x for x in rep["rows"]}
        self.assertFalse(by["bridge"]["ok"])
        for st in ("hello", "stat", "gate"):
            self.assertIsNone(by[st]["ok"], st)
            self.assertIn("an updater is running", by[st]["note"])

    def test_bridge_refuses_when_the_port_is_not_there_at_all(self):
        old = postflash.device_tree
        postflash.device_tree = lambda com: (False, [], ["Standard Serial over Bluetooth link (COM9)"])
        try:
            r = mkrun(self.tmp)
            self.assertFalse(r.st_bridge())
        finally:
            postflash.device_tree = old
        self.assertEqual(r.hard_stop, "")

    def test_rx_tunes_to_the_hotspots_own_tx_frequency(self):
        """Two full air runs reported 0 frames in every mode while the hotspot logged 0% packet loss for every
        seed: the radio was on 446.000 and the hotspot transmitted on 446.550. A radio tuned 550 kHz away and a
        radio with a broken receiver produce the same zero, so the stage reads the target out of the hotspot's
        own config and proves the radio took it."""
        radio = FakeRadio(freq="0446000000")

        def fake_hot(cmd, secs=120):
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            if "armmode.py" in cmd:
                return "ARMED\n"
            radio.ws[AT["vframes"]] += 337
            radio.ws[AT["last_mode"]] = fkcat.MODES.index("YSF")
            return "call 1 end\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp, radio)
            self.assertTrue(r.st_rx())
        finally:
            postflash.hot = old_hot
        self.assertIn("FQ 0,0446550000", radio.asked)
        self.assertEqual(r.radio_freq, "0446000000")      # remembered, so restore can put it back

    def test_rx_parses_the_frequency_line_not_the_stray_digits(self):
        """hot() returns stdout+stderr and the hotspot's shell greets every login with
        `setlocale: ... (en_US.UTF-8)`. Taking "the digits after the last =" harvested the 8 out of UTF-8 and
        asked the radio for 4465500008 Hz; the radio accepted it and clamped itself to 170.530 MHz."""
        radio = FakeRadio(freq="0446000000")
        noisy = ("TXFrequency=446550000\n"
                 "bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8)\n")
        old_hot, postflash.hot = postflash.hot, lambda cmd, secs=120: noisy
        try:
            r = mkrun(self.tmp, radio)
            ok, how = r.tune_to_hotspot()
        finally:
            postflash.hot = old_hot
        self.assertTrue(ok, how)
        self.assertIn("FQ 0,0446550000", radio.asked)
        self.assertFalse(any("4465500008" in c for c in radio.asked))

    def test_rx_refuses_when_the_radio_will_not_tune(self):
        class Stuck(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                if cmd.startswith("FQ"):
                    self.asked.append(cmd)
                    return "FQ 0,0446000000"           # accepts the command, ignores it
                return FakeRadio.ask(self, cmd, want, tries)

        old_hot, postflash.hot = postflash.hot, (lambda cmd, secs=120:
            "TXFrequency=446550000\n" if "TXFrequency" in cmd else "SNAPPED\n")
        try:
            r = mkrun(self.tmp, Stuck())
            self.assertFalse(r.st_rx())
        finally:
            postflash.hot = old_hot
        self.assertIn("DID NOT TAKE IT", r.rows[-1]["detail"]["tune"])

    def test_tx_seeds_before_it_keys(self):
        """Frank takes its transmit mode from the mode it most recently HEARD - recency outranks the mode lock,
        and the flashed patch has no mode-set op. Keying a hotspot that has only been ARMED for YSF transmits
        whatever was last decoded; on 2026-12-15 that was NXDN and two modes reported a silent transmitter.
        The seed is what makes the mode under test the recent one, so it must come before the key-up."""
        radio = FakeRadio()
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            if "ysf_send.py" in cmd:                        # the radio hears it, so the last call heard is YSF
                radio.ws[AT["vframes"]] += 390
                radio.ws[AT["last_mode"]] = fkcat.MODES.index("YSF")
            return "ARMED\n"

        import nightrun
        old_hot, postflash.hot = postflash.hot, fake_hot
        old_end, old_lines = nightrun.log_end, nightrun.log_lines
        nightrun.log_end = lambda: ("MMDVM-2026-12-15.log", 0)
        nightrun.log_lines = lambda mark: (
            ["M: YSF, received RF header from N0CALL to DG-ID 0",
             "M: YSF, received RF end of transmission, 4.0 seconds, BER: 0.4%"], mark)
        try:
            r = mkrun(self.tmp, radio, modes=["ysf"], secs=0.1)
            self.assertTrue(r.st_tx())
        finally:
            postflash.hot = old_hot
            nightrun.log_end, nightrun.log_lines = old_end, old_lines
        arm_i = next(i for i, c in enumerate(seen) if "armmode.py" in c)
        seed_i = next(i for i, c in enumerate(seen) if "ysf_send.py" in c)
        self.assertLess(arm_i, seed_i)                     # arm, then seed, then key
        key_i = radio.asked.index("FK T")
        self.assertIn("FK A", radio.asked[:key_i])
        self.assertIn("FK R", radio.asked[key_i:])
        self.assertIn("FK Z", radio.asked[key_i:])
        self.assertEqual(r.rows[-1]["detail"][0]["tx_ber"], 0.4)

    def test_tx_reports_a_silent_hotspot_as_a_failure(self):
        radio = FakeRadio()

        def fake_hot(cmd, secs=120):
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "ysf_send.py" in cmd:                              # the seed WAS heard: the key-up is valid,
                radio.ws[AT["vframes"]] += 390                    # so a silent hotspot after it is a real
                radio.ws[AT["last_mode"]] = fkcat.MODES.index("YSF")   # transmit failure and not a skipped test
            return "SNAPPED\n"

        import nightrun
        old_hot, postflash.hot = postflash.hot, fake_hot
        old_end, old_lines = nightrun.log_end, nightrun.log_lines
        nightrun.log_end = lambda: ("x", 0)
        nightrun.log_lines = lambda mark: ([], mark)
        try:
            r = mkrun(self.tmp, radio, modes=["ysf"], secs=0.1)
            self.assertFalse(r.st_tx())
        finally:
            postflash.hot = old_hot
            nightrun.log_end, nightrun.log_lines = old_end, old_lines
        self.assertTrue(r.rows[-1]["detail"][0]["ok"] is False)

    def test_tx_does_not_key_a_mode_the_radio_never_heard(self):
        """The method rests on the seed making this mode the recent one, and the radio decoding the seed is not
        guaranteed. If it did not, recency stays put, Frank transmits the OLD mode, and a hotspot armed for this
        one logs nothing - which is not a transmit failure, it is a test that never ran. Reporting it as a
        failure is the same error as a negative from a receiver that was not listening.

        The guard reads `last_mode` and the frame delta, NOT `ch_recent`: fv_stat.ch_recent is written only
        inside fv__tx_choice, which runs only at key-up, so before the first key-up of a session it always
        reads "none". Guarding on it refused all five modes on 2026-12-16 while the radio was decoding 273-376
        frames of every seed."""
        radio = FakeRadio()
        radio.ws[AT["last_mode"]] = fkcat.MODES.index("P25")      # the seed is NOT heard; the last call stays P25
        import nightrun
        old_hot, postflash.hot = postflash.hot, (lambda cmd, secs=120:
            "TXFrequency=446550000\n" if "TXFrequency" in cmd else "SNAPPED\n")
        old_end = nightrun.log_end
        nightrun.log_end = lambda: (_ for _ in ()).throw(AssertionError("must not reach the key-up"))
        try:
            r = mkrun(self.tmp, radio, modes=["ysf"], secs=0.1)
            r.st_tx()
        finally:
            postflash.hot = old_hot
            nightrun.log_end = old_end
        row = r.rows[-1]["detail"][0]
        self.assertIsNone(row["ok"])                              # not tested, not failed
        self.assertEqual(row["last_mode"], "P25")
        self.assertNotIn("FK T", radio.asked)                     # and no RF was emitted

    def test_restore_puts_back_what_the_run_found(self):
        """Not `frankmode.sh restore`, which puts back a snapshot from 2026-12-12. Running that on 12-15 reverted
        RXOffset and TXOffset from -700 to 0 and the next run reported that the hotspot could not hear the radio
        in any mode. The radio was fine."""
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            return "RXOffset=-700\nTXOffset=-700\nactive\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            r.snap_hotspot()
            self.assertTrue(r.st_restore())
        finally:
            postflash.hot = old_hot
        self.assertTrue(r.hotspot_snap.startswith("/etc/mmdvmhost.postflash."))
        self.assertTrue(any("cp %s /etc/mmdvmhost" % r.hotspot_snap in c for c in seen))
        self.assertFalse(any("frankmode.sh restore" in c for c in seen))
        self.assertIn("RXOffset=-700", r.rows[-1]["note"])

    def test_restore_restarts_exactly_the_parrots_that_were_running(self):
        """2026-12-20: a run stopped ysfparrot / p25parrot / nxdnparrot to seed and never started them again, so DG-ID 9
        and the P25 parrot were dead afterwards. The snapshot records which parrot units were active - before any stage
        stops them - and the restore starts those and only those, then checks each one is active."""
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "echo SNAPPED" in cmd:
                self.assertIn("is-active --quiet", cmd)          # the probe rides on the snapshot itself
                return "SNAPPED\nPARROT ysfparrot.service\nPARROT p25parrot.service\n"
            if "armmode.py" in cmd:
                return "ARMED\n"
            if "cp /etc/mmdvmhost.postflash." in cmd:
                return ("PSTATE ysfparrot.service active\nPSTATE p25parrot.service active\n"
                        "RXOffset=-1050\nTXOffset=-700\nactive\n")
            return ""

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            r.snap_hotspot()
            self.assertEqual(r.parrots, ["ysfparrot.service", "p25parrot.service"])
            self.assertTrue(r.st_restore())
        finally:
            postflash.hot = old_hot
        restore = [c for c in seen if "cp /etc/mmdvmhost.postflash." in c][-1]
        self.assertIn("for u in ysfparrot.service p25parrot.service; do sudo systemctl start $u; done", restore)
        self.assertNotIn("nxdnparrot", restore)                  # it was not running: it stays stopped
        self.assertNotIn("m17parrot", restore)
        self.assertEqual(r.rows[-1]["detail"]["parrots"], {"ysfparrot.service": "active", "p25parrot.service": "active"})
        self.assertIn("parrots restarted: ysfparrot.service p25parrot.service", r.rows[-1]["note"])

    def test_restore_fails_when_a_recorded_parrot_will_not_start(self):
        def fake_hot(cmd, secs=120):
            if "echo SNAPPED" in cmd:
                return "SNAPPED\nPARROT ysfparrot.service\n"
            return "PSTATE ysfparrot.service failed\nRXOffset=-1050\nTXOffset=-700\nactive\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            r.snap_hotspot()
            self.assertFalse(r.st_restore())
        finally:
            postflash.hot = old_hot
        self.assertIn("NOT ACTIVE: ysfparrot.service", r.rows[-1]["note"])

    def test_restore_starts_no_parrot_when_none_was_running(self):
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            return "SNAPPED\n" if "echo SNAPPED" in cmd else "RXOffset=-1050\nTXOffset=-700\nactive\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            r.snap_hotspot()
            self.assertTrue(r.st_restore())
        finally:
            postflash.hot = old_hot
        self.assertFalse(any("systemctl start" in c for c in seen))
        self.assertIn("none were running", r.rows[-1]["note"])

    def test_restore_is_not_fooled_by_inactive(self):
        """`"active" in out` used to pass an MMDVMHost that systemctl called "inactive"."""
        def fake_hot(cmd, secs=120):
            return "SNAPPED\n" if "echo SNAPPED" in cmd else "RXOffset=-1050\nTXOffset=-700\ninactive\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp)
            r.snap_hotspot()
            self.assertFalse(r.st_restore())
        finally:
            postflash.hot = old_hot

    def test_the_parrots_are_recorded_before_any_stage_stops_them(self):
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\nPARROT p25parrot.service\n"
            return "ARMED\n" if "armmode.py" in cmd else "sent\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp, modes=["p25"])
            r.st_rx()
        finally:
            postflash.hot = old_hot
        probe = next(i for i, c in enumerate(seen) if "is-active --quiet" in c)
        stop = next(i for i, c in enumerate(seen) if "systemctl stop" in c)
        self.assertLess(probe, stop)
        self.assertEqual(r.parrots, ["p25parrot.service"])

    def test_restore_does_nothing_when_no_hotspot_stage_ran(self):
        """A bench-only run must not reach for the hotspot at all, let alone rewrite its config."""
        called = []
        old_hot, postflash.hot = postflash.hot, lambda c, secs=120: called.append(c) or ""
        try:
            r = mkrun(self.tmp)
            self.assertIsNone(r.st_restore())
        finally:
            postflash.hot = old_hot
        self.assertEqual(called, [])

    # ---- the bridge goes when the run does (2026-12-18: a leftover held COM13 and stopped answering)

    def _fake_bridge(self):
        class P:
            terminated = False
            def poll(self):
                return None if not self.terminated else 0
            def terminate(self):
                self.terminated = True
            def wait(self, t=None):
                return 0
            def kill(self):
                self.terminated = True
        return P()

    def test_stop_bridge_kills_this_runs_bridge_by_its_tag_and_checks_it_is_gone(self):
        scripts = []
        old = postflash.ps
        postflash.ps = lambda script, secs=120: scripts.append(script) or "KILLED 4242\nLEFT 0\n"
        try:
            r = mkrun(self.tmp)
            r.bridge, r.bridge_tag = self._fake_bridge(), "pf-77-20261221120000"
            got = r.stop_bridge()
            again = r.stop_bridge()                       # once only: the tag is spent
        finally:
            postflash.ps = old
        self.assertTrue(r.bridge.terminated)
        self.assertEqual(len(scripts), 1)
        self.assertIn("*catbridge.py*pf-77-20261221120000*", scripts[0])
        # the powershell running the query has the tag in its own command line: python processes only
        self.assertIn("$_.Name -like 'python*'", scripts[0])
        self.assertEqual(got, {"tag": "pf-77-20261221120000", "killed": ["4242"], "left": 0})
        self.assertEqual(again, {})

    def test_stop_bridge_touches_nothing_when_this_run_started_no_bridge(self):
        """Somebody else's bridge is not ours to kill: no tag, no call to the bench laptop at all."""
        called = []
        old = postflash.ps
        postflash.ps = lambda script, secs=120: called.append(script) or ""
        try:
            self.assertEqual(mkrun(self.tmp).stop_bridge(), {})
        finally:
            postflash.ps = old
        self.assertEqual(called, [])

    def test_stop_bridge_reports_a_bridge_it_could_not_confirm_gone(self):
        old = postflash.ps
        postflash.ps = lambda script, secs=120: "TIMEOUT"
        try:
            r = mkrun(self.tmp)
            r.bridge_tag = "pf-1-x"
            self.assertIsNone(r.stop_bridge()["left"])
        finally:
            postflash.ps = old

    def test_the_bridge_stage_tags_its_bridge_and_kills_only_python_strays(self):
        scripts, launched = [], []

        class Popen:
            def __init__(self, cmd, **kw):
                launched.append(cmd)
            def poll(self):
                return None

        class Sock:
            def close(self):
                pass

        old = (postflash.device_tree, postflash.ps, postflash.sh, postflash.subprocess.Popen,
               postflash.socket.create_connection, postflash.time.sleep)
        postflash.device_tree = lambda com: (True, [], ["TH-D74 (COM13)"])
        postflash.ps = lambda script, secs=120: scripts.append(script) or ""
        postflash.sh = lambda cmd, secs=120: ""
        postflash.subprocess.Popen = Popen
        postflash.socket.create_connection = lambda addr, t=None: Sock()
        postflash.time.sleep = lambda s: None
        try:
            r = mkrun(self.tmp)
            self.assertTrue(r.st_bridge())
        finally:
            (postflash.device_tree, postflash.ps, postflash.sh, postflash.subprocess.Popen,
             postflash.socket.create_connection, postflash.time.sleep) = old
        self.assertTrue(r.bridge_tag.startswith("pf-"))
        self.assertTrue(launched[0][-1].endswith("catbridge.py COM13 5590 " + r.bridge_tag))
        self.assertIn("$_.Name -like 'python*'", scripts[0])

    def test_main_stops_its_bridge_and_restores_a_hotspot_it_touched_without_being_asked(self):
        """`--stages rx` (no restore) used to leave the hotspot armed for one mode with every parrot stopped, and
        the bridge on COM13. The finally now does both: restore the hotspot from the run's snapshot, then stop the
        bridge this run started."""
        seen, stopped = [], []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "echo SNAPPED" in cmd:
                return "SNAPPED\nPARROT ysfparrot.service\n"
            if "cp /etc/mmdvmhost.postflash." in cmd:
                return "PSTATE ysfparrot.service active\nRXOffset=-1050\nTXOffset=-700\nactive\n"
            return ""

        def fake_rx(run):
            run.snap_hotspot()
            raise OSError("the link dropped")

        old = (postflash.hot, postflash.Run.st_rx, postflash.Run.stop_bridge)
        postflash.hot = fake_hot
        postflash.Run.st_rx = fake_rx
        postflash.Run.stop_bridge = lambda run: stopped.append(1) or {}
        argv = sys.argv
        sys.argv = ["postflash.py", "--stages", "rx", "--port", "nowhere:1", "--out", self.tmp]
        try:
            postflash.main()
        finally:
            sys.argv = argv
            postflash.hot, postflash.Run.st_rx, postflash.Run.stop_bridge = old
        rep = json.load(open(os.path.join(self.tmp, "report.json")))
        by = {x["stage"]: x for x in rep["rows"]}
        self.assertFalse(by["rx"]["ok"])
        self.assertTrue(by["restore"]["ok"], by["restore"])
        self.assertIn("parrots restarted: ysfparrot.service", by["restore"]["note"])
        self.assertTrue(any("for u in ysfparrot.service; do sudo systemctl start" in c for c in seen))
        self.assertEqual(stopped, [1])

    def test_an_asked_for_restore_is_not_run_twice(self):
        restores = []

        def fake_hot(cmd, secs=120):
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            if "cp /etc/mmdvmhost.postflash." in cmd:
                restores.append(cmd)
            return "RXOffset=-1050\nTXOffset=-700\nactive\n"

        old = (postflash.hot, postflash.Run.st_rx)
        postflash.hot = fake_hot
        postflash.Run.st_rx = lambda run: run.snap_hotspot() and run.add("rx", True, [], "")
        argv = sys.argv
        sys.argv = ["postflash.py", "--stages", "rx", "restore", "--port", "nowhere:1", "--out", self.tmp]
        try:
            postflash.main()
        finally:
            sys.argv = argv
            postflash.hot, postflash.Run.st_rx = old
        self.assertEqual(len(restores), 1)

    def test_restore_puts_the_hotspot_back_even_when_the_radio_link_is_dead(self):
        class Dead(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                raise BrokenPipeError(32, "pipe command exited")

        def fake_hot(cmd, secs=120):
            return "SNAPPED\n" if "echo SNAPPED" in cmd else "RXOffset=-1050\nTXOffset=-700\nactive\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            r = mkrun(self.tmp, radio=Dead())
            r.radio_freq = "0446000000"
            r.snap_hotspot()
            self.assertTrue(r.st_restore())
        finally:
            postflash.hot = old_hot
        self.assertIn("NOT put back", r.rows[-1]["note"])

    # ---- the YSF seed beside DGIdGateway

    def test_the_ysf_seed_is_this_trees_seeder_and_binds_beside_dgidgateway(self):
        import base64
        import re
        cmd = postflash.seed_cmd("ysf")
        b64 = re.search(r'echo (\S+) \| base64 -d', cmd).group(1)
        src = open(os.path.join(ROOT, "tools", "ysf_send.py"), "rb").read()
        self.assertEqual(base64.b64decode(b64), src)
        self.assertIn(b"SO_REUSEADDR", src)
        self.assertTrue(cmd.endswith(" probe8s.ysf N0CALL ALL 1 0"))
        for m in ("dmr", "p25", "nxdn", "m17"):
            self.assertEqual(postflash.seed_cmd(m), postflash.SEED[m])

    def test_rx_and_tx_send_the_inline_seed(self):
        seen = []

        def fake_hot(cmd, secs=120):
            seen.append(cmd)
            if "TXFrequency" in cmd:
                return "TXFrequency=446550000\n"
            if "echo SNAPPED" in cmd:
                return "SNAPPED\n"
            return "ARMED\n" if "armmode.py" in cmd else "sent\n"

        old_hot, postflash.hot = postflash.hot, fake_hot
        try:
            mkrun(self.tmp, modes=["ysf"]).st_rx()
        finally:
            postflash.hot = old_hot
        seeds = [c for c in seen if "N0CALL ALL 1 0" in c]
        self.assertEqual(len(seeds), 1)
        self.assertIn("base64 -d", seeds[0])
        self.assertNotIn("python3 ysf_send.py", seeds[0])

    def test_the_stage_order_is_the_documented_one(self):
        self.assertEqual(postflash.STAGES[:3], ("wait", "bridge", "hello"))
        self.assertEqual(postflash.STAGES[-1], "restore")


if __name__ == "__main__":
    unittest.main()
