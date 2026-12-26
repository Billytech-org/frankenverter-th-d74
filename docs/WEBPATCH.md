# The web patcher — design, and the one decision that matters

A browser page where a TH-D74 owner supplies **their own** Kenwood updater, receives a patched updater carrying
Frank Mode, and installs it themselves at their own risk. Designed 2026-12-14. Not yet built.

## The decision that changes everything: nothing is uploaded

The obvious implementation is a form that uploads the user's `TH-D74_V111_e.exe` to a server, patches it there and
sends back the result. **Do not build that.** It would mean making a copy of Kenwood's copyrighted firmware on our
infrastructure — a reproduction, however transient — and it would spread further through request logs, CDN caches,
temp files and backups. The whole legal posture of this project is *"we distribute none of Kenwood's code"*, and a
server-side patcher quietly throws that away.

**The patch runs entirely in the user's browser. The firmware never leaves their machine.**

We serve static files only: HTML, JavaScript, WASM, and our own patch payload. There is no upload endpoint, no
backend, no database, nothing to log and nothing to subpoena. The user picks a local file, the page patches it in
memory, and the browser offers the result as a download. This is the same architecture nicsure used for the
RT-950 Pro Web Flasher, and it is both the safer and the cheaper design — static hosting, no server costs, no
request volume to manage.

It is also a *stronger* claim than the usual one. "We never see your firmware" is verifiable by anyone with the
network tab open.

## How it works

The patch chain already exists and is already structured correctly, because `tools/fvupdater.py` was written to
take the stock updater as **input**:

```
fvupdater.py [--rx-only] [--fw FW.bin --manifest M.json] STOCK.exe SEG2.bin|stock OUT.exe
```

The user supplies `STOCK.exe`. We supply `SEG2.bin` (the Frank DSP module) and `FW.bin` (the patched ARM program) —
both **wholly our own code**. Nothing in the payload is Kenwood's.

**Runtime: Pyodide (CPython compiled to WASM).** This is the right choice for a specific reason, not convenience:
it runs `fvupdater.py`, `fvseg.py` and `armpatch.py` *verbatim* — the exact code path that produced the image now
flying on the owner's radio, including every guard in it. A JavaScript or Rust reimplementation would be smaller
and faster and would need its own correctness argument from scratch. The guards are the valuable part:

* every segment of the output must have the same address, size and id as the stock one;
* all addresses must be at or above flash `0x200000`, so the boot program and settings are never touched;
* the stock file must satisfy the check formulas, so a different updater version is **refused rather than guessed at**;
* the output is decoded again and every segment verified before it is handed back.

Those run in the browser unchanged. A patch that fails any of them produces no download.

Cost: Pyodide is a ~6 MB first load, cached thereafter. Acceptable for a thing a user does once.

## The waivers

The owner specified three separate acknowledgements, and a fourth for the public release. They are only worth anything if they are three *different*
things the user actually has to think about, so:

**1. Licence and operating responsibility.** Frank Mode transmits. You need an amateur licence valid for the modes
and frequencies you use; you are the control operator and you alone are responsible for every emission. This
firmware does not and cannot check your licence, your band plan or your local regulations. MCW is not permitted in
144.0–144.1 MHz; digital voice has its own allocations; some modes are not legal in some countries at all.

**2. Damage, warranty and recovery.** This modifies your radio's firmware. It voids your warranty. It is not
endorsed by, affiliated with or supported by JVCKENWOOD. It may render the radio unusable.
*Stated accurately, because overstating risk is its own kind of dishonesty:* the updater never writes below flash
`0x200000`, the boot program and FldmLoader live below that, and programming mode (**PTT + 1 at power-on**) remains
available — so a bad main firmware is normally recoverable by re-flashing Kenwood's stock updater. "Normally" is
not "always", we have not tested every failure, and recovery is entirely your responsibility.

**3. Copyright and patents.** You supply your own firmware and you confirm you obtained it lawfully from Kenwood.
We distribute no Kenwood code; the patch payload is wholly our own. Separately: AMBE+2 voice coding is covered by
**US 8,359,197, which is active until 2028-05-20**. A clean-room implementation avoids the copyright question and
**not** the patent question. Whether you may use AMBE+2 voice in your jurisdiction is yours to assess. We do not
advise you on it. **DECIDED (owner, 2026-12-21): the payload includes the AMBE+2 coder** - a distributed AMBE+2
binary, with waiver 3 saying so, naming the patent and stating that no patent licence comes with it.

**4. Your install is your responsibility (added 2026-12-22, owner, for the public release).** You install at your
own risk. You alone are responsible for your radio, the firmware you put on it, the install, its recovery and
everything you transmit. The author owes no support. You have read and accept the FrankenVerter Personal-Use
Licence (`LICENSE`, served beside the page as `web/LICENSE.txt` and linked from the box; `test_fvweb.py` holds the
two byte-identical). The build record names this waiver with its own acceptance time, like the other three.

Each gets its own checkbox, unchecked by default, with the full text visible — not behind a link, not pre-ticked,
and no "accept all" button. The Patch button stays disabled until all four are ticked and a file is chosen (and,
since the wizard, W3 in `docs/WIZARD.md`, until a backup of the radio has passed the page's check).

## What a waiver does not do — say this to the owner, not to the user

Three checkboxes are risk *reduction*, not immunity, and it would be dishonest to present them as a shield:

* Clickwrap warranty disclaimers are **generally** enforceable in the US and much of the EU. Consumer-protection
  law in some jurisdictions limits how far they go, and a few void them outright.
* They bind **only the user who clicks**. They do not bind a third party the user interferes with, and a regulator
  investigating an illegal transmission has no interest in our checkbox.
* They do not create a patent licence. If AMBE+2 use is infringing in some jurisdiction, a user's acknowledgement
  does not fix that for them or for us.

The real protection is architectural, and we already have most of it: **distribute no Kenwood code**, **run nothing
server-side**, **say plainly that the payload carries an AMBE+2 binary** (decided 2026-12-21), **make no claim of fitness for any purpose**, and keep the project
plainly non-commercial and amateur. The waivers sit on top of that. Getting the architecture right matters far more
than the wording, which is why the no-upload decision above is the important one.

This is engineering judgement, not legal advice. If the patcher is going to be public and findable, one hour of an
actual attorney's time on the three texts is money well spent.

## Scope boundaries

* **The patcher patches. It does not flash.** The user runs the patched updater themselves on Windows, exactly as
  they would run Kenwood's. Web Serial flashing is technically possible — nicsure does it for the RT-950 — but it
  would mean us driving the write protocol, which moves the brick risk from the user's tool to ours. Not in v1.
* **No telemetry, no analytics, no error reporting.** A page that promises the firmware never leaves the machine
  must not then phone home about it.
* **Version-locked.** V1.11 only at first. The guards refuse anything else rather than guessing, which is the
  correct behaviour and should be surfaced as a clear message, not a crash.
* **Reproducible.** Publish the payload's SHA-256 and let the user verify the patched output against a published
  hash for their stock input. That is what makes "wholly our own code" checkable rather than asserted.

## Two variants (2026-12-26)

`payload/patch.*` is the standard ARM patch; `payload/sky/patch.*` is the same sources built with `FV_SKYCMD=1` (Sky Command,
Menus 657-659). The DSP module is shared. The box in step 3c (`#sky`, off by default, excludes *Receive only*) picks the manifest in
`fvweb.patch(sky=True)`; every check of the tools runs on the chosen one. `make web-payload` builds both, `webrecord.py` refuses a
standard patch that carries Sky Command or a Sky patch that does not, and `BUILD.json` hashes all five files.

## Build order

1. Get `fvupdater.py` + `fvseg.py` + `armpatch.py` running under Pyodide headlessly, patching a known stock input to
   a known output hash. This is the whole technical risk; do it before any UI.
2. Minimal UI: file picker, three waivers, patch, download, and the guard failures surfaced as readable messages.
3. Hash verification and the reproducibility page.
4. Only then: polish. Payload decided 2026-12-21: with the AMBE+2 coder (see section *Payload, fixed 2026-12-21*).

---

# Implementation note — built 2026-12-15, in `web/`, not deployed

The design above was implemented as written. Nothing was redesigned; two things in it turned out to be
inaccurate, and both are corrected below rather than quietly worked around. **Nothing is published:
there is no remote, nothing was pushed, and the page has only ever been served on `127.0.0.1`.**

## What is there

| Path | What it is | Committed |
|---|---|---|
| `web/index.html`, `web/style.css`, `web/app.js` | the page: the three waivers, the gate, the file picker, the two downloads | yes |
| `web/patch-worker.js` | Pyodide in a Web Worker; fetches the tools and the payload once, writes them into the in-memory filesystem, drives `fvweb.py` | yes |
| `web/py/fvweb.py` | the orchestration layer: sets `sys.argv` and calls each tool's own `main()`, as a shell would | yes |
| `web/serve.py` | a local static server with the MIME types a module worker and WASM need, and a strict CSP | yes |
| `web/tests/make_fixture.py` | builds a **synthetic** TH-D74-shaped updater that satisfies the real check formulas and the real ARM manifest, plus twelve deliberately broken variants | yes |
| `web/tests/test_fvweb.py` | 24 tests, native CPython, synthetic fixtures only | yes |
| `web/tests/test_browser.py` | drives the page in headless Chromium: the gate, the refusals, a full patch, and the network log | yes |
| `web/tools/sync-payload.sh` | refills `web/payload/` from `tools/` and `build/` | yes |
| `web/radio.js`, `web/readonly.js`, `web/radio-worker.js`, `web/py/fvradio.py` | step 8 (was section 6), *Your radio now*: reads the radio over WebSerial, read only (`docs/WIZARD.md`, W2) | yes |
| `web/tests/test_radio_browser.py` | drives section 6 in headless Chromium against a mock `navigator.serial` | yes |
| `web/wizard.js`, `tools/fvd74.py` | the install wizard's steps 1, 2, 6 and 7: details, the backup check (the Patch button's fourth gate), the `.d74` settings file, the hotspot sheet (`docs/WIZARD.md`, W3) | yes |
| `web/tests/test_wizard_browser.py` | drives the whole wizard in headless Chromium with synthetic backups and a mock radio | yes |
| `web/payload/` | `fv_hook.out`, `patch.bin`, `patch.json`, and verbatim copies of the four tool scripts | **no — ignored** |
| `web/vendor/pyodide/` | Pyodide 314.0.8, 13 MB served (6 files), from the npm registry | **no — ignored** |

Pyodide is pinned here because `web/vendor/` is ignored and the version would otherwise be recorded nowhere:
**`pyodide@314.0.8`**, `npm pack pyodide`, tarball sha256
`9a52704e0ae5b07aaacb8e4fed9f1658e8024694a078695ea45ac79dee4cefcb`. Six files are served from it:
`pyodide.mjs`, `pyodide.asm.mjs`, `pyodide.asm.wasm`, `python_stdlib.zip`, `pyodide-lock.json`,
`package.json`. (Fetched from the npm registry rather than through a web scraper: Firecrawl returns rendered
pages, not a 6.5 MB tarball of WebAssembly.)

## Correction 1: the payload cannot be `SEG2.bin` and `FW.bin`

Above, the design says *"We supply `SEG2.bin` (the Frank DSP module) and `FW.bin` (the patched ARM program)
— both **wholly our own code**. Nothing in the payload is Kenwood's."*

**That is not what those two files are.** `tools/fvseg.py` produces `SEG2.bin` by inserting our module into a
copy of **Kenwood's** 1 MiB DSP program, and `tools/armpatch.py` produces `FW.bin` by inserting our blob into a
copy of **Kenwood's** 2.5 MiB ARM program. Shipping either from a web page would be distributing 3.5 MB of
Kenwood's firmware to every visitor — exactly the thing the no-upload decision exists to avoid, arriving from
the other direction. The error is in the description, not in the tools: both have always taken the stock image
as *input*, which is why the fix is free.

So the browser runs **all three** tools, in `tools/mkupdaters.sh`'s own order, deriving both intermediates from
the user's own file:

```
            user's TH-D74_V111_e.exe
                     |
   fvupdater.decode / segments / image        (their file, parsed by the tool's own parser)
         |                         |
   stock segment 2          stock FIRMWARE + banner
         |                         |
   fvseg.py + fv_hook.out    armpatch.apply + patch.json/patch.bin
         |                         |
   SEG2.frank.bin             FW.bin
         \_________   ________/
                   \ /
      fvupdater.py --fw FW.bin --manifest patch.json  STOCK.exe  SEG2.frank.bin  OUT.exe
```

`fvupdater.py` then re-derives `FW.bin` from the manifest itself and refuses unless ours is byte-identical, so
the one step taken as a function call rather than a subprocess is still checked by the tool that matters.

**The payload is therefore `fv_hook.out` (659 KB), `patch.bin` (1,122,072 B) and `patch.json` (7 KB).** The
first two are wholly our own compiled code. The third is ours too, with one exception worth stating plainly
rather than rounding away: its 78 `sites` quote **262 bytes of Kenwood's own instructions** as the bytes each
site must find before it will patch anything. That is what version-locks the patch, it is unavoidable in a
patch manifest, and 262 bytes of matched opcodes is as *de minimis* as this gets — but "nothing in the payload
is Kenwood's" was not true, and the page now says so in waiver 3 instead of claiming otherwise.

It is also the reason `web/payload/` is `.gitignore`d rather than committed.

## Correction 2: the three waivers are three, and the record proves it

Implemented as specified — three checkboxes, none pre-ticked, full text visible, no "accept all", control
disabled until all three. Two things were added that the design did not call for:

* **the acceptance is recorded in the output.** Each tick is timestamped separately when it is made, and all
  three timestamps go into a `build-record.txt` the user downloads beside the `.exe`, together with the input
  and output sha256, the segment table, and every line the tools printed. Untick a box and its timestamp is
  dropped, so the record cannot outlive the acceptance.
* the record repeats this document's own framing to the *user*, not only to the owner: *"Accepting a waiver
  reduces risk. It is not immunity, and it is not legal advice."* Overstating what a checkbox buys would be the
  same kind of dishonesty the damage waiver was careful to avoid.

`web/tests/test_browser.py` walks all sixteen combinations of the four boxes (eight of three before waiver 4) and asserts the button is enabled
for exactly one of them, then unticks each in turn and asserts it locks again.

## Pyodide: the tools run verbatim, and needed no changes

This was the whole technical risk and it is retired. `fvupdater.py`, `fvseg.py`, `armpatch.py` and `armfw.py`
run **unmodified** under Pyodide 314.0.8 (CPython 3.14.2 on WebAssembly). No shim, no monkey-patch, no vendored
fork — `tests/test_fvweb.py` holds `web/payload/tools/*.py` byte-for-byte against `tools/*.py` so the page can
never drift from the tested code. Everything they need is there: `argparse`, `struct`, `re`, `json`,
`hashlib`, `tempfile.mkstemp`, `os.replace`, `os.umask`, `os.chmod` and `os.path.samefile` all behave on
Pyodide's in-memory filesystem, including `armpatch.write_atomic`'s temp-file-and-rename.

**Measured, on the real 19,713,024-byte V1.11 updater:**

| | native CPython 3.14 | headless Chromium, Pyodide |
|---|---|---|
| whole chain | 25 s | **43 s** |
| output | `3e519feb9d2f44ec792c3aeb930412e6d1422782ae053920a1797b3450a43a9d` | **the same bytes** |

1.7× slower than native, not the 4× that was feared. Pyodide loads in about 4 s on top of that, once, and the
synthetic fixture (7.7 MB) goes through in 17 s.

The cost is dominated by `decode()` and `encode()`, which walk 19.5 MB of hex text a byte at a time in pure
Python, three times (the input, the re-encode, and the decode of the finished copy that checks it). That is the
price of running the guards rather than reimplementing them, it is paid once per radio, and the work happens in
a Web Worker so the page never freezes. **Do not optimise this by rewriting the decoder.** If it ever has to be
faster, memoise `decode` on identical input bytes — it is a pure function and that removes one of the three
passes without touching a line of the tools.

Memory is the real constraint, not time. The native run's peak RSS is **609 MB**, measured: 434,478 decoded
tokens is a large Python object graph and it exists twice during the final check. The browser figure was *not*
measured — Chromium will not report per-tab memory without cross-origin isolation, which this page deliberately
does not ask for — but it will be of that order. A 64-bit desktop browser handles it; a phone will not, and the
page says so when the allocation fails rather than dying silently. The out-of-memory path has never been seen
to fire.

## Evidence

Headless Chromium (`/usr/bin/chromium`, Playwright's own browsers are not installed), served from
`http://127.0.0.1:8787`:

* **a real end-to-end patch.** The owner's own `TH-D74_V111_e.exe` was chosen through the page's file picker —
  read off disk by the browser, never served, never uploaded — patched entirely in the tab, and downloaded.
  The downloaded file is **byte-identical** to the native reference run. Its FIRMWARE and DSP segments were
  separately pulled back out with `TH-D74/tools/extract_updater.py` and matched the intended images exactly,
  which is `tools/mkupdaters.sh`'s own `FIRMWARE-OK` / `DSP-OK` check done by a third code path.
* **a synthetic end-to-end patch**, same comparison, with no Kenwood file anywhere in it. This is the one that
  can run in CI. The receive-only build goes through the browser the same way and produces a different file,
  also matching its own native reference.
* **the no-upload claim, checked rather than asserted.** Every request the page made during a full session was
  recorded: 17 GETs, all to the origin, none with a body, nothing after the payload has loaded. The test fails
  if any request is a POST, carries a body, or leaves the origin.
* the page runs under a CSP of `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self';
  form-action 'none'`, so there is no code path by which it *could* send the firmware anywhere. The page was
  developed and tested under it, and it is strict enough that Playwright's own `eval`-based waits are blocked
  by it. **It is sent by `web/serve.py`, which is a local development server** — whatever eventually hosts this
  has to send those headers itself, and that belongs on the deployment checklist rather than in the page.

## What the refusals say

Every one of these is the tool's own wording, passed through with its prefix stripped and the stage named.
`web/tests/make_fixture.py --break` produces a fixture for each, and `test_fvweb.py` asserts the text:

| What the user did | What they are told |
|---|---|
| picked the `.zip`, an installer, or anything else | *this file is not a TH-D74 firmware updater (no resource after 'TH-D74 Firmware Updater')* — plus what to look for instead |
| **picked a different firmware version** | *the input FIRMWARE is not the manifest's V1.11.000 (CA / CB differ)* — plus *"Your file's FIRMWARE says V1.10.000; this patch is built for V1.11.000 … the tool refuses rather than guessing at a firmware it does not know"* |
| version text does not match but the sums do | *the input FIRMWARE's version text at 0xA0 is b'V1.10.000', not the manifest's 'V1.11.000'* |
| a firmware whose bytes have been altered at a patch site | *site 0xC0000264: stock bytes differ* |
| an updater that writes below flash 0x200000 | *the stock file writes below flash 0x200000 (0x60100000): not an updater this tool knows* |
| an updater with no DSP segment | *no segment at 0x60E00000: this updater has no DSP segment* |
| an updater whose own checksums do not follow V1.11's rules | *stock FC is not CB(FIRMWARE) + CA(IMAGE) + CA(DSP)*, *stock check-byte record is not FC*, *stock DSP CB/CA is not the word sum*, *stock FIRMWARE CA / CB do not follow the word-sum rule* |
| something our own code got wrong | *"The patcher broke … This is a fault in the page, not a refusal by the tools, and it is not a diagnosis of your file"* — a crash is never dressed up as a verdict on the user's firmware |

In every case there is no download. The gap the layer had to fill itself is narrow and documented in
`web/py/fvweb.py`: a file with no firmware resource has nothing to extract, so the web layer speaks first and
quotes the refusal `fvupdater.py` would have given. A test counts the `raise Refused` sites so a new check
cannot be added here without somebody noticing.

## Against the build order above

1. **Done.** The tools run under Pyodide verbatim and reproduce the native output hash.
2. **Done.** File picker, three waivers, patch, download, readable refusals.
3. **Half.** The page publishes the sha256 of `patch.bin` and `fv_hook.out`, and the build record carries the
   input and output hashes, so a user can prove what they ran. There is no published table of *stock input →
   expected output* hashes, because that table has nowhere to live until something is published.
4. **Payload done 2026-12-21** (with the AMBE+2 coder, owner's decision); polish not started.

## Payload, fixed 2026-12-21

Three faults in how `web/payload/` was filled, all fixed:

* **Stale.** The copy dated from 2026-12-15, a week of features behind. Nothing noticed, because nothing recorded
  what the payload was.
* **Wrong DSP build.** `sync-payload.sh` took `build/hook/fv_hook.out`, the plain module; the release packaged by
  `tools/mkupdaters.sh --cwrx` is the CW receiver build in `build/hook-cw`. Now the default (`FV_WEB_HOOK` overrides).
* **RadioID data could ship.** `patch.bin` carries the call-sign table, and whatever `FV_CS_CSV` named at build time
  went into it - the fixture, or a real RadioID download. The owner decided 2026-12-20 that RadioID data is each
  user's to supply, so a distributed payload must have an empty table (`FV_CS_CSV=none`, `tools/fvcs.py` `EMPTY`).

The payload is now built only by **`make web-payload`**: the release DSP module (`FVCWRX=1`, AMBE+2 included unless
`FV_NO_AMBE2=1`), the ARM patch with `FV_CS_CSV=none FV_NXDN_CSV=none` (the NXDN table, 2026-12-22, is empty too), then `tools/webrecord.py` writes `build/web/BUILD.json` -
commit, clean tree or not, DSP variant, AMBE+2 present, call-sign count, sha256 of every file - each **read from the
build** (symbols in the module's map; the call-sign directory read out of `patch.bin`), not from the flags that were
meant to produce it. `sync-payload.sh` and `--check` refuse a payload without that record, with a non-empty
call-sign table, or with a non-release DSP module. The page shows the record (*built from*, *AMBE+2 coder*,
*call-sign table*), and waiver 3 now says the payload contains the AMBE+2 coder. Web users get caller ID as DMR / NXDN
id numbers; call signs need a source build with their own RadioID files (`user.csv`, `nxdn.csv`).

Verified 2026-12-21 on commit `8bbc321`: `web/tests/test_fvweb.py` 24/24; `web/tests/test_browser.py` in headless
Chromium, **55/55 with the real Kenwood V1.11 updater** (`--stock`): patched in the browser in 42 s, and the download
is byte-identical to the native chain (`da437d83...`). No request left the origin, none was a POST.

## Not done, and known

* **Not deployed, not published, no remote, no push.** `docs/PREPUB_AUDIT.md` governs; publication comes from a
  fresh repository and from the owner's own gate.
* **Only ever driven in Chromium.** Not tested in Firefox or Safari. Module workers and `FS.readFile` are
  standard, but "should work" is not "was seen to work".
* **The browser's memory use was never measured**, only the native run's 609 MB, and the out-of-memory path
  has never been seen to fire.
* The page is in English only, and the licence text it should carry is still `docs/LICENSE_DECISIONS.md`'s
  open question — the footer disclaims warranty and association, which is not the same as a licence.
