# Using YSF: reflectors, DG-ID and BrandMeister — every menu and every field

Written 2026-12-15. Companion to `docs/YSF_BRANDMEISTER.md`, which argues *why* BrandMeister over YSF is worth
doing. This file is the *how*: which setting lives where, what each field actually changes, and what Frank's YSF
transmission can and cannot steer. Field values quoted below were read off the owner's the hotspot (WPSD on a
Pi 3B) on 2026-12-15; the owner's call sign and DMR ID are written here as `<CALL>` and `<DMRID>`.

A YSF call from this radio crosses **two** machines, and the settings live on both:

```
  TH-D74 (Frank YSF)  --RF-->  MMDVMHost  -->  one of three YSF hosts  -->  the world
     Menu 610, 654,            /etc/mmdvmhost      YSFParrot  (echo, no network)
     655, 680                  [System Fusion]     YSFGateway (YSF + FCS reflectors, WiresX)
                                                   DGIdGateway (one reflector per DG-ID)
                                                   YSF2DMR    (BrandMeister / any DMR master)
```

**Only one of those four can have the radio's YSF traffic at a time**, because MMDVMHost sends it to exactly one
UDP port. That single port is the whole routing decision, and it is section 3.

---

## 1. The radio side: four menus, and only four

Frank's YSF transmit is `ysf_vd2_voice_encode` on the DSP (see `docs/ARCHITECTURE.md`); the ARM patch only
collects these numbers and hands them down. Nothing else on the radio affects a YSF call.

| No. | Name | What it is | What it changes on the air | Needed? |
|---|---|---|---|---|
| **610** | My Callsign | The radio's own D-STAR call sign | The YSF **source call sign**: CSD1/CSD2 and the V/D2 data channel. Also the only identity a reflector or bridge sees. | **Yes — a Frank key-up with 610 blank does not transmit at all, in any mode.** |
| **654** | Frank TX | Master switch, `Off`/`On` | Nothing. `Off` makes every key-up stock D-STAR instead of YSF. | Must be `On` |
| **655** | TX Freq Trim | −1500..1500 Hz, blank = none | A DC term in the modulation; shifts the Frank carrier. Applies to all five modes, not just YSF. | No (leave blank unless `docs/TRIM.md` §7 says otherwise) |
| **680** | YSF DG-ID | 0–99, default 0 | The **DG-ID field in every frame's FICH**. Nothing else. | Depends entirely on which host is listening — see section 4 |

There is **no YSF-specific id**. YSF carries a call sign, not a number, so 650/660/670 are irrelevant here and
`fvp_cfg_missing` asks only for 610. This is why YSF is the one Frank mode that needs no licence database
lookup to configure.

Setting them: **[MENU]**, then `6`,`8`,`0` for DG-ID. Or **F + [\*MHz]** → `FRANK MODE` → `YSF`, then **[MENU]
680**. The band A mode badge reads `YSF` filled when it will transmit and outlined when 654 is `Off`.

### What the radio cannot do

Frank's YSF transmission is **voice only**: FICH + CSD + V/D2 voice frames. It does **not** generate WiresX data
frames. That one sentence decides most of section 4: every YSF routing mechanism that works by the radio sending
a WiresX "connect to room 12345" command — which is how a real FT-70 or FT-3 changes reflector — is unavailable
to us. Frank can steer a destination **only** through the DG-ID number in the FICH, and only to a host that
reads it.

---

## 2. What is in `/etc/mmdvmhost` — the radio-facing side

```
[System Fusion]              [System Fusion Network]
Enable=1                     Enable=1
LowDeviation=0               LocalAddress=127.0.0.1
SelfOnly=0                   LocalPort=3200
TXHang=4                     GatewayAddress=127.0.0.1
RemoteGateway=0              GatewayPort=42012      <-- the routing decision
ModeHang=2                   ModeHang=20
```

| Field | What it does | Why it matters to Frank |
|---|---|---|
| `Enable` | Whether the modem demodulates YSF at all | Must be 1. Turning on more modes than needed costs modem CPU and adds mode-hang collisions; during Frank testing we keep **System Fusion only**. |
| `SelfOnly` | Accept RF only from the configured `[General] Callsign` | Must be 0 unless the radio's 610 exactly equals the hotspot call sign. A silent reject looks identical to a demod failure — this is the trap that cost us a session on NXDN. |
| `LowDeviation` | Expect ~half-deviation YSF | Leave 0. Frank's YSF measured 0.4 % BER at normal deviation on 2026-12-14. |
| `TXHang` / `ModeHang` | Seconds the modem stays in YSF after RF or network traffic | Larger values stop the modem flapping between modes between overs. |
| `RemoteGateway` | Hands DG-ID/WiresX handling to a remote gateway | Leave 0. |
| `LocalPort` **3200** | Where MMDVMHost *receives* from the gateway | Fixed; all four hosts send here. |
| `GatewayPort` | Where MMDVMHost *sends* RF traffic | **This is the only thing that picks a destination.** |

---

## 3. The one field that chooses the destination

`GatewayPort` in `[System Fusion Network]`. **Changed on 2026-12-17 to 4200 (DGIdGateway)** so that Menu 680
selects the room — see the box at the end of section 5 for the live map. The paragraph below records the state
it was in from the first on-air YSF decode until then, because that is the configuration every measurement in
`docs/ONAIR_*.md` before 2026-12-17 was taken in:

> On the hotspot it was **42012**, and the process holding 42012 was **YSFParrot**:

```
UNCONN 0.0.0.0:42012   users:(("YSFParrot",pid=14695))
UNCONN 0.0.0.0:42000   users:(("YSFGateway",pid=15101))   <- YSF reflector network side
UNCONN 127.0.0.1:4200  users:(("YSFGateway",pid=15101))   <- YSFGateway's RF side, receiving nothing
UNCONN 127.0.0.1:3200  users:(("MMDVMHost",pid=9439))
```

So **the hotspot is in YSF Parrot (echo) mode**, which is how we proved the first on-air YSF decode by loopback,
and it was left that way. `ysfgateway` is running and configured for `Startup=XX-Alabama Link`, but MMDVMHost
never sends it anything, so that startup host is inert. `dgidgateway` and `ysf2dmr` are both `inactive`.

| Destination | `GatewayPort` | Service | What a Frank key-up reaches |
|---|---|---|---|
| **Parrot** | 42012 | `ysfparrot` | Itself, ~2 s later. No network. The right setting for BER and decode testing. |
| **YSF / FCS reflectors** | 4200 | `ysfgateway` | The reflector named in `[Network] Startup`. DG-ID ignored (see 4.1). |
| **One reflector per DG-ID** | 4200 | `dgidgateway` | Whichever reflector the matching `[DGId=n]` block names. |
| **BrandMeister** | 42013 | `ysf2dmr` | The DMR talkgroup in `[DMR Network] StartupDstId`. |

On WPSD this is normally changed from the dashboard's **Configuration → YSF Startup Host** selector, which
rewrites `GatewayPort` and starts/stops the matching service. Editing `mmdvmhost` by hand without stopping the
other service leaves two processes fighting for port 3200.

---

## 4. Path A — YSF and FCS reflectors (`/etc/ysfgateway`)

```
[General]  Callsign=<CALL>  Suffix=Y  Id=<DMRID>
           RptAddress=127.0.0.1  RptPort=3200      # -> MMDVMHost
           LocalAddress=127.0.0.1  LocalPort=4200  # <- MMDVMHost, when GatewayPort=4200
           WiresXMakeUpper=1  Debug=0
[Network]  Startup=XX-Alabama Link  Reconnect=1  InactivityTimeout=1440  Revert=1
[YSF Network] Enable=1 Port=42000 Hosts=/usr/local/etc/YSFHosts.txt ReloadTime=1440
              ParrotAddress=127.0.0.1 ParrotPort=42012
              YSF2DMRAddress=127.0.0.1 YSF2DMRPort=42013
              YSF2NXDNPort=42014  YSF2P25Port=42015
[FCS Network] Enable=1 Port=42001 Rooms=/usr/local/etc/FCSHosts.txt
[Remote Commands] Enable=1 Port=6073
```

| Field | What it does |
|---|---|
| `[General] Callsign` + `Suffix` | The identity the **reflector** sees for this hotspot, shown on its dashboard as `<CALL>-Y`. Independent of the radio's 610 — a reflector sees the hotspot's call sign in the gateway header and the radio's in the voice frames. |
| `[General] Id` | The hotspot's DMR ID, used for registration/lookup. `1234567` is the WPSD placeholder and should be the owner's real id. |
| `RptAddress` / `RptPort` | Where YSFGateway sends network audio back to MMDVMHost. Always `127.0.0.1:3200`. |
| `LocalAddress` / `LocalPort` | Where YSFGateway listens for RF traffic — **4200**. Pointing MMDVMHost's `GatewayPort` here is what selects this path. |
| `[Network] Startup` | **The reflector joined at boot**, by its name in `YSFHosts.txt` (1,778 entries; `XX-Alabama Link` is `02034;XX-Alabama Link;Alabama Link;96.47.95.121;42002`). With Frank this is the *only* way to choose a reflector, because Frank cannot send WiresX. |
| `[Network] Reconnect` / `Revert` | Rejoin `Startup` after a network drop, and revert to it after a manual room change. With `Revert=1` and `InactivityTimeout=1440`, a hand-linked room falls back to `Startup` after 24 h idle. |
| `[YSF Network] Hosts` / `ReloadTime` | The reflector list file and how often (minutes) it is re-read. WPSD regenerates it with its own hostfile processor. |
| `ParrotPort`, `YSF2DMRPort`, `YSF2NXDNPort`, `YSF2P25Port` | Where YSFGateway forwards traffic when a **WiresX** room selection names the parrot or a cross-mode bridge. From a real Fusion radio these are selectable rooms; **from Frank they are unreachable**, which is why the BrandMeister path (section 6) has to be selected at MMDVMHost instead. |
| `[FCS Network] Enable` / `Rooms` | The FCS reflector family (3,010 rooms). Same mechanics, different protocol. |
| `[Remote Commands] Port 6073` | UDP command socket — the way to link/unlink a room from a script instead of from the radio. **This is the substitute for WiresX that Frank actually has.** |
| `[Info] RX/TXFrequency, Lat, Long, Name, Description` | What the reflector dashboard shows about this hotspot. Cosmetic on the air. |

### 4.1 DG-ID on this path

Plain YSFGateway does not route by DG-ID. **Menu 680 therefore has no routing effect on path A** — the only
thing that matters is whether the far end filters on it. Many reflector-connected radios run DG-ID 0 and most
gateways pass everything, so `680 = 0` is the correct setting for a reflector call, and a non-zero value is the
most likely reason for "the hotspot shows my call but the reflector is silent".

---

## 5. Path A′ — one reflector per DG-ID (`/etc/dgidgateway`)

This is the path that makes Menu 680 into a *selector*, and it is the most interesting one for Frank, because a
two-digit number in a menu is the only destination control Frank has.

```
[General] Callsign=<CALL> Suffix=Y Id=<DMRID>
          RptAddress=127.0.0.1 RptPort=3200
          LocalAddress=127.0.0.1 LocalPort=4200
          RFHangTime=20 NetHangTime=20 Bleep=1
[YSF Network]  Hosts=/usr/local/etc/YSFHosts.txt RFHangTime=20 NetHangTime=20
[FCS Network]  RFHangTime=20 NetHangTime=20
[IMRS Network] RFHangTime=20 NetHangTime=20
[DGId=0] Type=Gateway Static=1 Address=127.0.0.1 Port=4200 Local=3200
         RFHangTime=120 NetHangTime=120
[Enabled] Enabled=0
```

| Field | What it does |
|---|---|
| `[DGId=n]` | One block **per DG-ID value**, `n` = exactly what Menu 680 sends. Key up with 680 = 5 and the `[DGId=5]` block decides where the call goes. |
| `Type` | `YSF` (a YSF reflector by name), `FCS` (an FCS room), `Gateway` (hand off to YSFGateway), `Parrot`, `IMRS`, or `None` (drop). |
| `Name` | For `Type=YSF`/`FCS`, the reflector or room to join for that DG-ID. |
| `Static` | `1` = stay linked permanently; `0` = link on first transmission, unlink after `NetHangTime`. |
| `Address`/`Port`/`Local` | For `Type=Gateway`, where to forward — here back to YSFGateway on 4200. |
| `RFHangTime` / `NetHangTime` | How long this DG-ID holds the slot after RF or network traffic. |
| `Bleep` | Courtesy tone on link/unlink. |
| `[Enabled] Enabled=0` | WPSD's own master switch for this service. Currently off. |

**This is now the live configuration (2026-12-17).** `[Enabled] Enabled=1`, `dgidgateway` running, MMDVMHost's
`GatewayPort` moved to 4200, and `ysfparrot` / `ysfgateway` stopped so exactly one process holds each of ports
3200 and 4200. Every room name below was checked against that day's `YSFHosts.txt` (1,771 entries, refreshed by
WPSD's own hostfile updater) — a `Name=` that does not match a list entry exactly is silently never linked:

| Menu 680 | Block | Room | |
|---|---|---|---|
| 0 | `Type=YSF` | `XX-Alabama Link` | `Static=1` — linked at startup, held permanently |
| 1 | `Type=YSF` | `XX-Alabama Link` | links on first transmission |
| 2 | `Type=YSF` | `US-AMERICA` | |
| 3 | `Type=YSF` | `US-North America` | |
| 9 | `Type=Parrot` | echo, no network | the BER and decode path, now one DG-ID away |

`[System Fusion] SelfOnly` was also set to **0** at the same time. It had been 1, which accepts RF only from the
hotspot's own `[General] Callsign` and rejects everything else *silently* — indistinguishable from a demodulation
failure, and the trap that cost a session on NXDN.

The shipped configuration had a single `[DGId=0] Type=Gateway` block, i.e. "DG-ID 0 behaves exactly like path A".
To give Frank a destination picker, add blocks — for example `[DGId=1] Type=YSF Name=XX-Alabama Link Static=1`
and `[DGId=2] Type=Parrot` — and then **Menu 680 becomes the reflector selector on the radio**, with no WiresX
needed. That is the single highest-value hotspot change available to this project and it has **not been done**.

---

## 6. Path B — BrandMeister (`/etc/ysf2dmr`)

```
[YSF Network] Callsign=<CALL> Suffix=Y
              DstAddress=127.0.0.1 DstPort=42000     # -> YSFGateway's network socket
              LocalAddress=127.0.0.1 LocalPort=42013 # <- MMDVMHost, when GatewayPort=42013
              EnableWiresX=1 RemoteGateway=0 HangTime=1000 WiresXMakeUpper=1
              DT1=1,34,97,95,43,3,17,0,0,0
              DT2=0,0,0,0,108,32,28,32,3,8
[DMR Network] Id=1234567            <-- placeholder, must be the owner's DMR ID
              StartupDstId=3170603  StartupPC=0
              Address=87.117.229.173 Port=62031 Local=62032
              Password=passw0rd     <-- placeholder, must be the BrandMeister hotspot password
              Jitter=500 EnableUnlink=1 TGUnlink=4000 PCUnlink=0
              TGListFile=/usr/local/etc/TGList_BM.txt
[DMR Id Lookup] File=/usr/local/etc/DMRIds.dat Time=24 DropUnknown=0
[Enabled] Enabled=0
```

| Field | What it does | Frank note |
|---|---|---|
| `[DMR Network] Id` | The DMR id YSF2DMR logs into BrandMeister with and stamps on every repacked call | **`1234567` is a placeholder.** Leaving it is the same class of error as the NXDN `NNNN` incident: transmitting under an id issued to somebody else. Set it to the owner's own id. |
| `Password` | BrandMeister hotspot security password | **`passw0rd` is a default.** BrandMeister will refuse the login. |
| `Address` / `Port` / `Local` | The BrandMeister master, `87.117.229.173:62031`, local 62032 | Nothing radio-side. |
| `StartupDstId` | **The talkgroup every call lands on.** `3170603` as shipped | Because Frank sends no WiresX, this is the *only* talkgroup selector. Changing talkgroup means editing this file, not touching the radio. |
| `StartupPC` | `0` = the startup destination is a talkgroup; `1` = a private call | |
| `EnableWiresX` / `TGListFile` | Lets a Fusion radio pick a talkgroup from `TGList_BM.txt` (1,859 entries) with a WiresX search | **Dead for Frank.** Harmless to leave on. |
| `EnableUnlink` / `TGUnlink` / `PCUnlink` | Sends an unlink to TG 4000 before linking a new one | Only fires on a WiresX change, so also dead for Frank. |
| `Jitter` | Network de-jitter buffer, ms | |
| `HangTime` | How long after the last YSF frame the DMR call is held open | 1000 ms. If the DMR side ends calls early, this is the knob. |
| `DT1` / `DT2` | The literal bytes placed in YSF's V/D2 data channel | Cosmetic (the "DT" text a Fusion display shows). Frank fills its own CSD. |
| `[DMR Id Lookup] DropUnknown` | Refuse traffic from ids not in `DMRIds.dat` | `0` — leave it, or a brand-new id is silently dropped. |
| `[Info] *` | Dashboard decoration | |

### 6.1 Why no transcoding happens

Frank's YSF transmit is V/D mode 2 (`FICH` byte 2 = `0x02` = `YSF_DT_VD2`) carrying **AMBE+2 49-bit voice
parameters** (`fv_tx_codec` → `DV_VC_AMBE2_49`). DMR carries the **same** parameters re-FEC'd into a 72-bit
form. YSF2DMR strips one FEC and applies the other; no speech is ever decoded, which is why it runs on a Pi with
no vocoder chip. Nothing in Frank changes for this path — the mode we transmit best is the mode the bridge wants.

---

## 7. Reflectors vs BrandMeister, side by side

| | YSF / FCS reflectors (A, A′) | BrandMeister (B) |
|---|---|---|
| Service | `ysfgateway` (or `dgidgateway`) | `ysf2dmr` |
| `GatewayPort` | 4200 | 42013 |
| Identity on the air | Call sign (Menu 610) | Call sign **plus** YSF2DMR's `Id` |
| Destination chosen by | `[Network] Startup`, or Menu **680** with DGIdGateway | `StartupDstId` on the hotspot only |
| Can the radio change it? | **Yes, with DGIdGateway** — 680 is the selector | **No.** Frank sends no WiresX |
| Needs a DMR ID? | No | **Yes**, the owner's own |
| Needs a password? | No | Yes, the BrandMeister hotspot password |
| Who you talk to | Fusion operators | the whole DMR world on that talkgroup |
| Risk if misconfigured | A silent reflector | **Transmitting under another licensee's id** |
| Status for Frank | Proven to the parrot; reflector path untested | Configured, never started, never keyed |

**The recommendation is unchanged and is in two steps.** First set up `dgidgateway` so Menu 680 selects a
reflector — it needs no new identity, no password, and it turns a dead menu item into the radio's only
destination control. Only then wire YSF2DMR, with a real id and a real password, as a second DG-ID.

---

## 8. Doing it: the exact sequence

**To the parrot (where it is now) — the test configuration**

1. `GatewayPort=42012`, `ysfparrot` running. Already true.
2. Radio: 610 set, 654 `On`, 680 `0`, mode `YSF`. Key up, speak, release; the hotspot echoes ~2 s later.

**To a reflector (path A)**

1. WPSD dashboard → Configuration → **YSF Startup Host** → pick a reflector (this rewrites `GatewayPort` to
   4200, starts `ysfgateway`, stops `ysfparrot`, and sets `[Network] Startup`).
2. Set `[General] Id` to the owner's DMR ID first; the placeholder misattributes the hotspot.
3. Radio: 680 `0`.
4. Verify on the reflector's dashboard, not on the radio.

**To a reflector chosen by Menu 680 (path A′) — not yet done**

1. Add a `[DGId=n]` block per destination to `/etc/dgidgateway`, set `[Enabled] Enabled=1`.
2. Dashboard → YSF Startup Host → the DG-ID Gateway option (`GatewayPort` 4200, `dgidgateway` up,
   `ysfgateway` down).
3. Radio: Menu **680** = `n`.

**To BrandMeister (path B) — not yet done**

1. `/etc/ysf2dmr`: real `Id`, real `Password`, chosen `StartupDstId`.
2. `[Enabled] Enabled=1`, dashboard → YSF Startup Host → **YSF2DMR** (`GatewayPort` 42013).
3. Radio: 610 set, 654 `On`, mode `YSF`. 680 is irrelevant.
4. Verify on BrandMeister's dashboard — **last-heard must show the owner's own call and id.** If it shows
   `1234567`, stop transmitting and fix the config.

## 9. State as found, 2026-12-15

`ysfgateway` **active**, `mmdvmhost` **active**, `dgidgateway` **inactive**, `ysf2dmr` **inactive**.
`[System Fusion Network] GatewayPort=42012` → YSFParrot. System Fusion is the only mode enabled. Nothing in this
document has been changed on the hotspot; it is all read-only observation plus the sequences above, which are
the owner's to authorise.

## 2026-12-19 — the doubled gateway, and what WPSD's scripts do

After a hotspot reboot, `YSFGateway` was running beside `DGIdGateway`, **both bound to 127.0.0.1:4200** and both
linked to XX-Alabama Link, so MMDVMHost's YSF traffic could reach either. The cause: `ysfgateway.timer` was enabled and
starts YSFGateway at boot (WPSD's `pistar-watchdog`, which would also revive it while `[System Fusion Network]
Enable=1`, is in a **failed** state on this hotspot). With the owner's OK:

* `ysfgateway.timer` disabled and `ysfgateway` stopped. **WPSD's `/usr/local/sbin/ysfgateway.service stop` also stops
  DGIdGateway** (and its `start` starts it), so DGIdGateway went down for ~11 s and was restarted by hand.
* `dgidgateway.timer` **enabled**, because DGIdGateway had only ever been started at boot *by YSFGateway's script*;
  with that timer off it would not have come back after a reboot.
* State now: `dgidgateway` active, sole holder of 127.0.0.1:4200, linked to XX-Alabama Link, "Link successful to
  MMDVM". YSFParrot (42012) unchanged. **Not yet proven end to end** (no YSF call through it since) and **the reboot
  path is untested**.
* Revert: `sudo systemctl enable --now ysfgateway.timer && sudo systemctl start ysfgateway` (which restarts
  DGIdGateway too), and optionally `sudo systemctl disable dgidgateway.timer`.

Wires-X option A (owner's choice, `docs/WIRESX.md`) will bring YSFGateway back **on its own ports behind DG-ID 0** —
the pairing WPSD's scripts assume — instead of on 4200 beside DGIdGateway.

## 2026-12-20 — Wires-X option A, stage 3a (private), in place

The doubled gateway came back overnight: YSFGateway was restarted at 02:37 (WPSD nightly), again on 127.0.0.1:4200
beside DGIdGateway. Fixed for good by giving it the place option A gives it (`docs/WIRESX.md` §3.2, owner's choice):

* Backups: `/home/pi-star/frank-backups/{dgidgateway,ysfgateway,mmdvmhost}.before_wiresx_20261220`.
* `/etc/dgidgateway` `[DGId=0]`: `Type=Gateway`, `Address=127.0.0.1`, `Port=42025`, `Local=42026` (was `Type=YSF`,
  `Name=XX-Alabama Link`). DG-IDs 1, 2, 3, 9 untouched.
* `/etc/ysfgateway`: `LocalPort=42025`, `RptPort=42026` (were 4200 / 3200), `[Network] Startup=` **empty** — stage 3a,
  YSFGateway starts unlinked, so DG-ID 0 reaches no reflector until a Wires-X CONNECT. `/etc/mmdvmhost` unchanged.
* `ysfgateway.timer` enabled again (it belongs in this layout); `dgidgateway.timer` stays enabled.
* Verified: one owner per port — YSFGateway 42025, DGIdGateway 4200 + 42026, MMDVMHost 3200; DGIdGateway "Linked to
  YSFGateway", DG-IDs 2/3/9 re-added; YSFGateway "Link successful to MMDVM". YSFParrot (42012) was found stopped
  (postflash stops the parrots and does not restart them) and was started.
* **Not yet proven on the air** (the radio stopped keying — see ONAIR) and the reboot path is untested.
* **DG-ID 0 behaviour change:** it no longer lands on XX-Alabama Link by default; use DG-ID 1 (same room) or a
  Wires-X CONNECT 02034. Stage 3b would set `Startup=XX-Alabama Link` once Wires-X is proven.
* Revert: copy the three backups back, `sudo systemctl disable ysfgateway.timer`, restart ysfgateway, dgidgateway,
  mmdvmhost.

**Harness finding:** `ysf_send.py` (postflash's YSF seed) binds MMDVMHost's `GatewayPort` (4200) to impersonate the
gateway, and DGIdGateway has owned 4200 since 2026-12-17, so the YSF receive seed fails with `EADDRINUSE` whenever
DGIdGateway runs. The YSF receive row cannot pass in this layout until the seed stops DGIdGateway around itself (or
sends through DGIdGateway). Logged in TODO.

## 2026-12-21 — the YSF seed binds beside DGIdGateway (harness fix, host-tested only)

The three ways in that stop something were each ruled out: stopping `dgidgateway` drops every DG-ID's link;
posing as YSFGateway (127.0.0.1:42025 -> DGIdGateway 42026, DG-ID 0) means stopping `ysfgateway`, and WPSD's stop
script takes DGIdGateway down with it; posing as YSFParrot behind DG-ID 9 finds nothing to send to, because
DGIdGateway opens a non-static DG-ID's socket **unbound** (`ss -uanp` on the hotspot shows only 4200, 42026 and
21110 for it) and links it only when the radio keys that DG-ID.

What works: DGIdGateway opens 4200 with `SO_REUSEADDR`, so `ysf_send.py` sets it too and binds 127.0.0.1:4200
**beside** it for the 8 s of the seed, then closes. Nothing on the hotspot is stopped and DG-ID state is untouched
(the frames go straight to MMDVMHost, as from any gateway). Side effect: while both are bound, Linux delivers
datagrams for 4200 to the newer socket, so DGIdGateway misses MMDVMHost's polls for those seconds — well inside
its link timeout. `postflash.py` now sends `ysf_send.py` from this tree inline (`python3 -c`), so the hotspot's
own copy no longer matters. **Not yet run on the hotspot**: the first postflash YSF rx row is the proof.

