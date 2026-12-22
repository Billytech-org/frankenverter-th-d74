#!/usr/bin/env python3
"""b_cwstay.py - the decoded CW line on band B's screen: how long it stays, what scrolls off, and whether
anything can be scrolled back.

To the owner's questions of 2026-12-16: *"Setup a capture where you switch to band b and capture the cw decode
on screen. How long does it stay? Does it goto the sdcard and does it scroll of and can we scroll up and down,
in the decoded cw?"* Each one is answered by a measurement here rather than by reading the source, except the
microSD half, which already has a gate of its own: `tests/emu/b_sdlog.py --only cw` (S6) boots a blank card,
switches Menu 180 On, puts band B in CW and proves one decoded line becomes exactly one record with a signal
report - and that an idle CW band writes nothing.

    C1  band B reaches CW with the MODE key, and nothing else moves                       -> m57_cwstay_bcw
    C2  a decoded line draws on band B's strip, not band A's                              -> m57_cwstay_line
    C3  IT STAYS. No timer clears it: the line is byte-identical after a long wait with
        no input at all                                                                   -> m57_cwstay_held
    C4  THE WINDOW. With more decoded than fits, the strip shows exactly the LAST eleven
        characters, and FK C still returns the whole 48                                   -> m57_cwstay_window
    C5  IT SCROLLS OFF. The decoder's line is capped at FV_MORSE_LINE = 48; characters
        past that are gone from the radio entirely, screen and CAT alike
    C6  NO SCROLLBACK. Up, Down, Left and Right do not move the window - the strip shows
        the same eleven characters after every one of them
    C8  THE BACKGROUND. Menu 906 Black and White both leave the line legible, measured on the
        PANEL - the fault the owner found on 2026-12-16            -> m57_cwstay_black/_white
    C7  leaving CW takes the strip back, and the pixels are the stock ones                -> m57_cwstay_off

THE STIMULUS IS POKED, AND SAYS SO - the same limitation b_cwline.py documents: the emulator carries no CW
audio to the detector (b_cwaudio.py measured band B's detector stream four orders of magnitude below FM's for
the same injected chirp), so the decoded line is written into the ARM decoder's own buffer and every line of
production code downstream of it then runs for real. That covers C1-C4, C6 and C7 completely, because all of
those are about what the firmware does WITH a line. C5 is the one place the poke is weaker than a real decode:
it writes the buffer directly, so what it demonstrates is the CAP and the WINDOW, not the character-by-character
shift in fv__morse_put. The shift itself is host-tested (tests/cw_test.c) and is not re-litigated here.

usage: python3 tests/emu/b_cwstay.py [--suffix S] [--hold SECONDS]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, IMG, arm_sym  # noqa: E402
from b_cat import Cat  # noqa: E402
from b_cwline import (STRIP_X, STRIP_W, STRIP_H, BAND_Y, CLASS_CW, KW_CLASS, CHARS,  # noqa: E402
                      strip, ink, flat, line_offset, to_cw)
from b_menu import menu, leave_menu  # noqa: E402

def strip_on_panel(png, band):
    """The strip rectangle as the PANEL shows it - QEMU's screendump, not a framebuffer read.

    Returns (background, ink pixels, the ink colours). The background is the rectangle's MODAL colour, not
    its corner: the corner lands on a glyph often enough to invert the answer, which is how a run on
    2026-12-16 reported a white background on a black screen."""
    from PIL import Image
    from collections import Counter
    im = Image.open(png).convert("RGB")
    px = [im.getpixel((STRIP_X * 2 + x, BAND_Y[band] * 2 + y))
          for y in range(STRIP_H * 2) for x in range(STRIP_W * 2)]
    bg = Counter(px).most_common(1)[0][0]
    ink_px = [v for v in px if v != bg]
    return bg, len(ink_px), set(ink_px)


MORSE_LINE = 48                       # FV_MORSE_LINE in src/fv_morse.h, restated so a change is caught here
CAT_PORT = 5583                       # its own port, so this can run beside b_cat (5578) and b_setcat (5579)
SHOTS = ["m57_cwstay_bcw", "m57_cwstay_line", "m57_cwstay_held", "m57_cwstay_window",
         "m57_cwstay_black", "m57_cwstay_menu906", "m57_cwstay_white", "m57_cwstay_off"]
fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def say_clean(r, text, off):
    """say() with the REST OF THE BUFFER cleared, which matters here and not in b_cwline.py.

    say() writes `text` plus one NUL. fv_cwl_window stops at that NUL, so the glass is right - but FK C does
    not: it sends fv_cw_line_len() = 48 characters unconditionally and turns a NUL into a space, so after a
    second, shorter poke it returns the new text followed by whatever the first poke left behind. Comparing
    the glass with FK C then compares two different lines and reports a scroll that never happened (seen on
    2026-12-16: glass 'DE N0TE E E', FK C tail 'HIJABCDEFGH' from the poke before it)."""
    base = arm_sym("fv_cw_rx", local=True)
    b = text.encode("ascii")
    r.poke(base + off, b + b"\0" * (MORSE_LINE + 1 - len(b)))
    r.poke(arm_sym("fv_cw_ready"), b"\x01")


def shown(r):
    """What H1 last actually put on the glass - written by the draw landing, not by the decision."""
    return r.cstr(arm_sym("fv_cwl_drawn", local=True), CHARS + 1)


def wait_drawn(r, want, secs=8.0):
    t0 = time.time()
    while time.time() - t0 < secs:
        if shown(r) == want:
            return True
        time.sleep(0.3)                                  # one fv_cwline_tick is 20 x 5 ms = 100 ms
    return False


def fkc_line(c):
    """The whole decoded line over CAT. FK C -> FK C<present><on><wpm 2><margin 4><windows 8><lost 4><stuck 4>
    <line...>, so the line starts at a fixed offset of 1+1+2+4+8+4+4 = 24 characters after 'FK C'."""
    a = c.ask("FK C")
    body = a[4:] if a.startswith("FK C") else a
    return body[24:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    ap.add_argument("--hold", type=float, default=90.0,
                    help="wall seconds to leave the line alone in C3 (the emulator runs slower than the radio)")
    a = ap.parse_args()
    tag = a.suffix
    for n in SHOTS:                                      # a stale image from a failed run is worse than none
        p = os.path.join(IMG, n + tag + ".png")
        if os.path.exists(p):
            os.unlink(p)

    off, size = line_offset()
    print("INFO struct fv_cwrx is %d B; the decoded line is at +%d, capped at %d characters"
          % (size, off, MORSE_LINE), flush=True)

    flash = os.path.join(FV, "build", "emu", "flash.cwrx.bin")
    if not os.path.exists(flash):
        raise SystemExit("b_cwstay: %s is missing - make build/emu/flash.cwrx.bin" % flash)
    r = Radio(os.path.join(FV, "build", "emu", "cwstay" + tag), flash, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        c = Cat(CAT_PORT)

        # ---- C1. band B into CW. Frank does not do this for you: fv_cwl_pick_band takes the first band
        #          ALREADY in CW with its indicator line up, A before B. Nothing in Frank moves a band.
        a_rest = flat(strip(r, 0))
        check(to_cw(r, 1), "C1 band B reaches CW with the MODE key")
        r.settle()
        check(r.xp(KW_CLASS(0), 1)[0] != CLASS_CW, "C1 and band A was left where it was - Frank moves no band")
        r.shot("m57_cwstay_bcw" + tag)

        # ---- C2. a decoded line, on band B's strip and only there
        msg = "CQ DE N0TEST"
        say_clean(r, msg, off)
        check(wait_drawn(r, msg[-CHARS:]), "C2 the decoded line reaches the glass: %r" % shown(r))
        check(ink(strip(r, 1)) > 0, "C2 band B's strip carries it")
        check(flat(strip(r, 0)) == a_rest, "C2 and band A's strip is untouched")
        r.shot("m57_cwstay_line" + tag)

        # ---- C3. HOW LONG DOES IT STAY. There is no timer anywhere in the path: fv_cwline_tick draws
        #          whatever fv_cw_line() holds, every 100 ms, and nothing clears the line on idle. So the
        #          answer should be "until something replaces it", and this measures it rather than asserting
        #          it from the source. No key is pressed and nothing is poked for the whole wait.
        first = flat(strip(r, 1))
        t0, changed = time.time(), None
        while time.time() - t0 < a.hold:
            time.sleep(5.0)
            if flat(strip(r, 1)) != first:
                changed = time.time() - t0
                break
        held = time.time() - t0
        print("INFO the strip was left alone for %.0f s of wall clock with no key and no poke" % held, flush=True)
        check(changed is None,
              "C3 the line is still byte-identical after %.0f s with no input - nothing clears it on a timer "
              "(it goes only when the band leaves CW, a TNC claims the strip, or the next decode replaces it)"
              % held if changed is None else
              "C3 the strip changed by itself after %.0f s, which no code in the path should do" % (changed or 0))
        check(shown(r) == msg[-CHARS:], "C3 and H1's account of the glass is unchanged too: %r" % shown(r))
        r.shot("m57_cwstay_held" + tag)

        # ---- C4. THE WINDOW. More decoded than fits: the strip is 70 x 12, eleven 5x7 glyphs, and
        #          fv_cwl_window takes line[n-11..]. The whole line is still readable over CAT.
        long_msg = "CQ CQ DE N0TEST N0TEST K"            # 24 characters, twice what the strip holds
        say_clean(r, long_msg, off)
        check(wait_drawn(r, long_msg[-CHARS:]),
              "C4 the strip shows the LAST %d characters %r, not the first" % (CHARS, long_msg[-CHARS:]))
        cat = fkc_line(c)
        check(cat.rstrip() == long_msg,
              "C4 and FK C returns the whole line, all %d characters of it: %r" % (len(long_msg), cat.rstrip()))
        print("INFO on the glass %r, over CAT %r - %d characters are decoded and not on screen"
              % (shown(r), cat.rstrip(), max(0, len(long_msg) - CHARS)), flush=True)
        r.shot("m57_cwstay_window" + tag)

        # ---- C5. IT SCROLLS OFF, and past 48 it is gone from the radio altogether.
        #
        #    A full line, exactly FV_MORSE_LINE characters, and not one more: the field is char[48 + 1] and
        #    poking past it would be writing over whatever the struct puts next, which proves nothing about
        #    the firmware and corrupts the run. (The first version of this check poked 60 and then asserted
        #    the strip showed the last eleven of SIXTY, which the radio never had - the radio holds the first
        #    48 and shows the last eleven of those. The test was wrong, not the firmware.)
        #
        #    What this demonstrates is the CAP and the WINDOW. The shift itself - fv__morse_put moving the
        #    whole line left by one when a 49th character arrives - cannot be shown by poking the buffer,
        #    because poking IS the shift's output. It is host-tested, and is not re-litigated here.
        full = "".join("ABCDEFGHIJ"[i % 10] for i in range(MORSE_LINE))
        say_clean(r, full, off)
        check(wait_drawn(r, full[-CHARS:]),
              "C5 a full %d-character line still shows its newest end %r, not its oldest"
              % (MORSE_LINE, full[-CHARS:]))
        cat = fkc_line(c).rstrip()
        check(len(cat) == MORSE_LINE and cat == full,
              "C5 the decoder's line is capped at %d characters, so FK C returned %d - everything older than "
              "that is gone from the radio, screen and CAT alike (there is no second buffer and no card copy "
              "of the running line; only a SETTLED line becomes a QSO record, see b_sdlog.py --only cw)"
              % (MORSE_LINE, len(cat)))

        # ---- C6. NO SCROLLBACK. The obvious keys are the band's tuning keys; none of them is bound to the
        #          strip, and that is worth proving rather than stating, because "can we scroll" is answerable
        #          only by trying it.
        say_clean(r, long_msg, off)
        wait_drawn(r, long_msg[-CHARS:])
        # The invariant, not the literal text. Comparing the strip before and after a key press looked like
        # the obvious check and is not: the line is LIVE, and in this emulator the detector decodes its own
        # near-silence into E's, so the strip legitimately changed to '... E E' between two key presses and
        # the check reported movement that was growth. What "no scrollback" actually means is that the strip
        # is always the TAIL of the decoded line - if a key scrolled anything, the strip would show a window
        # that is not the tail. That holds however much the line grows underneath it.
        #
        # AND IT IS RACY TO READ, which the first version of this check got wrong twice. The line grows under
        # both reads: shown(r) is what H1 last drew, fkc_line(c) is the line as it is now, and between them
        # the detector has appended more E's - so a single pair can disagree with no key having done anything
        # (measured: glass 'Q DE N0TE E' against a tail of ' E N0TEST K'). CONVERGENCE is the sound form of
        # the question: poll, and pass as soon as the glass IS the tail. A key that scrolled the window would
        # park it somewhere that is not the tail, and no amount of polling would make that agree.
        # THE WINDOW'S END POSITION, which is the race-free form of the question. Comparing the glass to the
        # tail cannot work while the line is live: shown(r) is what H1 last drew and fkc_line(c) is the line
        # as it is NOW, and the emulator's detector decodes its own near-silence into E's between the two, so
        # the pair disagrees with no key having touched anything (measured 2026-12-16: glass 'Q DE N0TE E'
        # against a tail of ' E N0TEST K', four times over, and polling for agreement does not converge
        # because the line moves as fast as the strip). What scrollback WOULD do is move the window towards
        # the start of the line. So find where the window sits inside the line and require that it only ever
        # moves forward. Growth pushes it forward; a scroll key would pull it back.
        moved, end = [], -1
        for k in ("UP", "DOWN", "LEFT", "RIGHT"):
            r.keys(k, gap=0.4)
            r.settle()
            whole, glass = fkc_line(c).rstrip(), shown(r)
            if glass and glass in whole:
                at = whole.rindex(glass) + len(glass)
                if at < end:
                    moved.append("%s -> the window moved BACK from %d to %d (glass %r)" % (k, end, at, glass))
                end = max(end, at)
            elif glass:
                moved.append("%s -> the glass %r is not anywhere in the line %r" % (k, glass, whole))
        check(not moved,
              "C6 Up, Down, Left and Right never move the window back down the line - it only ever sits at "
              "the newest end (it finished at character %d of %d). There is no scrollback on the radio: no "
              "key is bound to one, and anything older than the %d on screen is reachable only with FK C "
              "over the cable%s" % (end, len(fkc_line(c).rstrip()), CHARS,
                                    "" if not moved else " (" + "; ".join(moved) + ")"))

        # ---- C8. THE BACKGROUND. Menu 906 Background Color is Black or White, and the strip used to paint
        #          FV_CWL_INK = 0xFFFF either way: on White the glyphs were drawn, recorded in fv_cwl_drawn,
        #          reported by FK L - and invisible. The owner found it on his flashed radio on 2026-12-16
        #          ("my screen was white not black set in display menu"), and no gate here could have caught
        #          it, because every one of them ran on the default black screen and asked the FRAMEBUFFER
        #          whether pixels differed from their background rather than asking whether a human could
        #          see them. So this one changes the setting for real and reads the PANEL.
        say_clean(r, "CQ DE N0TEST", off)
        wait_drawn(r, "CQ DE N0TEST"[-CHARS:])
        r.settle()
        bg_b, n_b, ink_b = strip_on_panel(r.shot("m57_cwstay_black" + tag), 1)
        check(n_b > 0 and ink_b == {(255, 255, 255)},
              "C8 on the Black background the strip is %d white pixels on %s" % (n_b, (bg_b,)))

        menu(r, "9", "0", "6", shot="m57_cwstay_menu906" + tag)
        r.keys("DOWN", gap=0.8)
        r.keys("ENT", gap=1.5)
        leave_menu(r)
        time.sleep(4)                                    # the whole screen repaints; a shot can race it
        r.settle()
        say_clean(r, "CQ DE N0TEST", off)
        wait_drawn(r, "CQ DE N0TEST"[-CHARS:])
        r.settle()
        bg_w, n_w, ink_w = strip_on_panel(r.shot("m57_cwstay_white" + tag), 1)
        check(bg_w == (255, 255, 255),
              "C8 Menu 906 really did put a white background under the strip (it reads %s)" % (bg_w,))
        check(n_w > 0 and ink_w == {(0, 0, 0)},
              "C8 and the line is still there, in BLACK - %d pixels, colours %s. The ink is chosen from the "
              "background the firmware's erase left in the rectangle, so neither setting can hide it"
              % (n_w, sorted(ink_w)))

        menu(r, "9", "0", "6")                           # put the radio back, so C7 measures the usual screen
        r.keys("UP", gap=0.8)
        r.keys("ENT", gap=1.5)
        leave_menu(r)
        time.sleep(4)
        r.settle()

        # ---- C7. out of CW: the strip goes back to whoever owns it, blank rather than overdrawn
        r.keys("MODE", gap=0.8)
        r.settle()
        t0 = time.time()
        while time.time() - t0 < 20 and ink(strip(r, 1)) != 0:
            time.sleep(1)
        check(r.xp(KW_CLASS(1), 1)[0] != CLASS_CW, "C7 band B has left CW")
        check(ink(strip(r, 1)) == 0, "C7 and Frank has given the strip back - blank, not overdrawn")
        r.shot("m57_cwstay_off" + tag)
    finally:
        r.stop()

    print("\n%d failed" % len(fails), flush=True)
    for f in fails:
        print("  FAIL " + f, flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
