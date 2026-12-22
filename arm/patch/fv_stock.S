@ fv_stock.S - stock TH-D74 V1.11 functions the Frank Mode patch calls (Thumb). Declared only through .thumb_set
@ (armhook.py: a plain absolute symbol would be reached in ARM state under --use-blx).
@ Never add 0xC0062868 (it stores a boot mode and resets; armbuild refuses it).
@ SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
    .syntax unified
    .thumb
    .macro KW name, addr
    .global \name
    .thumb_set \name, \addr
    .endm
    KW kw_set_write,      0xC00108DA   @ (off, len, src): settings store write + journal (R3)
    KW kw_set_read,       0xC0010824   @ (off, len, dst)
    KW kw_vfo_save,       0xC001327A   @ (band): working record -> VFO record + store (R5)
    KW kw_ctl_band,       0xC0010DEC   @ (): the band the keys act on (Task 7 checks)
    KW kw_lang,           0xC000FD58   @ (): 1 = Japanese
    KW kw_popup,          0xC002EA18   @ (idx): show a status-bar pop-up (R6)
    KW kw_fb_px,          0xC00788C2   @ (y, x): framebuffer pixel address (leaf; R8)
    KW kw_key_event,      0xC00C24C4   @ (key, released): the keypad driver's own event post (0xC0098586 to the UI task). Matrix code -> key number is the firmware's table at 0xC004AF1C; PTT is
                                       @ NOT on this matrix, so nothing reached from here can transmit.
    KW kw_elem_post,      0xC0037F18   @ (band, elem, state): display element post 0x00600051
    KW kw_disp_commit,    0xC0037D4C   @ (): commit post 0x00600021 (the LCD push)
    KW kw_status_text,    0xC0038448   @ (struct popup *, on)
    KW kw_status_overlay, 0xC0038064   @ (on)
    KW kw_sound,          0xC003AA30   @ (id): 2 OK, 0xA error, 8 store
    KW kw_screen_push,    0xC0031514   @ (id): 0 pops to the main screen
    KW kw_mode_ok,        0xC0011950   @ (band, mode): 0 = the handler would accept this mode, 0x7F = refuse
    KW kw_cat_reply,      0xC002C134   @ (name, payload, len): send a CAT reply - it adds the space and the CR
                                     @ (read off the stock ID handler 0xC002B078: reply("ID", "TH-D74", 6))
    KW kw_cat_qmark,      0xC002BF68   @ (): answer `?`. 72 stock callers share it, so never HOOK it - only call it
    KW kw_cat_tx,         0xC002AE68   @ (cmd, len, ctx): the stock `TX` CAT handler, row 15 of the command table
    KW kw_cat_rx,         0xC002AD4C   @ (cmd, len, ctx): the stock `RX` CAT handler, row 11. Kenwood ships both:
                                     @ software PTT is not ours to add, only ours to gate (arm/patch/fv_cat.c)
    KW kw_dvdr_set,       0xC0011E2A   @ (1 = DV, 0 = DR): the DV/DR Select byte alone, no mode change (ch.40)
    KW kw_dvdr_toggle,    0xC008AD7E   @ (): the stock DV <-> DR switch: class 2 -> 3 and post {1,1} (ch.39b)
    KW kw_dvdr_after,     0xC008AE0E   @ (): what its own caller runs next (0xC008AD12: redraw 0xC0031AD4(1))
    KW kw_f_cancel,       0xC0068A68   @ (): leave F mode
    KW kw_f_set_cursor,   0xC0068AA6   @ (cursor)
    KW kw_menu_idx,       0xC001CC9C   @ (): pointer to the current menu item index (u16)
    KW kw_menu_redraw,    0xC0037D78   @ (what): the group-select enter posts 5
    KW kw_menu_grp_draw,  0xC002EB4C   @ ()
    @ The microSD QSO log (arm/patch/fv_sd.c). The NO-WAIT twins of the message calls, never the blocking
    @ ones: we run in task 15's ADC scan, and a task 15 that stops answering stalls SD housekeeping
    @ (TH-D74 journey chapter 29). Kenwood uses these two itself, from task 26, for the same reason.
    KW kw_cur_task,       0xC001D6A2   @ (): the running task's id, for the message block's owner
    KW kw_msg_alloc_nw,   0xC001C648   @ (task, size, &msg): allocate, timeout 0; *msg = -1 when the pool is empty
    KW kw_msg_send_nw,    0xC001C4F2   @ (task, msg): post, timeout 0 (0xC001C4E4 is the -1 twin: do not use)
    KW kw_smeter,         0xC0062D90   @ (1 = band A, 2 = band B): the S-meter level, 0..5. THE CAT `SM` COMMAND'S
                                     @ OWN READER (0xC002B26C -> 0xC002BCD4 -> here), so Frank's column and the
                                     @ radio's own mean the same thing. It reads two bytes through 0xC0046110 and
                                     @ picks band B's receiver with 0xC00AA9F2; no locks, no messages, safe from
                                     @ task 15. Calling it is how the FM-radio case is got right without us
                                     @ knowing which of the three slots at 0xC235D970 band B is using today.
