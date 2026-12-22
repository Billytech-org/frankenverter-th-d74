/* Emulator test helper (tests/emu/b_wiresx.py; host build, never linked into QEMU): the WIRES-X content of a YSF
 * capture. Reads the frames tests/emu/ysf_demod.py found (960 bytes, one bit each, per frame), decodes every Data FR
 * frame with franken/dv_wiresx.h (wx_frame_from_air), reassembles (wx_rx_frame) and parses what it gets.
 *   build/emu/wx_frames FRAMES.bits      (`make build/emu/wx_frames`)
 * Prints one line per frame ("F <n> FI <fi> FN <fn>/<ft> BN <bn>/<bt> DT <dt> DGID <d> ok <ok1><ok2>"), then for each
 * message reassembled "MSG <hex bytes>" followed by "CMD <kind> ROOM <n> MODEL <hex>" or "REPLY <kind> ...", and a
 * last line "TOTAL fr <n> voice <n> msgs <n>".
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "dv_wiresx.h"

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: wx_frames FRAMES.bits\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 1; }
    uint8_t b[960]; float s[960];
    static struct wx_rx x;
    int n = 0, fr = 0, voice = 0, msgs = 0;
    wx_rx_reset(&x);
    while (fread(b, 1, 960, f) == 960) {
        for (int i = 0; i < 960; i++) s[i] = b[i] ? 1.f : -1.f;
        uint8_t f4[4]; struct ysf_fich fi;
        if (ysf_fich_decode(s + 40, f4, 0) != 0) { n++; continue; }
        ysf_fich_unpack(&fi, f4);
        if (fi.dt != YSF_DT_FR) { if (fi.fi == YSF_FI_COMM) voice++; n++; continue; }
        struct wx_frm w; int ok1, ok2, dg;
        wx_frame_from_air(s, &w, &ok1, &ok2, &dg);
        printf("F %d FI %d FN %d/%d BN %d/%d DT %d DGID %d ok %d%d", n, w.fi, w.fn, w.ft, w.bn, w.bt, fi.dt, dg, ok1, ok2);
        if (w.fi == YSF_FI_COMM && w.fn == 0) {
            char c[21]; for (int i = 0; i < 20; i++) c[i] = (w.d1[i] >= 32 && w.d1[i] < 127) ? (char)w.d1[i] : '.';
            c[20] = 0; printf(" CSD1 '%s'", c);
        }
        printf("\n");
        fr++;
        int len = wx_rx_frame(&x, w.fi, w.fn, w.ft, w.bn, w.bt, w.d1, ok1, w.d2, ok2);
        if (len > 0) {
            msgs++;
            printf("MSG");
            for (int i = 0; i < len; i++) printf(" %02X", x.buf[i]);
            printf("\n");
            uint32_t room = 0; struct wx_reply r;
            int c = wx_parse_cmd(x.buf, len, &room);
            if (c != WX_CMD_NONE) printf("CMD %d ROOM %u MODEL %02X SEQ %u DGID %d\n", c, room, x.buf[4], x.buf[0], dg);
            else if (wx_parse_reply(x.buf, len, &r, 0, 0))
                printf("REPLY %02X linked %d status %c room '%s' name '%s'\n", r.kind, r.linked, r.status ? r.status : '-',
                       r.room.id, r.room.name);
        }
        n++;
    }
    printf("TOTAL fr %d voice %d msgs %d frames %d\n", fr, voice, msgs, n);
    return 0;
}
