@ fv_sky_stock.S - stock TH-D74 V1.11 functions the Sky Command prototype calls (FV_SKYCMD builds only).
@ Same convention as arm/patch/fv_stock.S (.thumb_set, never a plain absolute symbol).
@ SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
    .syntax unified
    .thumb
    .global kw_tnc_frame
    .thumb_set kw_tnc_frame, 0xC0022664   @ (band 0/1, len, frame): post 0x00EE0A02 to mailbox 0xE, the packet TNC's
                                          @ frame entry (APRS beacon / KISS use the same message) - design notes
    .global kw_tnc_request
    .thumb_set kw_tnc_request, 0xC007E7B4 @ (ctx): ask the TX manager for a data transmission on the data band;
                                          @ 1 = granted (KISS's own call, 0xC007E84C). ctx: 6+ bytes we own
    .global kw_tnc_ringw
    .thumb_set kw_tnc_ringw, 0xC010B2FC   @ (frame, len): write the TX ring (0 ok, 0x7F full) - the APRS builder's writer
    .global kw_tnc_dcd
    .thumb_set kw_tnc_dcd, 0xC007E85C     @ (): KISS's carrier check before a TX request: 0 = clear, 0x7F = busy
                                          @ (0xC00398EA, skipped by the KISS full-duplex parameter) - Q6
    .global kw_tnc_persist
    .thumb_set kw_tnc_persist, 0xC007E882 @ (): KISS's p-persistence draw: 0 = go, 0x7F = wait a slot - Q6
    .global kw_tid
    .thumb_set kw_tid, 0xC001D6A2         @ (): the running task's id (u16), the sender field every stock post writes - S4b
    .global kw_disp_send
    .thumb_set kw_disp_send, 0xC003965A   @ (msg, len): send a display-task message (skipped while 0xC235E2FA == 2);
                                          @ 0xC0038264 builds the 0x6000F1 text-object message and sends it here - S4b
