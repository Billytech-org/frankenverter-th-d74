# What works with what — radio × hotspot, mode by mode (2026-12-20)

Measured on the air with the `WX` image and the hotspot (WPSD, MMDVM_HS, all modes enabled, `RXOffset=-1050`),
one key-up per row from the destination list (`tools/destrun.py`), hotspot and radio logs read for each.

| Mode | Hotspot network | Where a call goes | Pick it on the radio | On the air today |
|---|---|---|---|---|
| **DMR** | **BrandMeister** (DMRGateway → US master 3102), TS2, CC1 | the **talkgroup the radio sends** — BM links any TG dynamically | a `DMR …` row (86 TGs), a favourite, or **type it in Menu 651** | ✅ 2/2 to Parrot 9990, BER 0.0–0.3 %, **BM echo received** (1 miss right after a YSF echo — mode hang) |
| **YSF** | DGIdGateway; DG-ID 0 → YSFGateway | **by DG-ID**: 0 Wires-X room · 1 XX-Alabama Link · 2 US-AMERICA · 3 US-North America · 9 local Parrot | a `YSF` row (Menu 680) or a `[Wires-X]` row (DG-ID 0) | ✅ Parrot echo, radio decoded it · ✅ Wires-X CONNECT Parrot and XX-Alabama Link, DISCONNECT (owner, 15:16–15:29) |
| **P25** | P25Gateway, **static 10100** | TG 10100 = the *network* "P25 Parrot" (85.119.83.102); other TGs link dynamically | a `P25` row or **Menu 662** | ⚠ 3 of 5 heard with all modes enabled (8/10 and 10/10 when the hotspot was armed for P25 only); **no echo** came back from 10100 |
| **NXDN** | NXDNGateway, **static 65000** (Worldwide) | TG the radio sends; 65000 always linked | an `NXDN` row or **Menu 672** | ✅ BER 1.2 %, network traffic came back and the radio decoded it |
| **M17** | **network OFF** (2026-12-20, so it stops relaying traffic and blocking RF) | RF only — the hotspot hears you, nothing goes to a reflector | an `M17` row or **Menu 691** | ✅ BER 0.1 % (hotspot only) |
| D-STAR | **off** on the hotspot | nowhere via this hotspot | — | not available here |

## How the modes interact

* **One mode at a time.** After any call — yours or network traffic — the hotspot holds that mode for its mode hang
  (**20 s** after network traffic for YSF/P25/NXDN/DMR here, per `/etc/mmdvmhost`), and ignores every other mode
  until it goes idle. Wait ~20 s after an echo or a network call before keying a different mode.
* **The Wires-X link lives on the hotspot, in DG-ID 0 only.** Connecting a room does not stop the radio using DMR,
  P25, NXDN or M17, and does not change DG-IDs 1/2/3/9. It stays linked until a DISCONNECT, another CONNECT, or
  24 h of inactivity.
* **All modes enabled costs P25 reliability on this hotspot** (MMDVM_HS scanning). If P25 matters, arm the hotspot for
  P25 (`armmode.py P25`) during that session.
* **Network relays block your RF.** While the hotspot transmits network traffic it cannot hear the radio — why the
  M17 network was turned off.
* **postflash stops the parrots** (YSF, P25, NXDN) and does not restart them (harness fault, TODO); YSFParrot and
  P25Parrot were restarted by hand today.

## Names that mean different networks

* **`YSF1 XX-Alabama Link`** = the **YSF reflector** "XX-Alabama Link" (YSF room 02034). It is *not* BrandMeister.
* **`DMR Alabama 3101`** (and 31015 Central, 31016 NW, 31017 East, 31019 Tac) = **BrandMeister DMR talkgroups**.
* Whether the YSF reflector is bridged to a BM talkgroup is decided by whoever runs that reflector; nothing here
  shows it either way.
* **`YSF0 XX-Alabama Link`** is stale text: since 2026-12-20 DG-ID 0 is the Wires-X room (nowhere until a CONNECT).

## Typing a DMR talkgroup on the radio

Yes: **Menu 651 `DMR Talkgroup`** takes any number (1–16777215) from the keypad; BrandMeister links it on your first
key-up. Menu 653 time slot stays **2** for this simplex hotspot, Menu 652 colour code **1**. For TGs you use often,
add favourites over USB (`tools/fvfav.py COM13 add DMR 31015 --label "Central AL"`), which appear starred at the top
of F + [\*MHz].
