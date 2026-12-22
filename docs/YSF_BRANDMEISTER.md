# BrandMeister over YSF: route around our weakest mode with our strongest

Written 2026-12-15, answering the owner's question. `docs/COMPARISON.md` has carried a row saying OpenD74 reaches
**BrandMeister on DMR** and we are **hotspot only**. That row assumed the way to BrandMeister is DMR. It is not
the only way, and for this radio it is probably not the best one.

## The argument in one paragraph

Frank's **YSF transmit is our best mode and DMR is our worst.** Measured on the air against the hotspot on
2026-12-14 (`docs/ONAIR_20261214_postflash.md`): YSF keyed at **0.4 % BER**, DMR at **3.9 %** — and on receive
YSF took 595 of 595 frames while DMR is the subject of the entire m46–m51 investigation, which ended with the
polarity cause fixed on the bench and the radio's **second cause still unexplained**. Meanwhile `YSF2DMR` is
already installed and configured on the hotspot. So a BrandMeister talkgroup call can be made over Frank's YSF
mode, and our DMR transmit does not have to be fixed first.

## Why it works: it is a repack, not a transcode

| | voice payload |
|---|---|
| Frank's YSF transmit | **V/D mode 2**, `ysf_vd2_voice_encode`, **AMBE+2 49-bit** parameters (`fv_tx_codec` → `DV_VC_AMBE2_49`; FICH byte 2 = `0x02` = `YSF_DT_VD2`) |
| DMR | **AMBE+2**, the same 49 voice-parameter bits, re-FEC'd into the 72-bit form |

The vocoder parameters are **identical**. YSF2DMR strips YSF's FEC and applies DMR's; it never decodes speech,
which is exactly why it runs on a Raspberry Pi with no vocoder chip. This project already relies on that same
identity in the other direction — `host/fv_dvnet.c`'s NXDN seeder carries "a 33-byte rebuild form whose voice
payload is FEC-free 49-bit AMBE+2 parameters".

So nothing in Frank has to change. The mode we already transmit best is the mode the bridge already wants.

## What is on the hotspot right now

`/usr/local/bin/` carries the full gateway set — `YSF2DMR`, `DMR2YSF`, `DMRGateway`, `DMR2NXDN`, `NXDNGateway`,
`P25Gateway`, `M17Gateway`, `DGIdGateway`, `APRSGateway`, `DAPNETGateway` — and `/etc/ysf2dmr` exists and is
configured:

```
[YSF Network]  DstAddress=127.0.0.1   LocalAddress=127.0.0.1
[DMR Network]  Id=1234567             StartupDstId=3170603   StartupPC=0
               Address=87.117.229.173 Password=passw0rd
               TGListFile=/usr/local/etc/TGList_BM.txt
```

**It is not ready to use as it stands**, and these are the reasons, not opinions:

1. **`Id=1234567` is a placeholder.** It must be the owner's own DMR ID or BrandMeister will reject the login or
   attribute the traffic to somebody else. This is the same class of mistake as the NXDN `NNNN` incident, where
   Frank transmitted an id issued to another licensee — see `docs/STATE.md` open item 4. Set it deliberately.
2. **`Password=passw0rd` is a default**, not the owner's BrandMeister hotspot security password.
3. Enabling YSF2DMR changes what the hotspot's YSF side connects to: YSF traffic stops going to YSF reflectors
   and starts going to BrandMeister. That is a choice about how the hotspot is used, not a Frank setting.
4. `StartupDstId=3170603` decides which talkgroup a call lands on by default.

## What has NOT been done

**Nothing.** This file is analysis from the configuration and from our own measured YSF behaviour. No YSF2DMR
service was started, no config was changed, and **no call has been made over this path.** The hotspot was left
exactly as it was found: System Fusion only, M17 off, `RXOffset`/`TXOffset` `-700`, `DMRTXLevel=50`.

The confirming test is small and the owner's to authorise: set the DMR ID and password, start YSF2DMR, key Frank
in YSF mode, and watch BrandMeister's dashboard for the talkgroup. Because Frank rides the stock D-STAR
transmitter, **Menu 610 `My Callsign` must be set**, as it must for every Frank mode.

## What this does and does not fix

It **does** give a route to BrandMeister that uses the mode this radio transmits best, and it closes the
`COMPARISON.md` row by a different door than the one that row assumed.

It **does not** fix DMR. The 3.9 % BER, the m46–m51 variance and the unexplained mid-call entry failure are all
still open, and a working YSF bridge removes the urgency without removing the defect. Worth saying plainly so
the DMR work does not get quietly abandoned because the owner can suddenly reach BrandMeister.
