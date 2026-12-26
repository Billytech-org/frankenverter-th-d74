# The public download: what it does, what it does not, and why

Written 2026-12-23 at the owner's request. **This is the one table.** `docs/PUBLIC.md`, `docs/MANUAL.md` §1.2,
`docs/INSTALL_GUIDE.md`, the publication tree's `README.md` and the wizard page (`web/index.html`, section
*What this download does and does not do*) carry copies of it. Change it here first, then the copies.

"The public download" means the install wizard's payload on billytech.org and a build from the public source
without your own RadioID files. The owner's personal image differs only in the rows marked **No** and in the boot
picture: he builds it with his own RadioID downloads (`tools/mkupdaters.sh`, `docs/CALLERID.md` §6.1-6.2), and
nobody else may receive it.

| Feature | Public download | Why, and how to get it |
|---|---|---|
| Receive and transmit DMR, P25, NXDN, YSF, M17 | **Yes**, all five | |
| AMBE+2 voice (DMR, YSF, NXDN) | **Yes**, included | We wrote the coder from the patent's published text. US 8,359,197 runs until 2028-05-20 and no patent licence comes with the coder, so using it is your decision. |
| P25 and M17 voice | **Yes** | |
| Call signs on the call screen, DMR and P25 | **No**: you see the id number | RadioID's terms forbid re-publishing their data, so the download carries none of it. Download your own `user.csv` from RadioID and build from source. |
| Call signs, NXDN | **No**: you see the id number | The same RadioID terms. Build from source with your own `nxdn.csv`. |
| Call signs, YSF and M17 | **Yes** | The caller's radio sends its call sign in the signal. |
| Country flag, DMR and P25 | **Yes** | The id's first three digits are the country code. No data needed. |
| Country flag, YSF and M17 (Wires-X rooms too) | **Yes** | Frank reads the call-sign prefix against the ITU's public table of call-sign series. |
| Country flag, NXDN | **Only with your own RadioID NXDN list** | An NXDN id carries no country. Your list supplies it. If the list gives a call sign without a country, Frank uses the call sign's prefix. |
| Favourites and talkgroups | **Yes** | |
| Wires-X | **Yes** | |
| Sky Command (work an HF station) | **Only if you tick it** | Experimental: seen working in the emulator, not on a real radio yet. Menus 657-659; see the Sky Command supplement (`docs/SKYCOMMAND_MANUAL.md`). |
| Boot picture | **Kenwood's stock picture** | The page patches the firmware and leaves the picture alone. For your own picture, build from source with `tools/mkupdaters.sh --splash`. |
| TH-D74 emulator | **Not in this download** | The emulator is a separate project with its own download, not yet published. You bring your own Kenwood updater for it too. |
| Writing settings to the radio over USB (wizard step 6) | **Chrome or Edge only** | The page talks to the radio through WebSerial, and Firefox and Safari lack it. In those browsers the page makes a settings file you load with Menu 810. |
| Kenwood code, uploads, a server | **Never** | You supply Kenwood's updater and the page patches it in your browser tab. It uploads nothing, and no server sits behind it. |
| Licence | **Personal use** | You may build, install and run it on radios you own, and send changes back. You may not share builds, or use it commercially without written permission. You operate under your own licence, call sign and ids. `LICENSE` has the full text. |

Sources for the rows: RadioID's terms, `docs/CALLERID.md` §6.1 (the licence note) and `docs/LICENSE_DECISIONS.md`
"Settled 2026-12-20"; the country rules, `docs/CALLERID.md` §4 and §6.3; the patent, `docs/PUBLIC.md`; the
browser limit, `docs/WIZARD.md` and `docs/INSTALL_GUIDE.md` *Firefox or Safari*; the licence, `LICENSE` and
`docs/LICENSE_DECISIONS.md`.
