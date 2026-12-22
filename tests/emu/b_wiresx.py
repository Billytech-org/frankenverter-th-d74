#!/usr/bin/env python3
"""b_wiresx.py - WIRES-X v1 on the emulated radio (docs/WIRESX.md "Built", TODO "APPROVED" 3).

    W1  the [Wires-X] rows are in F + [*MHz]: FK N counts them, the list draws them (screenshots, Menu 906 Black
        AND White - the owner's radio is White)
    W1n the rows say their network (owner 2026-12-20): "[YSF by DG-ID]" over the YSF rows, "YSF0 Wires-X room",
        "[BM ...]" headings over "BM <tg> <name>" rows (screenshots, Black AND White)
    W2  choosing "WX>02034 XX-Alabama" (FK N, the same fv_pick_set the keypad's ENT runs) puts band A on YSF DG-ID 0,
        arms the command (the TX block at 0xC016E200 is whole: magic, even seq, 7 frames) and says so
    W3  a PTT TAP sends the command and nothing else: the capture, demodulated (ysf_demod.py) and decoded by the
        host WIRES-X receiver (build/emu/wx_frames, franken/dv_wiresx.h), is three Data FR headers, FN 0 with
        CSD1 "**********N0CALL", FN 1 with the exact CONNECT bytes (model 0x20, room 02034), the terminator, every
        frame on DG-ID 0; the DSP acked it and the ARM disarmed (one press, one command)
    W4  the REAL reply YSFGateway sent on the air on 2026-12-20 (tests/data/wx_reply_conn_alabama_ysfgw.bin, through
        build/fv_host wx FILE: a TXDelay preamble and the six frames) played 1.0 s after W3's key-up went back to
        receive - the timing on the air - reaches the ARM through the DSP's ring and is shown: the pop-up
        "WX 02034 XX-ALABAMA" and the status row "Status: XX-ALABAMA" (Black, White)
    W5  the next YSF key-up is ordinary voice: V/D 2 frames on DG-ID 0, no Data FR, nothing sent twice
    W8  the 2026-12-20 failure: PTT HELD through the answer. The answer is on the air ~2.0 s after the key-up; the
        radio must have gone back to receive by itself once the burst was out (fv_wx.c: Kenwood's RX handler with
        the PTT still down), decode the real reply, and not key again when the PTT is finally let go. On the WX
        image (no fix) the same row gives 0 ring slots and "no answer"
    W6  the DG-ID hang guard: after a YSF over on DG-ID 2, choosing a WIRES-X row arms nothing and says "WX wait 4m"
    W7  the DSP's work stack after all of it (fv_wstack margin)

usage: python3 tests/emu/b_wiresx.py [--image cwrx|bcat] [--tap 0.8] [--suffix S]

No card rows: on 2026-12-19 every Menu 800 save in this emulator reset it whenever its USB was on (stock too).
Screenshots: TH-D74 journey images wiresx_* (bemu), and 2x copies in docs/journey/img/wiresx_*_x2.png.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import bemu  # noqa: E402
from bemu import Radio, FV, arm_sym, mic48  # noqa: E402
from b_cat import to_dv, Cat  # noqa: E402
from b_cid3a import set_bg  # noqa: E402
import b_dest  # noqa: E402

CAT_PORT = 5586                        # its own: not 1234 (IC-705), nor 5578-5584 (other gates)
PICK, SCREEN, MODES = b_dest.PICK, b_dest.SCREEN, b_dest.MODES
WXTX, WXRX = 0xC016E200, 0xC016E600    # src/fv_wx.h FVW_TX_ADDR / FVW_RX_ADDR
E_DGID = 21
CROPS = os.path.join(FV, "docs", "journey", "img")
WX_CMD_CONN = 5                        # franken/dv_wiresx.h
ROOM = 2034                            # the room of the real reply (tests/data/WIRESX_FIXTURES.md)
REPLY = os.path.join(FV, "tests", "data", "wx_reply_conn_alabama_ysfgw.bin")
fails = []
A = None


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)
    return bool(c)


def say(s):
    print(s, flush=True)


def wxs(r):
    """struct fv_wxs (arm/patch/fv_wx.c): ten u32, eight u8, the status text, the unkey count."""
    b = r.xp(arm_sym("fv_wxs"), 72)
    v = struct.unpack_from("<10I8B", b, 0)
    k = ("t", "armed_t", "sent_t", "guard_t", "txseq", "rd", "room", "replies", "cmds", "sent",
         "state", "cmd", "seq", "rd_ok", "guard", "guard_tx", "answered", "rel")
    d = dict(zip(k, v))
    d["status"] = b[48:68].split(b"\0")[0].decode("ascii", "replace")
    d["unkeys"] = struct.unpack_from("<I", b, 68)[0]
    return d


def dsp(r):
    """The fv_stat words these rows time and judge by: converter blocks (2000 a second of radio time), the last
    type-2 command (0x401 keyed, 0x2200 released, 0x101 back in receive), type-2 commands, tx_state."""
    s = r.fv_stat(50)
    return {"conv": s[45], "tx_last": s[40], "tx_cmds": s[39], "tx_state": s[48]}


def ring_wr(r):
    return struct.unpack("<I", r.xp(WXRX + 4, 4))[0]


def txblock(r):
    b = r.xp(WXTX, 16)
    magic, seq, n, chk = struct.unpack("<4I", b)
    return {"magic": magic, "seq": seq, "n": n}


def fk_n(row):
    c = Cat(CAT_PORT)
    try:
        rep = c.ask("FK N%02X" % row)
    finally:
        c.s.close()
    return rep


def shot2x(r, name):
    from PIL import Image
    png = r.shot(name + A.suffix)
    px = bemu.shot_rgb(png, 200, 8)                          # the title bar's background, right of "FRANK MODE"
    white = sum(px) > 3 * 160
    check(white == ("white" in name), "%s: the screen is on %s (title background %r)"
          % (name, "White" if white else "Black", px))
    out = os.path.join(CROPS, name + A.suffix + "_x2.png")
    if os.path.exists(out):
        raise SystemExit(f"b_wiresx: {out} exists; not overwriting (use --suffix)")
    im = Image.open(png).convert("RGB")
    im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(out)
    say(f"SHOT {png} | {out}")
    return out


def open_at(r, row):
    st = b_dest.open_list(r)
    total = r.xp(arm_sym("fv_kinds_extra") + 2, 1)[0] + 1
    for _ in range((row - st[1]) % total):
        r.keys("DOWN")
        time.sleep(0.15)
    time.sleep(0.6)
    r.settle()
    return r.xp(PICK, 3)


def wstack(r):
    """fv_wstack's high-water mark: (used, size, margin). The base comes from the map of the module IN the image
    (build/hook-cw for cwrx, build/hook for bcat), which this gate's image was just built from; bemu's
    dsp_stack_base() pattern search is not used because its signature (an exact painted run in fv_stack) did not
    hold on one boot of 2026-12-19 (2,024 painted bytes where it wants 2,304), and this needs only fv_wstack."""
    mp = os.path.join(FV, "build", "hook-cw" if A.image == "cwrx" else "hook", "fv_hook.map")
    base = bemu.map_addr("fv_wstack", mp)
    size = r.dsp_stack_sizes()["wstack"]
    b = r.mem(base, size, "wstack.bin")
    n = 0
    while n + 4 <= len(b) and b[n:n + 4] == bemu.FV_PAINT:
        n += 4
    return size - n, size, n


def wx_row(kind, room=0):
    """The list row of a WIRES-X row (mode 7 in the generated table), no favourites written."""
    h = open(os.path.join(FV, "arm", "patch", "fv_dest_data.h")).read()
    rows = re.findall(r'\{ (\d), +(\d+), +(\d+), "([^"]*)" \}', h)
    for i, (m, t, v, _l) in enumerate(rows):
        if int(m) == 7 and int(t) == kind and int(v) == room:
            return MODES + i
    raise SystemExit("b_wiresx: no WIRES-X row %d/%d in fv_dest_data.h" % (kind, room))


def capture(r, tag, seconds, mic=None):
    raw = os.path.join(r.d, tag + ".raw")
    r.audio_out(raw)
    if mic:
        r.audio_in(mic)
    r.ptt(True)
    time.sleep(seconds)
    r.ptt(False)
    time.sleep(6)
    return raw


def wx_decode(raw):
    bits = raw[:-4] + ".bits"
    subprocess.run([sys.executable, os.path.join(FV, "tests", "emu", "ysf_demod.py"), raw, bits],
                   capture_output=True, text=True)
    if not (os.path.exists(bits) and os.path.getsize(bits)):
        return ""
    wx = subprocess.run([os.path.join(FV, "build", "emu", "wx_frames"), bits], capture_output=True, text=True,
                        errors="replace").stdout
    ysf = subprocess.run([os.path.join(FV, "build", "emu", "ysf_frames"), bits], capture_output=True, text=True,
                         errors="replace").stdout
    return wx, ysf


def wait_for(fn, limit=20):
    t0 = time.time()
    while time.time() - t0 < limit:
        if fn():
            return True
        time.sleep(0.5)
    return False


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx", choices=("cwrx", "bcat"))
    ap.add_argument("--tap", type=float, default=2.0,
                    help="seconds of PTT for the command, WALL clock. The emulator runs slower than real time: on "
                         "2026-12-19 a 0.8 s wall press was about 0.34 s of radio time (the carrier dropped 0.99 s "
                         "after the key-up, the end of the 0.65 s release hold), short of the 0.42 s the burst "
                         "needs (tests/wxeng_test.c section 3). 2 s wall is comfortably more than that.")
    ap.add_argument("--suffix", default="")
    A = ap.parse_args()
    for t in ("wx_frames", "ysf_frames"):
        if not os.path.exists(os.path.join(FV, "build", "emu", t)):
            raise SystemExit("b_wiresx: make build/emu/%s first" % t)
    air = {}
    for k, lead in (("real_l1000", 1000), ("real_l0", 0)):   # the hotspot's air of the real reply, 1.0 s / no lead
        air[k] = os.path.join(FV, "build", "st", "WX_%s.pcm" % k)
        subprocess.run([os.path.join(FV, "build", "fv_host"), "wx", REPLY, air[k], str(lead), "1"], check=True,
                       stdout=subprocess.DEVNULL)
    img = os.path.join(FV, "build", "emu", "flash.%s.bin" % A.image)
    n_dest = b_dest.dest_n()
    r = Radio(os.path.join(FV, "build", "emu", "wiresx" + A.suffix), img, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        check(to_dv(r, "W0"), "W0 band A is in DV")
        r.settle()
        say("INFO fv_wstack after boot: %r" % (wstack(r),))
        # the emulator's flash starts on Menu 906 = Black (b_cid3a.py leaves it so); set_bg only steps the value

        # ---- W1. the rows
        rep = fk_n(0xFF)
        say("INFO FK N FF -> %r" % rep)
        st_row, conn_row = wx_row(0), wx_row(2, ROOM)
        head = st_row - 1
        st = open_at(r, conn_row + 3)
        check(st[1] == conn_row + 3, "W1 the list walks to the last Wires-X row (cursor %d, top %d)" % (st[1], st[2]))
        black_rows = shot2x(r, "wiresx_black_rows")
        b_dest.to_main(r)
        set_bg(r, True)
        open_at(r, conn_row + 3)
        white_rows = shot2x(r, "wiresx_white_rows")
        b_dest.to_main(r)
        say("INFO heading row %d, status row %d, Parrot row %d, %d table rows" % (head, st_row, conn_row, n_dest))

        # ---- W1n. the rows say their network
        rows_t = b_dest.dest_rows()
        heads = [l for m, v, l in rows_t if m == 0]
        check(heads[:2] == ["[YSF by DG-ID]", "[Wires-X]"] and all(h.startswith("[BM ") for h in heads[2:]),
              "W1n headings: %s" % heads)
        check(rows_t[1] == (4, 0, "Wires-X room"), "W1n DG-ID 0 is the Wires-X room: %r" % (rows_t[1],))
        ysf9, bm = b_dest.row_of(4, 9), b_dest.row_of(1, 31015)
        net = []
        for white in (False, True):
            set_bg(r, white)
            open_at(r, ysf9)
            net.append(shot2x(r, "wiresx_%s_ysfrows" % ("white" if white else "black")))
            b_dest.to_main(r)
            open_at(r, bm)
            net.append(shot2x(r, "wiresx_%s_bmrows" % ("white" if white else "black")))
            b_dest.to_main(r)
        # set_bg steps the value: W1 left it on White, the loop went Black then White, so W2 on is White as before

        # ---- W2. arm CONNECT 00001
        pops = r.astat()["popups"]
        rep = fk_n(conn_row)
        say("INFO FK N %02X -> %r" % (conn_row, rep))
        shown = r.fv_shown_wait("WX armed: press PTT", 20)
        w = wxs(r)
        v1, e = r.settings()
        blk = txblock(r)
        check(w["state"] == 1 and w["cmd"] == WX_CMD_CONN and w["room"] == ROOM,
              "W2 armed: state %d cmd %d room %d" % (w["state"], w["cmd"], w["room"]))
        check(blk["magic"] == 0x31585746 and blk["seq"] % 2 == 0 and blk["seq"] == w["txseq"] and blk["n"] == 7,
              "W2 the TX block is whole: %r" % blk)
        check(e[E_DGID] == 0 and "YSF0" in "".join(b_dest.route(r)),
              "W2 band A is on YSF DG-ID 0: ext DG-ID %d, route %r" % (e[E_DGID], b_dest.route(r)))
        check(shown == "WX armed: press PTT" and r.astat()["popups"] > pops, "W2 the pop-up says '%s'" % shown)
        r.shot("wiresx_armed" + A.suffix)

        # ---- W3. PTT tap: the burst and nothing else - and, as on the air, the node's answer 1.0 s after the
        #      radio is back in receive (W4)
        raw = os.path.join(r.d, "wiresx_conn" + A.suffix + ".raw")
        r.audio_out(raw)
        r.ptt(True)
        time.sleep(A.tap)
        r.ptt(False)
        t0, back = time.time(), None
        while time.time() - t0 < 30:
            d = dsp(r)
            if d["tx_last"] == 0x101 and d["tx_state"] == 0:
                back = d
                break
            time.sleep(0.2)
        r.audio_out(os.path.join(r.d, "after_w3.raw"))     # the W3 capture ends here: the receive is not in it
        pops, wr0 = r.astat()["popups"], ring_wr(r)
        r.squelch(True)
        r.audio_in(air["real_l1000"])                      # 1.0 s of carrier, the TXDelay preamble, the six frames
        say("INFO W3 back in receive (%r); the real reply starts 1.0 s of radio time later" % (back,))
        time.sleep(6)
        wx, ysf = wx_decode(raw)
        say("---- wx_frames:\n" + wx.strip() + "\n----")
        msg = re.search(r"^MSG ((?:[0-9A-F]{2} ?)+)$", wx, re.M)
        cmd = re.search(r"^CMD (\d+) ROOM (\d+) MODEL ([0-9A-F]{2}) SEQ (\d+) DGID (\d+)", wx, re.M)
        seq = (w["seq"] - 1) & 0xFF                        # fv_wxs.seq is the NEXT number; this one used the last
        want = [seq, 0x5D, 0x23, 0x5F, 0x20] + list(b"%05d" % ROOM) + [0x20] * 5 + [0x03]
        want.append(sum(want) & 0xFF)
        got = [int(x, 16) for x in msg.group(1).split()] if msg else []
        check(got == want, "W3 the exact CONNECT bytes: %s (want %s)" % (" ".join("%02X" % x for x in got),
                                                                         " ".join("%02X" % x for x in want)))
        check(bool(cmd) and cmd.group(1) == str(WX_CMD_CONN) and cmd.group(2) == str(ROOM) and cmd.group(3) == "20"
              and cmd.group(5) == "0", "W3 parsed: CONNECT room %d, model 0x20, DG-ID 0 (%s)"
              % (ROOM, cmd.group(0) if cmd else None))
        frs = re.findall(r"^F \d+ FI (\d) FN (\d)/(\d) BN \d/\d DT 1 DGID (\d+) ok (\d\d)", wx, re.M)
        kinds = [(int(a), int(b)) for a, b, _c, _d, _e in frs]
        check(kinds.count((0, 0)) == 3 and (1, 0) in kinds and (1, 1) in kinds and kinds.count((2, 0)) >= 1
              and all(d == "0" for *_x, d, _o in frs) and all(o == "11" for *_x, o in frs),
              "W3 three headers, FN 0, FN 1, the terminator (sent twice), all DG-ID 0, every CRC good: %s" % kinds)
        check("CSD1 '**********N0CALL    '" in wx, "W3 FN 0 CSD1 is ten '*' and N0CALL (Menu 610)")
        tot = re.search(r"TOTAL fr (\d+) voice (\d+)", wx)
        check(bool(tot) and tot.group(2) == "0", "W3 no voice frame in the burst (%s)" % (tot.group(0) if tot else None))
        w = wxs(r)
        ack = struct.unpack("<I", r.xp(WXRX + 8, 4))[0]
        # state 2 (sent, waiting) or already 0 again: the answer of W4 may already be in
        check(w["state"] in (0, 2) and w["sent"] == 1 and ack == w["txseq"] and txblock(r)["n"] == 0,
              "W3 the DSP acked seq %d, the ARM disarmed (state %d, sent %d, block n %d, row '%s')"
              % (ack, w["state"], w["sent"], txblock(r)["n"], w["status"]))
        tx_state = r.u32s(0xC209FD80 + 4 * 48, 1)[0]
        check(tx_state == 0, "W3 the transmitter is idle again (tx_state %d)" % tx_state)

        # ---- W4. the real reply, 1.0 s after the turnaround. In this emulator the ARM's 5 ms tick runs ~2.5x faster
        #      than the simulated DSP (a 1.05 s burst took ~4 s of ticks), so the ARM's 8 s answer window can close
        #      before the reply - played in DSP time - has finished, and "no answer" may come first. The radio runs
        #      both in real time. What is judged is the reply itself: in the ring, parsed, on the row.
        check(back is not None, "W4 the W3 key-up went back to receive (tx_last 0x101, tx_state 0): %r" % (back,))
        ok = wait_for(lambda: wxs(r)["replies"] >= 1, 90)
        r.squelch(False)
        w = wxs(r)
        shown = r.fv_shown_wait("WX 02034 XX-ALABAMA", 20)
        check(ok and w["status"] == "XX-ALABAMA" and w["state"] == 0 and ring_wr(r) - wr0 == 6,
              "W4 the real reply reached the ARM: replies %d, status '%s', state %d, ring slots %d"
              % (w["replies"], w["status"], w["state"], ring_wr(r) - wr0))
        check(shown == "WX 02034 XX-ALABAMA" and r.astat()["popups"] > pops, "W4 the pop-up says '%s'" % shown)
        r.shot("wiresx_reply_popup" + A.suffix)
        open_at(r, st_row)
        white_status = shot2x(r, "wiresx_white_status")
        b_dest.to_main(r)
        set_bg(r, False)
        open_at(r, st_row)
        black_status = shot2x(r, "wiresx_black_status")
        b_dest.to_main(r)

        # ---- W5. voice after a command
        raw = capture(r, "wiresx_voice_after" + A.suffix, 6.0, mic=mic48())
        wx, ysf = wx_decode(raw)
        vd2 = len(re.findall(r"FICH ok .*FI COMM .*DT VD2 .*DGID 0 ", ysf))
        tot = re.search(r"TOTAL fr (\d+) voice (\d+)", wx)
        check(vd2 >= 3 and bool(tot) and tot.group(1) == "0",
              "W5 the next key-up is voice: %d V/D 2 frames on DG-ID 0, %s" % (vd2, tot.group(0) if tot else None))
        check(wxs(r)["sent"] == 1, "W5 nothing was sent twice (sent %d)" % wxs(r)["sent"])

        # ---- W8. PTT held through the answer (2026-12-20): back to receive by itself, the reply shown
        w0, wr0 = wxs(r), ring_wr(r)
        fk_n(conn_row)
        shown = r.fv_shown_wait("WX armed: press PTT", 20)
        check(wxs(r)["state"] == 1, "W8 armed again: '%s'" % shown)
        say("INFO W8 armed: wxs %r, ack %d, block %r, dsp %r"
            % (wxs(r), struct.unpack("<I", r.xp(WXRX + 8, 4))[0], txblock(r), dsp(r)))
        c0 = dsp(r)["conv"]
        r.ptt(True)
        seen, played, released, rx_at, keyed, t0 = [], None, None, None, False, time.time()
        while time.time() - t0 < 60:
            d = dsp(r)
            e = (d["conv"] - c0) / 2000.0                  # seconds of radio time since the PTT went down
            seen.append((round(e, 2), hex(d["tx_last"]), d["tx_state"]))
            if d["tx_last"] & 0xFF00 == 0x400:
                keyed = True
            if rx_at is None and keyed and d["tx_last"] == 0x101:
                rx_at = (e, d["tx_cmds"])
            if played is None and e >= 1.9:                # ~2.0 s after the key-up: where the answer is on the air
                r.squelch(True)
                r.audio_in(air["real_l0"])
                played = e
            if e >= 3.6:
                break
            time.sleep(0.2)
        r.ptt(False)
        released = dsp(r)["tx_cmds"]
        ok = wait_for(lambda: wxs(r)["replies"] > w0["replies"], 90)
        time.sleep(3)
        r.squelch(False)
        w, after = wxs(r), dsp(r)
        say("INFO W8 after: wxs %r, ack %d, block %r, dsp %r"
            % (w, struct.unpack("<I", r.xp(WXRX + 8, 4))[0], txblock(r), after))
        say("INFO W8 timeline (radio s, tx_last, tx_state): %s"
            % [x for i, x in enumerate(seen) if i == 0 or x[1:] != seen[i - 1][1:]])
        check(rx_at is not None and played is not None and rx_at[0] < played and w["unkeys"] == w0["unkeys"] + 1,
              "W8 the radio went back to receive by itself at %.2f s, PTT still held (answer at %.2f s; unkeys %d)"
              % (rx_at[0] if rx_at else -1, played or -1, w["unkeys"]))
        check(ok and w["status"] == "XX-ALABAMA" and ring_wr(r) - wr0 == 6 and w["sent"] == w0["sent"] + 1,
              "W8 the real reply decoded with the PTT held: replies %d -> %d, ring slots %d, status '%s'"
              % (w0["replies"], w["replies"], ring_wr(r) - wr0, w["status"]))
        check(after["tx_cmds"] == released and after["tx_last"] == 0x101,
              "W8 letting go of the PTT keys nothing (type-2 commands %d -> %d, last %#x)"
              % (released, after["tx_cmds"], after["tx_last"]))

        # ---- W6. the DG-ID guard
        ysf2 = b_dest.row_of(4, 2)
        fk_n(ysf2)
        time.sleep(2)
        b_dest.to_main(r)
        capture(r, "wiresx_ysf2_over" + A.suffix, 2.0, mic=mic48())
        cmds = wxs(r)["cmds"]
        fk_n(conn_row)
        shown = r.fv_shown_wait("WX wait 4m (DG-ID)", 20)
        w = wxs(r)
        check(shown == "WX wait 4m (DG-ID)" and w["cmds"] == cmds and w["state"] != 1 and w["guard"] == 1,
              "W6 after a YSF over on DG-ID 2 a WIRES-X row arms nothing: '%s' (cmds %d -> %d, state %d)"
              % (shown, cmds, w["cmds"], w["state"]))
        set_bg(r, True)
        open_at(r, st_row)
        guard_shot = shot2x(r, "wiresx_white_guard")
        b_dest.to_main(r)
        set_bg(r, False)                                    # leave the flash on Black, as found

        # ---- W7. the DSP's work stack
        used, size, margin = wstack(r)
        say("INFO fv_wstack used %d of %d, margin %d" % (used, size, margin))
        check(margin >= 1024, "W7 fv_wstack keeps 1 KB or more after the Data FR receive (margin %d)" % margin)
        say("CROPS %s %s %s %s %s %s" % (black_rows, white_rows, white_status, black_status, guard_shot, " ".join(net)))
    finally:
        r.stop()
    print("\n%d failed" % len(fails), flush=True)
    for f in fails:
        print("  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
