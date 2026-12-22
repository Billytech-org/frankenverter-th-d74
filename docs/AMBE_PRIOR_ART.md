# AMBE+2 patent: how other projects handle it (web research 2026-12-21)

Research agent (web search); every row has its source. Not legal advice.
Follows the DSP size measurement in `docs/PUBLIC.md` ("Measured 2026-12-21").

I verified most of the eight questions with source URLs, but some gaps remain and are flagged at the end. Firecrawl scraping worked, but its search endpoint returned empty results on every query, and the Bing and DuckDuckGo fallbacks failed. So I used WebSearch only to find URLs, and fetched and read every page cited below through a self-hosted scraper.

## Project, approach and source

| Project | How it handles the AMBE/IMBE patents | Source |
|---|---|---|
| **mbelib** | ISC source only. Its README "PATENT NOTICE" says the code is "provided for educational purposes only… a written description of how certain voice encoding/decoding algorithms could be implemented. Executable objects… may be covered by one or more patents." | https://github.com/szechyjs/mbelib |
| **mbelib-neo** (now at `arancormonk`; the old `lwvmobile` URL returns 404) | It explicitly drops the educational framing: "educational or research use is not asserted as an exemption." AMBE+2 stays enabled. It ships binary releases plus a full corresponding-source archive. Its patent record (reviewed 2026-10-17) maps claims 1, 42, 60 and 72 of US 8,359,197 to its own files, marks the patent "Active, 2028-05-20", and keeps a watchlist of related patents. It now has a D-STAR AMBE and AMBE+2 **encoder**, whose analysis "follows… TIA-102.BABA chapter 5". | https://raw.githubusercontent.com/arancormonk/mbelib-neo/HEAD/README.md, https://raw.githubusercontent.com/arancormonk/mbelib-neo/HEAD/legal/patents.md |
| **tcd-mbelib-neo-plugin** (reflector transcoder) | Kept **out of the main urfd-ng tree on purpose**: the user has to clone it into place, and it is off until loaded. It cites US 8,359,197 as live and says its European counterparts had lapsed by 2024-03-26. It also notes that DVSI's transcoder patents (US 7,634,399 and others) have expired. | https://raw.githubusercontent.com/jcmerg/tcd-mbelib-neo-plugin/HEAD/README.md |
| **DSD / DSD-FME** | ISC source. The READMEs I fetched have no patent text; they depend on mbelib. | https://github.com/szechyjs/dsd, https://github.com/lwvmobile/dsd-fme |
| **DSD-neo** | Ships binaries for Linux, macOS, Windows and Android. It says licensing "and passing tests do not establish legal clearance" and keeps a separate patent and licensing status file. | https://raw.githubusercontent.com/arancormonk/dsd-neo/HEAD/README.md |
| **DSD+** | Closed-source Windows zip from its own site. The Fast Lane paid tier is closed to new members. The homepage says nothing about patents. | https://www.dsdplus.com/ |
| **md380tools emulator** | Runs TYT's own AMBE code under qemu-user. The repo has no firmware ("Tytera's firmware is of unknown license and is not included"), and the build fetches TYT's original firmware with curl. | https://github.com/travisgoodspeed/md380tools, https://raw.githubusercontent.com/travisgoodspeed/md380tools/master/firmware/Makefile_orig |
| **md380emu** (dynarmic fork) | `download.sh` fetches the vendor zip and checks its SHA-256. **However, the repo itself contains `firmware/d02032-core.img` (128 KB)**, so it does commit part of the firmware. | https://raw.githubusercontent.com/rhgndf/md380emu/HEAD/firmware/download.sh, https://api.github.com/repos/rhgndf/md380emu/contents/firmware |
| **OpenGD77** (the GitHub copy is an archive) | "The CODEC from the original binary is re-used to avoid intellectual property infringement. Distributing the resulting binary is therefore problematic." | https://raw.githubusercontent.com/open-ham/OpenGD77/HEAD/README.md |
| **OpenGD77 STM32 (MD-UV380/RT3S)** | Uses a **donor firmware**: the user supplies the official firmware file with `-s`. The loader checks its SHA-256, decrypts the AMBE section (XOR cipher) and merges it in at flash time. With no donor the result is labelled "FM Only". It refuses to flash the donor file itself. | https://raw.githubusercontent.com/sptq/opengd77-rt3s-experiments/HEAD/MDUV380_firmware/tools/opengd77_stm32_firmware_loader.py, https://raw.githubusercontent.com/sptq/opengd77-rt3s-experiments/HEAD/README.md |
| **OpenD74** | Builds from the user's own Kenwood updater (no Kenwood code is distributed). **AMBE+2 comes from mbelib and mbelib-neo, and the README says it is in `firmware/opend74.patch` "compiled".** IMBE TX works by re-quantizing the D-STAR voice model. The README names US 8,359,197 and says "Check what applies to you." | https://github.com/cspencer49519/OpenD74 |
| **JMBE / SDRTrunk** | Source plus a "JMBE Creator" that builds the jar on the user's machine. The README reuses mbelib's notice word for word, and the wiki says to check the law "before downloading, compiling, using, or DISTRIBUTING compiled versions". | https://github.com/DSheirer/jmbe, https://github.com/DSheirer/sdrtrunk/wiki/JMBE |
| **op25** | GPL-3 fixed-point IMBE encoder and decoder written by Pavel Yazev (2009). The source headers carry no patent note. | https://raw.githubusercontent.com/boatbod/op25/master/op25/gr-op25_repeater/lib/imbe_vocoder/ch_encode.cc |
| **DroidStar** | Supports hardware AMBE (ThumbDV, DV3000 and others). A commit dated 2026-12-10 removed the op25 IMBE copy and added ISC software `mbe/{ambe,ambe2,imbe}`. | https://raw.githubusercontent.com/nostar/DroidStar/HEAD/README.md, https://api.github.com/repos/nostar/DroidStar/commits/53aa878632b5e9329e43fab87ecee768312dcc0f |
| **blip25-mbe** (Rust, MIT) | Published on crates.io. "Educational use"; its AMBE+2 code "unavoidably reads on the claims of US8359197, active until 2028-05-20." | https://docs.rs/crate/blip25-mbe/0.1.0 |
| **M17 / Codec 2** | Codec 2 (LGPL) was chosen for its open licensing; M17 was set up as a fully non-proprietary protocol. | https://en.wikipedia.org/wiki/M17_(amateur_radio) |
| **DVSI** | "For software license information, please contact DVSI." Its public warning targets counterfeit **chips**, not software. | https://dvsinc.com/products/docs.shtml |
| **Patent history** | Wikipedia: "The patent for IMBE has expired." KB9MWR says D-STAR AMBE has been out of patent since December 2017, and the one remaining AMBE+2 patent (filed 2003, granted 2013) runs to 2028. | https://en.wikipedia.org/wiki/Multi-Band_Excitation, https://www.qsl.net/kb9mwr/projects/dv/codec/ambe.html |

## Patterns

1. **"Educational / written description" wording is common, but projects no longer lean on it.** mbelib started it and JMBE copied it word for word. mbelib-neo now says outright that it claims no exemption, and DSD-neo says passing tests do not establish legal clearance. None of these sources argues that the wording is legally effective.
2. **There are three ways to deliver the codec:** (a) the user supplies the vendor's code (OpenGD77 donor firmware, md380 emulators); (b) the user compiles it (JMBE Creator, the tcd plugin as a separate opt-in); (c) the project ships binaries anyway (DSD-neo, mbelib-neo releases, OpenD74, DSD+). The donor model avoids patent questions only because it reuses code the vendor already licensed, and OpenGD77 still calls its binaries "problematic".
3. **Projects now name the exact patent and date.** Recent projects (mbelib-neo, tcd plugin, blip25-mbe, OpenD74) all cite US 8,359,197 and 2028-05-20, and keep dated patent-review files instead of a generic disclaimer.
4. **Shipping IMBE openly after expiry is not clearly documented.** op25 has distributed an IMBE encoder since 2009, before the generally cited expiry. I found no project that explicitly says "we began shipping IMBE when the patents expired."
5. **Codec 2 / M17 is the way to avoid the patent entirely.**

## Uncertain or unverified

- **Enforcement:** I found no DVSI cease-and-desist, lawsuit or GitHub DMCA notice aimed at open-source vocoder code. A search of the GitHub DMCA repo turned up nothing, but GitHub's code-search API needs authentication, so I could not search the repo thoroughly. A DMCA notice is a copyright tool and would not apply to a patent claim anyway. The only DVSI action I found concerns counterfeit chips. The claim that mbelib's authors stayed anonymous to avoid DVSI comes from a secondhand slide deck (AMBE_Exposed.pdf) that I did not open.
- **op25's patent note:** I could not verify it. osmocom.org blocks automated fetches with an Anubis challenge, and the GitHub sources have no patent text.
- **DSD+:** I did not verify any patent statement or how it gets its vocoder; the homepage has none.
- **Patent dates:** The IMBE and D-STAR AMBE expiry dates rest on Wikipedia (one line, no specific patent cited) and a ham blog, not on an official register. mbelib-neo's own dates are from Google Patents, which it says is "not verified against the official register."
- **OpenD74 vs. mbelib-neo:** OpenD74 cites mbelib-neo's documentation for the patent number. I did not check whether OpenD74's compiled patch includes mbelib-neo's AMBE+2 encoder.

This is not legal advice; it reports what the projects did and said.

> **Clean-room note:** the development record held a further section here, a summary of OpenD74's source written by
> a subagent that read that source against `docs/CLEANROOM.md` (recorded there as a breach, 2026-12-21). It is not
> published: nothing from that read may be implemented, and the public tree does not carry it.
