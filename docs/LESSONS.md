# Lessons learned (running)

New entries go at the top as issues occur. Each entry has the date, what went wrong or surprised us, why, and the
rule to follow now. Emulator and tooling lessons are in the TH-D74 repo (`log/LESSONS_LEARNED.md`).

---

## Correct the host's record rather than add one beside it (2026-12-16)

Frank rides the D-STAR transmitter, so every Frank key-up already made the firmware write a QSO line - with
`DV` in the Mode column, the D-STAR route in Caller and Called, and the Frank mark `FRANK  G` in RPT2. The
obvious fix was a TX record of our own with the right fields in it. That would have been wrong: the owner's
log would then have **two lines for every transmission**, one right and one wrong, and no logging program
would know which to keep.

The fix that works is to correct the line the firmware is already writing, in the gap between its builder and
its writer. It cost one hook and about fifty instructions, it inherits every column we would otherwise have
had to fill (the date, the frequency, the RF power, the S meter), and it cannot produce a duplicate because
there is only ever one line.

Two details made it safe rather than merely small. The hook site is **the one `BL` in the whole image that
reaches `0xC00455D0`** - checked by scanning seg0 for every encoding of that branch, not assumed - so it can
touch nothing but a QSO line. And the stash that tells it what the key-up really was is **spent where it is
used** and cleared at every PTT, so a stock transmission after a Frank one can never inherit a Frank mode.

**How to apply.** When the system we are patching already emits a record that is nearly right, change that
record. A second record is not an addition, it is a contradiction. Before hooking a call, count its callers.

## An empty column can be the right answer (2026-12-16)

The same day's open list said Frank's records "still carry no S meter and no RF power", as though both were
gaps to close. Only one of them was. **RF Power describes a transmission**, and every record Frank writes
itself is a reception; filling it would have put the operator's own power setting in a column a reader would
take as a fact about the contact heard. It is left empty, and the reason is written into `src/fv_qso.h` next
to the code that leaves it empty, so nobody closes the "gap" later.

The S meter was a real gap and was filled - through the radio's own `0xC0062D90`, the function the CAT `SM`
command uses, rather than by reading the byte it reads, because the byte's index depends on which receiver
band B is using and that is Kenwood's business to know. The range came free with it: Kenwood's own formatter
is `level * 2 + 0x2F`, which means a level above 5 would print punctuation into Kenwood's own log, so the
scale cannot go higher. **The formula proved the range that the emulator could not** - its S-meter reads full
scale whatever it hears.

**How to apply.** Before filling a field because it is empty, ask what a reader will believe it means. And
when a value's range cannot be measured, look at what the existing code would do with an out-of-range value:
code that would break is code that proves the range.

## "There is no path" meant "no path of ours" (2026-12-16)

The owner asked three times for contacts on the microSD card. Each time the answer was a careful explanation of
why there is no card write path: the controller is modelled, the import/export dispatch is located, the trail
stops at task 18, whose file code has never been disassembled. `docs/LOGGING.md` had a whole section on the
routes, priced worst-first, and the cheapest of them was still a reverse-engineering project.

Every word of that was true and the conclusion was wrong. **The radio already writes a QSO log to the card** -
`KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv`, one line per contact, whenever Menu 180 is On. Our own TH-D74
journey chapter 29 §6 describes it, with the file name, the format, the behaviour on a full card and the
observation that a Frank call leaves only the TX line. That chapter is the evidence that the feature exists
and that Frank is the only thing missing from it. The whole job turned out to be **one message** the firmware
already posts: fill a 222-byte record and hand it to task 18 with the command the stock logger uses.

The error was in the question. "Can we write to the card" was answered as "can we, Frank, drive the card",
which is a question about our capabilities, and the answer is no. The question the owner was asking was "can
the contacts end up in a file on the card", which is a question about the radio, and the answer was yes all
along.

**How to apply.** When a capability is missing, ask first whether the host system already has it and what
would have to be true for it to use our data. Search our own notes for the feature by its USER-visible name
(`QSO_LOG`, the menu item), not by the mechanism we imagined needing (FAT, block driver, task 18). And when a
request comes back a third time, re-derive the answer instead of restating it: three askings is the signal
that the answer is about the wrong thing.

## A detector that decodes noise is harmless on screen and ruinous in a log (2026-12-16)

The first emulator run of the card writer worked perfectly and produced a disaster: **184 records around one
real call**, 183 of them `E E E E E E E E E`. The CW decoder is a tone detector on the speaker; with the
squelch open on a YSF call it hears noise, noise slices into dits, and dits decode as `E`. The contact rule -
"log the line when it stops growing" - then fired about ten times a second.

Nothing was wrong with the decoder, the writer, or the rule. What was wrong was that an output which is
*advisory* on the screen became *authoritative* in a file. A junk line on the glass costs the operator a
glance; a junk line in the log costs them their log, and on a real card it would be megabytes of it.

The fix is a gate the feature already justified elsewhere: a CW record needs band B actually in CW. `docs/CW.md`
§5 had long said the detector only works properly with band B in CW or SSB - the same fact, never applied to
the logger because the logger was written before the card existed.

**How to apply.** When an existing signal gets a new consumer, re-ask what its false positives cost *there*.
A rate that is invisible in one place (10 Hz on a display) is the whole story in another (10 records a second
in a file). Look for an existing statement of the signal's valid conditions before inventing a filter.

## Kenwood had already written the non-blocking version (2026-12-16)

`0xC003BADA`, the firmware's own "append to the QSO log", allocates its message with `0xC001C612`, whose
timeout argument is **−1**: with an empty message pool it blocks forever. Frank's log tick runs inside task
15's ADC scan, and TH-D74 journey chapter 29 found that SD housekeeping (task 13) stalls when task 15 stops
answering. Calling the stock writer directly would have put the one failure this code must not cause right in
the middle of it.

Four halfwords away sit `0xC001C648` and `0xC001C4F2` - the same two calls with the timeout set to 0 instead,
each a copy of its twin with one instruction changed. Kenwood calls them from task 26, for the same reason we
needed them. Finding them took one look at the instructions either side of the blocking pair.

**How to apply.** Before writing a non-blocking version of a stock call, disassemble its neighbours. An RTOS
wrapper that takes a timeout is usually generated in a family - wait-forever, wait-zero, wait-n - and the
family lives together. The same habit applies to any stock helper: the variant you need is more often beside
the one you found than absent.

## The same screen, both ways round, on both images (2026-12-16)

`b_menu`'s M22 opens five stock menu items on the patched image and on Kenwood's, and requires the two to be
pixel-identical below the status bar - the check that says the patch has not disturbed a menu it does not own.
Item **120, SSB High Cut**, failed: the stock image showed `2.4 kHz` and the patched image showed a bare `kHz`.
That reads as a patch regression in a stock menu, which is about as alarming as this gate gets.

It is not one. Every run of this gate the repository has kept was compared by hash:

| | 12-10 | 12-11 | 12-15 | 12-16 |
|---|---|---|---|---|
| stock (reference) | `2.4 kHz` | `2.4 kHz` | **blank** | `2.4 kHz` |
| patched | `2.4 kHz` | `2.4 kHz` | `2.4 kHz` | **blank** |

**Both images have produced both screens.** The cause is the display rule this repo already knows: the display
task draws an element when its *state* changes and at no other time, so a value screen does not reliably paint
its value on entry - confirmed separately the same day on Menu 170, where the stored pitch index was 4, the
screen said `Hz` with no number for six seconds, and one `UP` press made `900 Hz` appear and stay. The *stock*
image does it too, which is the whole point.

The check is kept and still photographed; item 120 now reports a mismatch as a warning naming this entry
instead of failing. The other four are a list, two toggles and Reset, and none of them has ever differed.

**How to apply.** Before treating a pixel comparison as a regression, ask whether the thing being compared is
*deterministic*, and answer it from the runs already on disk rather than from one more run. Two minutes of
`md5sum` over four months of screenshots turned "the patch breaks a stock menu" into "this check cannot tell".
And a firmware that only redraws on a state change will defeat any screenshot test that does not force the
transition it wants to photograph - that is the same rule that produced the CW line's deduplicated-post bug.


---

## `timeout 10 sudo X` leaves X running for ever (2026-12-16)

A config probe on the owner's hotspot was wrapped in `timeout 10 sudo /usr/local/bin/DGIdGateway ...` on
2026-12-15 at 18:27. `timeout` killed `sudo`; the daemon `sudo` had already forked was not its child to kill,
and it was still running **twenty-two hours later**, polling MMDVMHost on a port MMDVMHost rejects and writing
`YSF, packet received from an invalid source` into the owner's log every five seconds - 1,337 lines in three
minutes when it was finally noticed.

**How to apply.** `timeout` bounds the process it starts and nothing that process forks. Any probe that goes
through `sudo`, `nohup`, a shell `&`, or a daemon that backgrounds itself needs `pkill -f` on the way out and a
check that the `pkill` worked - on someone else's machine, doubly so. Note also what hid it: the log line it
produced was about YSF and looked like a radio problem, so it read as background noise from the work in hand
rather than as a process nobody had stopped.

---

## A zero that means "it never arrived" and a zero that means "it never left" (2026-12-16)

The seeded-receive battery reported 0 frames decoded in all four modes. The hotspot's own log for the same
seconds said the opposite: 8.1 seconds, 0 % packet loss, BER 0.0 %, and no RF-queue overflow, which together
mean MMDVMHost handed every frame to the modem and the modem took them at the rate it should.

Both are true, and neither says where the signal stopped. The S-meter settles it in two readings that cost a
minute: **S 0 on the hotspot's own frequency through a deliberate 12-second transmission**, then **S 5 on two
FM broadcast stations** on the same receiver minutes later. The first alone is ambiguous - a deaf radio and a
silent transmitter produce the same 0. The second turns it into a measurement.

**How to apply.** When a link is dead, the cheapest discriminator is a *known-good* input to the same stage.
Do not reason from the transmitter's own report of itself: MMDVMHost reporting a clean transmission is a
statement about its queue, not about the air. And prefer the instrument that is already in the radio - the
S-meter answered in a minute what a packet count could not answer at all.

---

## A skipped test can report `ok` (2026-12-16)

`postflash.py --stages tx` printed `[ok  ] tx    0 of 0 modes heard by the hotspot` - because every mode was
skipped, so none of them failed. The skip itself was right: transmit leaves the route on Auto, which picks the
mode heard most recently, so with receive dead there is no mode to answer in and keying would prove nothing.
The reporting was not. In a table of green rows, that line reads as a pass.

**How to apply.** `all(x)` over an empty list is `True`, and a stage that can legitimately test nothing must
say *skipped*, not *ok*. Worth checking any harness whose verdict is "none of them failed".


---

## The emulator predicted the right place and the wrong thing (2026-12-16)

`docs/CWDISPLAY.md` carried an open question for days: with band B in CW and no signal, the emulator filled the
strip with `E E E E E` — single dits — and the entry said a real radio might do the same, in which case the
line would need a **signal gate**: draw only while the decoder is some margin above the floor. A threshold
nobody had a number for, which is why none was invented.

The radio answered on its first morning, and the answer was not dits. With the squelch open the slicer
**latched**: `key DOWN` on every poll for 21 s, a huge unmoving `margin`, `windows` advancing normally, `lost`
0, and the line frozen at the first two characters it decoded. The fix was not a gate and had nothing to do
with thresholds — it was a watchdog on how long a single mark may run, which is a number the decoder's own
slowest dah gives you for free.

The emulator was right that the strip would show *something* on an open squelch, and wrong about what, and the
difference between those two was an entire class of fix. Its detector runs on near-silence
(`b_cwaudio.py`: band B's detector stream is four orders of magnitude below FM's for the same chirp), so its
noise is not the radio's noise, and a decoder's behaviour **is** a function of its noise.

**How to apply.** When an emulator cannot carry the input a stage consumes, it can tell you that stage runs; it
cannot tell you what that stage will decide. Write the open question down as "unknown", which this one was —
but do not let a plausible emulator answer pre-shape the fix. The place a fix was being held for was not the
place the fix went.

---

## A reply parser that raises on an older device is worse than one that says "unknown" (2026-12-16)

`FK C` grew a `stuck` field, moving the decoded line four characters right. The first parser read the new
layout unconditionally, with a comment arguing the case: guessing from content is unsound, because `DEAD` and
`ABC1` are valid hex and `DE` is the most likely thing a CW decoder ever sees, so "a wrong answer that
announces itself beats a wrong answer that looks right".

That reasoning was sound about the ambiguity and wrong about the remedy. The announcement it chose was a
`ValueError` out of `int(..., 16)`, which is not a diagnosis — it is the tool dying on a radio that is working
perfectly. It surfaced immediately on three existing test fixtures, and the same crash would have met any older
image. The parser now reports `stuck` as **None**, printed `-`: unknown, which is true, rather than 0, which
would be a claim. The misread it cannot avoid is written down as a test of its own (`DEAD AIR` → `0xDEAD`), so
the limit is a known cost rather than a surprise.

**How to apply.** When a wire format grows a field, the old format does not stop existing. There are three
options, not two: read it right, read it wrong, or **say you do not know**. The third is almost always
available and almost always better than either of the first two — and a crash is the second one wearing a hat.

---

## The display-mode byte is not a map of the menus, and a test helper should not need one (2026-12-16)

Three emulator gates share a `leave()` that walks back to the main screen: press `MENU`, except on display mode
**8**, which is a text editor, where `ENT` is what steps out. It was written against Kenwood's own menus and it
is correct about them. On Menu 670 — Frank's NXDN id, one of our own numeric editors — it loops forever: that
editor reports mode **1**, and `MENU` on it does nothing at all. The photographer took a perfectly good picture
of Menu 670 and then failed its own check about it.

Measured: main 0, menu root 5, page list 1, item list 4, Frank's numeric editor **1**, Kenwood's text editor 8.
Note that 1 is two different things depending on where you are, which is the point — the byte is not a key into
a table of screen kinds, and the table nobody has all of is not worth completing for a test helper.

The helper now presses `MENU`, and presses `ENT` only if the screen **did not move**. That is true of every
editor whatever number it reports, and it cannot loop: `ENT` either opens something, and `MENU` gets another
go, or it stores and steps out.

**How to apply.** Prefer "did the thing I tried work?" over "what kind of thing am I looking at?" when the
second needs a map you only partly have. The observation is cheaper than the taxonomy and it does not go stale.

---

## Check stock before calling a screenshot a regression (2026-12-16)

The documentation photographer's Menu 170 shot shows `Hz` with no number, though the stored pitch index is 4 —
800 Hz, the default — and the manual says so. It looks exactly like a Frank regression in a menu Frank reads.
Pressing `UP` makes `900 Hz` appear and it stays, so the value is drawn, just not on entry.

Booting **stock V1.11** in the same emulator and opening the same menu produces the identical blank. So it is
not Frank's, and the picture is honest about what the emulator does; whether a real radio paints the value on
entry is a separate question, and one the manual should not be edited over.

**How to apply.** The stock image is right there and booting it costs two minutes. Before a screenshot becomes
a bug report, take the same screenshot of the thing we did not write.


## 2026-12-08

* **Holding the PTT release: a stock command handler only queues its work.** E4 held type-2 command 0x22 until
  Frank Mode's terminator was out, then called the stock handler from the vocoder task. Nothing happened: no A2,
  and the ARM switched to receive by itself after 0.7 s. The handler only stores the work function in 0x8000CA64
  and copies the ARM's message to 0x11820748. The EDMA Swi runs the work when bit 7 of the copy's first byte is
  set, and by then the ARM's mailbox byte had that bit cleared. The second try ran the stock handler at once and
  cleared the bit in the wrapper. A2 still came 28 ms after 0x22, as in a stock run: after every handler returns,
  the dispatcher (0x118065e0) copies the mailbox word to 0x11820748 again, bit 7 included. What works: the
  trampoline 0x1181FC60, the EDMA Swi's only way to the work runner 0x80002AA0, is replaced by a copy that calls
  `fv_runwork`. While 0x22 is held, `fv_runwork` returns without running anything. The message stays pending and
  unacknowledged (0x80002AA0 is what clears the mailbox bit and raises CHIPSIG), as if the DSP were slow. Live
  DMR: A2 0.28 s after 0x22, after the terminator. Rules: before calling a firmware handler out of its context,
  find out whether it acts or only queues; before hooking a side effect, read what the caller does after the
  hooked function returns.
* **P25 sent by the module had an all-zero link control.** Voice decoded, but no caller or talkgroup. The cause
  was the emulator's C674x simulator, not this code: it lacked SPLOOP reload, which cl6x -O3 uses for nested
  loops (the 40-bit group copy in `p25_ldu_lcs_enc`). Found by dumping `E.tx` from a replay (IDs right), then
  running the encoder alone on c6xrun at -O0 and -O3. Fixed in the TH-D74 repo (chapter 27). Rule: a result that
  is wrong only at -O3 on the simulator points at the simulator; reduce it to a small cl6x-vs-gcc test.
* **The ARM waits about 0.7 s for A2 after PTT release, then switches to receive by itself.** Frank Mode's tail
  must fit inside that: the DSP build keeps only 100 ms of modulation queued (`tx_ahead`, host default 250 ms), and
  the release is let through after 0.5 s at most.
* **The module ran out of DDR.** A 3 KB stack for the converter did not fit; the debug capture went from 1.5 s to
  1 s and the hook stack from 4 KB to 3 KB (high water 1.3 KB). About 7 KB is left below 0xC20A0000: new state
  goes to L2 or replaces debug space.

* **An NXDN call came up on the radio without a caller.** Starting the presented call on the first voice frame
  sent a header with MY `?` and UR `0`: NXDN delivers its ids in the SACCH a few frames after the voice starts.
  The message, refreshed a second later, had them, but a D-STAR header can't change mid-call, and the radio showed
  no call pop-up for it. Fix: start once an id has been heard within the last second (`fv_heard.ti`), or after
  0.5 s of voice at the latest; the voice waits in the speaker FIFO (1 s). Rule: check every mode's live header,
  not just one mode's, and see where each mode's ids arrive relative to its voice.

* **A P25 call presented to the radio never ended.** The presentation ended a call 0.4 s after the mode's last
  frame (`fv_heard.t`). After a P25 call the receiver's flywheel keeps taking digital silence for valid HDUs, and
  each one refreshed `t`, so the radio kept the call up with an empty speaker. DMR, YSF and M17 ended normally. Fix:
  `fv_heard.tv`, the time of the last *voice* frame, decides the start and the end of a presented call. Rule: a
  "call active" timer must be fed by something silence cannot produce. Test each mode with long silence after
  the call, not only with the call itself.
* **The sign flip at the hook is the band chain's own (byte 6 == 1 → XOR the sign bit).** See TH-D74 chapter 26.

* **The hook sees band A's samples with the sign flipped.** A D-STAR stream in the McASP input's polarity
  (`fv_dstar.h`, which matches the emulator's generator) fed to the stock receiver from the hook only made one
  report, A**C**: an inverted frame sync reads as D-STAR's end pattern (emulator chapter 16). With the level
  negated, the DSP decoded the presented call (A0, A4[00], A3[05], A4[03]). The FRANKEN receivers lock either
  way, so E2 didn't show it. Rule: anything injected at the hook uses the hook's polarity, the opposite of the
  air file's. The transmit side needs the same check.
* **A comparison loop that hides errors reports "DIFF" for a command that never ran.** The byte-identity loop
  sent fv_host's output to /dev/null; the call was missing `-v`, so it printed its usage and wrote no file, and
  every `cmp` failed. Rule: in a check loop, test that the output exists and is non-empty (`[ -s ]`) before
  comparing, and let the first failure's stderr through.
* **SYS/BIOS checks the stack of every task it switches out.** E2 ran `fv_work` in the Idle task on our own
  DDR stack. The first time the Swi readied a task while `fv_work` was running, `Task_checkStacks` (0x1180D8C8)
  found the Idle task's SP outside its stack (0x1182DEB0, 1 KiB). It called `Error_raise`, which ends in
  `xdc.runtime.Error.raise: terminating execution` and a branch-to-self at 0x1181E964: load 100 %, no more
  interrupts. Finding it took a `-p` profile of the hang (one PC), `-b` there (B15 in our stack), then a `-t`
  trace back to the raiser. Rule: a stack switch inside a task must stay within the range SYS/BIOS believes the
  task owns. `fv_idle_prep` (a leaf on the Idle stack) widens the Idle task's stackSize to reach our stack,
  after checking the object holds the expected stack and size.
* **A patch can be entered in the middle.** The first idle stub put its own code over 0x8000BE80–9F and replayed
  the stock IDLE inside the module. The saved state the E2 replay starts from has the DSP sitting in IDLE at
  0x8000BE94, so it woke up inside the stub's filler NOPs and fell into a compact `BNOP B3` that looped forever
  (load 100 %, `fv_idle` never called). Also, `.nocmp` alone did not stop the assembler from compacting the stub
  into a fetch packet with a header. Rule: keep every stock instruction the CPU can be resumed at (IDLE, an
  interrupt return point) at its own address. Assemble the stubs with `--no_compress`. `build.sh` now refuses a
  stub that is not 8 plain words.
* **The patch stub must cover a whole fetch packet.** 0x118077E0 starts a fetch packet whose header (0x118077FC)
  describes compact instructions. The stub replaces all 32 bytes, header included, and fv_orig_gmsk replays the
  four execute packets it removed. The last of them continues into the next fetch packet: the moves it makes in
  parallel with its CALLP happen before the call (parallel instructions read the old values), and the stock code
  then goes on at 0x1180780C.
* **Near data is off limits in the module.** B14 is the Kenwood program's data pointer. Build with
  `--mem_model:data=far`. `dsp/hook/build.sh` refuses a link with `.bss`, `.neardata` or `.rodata` content or any
  B14-relative access. RTS functions that set `errno` (sqrtf on a negative input) would write through B14, so keep
  them out of the hot paths.
* **Use our own stacks.** The size of the Kenwood Swi stack is unknown, so fv_entry switches to a stack in DDR.
  The idle-time work gets a separate stack, because the Swi can preempt it.
* **Float division costs about 100 cycles on the C674x** (`__c6xabi_divf`, 23 % of the first profile). Use
  `dv_div` / `vm_div` / `md_div` in loops: RCPSP + Newton on TI, `a / b` on the host.
* **Keep host output byte-identical while optimizing for the DSP.** Diff every change against a reference fv_host
  built from HEAD (neo and own, with and without noise). Twiddle tables must hold the exact values the old loops
  computed. A loop may be reordered only where the butterflies are independent.
* **Every remaining hard-coded table rebuild shows up at transmit start.** `vimbe_enc_init` rebuilt 0.5 M cosines
  (about 30 ms of DSP) at each PTT press. Build constant tables once.
* **P25: the flywheel decodes digital silence as a valid all-zero HDU (NAC 000).** Take the NAC only from
  LDU1/LDU2.
* **NXDN: the receiver loses the first frame.** Compare sent and received frames with an alignment offset search
  (±12).
* **M17 "@ALL" encoded as a space.** The broadcast destination is "ALL".
* **TI CGT:**
  * `__builtin_*` is undefined, so use `dsp/ti_compat.h` (`--preinclude`);
  * `.bss` via STATIC_BASE gives warnings, so use `--mem_model:data=far`;
  * without `-c` / `--ram_model` the link had no root and produced an empty output;
  * c6xrun stops at 2e9 cycles by default, so pass `-n`.
* **Check which channel fields reach the DSP before designing around them.** A DV memory channel stores UR, RPT1 and
  RPT2, but in DV mode the ARM sends RPT1/RPT2 as `DIRECT` whatever the channel holds; only UR passes. In DR mode all
  three pass. Found by poking the four RAM copies of a keypad-stored channel and reading the TX header at PTT
  (TH-D74 chapter 28). A route format that relied on RPT1 for DV channels would have silently done nothing.
* **The ARM sends the "channel change" command after every transmission too.** Type-4 command 0x01 (band A) comes
  with every VFO step, MODE, MR and memory step, and also about 50 ms after the return to receive (type-2 0x01
  [01]), together with band B's type-5 0x01. A lock cleared on every 0x01 was gone after the first transmission.
  The module now ignores a 0x01 within 0.2 s of the return to receive. Found in the first live E5 run; the host
  test could not show it. Rule: before using an ARM command as an event, list every time it is sent in a live run.
* **The module area is full.** `.text` 0x39380 + `.far` + stacks + `.const` fill the 0x7A000 bytes at 0xC2026000;
  E5's few hundred bytes failed to link until `fv_dbg` went from 1 s to 0.5 s (8 KB freed, 6.8 KB left). Anything
  larger needs a new region (or smaller tables) first.
* **A DMR receiver can tell the slot only on a repeater's downlink.** The CACH before each base-station burst carries
  the TC bit; mobile and hotspot transmissions have no CACH and no slot. TC is read from the CACH's third symbol and
  accepted after three equal readings (the receiver follows one slot, so TC is constant). The parity is not
  checked; the bit order (TC = slot - 1) follows TS 102 361-1 and is still to be confirmed against a real repeater.
* **The radio's list import rejects a whole file for one value it doesn't like, with no hint which.** The first
  Repeater List (Mode `DV`, six-decimal frequencies, empty tones) and the second (Kenwood's formats, but Wn 9,
  Cn 201, Gn 901) both gave "This file is invalid"; with Wn / Cn / Gn 1-5 it loaded. Kenwood publishes its own list
  (`KWD_yyyymmdd_E.tsv`), and that file loaded too. Rule: copy every value format from a file the vendor's own
  tool or the radio produced, import the vendor's file first as a control, then change one thing at a time.
* **An unsigned difference taken modulo a frame length is wrong whenever it wraps.** `(start - out) % 2880` on
  uint32_t: when start was behind out, the difference wrapped at 2^32, and 2^32 mod 2880 = 256, so every aligned
  DMR key-up came out 256 samples late. Found because the host test measured the burst position with a receiver
  instead of trusting the pad the code reported. Rule: cast the difference of two wrapping counters to a signed type
  before %, and test timing code by measuring the output.
* **Load ELF sections, not PT_LOAD segments, when patching into someone else's memory.** TI's linker put `.fvt2a`
  (0x8000D0FC) and `.fvt2b` (0x8000D108) into one 16-byte segment and filled the 8 bytes between them with zeros, so
  loading the segment wiped the stock type-2 command table entries 0x02 and 0x03. The emulator's overlay loader did
  exactly that from E4 on; no test noticed because the ARM never sent those two commands in any run. Found when
  `fvseg.py` refused to overwrite non-zero stock bytes. The overlay loader (TH-D74) and fvseg now load allocated
  sections. Rule: a patch tool must refuse to change bytes it was not asked to change.
* **A cipher that "gives no plaintext" per line may simply not reset per line.** The updater's `$` header records
  defeated a brute force over key start and step per line (chapter 29). The constructor sets the key once (c = d =
  39) and the decoder only ever advances it, so the key runs through the whole stream, data lines included. Decoded
  in order with one running key, every record came out as text. Rule: before brute forcing, find every write to the
  key fields in the code.
* **A rebuilt artifact that is byte-identical to the original is the best test of a re-encoder.** fvupdater given
  the stock segment 2 reproduces Kenwood's updater exactly, which checks the cipher, the record checksums, the
  segment sums and the final check formula in one comparison.
* **A safety check that runs after the write does not protect anything.** The first fvupdater wrote OUT.exe and
  then verified it, so a failed check left a bad updater on disk beside a good-looking name. It now runs every
  check first: stock formulas, segment list, the DSP diff against the allowed windows, the token diff, and the
  decode of the copy. Then it writes. Its refusal tests (a changed stock byte, a wrong length, a transmit stub under
  `--rx-only`) leave no file behind. Rule: for anything that will be flashed, verify in memory, then write.
* **"Will it brick?" splits into "what does the update write" and "what provides recovery".** Kenwood's updates
  never write below flash 0x200000. The programming-mode magic strings appear in none of the updated segments, so
  recovery (PTT + 1) lives in the boot program, which no update touches. A module crash therefore ends in a DSP
  hang, then the ARM watchdog restarts the radio, and the stock updater can always reflash. Rule: before a first
  flash, find the recovery path in the image itself and rehearse it with the vendor's own file.
* **A hotspot's network port makes a repeatable, legal on-air test source.** MMDVMHost transmits whatever arrives
  as YSFD packets on its gateway port, so our own encoder's frames, under the owner's callsign, go out on RF with
  the hotspot's timing. MMDVMHost's log is an independent check of the framing (FICH, packet loss, BER), and the
  radio under test only has to listen. Replaying recorded network traffic would be simpler, but it retransmits
  other stations' calls. Rule: test receive with calls we generate and can decode ourselves for a reference.
* **Null results need a positive control.** The ARM tail probe found no byte written. Planting a pattern in flash
  and finding it in every dump proved the dumps read live DDR, and showed that a full tail is harmless. Rule: before
  trusting "nothing changed", plant something the probe must see.
* **Guard content, not only position, and verify the output from the output.** `check_diff` (inside the windows?)
  accepted any bytes in a hook site, so fvupdater now requires the new FIRMWARE to equal the manifest's output. Its
  first final check compared the check-byte record with the FC it had just computed; a broken copy that never
  rewrote `#FC` passed every test. Now every check value is recomputed from the decoded copy, and the reviewer's four
  deliberately broken copies are all refused. Rule: for anything that will be flashed, compare against the
  generator's exact result, and recompute every check from what was written.


## B1: worktree and emulator gotchas (2026-12-10)

* A fresh `git worktree` has an empty `third_party/mbelib-neo` (submodule not initialised), so `make test` fails in cmake. Copy the source tree in without its `.git` file (a copied `.git` file points at a missing module directory and breaks every git command in the worktree).
* `hmp_session.py start` runs QEMU with DIR as its working directory: a `-drive file=` path must be absolute (a relative one gives "Could not open" and a dead monitor socket). Only HMP `pmemsave` wants the relative path.
* `system_reset` ends the QEMU process in these sessions (no restart). To reboot with the loaded settings, copy `DIR/flash.bin` aside, `stop`, and `start --flash` the copy.
* Menu 800 / 810 keys: `MENU 8 0 0` saves (starts at once, `AB` = OK), `MENU 8 1 0` lists, `ENT` loads (about 40 s).

## B2 follow-ups and B3: clocks, cross-checks, the DDR tail (2026-12-10)

* **A timestamp written in another context can be ahead of "now".** The receive path stamps a call with the engine
  clock, and a reader that took `now` a moment earlier sees the stamp one tick in the future. As an unsigned
  difference that is 2^32 - 1, "4.9 days old", so a call heard this instant was dropped. `fvp_ago` treats a
  difference of 2^31 or more as 0. The same rule applied to the channel-change time turns a change that is old by
  2^31 into "just now", so the caller must forget a change once it is older than the limit (`fvp_chan_age`, once a
  second). Rule: with a wrapping clock, decide what "ahead" means, and age out every stored time before the
  ambiguity is reached.
* **A compile-only probe proves nothing about the link.** The ARM patch has no libc, so a header that pulls in
  `memcpy` builds fine in the probe and fails only when the patch links. `make cross-check` now lists the probe's
  undefined symbols and refuses anything but `__aeabi_*` and `__gnu_thumb1_*`.
* **Find out why a boundary is where it is before moving it.** The first plan put `fv_pub` in the DSP window's last
  0x80 bytes, 0xC209FF80-0xC209FFFF. Commit c728d8d had already ended the module region at 0xC209FFE0: the stock
  segment 2 ends with 32 bytes of 0xFF there (flash 0xEFFFE0-0xEFFFFF, loaded to DDR at every boot), their use is
  unknown, `fvseg.py` refuses to overwrite non-zero stock bytes and `fvupdater.py`'s module window stops there.
  Nothing proves that range safe, so `fv_pub` took the whole L2 line 0xC209FF00-0xC209FF7F below it and FVDDR
  shrank to 0x79F00. Rule: a limit that someone set deliberately stays until its reason is disproved.
* **Header-only helpers multiply under an aggressive inliner.** At `-O3 --opt_for_speed=5`, cl6x inlined the
  80-byte extension check into every reader that validates internally and unrolled it each time: the module came out
  0x243 bytes over FVDDR. The fix: `FVP_NOINLINE` (`__attribute__((noinline, unused))`, which GCC and cl6x 8.5 both
  accept; `static inline` plus `noinline` makes GCC warn, `-Wattributes`), one `fvp_parse` per second in the idle
  work, and key-up using only the parsed `struct fvp_cfg`.
* **The TI auto-inliner moves code you did not touch.** Adding out-of-line functions changed which other functions
  it inlined: `fv_init` went into `fv_idle` (+0.9 KB); forbidding that sent `dv_sync_init` into `fv_init`, then
  `dv_lin_dec_soft` into three decoders. A module-wide `--opt_for_speed=4` came out *larger* than 5. What worked:
  `FUNCTION_OPTIONS(..., "--opt_for_speed=0")` only on functions that never run per sample (part B's key-up and
  idle work, `fv_init`), plus `FUNC_CANNOT_INLINE(fv_init)`. Measure per function (`--gen_func_subsections=on`,
  then the `TEXT Section` sizes from `dis6x`), and compare every per-sample function's instruction stream with the
  previous build. They were not literally unchanged: branch labels are encoded differently, the converter gained
  three padding words, and `fvd_begin` (once per call) inlined `fvd_message`. After the review fixes
  `m17_stream_decode` (once per M17 frame) inlined `dv_lin_dec_soft`. Forbidding that inline reshuffled a dozen
  functions, the per-sample front end among them, so it stayed. The time-stamp-counter idle clock then undid it on
  its own (back to the baseline) and made `dv__hunt_at` inline one of its five calls (+45 instructions, 4 calls).
  None of them got heavier: the same instruction counts, or an inlined call in place of a call. Rule: after a size
  change, check that no real-time function got heavier, not just the total.
* **"Once a second" needs a clock that always runs.** The idle settings read counted band A's receive blocks, which
  stop while band A is in FM, so after FM the parsed settings could be any age, and key-up used them. Key-up now
  reads and parses the settings itself (spec 3.2). The first replacement clock was wrong too: the converter was
  assumed to run 2000 blocks a second in every mode, but in FM it ran about 84 (the emulator's log shows the DSP at
  real time in FM, and the converter counter gave a rate of 0.042), so the idle read came every ~24 s. The idle read
  now uses the CPU's time-stamp counter (TSCL, 288 MHz, the DSP program's own SYS/BIOS frequency; the stock program
  starts it and a write cannot reset it). b_dsp (s) checks it against the DSP seconds in qemu.log: about one idle
  read per DSP second in FM. (k) checks key-up's own read. Rule: a refresh timer must be driven by something that
  runs in every state the data is used in, and that claim needs a measurement in each state.
* **One writer per field across contexts.** The plan's settings read (idle work, once a second) also set the engine's
  own id, which key-up sets per mode (P25 / NXDN ids differ from DMR's). Idle runs `fv_tx_start` after a key-up, so a
  settings read in between would have sent a P25 call with the DMR id. Now only key-up writes `E.cfg.id`. Rule: when
  two contexts can write the same field, give it to one of them.
* **An emulator wait is DSP time, not wall time.** With the settings read only once a second in the idle work, the
  first b_dsp run read `fv_pub` 3 s (wall) after a poke and saw the old settings: the DSP simulator ran at 0.146x,
  so 3 s was 0.44 s of DSP time. The gate checks themselves passed. b_dsp now measures the rate (band-A receive
  blocks over 10 s) and waits 1.5 DSP seconds (about 11 s) after every poke. Rule: in the emulator, derive waits
  from a measured DSP rate.
* **Emulator cases share the DSP's 10 s "heard recently" window.** In the review run, case (f) (bad extension)
  expected "DMR needs a TG" and got stock D-STAR. That was correct behaviour: the case had put band A back on the
  VFO while the D-STAR call heard in case (i) was still recent. 10 s of DSP time is over a minute of wall time at
  0.147x. Rule: a case that tests something other than the heard-call choice runs on memory (the route always
  counts), or waits out the window from the measured rate.
* **A locked P25 receiver decodes digital silence as valid frames.** b_dsp's P25 call record read 20 frames on one
  capture and 216 on an equivalent one (same 3.6 s, same 180 voice frames). Frank P25 is sent as LDU1/LDU2 only, with
  no HDU or TDU, so a call ends by lost lock. The emulator capture is exact zeros after the transmission. When the
  flywheel was still locked, an all-zero NID decoded as NAC 0 / DUID 0 (HDU), the all-zero HDU passed its codes, and
  "good" frames ran on to the end of the file. Over the air, noise follows the transmission. The test therefore
  counts P25 over the modulation span plus 1 s of low noise (20 / 20 / 22 frames for 3.60 / 3.60 / 3.95 s, 180 ms
  each). Open question for the receiver, not changed here: reject a NAC change or an all-zero frame while locked.
* **One store in the key-up handler cost 260 bytes.** A new fv_stat word written in `fv_t2_04` changed the TI
  inliner's choices elsewhere: `dv__hunt_at` +192 bytes and `fv__recent_keyup` out of line. Returning it from
  `fv__set_read` was worse (16 functions changed). Making the existing static `kcfg` global (`fv_kcfg`, named in the
  map) gave the test the same proof with an identical instruction stream in all 99 functions. Rule: before adding a
  debug store, see whether the test can read existing state through the map.

## B5: hook-site measurements and the Step 1 checks (2026-12-10)

* **CPU mode and stack at the part-B hook sites, stock V1.11** (`tests/emu/b_cpsr.py --tag stock2`, stock program on
  `flash.k.call.bin` = `flash.k.bin` plus My Callsign N0CALL, gdb on 1275). Every reached site runs in **System mode
  (cpsr & 0x1F = 0x1F)**, so the plain `mcr` cache helpers stay (no `fv_priv_on` wrapper). Depth = task stack top - sp
  at the site.

  | Site | Address | Task | sp | Depth |
  |---|---|---|---|---|
  | chan | 0xC002F5E8 | 0x10 | 0xC233CFFC | 80 |
  | tx_gate | 0xC002897C | 0x10 | 0xC233CF74 | 216 |
  | popup3 | 0xC002F2B0 | 0x10 | 0xC233CFF4 | 88 |
  | fine_key | 0xC0068DBA | 0x10 | 0xC233CFD4 | 120 |
  | pick_build | 0xC006C198 | 0x10 | 0xC233CF6C | 224 |
  | pick_title | 0xC006C490 | 0x10 | 0xC233CFBC | 144 |
  | pick_row | 0xC006C510 | 0x10 | 0xC233CED4 | 376 |
  | pick_cur | 0xC006C0A6 | 0x10 | 0xC233CE44 | 520 |
  | kinds_ent | 0xC006C2BC | 0x10 | 0xC233CFDC | 112 |
  | name_copy | 0xC0000264 | 0x10 | 0xC233CFAC | 160 |
  | grp_enter | 0xC01301FA | 0x10 | 0xC233CF7C | 208 |
  | num_fmt | 0xC0069A30 | 0x10 | 0xC233CFB4 | 152 |
  | txt_charset | 0xC0060208 | 0x10 | 0xC233CFF8 | 84 |
  | list_open | 0xC003DEB0 | 0x10 | 0xC233CEAC | 416 |
  | list_commit | 0xC003E514 | 0x10 | 0xC233CFDC | 112 |
  | badge_h1 | 0xC0076566 | 6 | 0xC233EDCC | 128 |
  | badge_h3 | 0xC00541CA | 0x10 | 0xC233CFC4 | 136 |
  | badge_h4 | 0xC00C43B0 | 0xF | 0xC23507A4 | 24 |

  Never-touched stack after the whole run: task 6 1160 B, task 0x10 3400 B, task 0xF 664 B (all >= 256).
  **Not reached:** txb_rpt1 / txb_rpt2 (0xC00EF358 / 0xC00EF388), menu_idx_save (0xC0041CD0), and the two block saves
  (0xC001CC0C / 0xC001D0AA; the power-off press did not visibly power the radio off in the emulator). See the next
  two items.
* **The D-STAR header builder in the plan is not on the PTT path.** Breakpoints on the builder 0xC00EEE4C (entry),
  its header branch 0xC00EF2E8 and both `bl 0xC00C8826` sites never fired on a DV PTT, an F, F redraw or a DR PTT.
  A gdb watch on the DSP's TX header (0x80000647 / 0x80000657) caught the writer: on every PTT, task 0xE runs
  0xC00F0920 (from 0xC00EE0D2) → 0xC00F0A84 → 0xC00EC8CE (fills the per-band route block 0xC2358220 + band*0x44) →
  **0xC00ECFE8**, which copies that block into 0x80000644 with 0xC00105DE (cpsr 0x13F, System). Chapter 34's
  "builder 0xC00EF2E8" was a disassembly reading [R]. Task 6's header hooks need a new RE pass on 0xC00EC8CE /
  0xC00ECFE8 before any hook. Rule: a hook site read from the disassembly is a guess until a breakpoint fires there on
  the path the feature needs.
* **0xC0041CBC is not "save the menu index on leaving the menu".** Its only caller is 0xC0041C74(mode), a reset
  dispatcher (mode 0 → 0xC0012918, 1 → `0xC0041CBC(0xFFFF)`, 2 → ...; then 0xC00434EA(0xB)), reached from the
  message handlers at 0xC004F790 and 0xC008E7E6. It writes 0xFFFF ("no index"), never a live index, so the plan's
  B14 hook at 0xC0041CD0 guards nothing a Frank index can reach. The live index reaches the store only through the
  block writes 0xC001CC0C / 0xC001D0AA. (Menu 999 Partial Reset in the emulator stopped at "Are you sure?": neither
  ENT nor A/B confirmed it.)
* **Key paths that differ from the plan's script.** F + [7REV] toggles SHIFT (Off / + / -) at once in DV; the kind-0
  value picker (screen 0xD) opens from the F list with the cursor on 7 SHIFT and ENT. A rejected F + [*MHz] leaves the
  F list open (F cancels it). Menu 120 is SSB High Cut, a list; the number editor example is Menu 615. MENU does not
  leave the text editor; ENT does (it stores the unchanged text). Rule (again): drive the UI one step at a time by hand
  before scripting it.
* **Settings write API 0xC00108DA does not compare.** It calls 0xC001C2BC(0, off, len, src): resolve the RAM address,
  lock, `memcpy` (0xC00105DE), unlock, then posts message 0x00400061 {off, len} for the journal. No source / RAM
  compare, so the brief's in-place `0xC00108DA(0xFA0, 0x60, 0xC0C00FA0)` would also have been journaled (conflict
  C10 is moot; the separate buffer stays).
* **VFO save 0xC001327A(band)** writes the working record straight to store `0x400 + idx*0x30` (0x28 bytes; offsets
  table 0xC0163450, idx = `*(*(0xC235DBA8 + 0xC + band*4))`). It does not touch the RAM VFO array 0xC2354D2C, so a
  picker that wants the VFO array updated must write it itself (Task 7).
* **The DSP loader also runs outside the start.** 0xC00A68A8 is called only from 0xC0060BCC (the DSP bring-up), which
  has three callers: 0xC00C2BEA and 0xC00C2C18 in the handler at 0xC00C2B88 (table word 0xC011A054), and 0xC00C49FA in
  0xC00C49CC (table word 0xC011A310), which holds the DSP in reset through the PSC (0xC00A6868) and reloads it, up to 5
  times (counter 0xC235E2EF). So the boot epoch (D-B10) also marks a DSP reload, and `fv_astat.boots` counts epochs,
  not boots: b_skeleton checks `boots >= 1` after a start.
* **The stock privileged-section idiom** at 0xC00F2758 is ARM code: `mrs r3, apsr; ldr r0, [ip, #0xb4]; tst r3, #0xf;
  push {r0-r3}; svceq #1; orrne r3, r3, #0x80; msrne cpsr_c, r3`. The old cpsr is in r3 (and pushed). Not needed
  while every site is System mode.
* **MMU attributes, measured** (Step 7, `flash.b.bin`, table 0xC3E00000): the sections 0xC01xxxxx (patch),
  0xC0Cxxxxx (settings RAM) and 0xC20xxxxx (DSP window) read `0xC0100C1A`, `0xC0C00C1A`, `0xC2000C1A`: identity
  sections, AP = 3, C = 1, B = 0 (write-through), domain 0, as audit A2 read them. ARM stores reach DDR without a
  clean; reads of DSP-written lines still need `fv_dinval`.
* **`system_reset` restarts with `-action reboot=reset`.** hmp_session puts `-no-reboot` first, so a later
  `-action reboot=reset` in the extra arguments wins: QEMU stays up, the firmware boots again (a second "DSP local
  reset released" in qemu.log) and `power_on()` brings the radio back. `Radio(reboot=True)` adds it; b_skeleton uses it
  for `--warm` and `--swrst`. The B1 note above applies only without that option.
* **Skeleton results.** b_skeleton passed on the plain image, seeds 0xC0FFEE12 and 0x5EED0036 (mailbox bytes 0x67 /
  0x66, "normal"), `--warm` and `--swrst`. A VFO step ran the channel hook once (R5 said about twice), and the boot
  ran it 3 times. After `--swrst` the statics and the epoch line came back fresh (boots 1, mailbox 0), so the
  emulator re-places the image at reset; the epoch rows prove `fv_boot_check` for a start that would not.
  b_cpsr on `flash.b.bin` (chan, badge_h4) gave the stock modes and identical never-touched margins (1160 / 3400 /
  664 bytes).
* **A "once per boot" reset that runs mid-session must recompute, not zero.** The first `fv_boot_check` zeroed
  `fv_rt` and relied on the calling hook to refresh its own band. A DSP reload (0xC00C49CC) rewrites the epoch line in
  mid-session, so the next hook call, perhaps for band B, cleared band A's VFO bit and left it wrong until band A's
  next channel change. The new b_skeleton row (epoch poked to 0, a band-B step) failed on the old image (`rt 0001`, and
  `rt 0100` after the epoch rows) and passes now: both bands are recomputed from the band state. The check and the
  clear also run with IRQs masked (`fv_irq_off` / `fv_irq_restore`, ARM, `msr cpsr_c`) behind an unmasked fast path,
  because hooks in tasks 6 and 0xF will call it too. Rule: a reset of derived state rebuilds it from its source.
* **[VFO] in DR stays in DR.** It enters DR from DV, but a second press does not leave (the band showed DR again in
  two runs). MODE in DR returns to the VFO in FM (chapter 34 5.3), which b_skeleton now uses.
* **Each guard layer needs a test that only it can pass.** The reviewer disabled the layers one at a time: the
  symbol check and the objdump branch scan covered for each other, and later the new `sub sp` scan covered for
  `-Wstack-usage` (its message held "stack usage"). Now each layer has its own test (unused setter symbol; a real
  BL with the symbol layer mocked out; a pointer word; gcc's own "stack usage is" text plus a VLA only gcc sees; a
  .S frame of 260 bytes; a shifted literal; a bytes hook that BLs or BLXs the setter or holds a mailbox word), and a
  mutation run of all 14 layers fails at least one test each. Known gaps (lint, not proof): an address built at run
  time from a variable (`0xC0062000 + off`) or from several instructions (`ldr; ldr; orrs; blx r0`).

## B6: the PTT gate and the DV transmit route (2026-12-10)

* **The header hooks of the first plan were on a receive-only path.** 0xC00EEE4C ("the D-STAR header builder") is
  task-0xE handler 0x17 and runs only for received calls (TH-D74 R6b). The transmit route is decided inline in
  0xC0017070 from a stack copy of the working record (`bl 0xC0011BC4` at 0xC001707E, nibble test at 0xC00170D4). One
  hook at the copy, flipping the copy's mode nibble 1 → 7, gives a header byte-identical to a DR PTT. Rule (again):
  a hook site is a guess until a breakpoint fires there on the path the feature needs, on the image being patched.
* **Step 1 on the Task 5 image** (gdb 1275, breakpoints that print and continue): tx_check (r4 = 0) runs before
  0xC0017070, once per PTT; at 0xC001707E r0 = 0, r6 = 0x5F, r7 = 0, task 0x10, cpsr 0x6000013F (System), sp
  0xC233CEB4 (408 B deep). Break Call: same path. Direct Reply: r6 = r7 = 0. Band B FM with the mark: tx_check (r4 = 1)
  only, no route builder. Band B with byte 9 poked to 0x11: the builder runs with band 1 (from 0xC0028A6A, r2 = r3 =
  0x5F), so the hook's `band == 0` test is the guard that matters, not the FM path.
* **ARMv5 Thumb has no low-to-low `mov`.** GCC's inline asm is in divided syntax here: `mov r2, r6` assembles as
  `adds r2, r6, #0`, and `orrs r2, r7` is refused ("not supported in Thumb16 mode"); `orr r2, r7` is the divided
  spelling of the same 16-bit ORRS. In unified syntax `mov r2, r6` is refused outright on arm926ej-s. Flags are dead
  after the hooked BL, so both forms are fine; the build test accepts either.
* **A header proof needs the stock DSP.** With the module, a Frank PTT sends DMR / P25 / ..., so the D-STAR header
  with its CRC is never on the air. `b_gate.py --only hdr` runs the patch over the stock DSP (`flash.armonly.bin`) with
  a valid `fv_pub` poked (`FVD1`, seq even, tx 1): the ARM decides "Frank", the stock DSP sends what the ARM built, and
  `dstar_rx.py` decodes it with its CRC.
* **gdb `call` needs an entry point.** `call ((void(*)(int))0xC002EA19)(3)` failed with "Entry point address is not
  known" until the script loaded `build/arm/patch/patch.elf` (`file ...`) before `target remote`. A breakpoint on the
  pop-up refresh 0xC002EE40 never fires on an idle screen; the channel hook site 0xC002F5E8 (key UP) is a safe task-0x10
  stop. Never end a gdb run with `timeout`: it sends SIGTERM to an attached gdb (here QEMU survived, but the plan's rule
  is to detach or stop QEMU first).
* **Pop-up 3 clears by itself (audit T9).** Called outside PTT with Frank's text, the status-bar text showed at once
  and was gone between 0.9 s and 1.4 s of wall time later (emulator). Task 7 can show pick results with
  `fv_once.msg = text; kw_popup(3);`.
* **The Digital Function Menu is F + MODE.** ENT on the main screen starts direct frequency entry (MENU cancels it).
  In the menu a digit opens that item at once (9 = Auto Reply list); ENT sets the value and returns to the menu; MENU
  leaves.
* **A call heard through a repeater arms no reply in DV.** A call N0TEST → N0CALL with RPT2 `N0TEST G` showed the
  caller screen but no reply icon, left the reply buffer 0xC235D614 empty, and the next PTT was an ordinary PTT (so the
  Frank route went out, correctly). Direct Reply and Auto Reply rows need a simplex call.
* **A check with two callers needs to know which one called.** tx_check (0xC0028970) runs from the PTT path
  (0xC0028512, before the route builder) and from 0xC002859A (0xC00285CE), the pre-built payload path of Auto Reply
  and the data senders, whose route is built *before* the check. A gate in tx_check that refused on missing Frank
  information would have stopped an Auto Reply, and a flag set by the gate for the route hook would have come too late
  for the data senders. Fix: the gate wrapper reads tx_check's saved lr (`ldr r1, [sp, #12]`; tx_check is
  `push {r4, r5, r6, lr}` with no other sp change before the hooked BL) and refuses only for 0xC0028517; the route hook
  calls `fv_decide` itself. Step 1b (gdb): PTT 0xC0028517; Auto Reply 0xC00285D3, entered from kind 7 (0xC0019A13),
  0xC0017070 not reached, the reply went out (`06 00 00 DIRECT DIRECT N0TEST`, CRC ok) with the DMR id missing. The
  build test pins the prologue bytes and both callers so a different firmware fails the build, not the radio.
* **`fv_astat` is full (16 words).** New per-call evidence goes into small structs of its own (`fv_rlog`,
  `fv_glog`, 4 bytes each), read by symbol from `patch.elf`; the counters stay append-only.
* **The module heals a garbage `fv_pub` in milliseconds.** `fv__publish` rewrites the line whenever its own copy
  differs (magic included), so the first G14 (poke `JUNK`, then PTT) saw a valid pub and sent DMR: a test-design
  error, not a code fault. Garbage and torn reads on the ARM side are tested on the stock DSP, where nothing rewrites
  the line (b_gate H0 absent, H11 garbage, H12 torn); with the module, G14 checks the heal and G15 a torn seq (the
  module does not look at seq parity, so a torn seq holds until the next change).
* **The caller's frame tells a Direct Reply from a PTT (review fix 1).** On a memory or CALL channel the route always
  wins, so with a Frank memory and an ID missing the first gate refused every Direct Reply, which would have gone out
  stock anyway. The PTT caller 0xC00284B4 is `push {r0, r1, r4-r7, lr}; sub sp, #0xc` with no other sp change before
  the call, so from tx_check's sp its ctx / payload pointers are words 7 / 8; gdb: ctx 0xC234DBC8 (`01 02 ..`),
  payload 0xC234DBCC (`5F 00` PTT, `00 00` reply), and the builder got exactly payload[0] / [1] as r2 / r3. The build
  test pins all 98 bytes of the caller up to the call, plus 0xC00289D8's kind-2 test.
* **Memory In in the emulator:** F, [2MR], ENT (stores into channel 0 and shows the Memory Channel List), ENT
  (recalls it: MR, DV, the route stored). `[2MR]` alone does nothing in DV; in FM it recalls a stored FM channel on
  this flash, where MODE does not change the mode. CALL then MODE gives a DV CALL channel.
* **Refusal rows prove the pop-up hook:** each Frank refusal adds 1 to `popups`; the stock TX Inhibit refusal leaves
  it unchanged (the stock show function ran).

* **A transmission of the radio's own is not a channel change.** The module read the ARM's post-transmission type 4
  0x01 as a channel change unless a type 2 0x01 [01] had just arrived, which is what a voice transmission sends.
  An APRS beacon or message ack sends no such message, so every beacon cleared the auto-match lock (chapter 38,
  APRS finding 2). Rule: when a hook keys off "the stock firmware told us X", check every path that reaches the
  same hook without X - here every transmission the module refuses, not only the ones it takes.
* **dstar_rx false-syncs on FM voice.** The first G0 (band A FM, mic audio) decoded a "header" with flags 2B4B54,
  garbage fields and a failed CRC. A "no D-STAR" assertion must mean "no header with a good CRC", not "no header line".

## A list the radio remembers is not a list you can count your way into

The F list (screen 0xC) keeps its cursor between opens. A test that pressed F and then seven DOWNs to reach SHIFT
worked the first time and, the second time, landed seven items further on - Memory In - where its ENT stored the
VFO into a memory channel and left the radio in the Memory Channel List, so every later row failed for a reason
that had nothing to do with what it was testing. **Read the cursor (the F block at 0xC235E154 + 4, byte 0) and
press only the steps that are missing, then check where it ended up.** The same goes for any stateful list: never
assume a UI starts where it started last time.

## A patched setter must reproduce the stock setter's side effects, not just its purpose

Screen 0xD's commit handler (0xC006C2B8) calls the kind's `set` and beeps; it does **not** close the list. In
stock, the list goes away because the kind-3 setter ends in 0xC002CD2A, which posts an event that takes the screen
down. Frank's own setter wrote the route correctly and left the list on screen - the pick had happened, but the
radio looked as though it had not. **When a hooked table entry replaces a stock function, read what the stock
function does after its visible job, and reproduce it** (here: `kw_screen_push(0)`, the F handler's own way back).

## capstone stops at the first byte it cannot decode

`thumbdis.py` disassembles until capstone's iterator ends, which is the first undecodable halfword - in the middle
of a 0x820-byte range it printed two lines and stopped, with no error. A table or a literal pool inside the range
is enough. **Use a wrapper that restarts after the bad halfword** (print it as `.hword` and continue), or a
disassembly can hide the very code you are looking for.

## A background test run can end up duplicated, and two runs share one session directory

`nohup python3 tests/emu/b_picker.py &` from a tool call was started twice within a few minutes (2026-12-10):
the second run copied a fresh flash into `build/emu/b7ref/` and replaced `mon.sock` while the first was still
using them, so the first run read a radio it had never booted (band A in DV at "boot") and then died on a monitor
command. `bemu`'s guard — at most two TH-D74 QEMUs on this host — does not help here: it refuses a *third* QEMU,
but a second run that starts while the first is between sessions passes the check and then collides inside the
directory.

**Rule.** Before starting an emulator run, check `ps -eo pid,etime,args | grep [q]emu-system-arm` and
`ps -eo pid,args | grep [b]_...py`; start it through the harness's own background mechanism rather than `nohup`,
so the run is tracked and its exit is reported; and never leave one running at the end of a session without
saying so. If a run dies mid-way, look for orphaned QEMUs (parent `init`) before starting another: they keep the
session directory alive and count against the two-QEMU guard.

## Never rebuild while an emulator test is running (2026-12-10)

`make emu-flash` during a `tests/emu/*.py` run does not only change the next run's image. The test copies
`flash.b.bin` when each `Radio` starts, so a running QEMU keeps the old image - but `bemu.arm_sym()` reads
`build/arm/patch/patch.elf` *live*, every call. A rebuild moves `fv_once`, `fv_pp_text` and every other patch
symbol under the running test, which then reads unrelated memory: row P1 of `b_picker.py` reported
`once {'msg': 4294967295, 'picking': 4294967295, ...}` - 0xFF gap fill - for code that was working.

Rule: before `make emu-flash`, check `ps` for a test process; if one is running, wait. A run that was going when
a build landed has to be thrown away, not interpreted.

## The stock text editor, when a test types instead of a person (2026-12-10)

Row M3 of `b_menu.py` entered 3112345 into Menu 650 and the radio saved **5**. Five probe runs
(`edprobe*.py`: one key at a time, a screenshot after each) found the editor's actual rules. None of them is the
telephone-keypad behaviour the first reading assumed, and the firmware is not at fault for any of it:

* the field is a fixed-width buffer, space padded. The counter under it (`8/8`, `9/9`) is **characters used of
  the field's width**, and the cursor - the one highlighted cell - starts at the **end** of the loaded value,
  which for a padded field is the last cell;
* a key **inserts** its character at the cursor and pushes the rest of the field right; whatever falls off the
  end is lost. Typing `N0CALL` into a field holding `ALL     ` from the first cell leaves `N0CALLAL`;
* the cursor does not move on by itself. Not on a different key, and not with time: a 36 wall-second pause
  (five radio seconds) changed nothing. There is no multi-tap timer to pace a test against. `LEFT` and `RIGHT`
  move it; pressing the same key again steps through that key's row (`F` is four presses of `3` on the hex
  charset, `P` two presses of `7` on the talkgroup charset);
* **`Clear` is a long press of `[A/B]`** - it empties the field and leaves the cursor on the first cell
  (`0/8`). The `Back` and `Clear` labels on the bottom line are long presses of keys the radio already has, not
  softkeys of their own: every short press of all 22 keys was tried first, and none of them cleared;
* `ENT` stores the field and closes the editor. **`MENU` does not close it.** A `leave_menu` helper that only
  pressed `MENU` walked into an editor (`MENU` on a page list opens that page's first item), stayed there, and
  typed the next rows' menu digits into the field - which is how five "stock item unchanged" rows came to
  compare two pictures of the same DMR ID editor.

So the way to enter a value is the way a person does it: long `[A/B]`, then the characters left to right.
`tests/emu/b_menu.py:type_value` does that, and `leave_menu` now looks at which screen it is on.

The mistake worth remembering is the second one, not the first: the test was written against a guess about the
editor, and when it failed the emulator's clock ratio was blamed for a timeout that does not exist.

## B7-B9: relocating the firmware's own tables (2026-12-10)

The picker, the menu and the badge all work the same way: a stock table is copied into the patch's code space with
Frank's entries appended, and every way the firmware reaches that table is redirected. What made that hard was
never the copy.

* **A literal-pool search does not find every reference.** The compiler reaches a nearby table with `adr`
  (`add rN, pc, #imm`), which no 32-bit-word search sees, and the loop that walks a table has its length compiled
  in as an immediate. `tools/addrrefs.py` lists all four forms (pool word, `adr`, raw word in another table, the
  bound) and `tests/refcover.py` exits non-zero when the hook list misses one. Measured over the menu's eight
  tables: **58 references at 37 sites**, plus 7 more at 5 sites for the picker's kind table, and two raw words
  that are font bitmap bytes rather than references (`--data`). A single missed `adr` would have left half the
  firmware reading the stock table and the other half the relocated one. `tests/test_refcover.py` runs the
  measurement over every `copy` hook in `hooks.json`, so a table relocated later is covered without being
  listed anywhere twice.
* **Font bitmaps look like table addresses.** A raw-word search over the whole image returns glyph rows whose
  value happens to equal the table's address. Each candidate has to be read in context before it is hooked.
* **Labels in the value picker are message ids, not strings.** The entry's `ids` field is an array of signed
  16-bit message numbers; Frank's own labels use negative numbers, which no stock id uses, and one hook answers
  those from Frank's table and passes everything else to the stock lookup. The same trick names the menu items.
* **There is no digits-only charset in the stock firmware.** Every text field is a call-sign-style charset of six
  input modes. Frank adds three small ones (digits, hexadecimal, digits with a `P`), in the stock format.
* **A `.data` section with nothing but zero-initialised variables links as NOBITS.** It then has no bytes in the
  image, so the variables live at addresses the updater never writes - erased flash that reads 0xFF. `armbuild`
  now refuses any NOBITS section in the patch, and the linker script forces `.data` to PROGBITS.
* **The screen does not refresh because a value changed.** The stock firmware redraws band A's mode tag when
  *it* changes something; Frank's own state changing is not an event it has. The badge therefore has a hook in
  the 5 ms task that recomputes every 100 ms and posts the erase, the draw and the commit itself. The idle-screen
  refresh path that looked like the natural place is never reached while nothing else happens.
* **The menu position the radio saves has to mean something to the next firmware.** The store keeps the last menu
  item at offset 0x38C, and the stock firmware trusts it. A Frank item number there crashed a radio that had been
  put back to stock, in the emulator, on the first boot. The patch now writes a stock item number instead, and
  `docs/OWNER_TEST_B.md` item 11 is the habit that covers the case where it cannot.
* **A field's width and its parser must agree.** Menu 651 is nine characters wide (a `P` and eight digits), and
  its save read eight. Typed as `000000091` - which is what a test that fills every cell
  does - the radio saved `9`. On a real radio nobody would have typed the ninth character, and the field would
  still have been wrong.

## [1VFO] goes into DR, and nothing takes it back out (2026-12-10)

Chapter 34 measured that `[1VFO]` on a DV channel turns it into DR (fn 0x62). A test row that wanted to come
back out pressed `[1VFO]` again - and the radio stayed in DR, which cost five rows of `b_picker.py` on the run
after that one, each failing with band A in class 2 where it wanted class 3.

Measured on the running radio instead of assumed (`drprobe.py`): from DR, `MODE` goes to **FM**, and the next
`MODE` to DV. `[1VFO]` and `[2MR]` only choose between the VFO and a memory channel. `b_picker.to_plain_dv`
presses `MODE` until band A reads class 3 with mode 0.

The habit that keeps finding these: when a key sequence has to put the radio in a particular state, read the
state back (`r.band(0)`) instead of trusting the sequence - and when it is wrong, probe the key one press at a
time rather than reasoning about what the key "should" do.

## The list opens through STEP, so it is a VFO list (2026-12-11)

The Frank list is opened by calling the stock **STEP Frequency** function (`orig_fine_key(FV_FN_STEP, ...)`): that
is what puts screen 0xD up, and the build hook then swaps the stock kind for Frank's. STEP is a VFO function -
a memory channel's step is the step it was stored with - so on a memory channel and on CALL the firmware does
nothing with it, and the list does not open.

The first reading of this was wrong in an instructive way. The hook sits on the **FINE** item, so the obvious
story was "FINE is a VFO function and the firmware refuses it there". The run said otherwise: `fv_astat.picks`
*does* move on a memory channel, so the hook is reached and Frank's code runs; it is the stock call it makes
that goes nowhere. Row P8 now presses `F` + `[#]` (the stock STEP item) on the same memory channel as a control,
and sees the stock picker refuse to open as well.

The gap is recorded rather than closed: rows P8 and P9 of `b_picker.py` assert what the radio does, and
`docs/OWNER_TEST_B.md` item 14 asks the owner whether picking on the VFO and storing with **Memory In** is
enough, or whether the list should be opened some other way for memory channels.

The wider lesson: borrowing a stock function inherits that function's *context rules* as well as its screen.
Check which channel kinds the donor is offered on - and when a counter says your code ran, do not explain the
symptom with a story in which your code never ran.

## Emulated audio plays in the radio's time, and the lock is not the window (2026-12-11)

`Radio.call(file, seconds)` starts a call file playing into the receiver and sleeps `seconds` of **wall** time.
The file is consumed at the emulated DSP's rate - about one radio second per seven wall seconds - so a
12-second call is still being decoded eighty seconds later. Two kinds of row broke on that:

* a row that changed channel "after the call" got new frames *after* the change, which is exactly what a
  channel change is supposed to invalidate, so the badge kept showing the heard mode;
* a row that waited "fourteen radio seconds" for the ten-second window to close waited while the call was
  still arriving, and the window never closed.

`b_badge.wait_audio_end()` sleeps until the file has played out (its length is in the file size), and
`b_badge.wait_quiet()` polls `fv_pub` until `recent_mode` is 0.

The second half of that fix was a reading error worth keeping: `wait_quiet` first waited for `lock_mode` to
clear as well, and timed out every time. The **lock** is cleared by a channel change, not by time (spec
section 2); the **window** is what a pick comes back from. Waiting for the wrong field looks exactly like the
firmware being broken.

## A gate row that forgets its screenshot suffix dies before its first check (2026-12-11)

`bemu`'s `shot()` refuses to overwrite a screenshot that already exists, on purpose: a published figure must
not be silently replaced by a later run. Every row of `b_gates.py` therefore passes `--tag t11` or
`--suffix _t11` so the gate run's screens get their own names. One row, `3-6`, was written without one, so the
re-run of `b_dsp.py` hit `ch36_t3_boot.png exists; not overwriting` at its first screenshot and exited after
48 seconds.

The tell in the summary is **0 PASS, 0 FAIL**: the script did not fail a check, it never reached one. A row
whose log shows no checks at all has a harness fault, not a firmware fault - read its log before reading any
code. (The runner's own report is honest here, which is the point of counting passes and failures separately
from the exit code.)

Re-running one row rewrites `build/emu/gates/summary.json` from that process's rows alone, so a single-gate
re-run is merged back into the main run's snapshot rather than replacing it.

**Three more passes of the same fault, 2026-12-11,** after the badge change meant every picture had to be
taken again:

* The tag is not always a suffix: `transmit()` appends `_tx`, so `ch36_t6_h1_dv_plain_t11_tx.png` carries it
  in the middle. Moving `*_t11.png` aside missed those, and the row died on the first one it reached.
* A row that dies this way has already written the pictures before the clashing one, and those then block its
  own re-run. Clear a failed row's pictures before asking it again.
* So the runner does it now: `--tag` names a run, a **full** run whose tag is already on disk is refused
  before the first emulator starts (naming the file it found), `--only` is taken as a deliberately resumed
  run and only warns, and a row whose log ends in `exists; not overwriting` is recorded as
  `NAME CLASH, not a result`.

## Making state one-shot takes the test's observable away with it (2026-12-11)

`fv_once.msg` is the text a refusal leaves for pop-up 3. The picker's pop-up was once lost because the caller
cleared it immediately after asking for the pop-up, and `kw_popup` only *posts* event 0xC - the display task
draws later. The fix was to clear it in `fv_popup3`, where it is used.

That fix broke five test rows. They read the pending pointer after the refusal (`r.fv_msg()`) and compared the
text, while also checking that the pop-up had been counted - two assertions that cannot both hold once the
pointer is cleared by the draw. The run said `66 PASS, 5 FAIL`, all five with `text ''`, and every counter said
the refusal had happened correctly.

The answer is to read what was **drawn**, not what is **pending**: `fv_show_msg` copies the text into
`fv_pp_text`, which is rewritten in full before every use and never cleared. `Radio.fv_shown()` reads it, and
`fv_shown_wait(expected)` waits for the draw, because the display task runs a few of the radio's milliseconds
later and however many wall seconds this host happens to be worth. The `popups` delta is what ties the text to
this refusal rather than an earlier one.

Two smaller things fell out of it:

* `fv_pp_text` is a file-scope `static`, so it is a LOCAL symbol: `armhook.read_symbols` needs `with_local=True`
  to see it. `b_picker.shown_msg` had been asking for it without that, catching the exception and returning
  `None` - and its check read `msg is None or msg == "..."`, so it had been passing without testing anything.
  A test that tolerates its own instrument being broken is not a test.
* When a one-shot is introduced, grep the suites for every reader of that state in the same change.

## The framebuffer is not the screen, and one commit pushes the whole picture (2026-12-11)

The TH-D74's panel hangs off EMIFA CS4: the firmware writes a window (command 0x22 with left, right, top and
bottom) and then streams pixels into it. Writing into the RGB565 framebuffer in DDR therefore shows nothing by
itself, which is why the badge's redraw ends with the commit post 0xC0037D4C.

Before making the badge wider than the stock element, that raised a question worth measuring rather than
guessing: does a commit push the element's rectangle, or more? Poke a red block into the framebuffer outside
the tag's element, change the badge so that H4 posts its redraw, and the block appears on the panel - as does
one poked at the far side of the screen. The commit pushes the picture, not the rectangle. A redraw of the
whole screen afterwards (two presses of `[A/B]`) wipes the pokes, which is the control: the firmware had
repainted that memory itself.

The emulator earns its keep here precisely because it models the panel rather than the framebuffer
(`qemu-machine/src/thd74.c` keeps its own 240 x 180 buffer and fills it only from streamed pixels). A test that
read DDR alone would have believed in a badge the radio never showed.

That measurement is sound and the wider badge still failed, for a different reason: see the next entry. Being
able to *reach* a pixel is not owning it.

## A text the firmware draws later cannot be read after a fixed sleep (2026-12-11)

The second half of the entry above, and the reason the fix polls rather than sleeps a little longer. `kw_popup`
only posts event 0xC; the handler that copies Frank's refusal text into the status bar runs when the display
task next gets to it - a few of the radio's milliseconds, and however many wall seconds this host is worth with
a second emulator running beside it. So even reading `fv_pp_text`, the buffer that is *not* cleared, has to wait
for the draw rather than assume it: `Radio.fv_shown_wait(text)` polls, and the counters (`gate_refused`,
`popups`) say the refusal happened. Neither should be read on a stopwatch - the same reasoning as the audio
timing lesson above: ask the radio, do not time it.

(What actually emptied rows H5, H13a, G1, G3 and G5 on 2026-12-11 was not the latency but the one-shot clear:
they read `fv_once.msg`, and `fv_popup3` clears it as it draws. Both are true, and the fix answers both.)

## A badge may not be wider than the element it replaces (2026-12-11)

The owner asked for bigger mode tags, "on par with the PTT font size". Eight-row letters with 2-px strokes do
not leave room for four of them in the stock mode-tag element, 24 px wide, so the first build grew the badge
to 36 px: 24 of stock element and a 12-px strip to its right, which every screenshot in the journey showed
empty, and which the module erased itself when the stock tag came home.

It drew, and it did not hold. Every screenshot showed the pill cut off at exactly 24 px, the right-hand end
black. The masks in DDR were byte-for-byte the builder's; the disassembly of the draw loop counted to 36 and
indexed the right bytes; painting a marker into the strip showed nobody touching it for eight seconds at a
time; and forcing a redraw through H4 alone left the full 35-px pill standing. Only a screen repaint lost it.

A gdb watchpoint on the one pixel settled it in a minute (port 1275, the one this host allows):

    (gdb) set *(unsigned short *)0xC22CA790 = 0xF81F     # (76,25), in the strip
    (gdb) watch *(unsigned short *)0xC22CA790

with the picker opened and closed from another thread. The writers, in order: 0xC0078CA0 painting black,
0xC007863C painting the picker's background, our own `fv_badge_h1_c` painting the badge - and then, after us,
0xC00785B6, reached from 0xC00788D2.

**Correction, 2026-12-14 (docs/CALLERID_DISPLAY.md section 2): the two addresses in that last sentence were
read wrong, and the conclusion drawn from them was wrong with them.** This paragraph said 0xC00788D2 was "the
firmware's tag dispatcher, a 15-case jump on the state byte at 0xC235E2FD", which blitted "the tag row" after
the element draw. Disassembled:

    c00788d2 push {r7, lr}
    c00788d4 ldr  r1, [pc, #0xb0]   ; = 0xc235e2fd
    c00788d6 ldrb r1, [r1]
    c00788d8 bl   #0xc00788e4
    c00788dc pop  {r1, pc}

It is a four-instruction wrapper around the **palette resolver**: 0xC235E2FD is the display *theme*, passed as
the second argument, and the 15-case jump inside 0xC00788E4 switches on **r0, the palette number**. It writes
no pixel. 0xC00785B6 is not a function either - it is `adds r5, r5, #2`, the store-pointer advance inside the
**erase-to-background loop** of 0xC0078498 entered with mode 0, which asks 0xC00788D2 for palette 8 once per
row. The thing that blacked out the strip was an ordinary element erase, bounded to that element's own
rectangle. The arithmetic never held either: that loop writes from p[0] to p[0]+p[2], so a call recorded as
x = 52 with a 24-wide rect cannot reach x = 76.

What actually owns x 76-101 is **element 42 or 43**, whose rect is (76, 20, 26, 12) in the *digital-line*
layout tables 0xC0131DA8 and 0xC0132488 - R8's "elements 42/43 have zero-size rects" is true of the analog
table 0xC01316C8 only - and R8's own proof 3 recorded exactly those being forced off in DV, which runs the
erase. That also explains why the eight-second marker proved nothing: the erase runs on a state change, not
on a timer.

**Two lessons, not one.** The rule below still stands and is the important one. The second is that an address
named in a gdb backtrace is a *frame*, not a function, and a jump table seen in a backtrace is not necessarily
switching on the variable you were thinking about when you read it. Four files carried this sentence for three
days because nobody disassembled the four instructions it named. Three minutes of `tdis.py` would have done
it. **Disassemble an address before giving it a name, especially a name that then becomes an argument against
doing something.**

**The rule.** A hook owns a rectangle only if it is the last writer to it. H1 is the last writer to the
element, because it replaces that draw; it is not the last writer to anything beyond it. Before painting
outside the rectangle a hook was given, find out who else writes there - a watchpoint on one pixel is cheaper
than any amount of reasoning about screenshots, and it answers the question that screenshots cannot: *who*,
not *whether*.

What shipped instead: the same PTT-sized letters, three to a pill, inside the 24-px element - `NXD`, `DST`,
`FRK` for the three four-letter names. Widening the badge is still possible, by hooking the dispatcher so the
module draws last; that is a proposal in `docs/PLAN.md`, with its own insertion-safety case to make, not a
mask change.

## The image lint cannot tell a bitmap from a pointer, and should not have to (2026-12-11)

`armbuild` refuses an image holding an aligned word that points into ARM local RAM (0xFFFF0000-0xFFFF1FFF,
with the boot-mode mailbox at the top of it), directly or shifted left 1-8 bits. The wider badge's masks are
five bytes a row, and a solid pill row followed by another put `F0 00 FF FF` in one aligned word: 0xFFFF00F0,
a number to us and a mailbox pointer to the builder. Eight files of flagged offsets, every one of them pixels.

The temptation is to teach the lint about `.rodata.fv_badge_*`. The better answer is to stop generating the
words: pad each mask row to a multiple of four bytes and align the array, so an aligned word can only be made
of one row's own pixels, and a `test_fvbadge` case walks every pill, border and label - shifts included - and
fails if one ever forms such a word. The guard keeps its teeth; the data stops setting them off.

## A runner that waits for the emulator counted itself as one (2026-12-11)

`bemu.qemu_count()` searched `ps -eo args` for `qemu-system-arm\S*\s.*-M thd74` anywhere in a line, to hold
this host to two TH-D74 emulators. An overnight script that waits with `pgrep -f "qemu-system-arm -M thd74"`
has that text in its own command line, and so does the shell that started it: two of them, and every new run
was refused with "two TH-D74 QEMUs already run on this host" while none did. The pattern is anchored now
(`re.match`). Any check that greps a process table should anchor at argv[0], or it will eventually find
itself.

## A pixel comparison needs the two radios to start alike (2026-12-11)

Row P16 proves the stock value picker is untouched by comparing screenshots from two sessions - one on the
stock image, one on the patched one - pixel for pixel below the status bar. On the gate run of 2026-12-11
three of its rows failed, all of them *main* screens, and the diff was eight pixels wide at x41-48: the stock
session was showing TX power `L` where the patched one showed `H`. Nothing to do with the patch, and nothing
to do with the keys either - the two **boot** screenshots, taken before any key is pressed, already differed
in exactly those pixels. The two images carry identical settings - `flash.b.bin` and
`flash.k.call.bin` are byte-identical below 0x200000, so every stored value the radio reads at boot is the
same, and the only differences are the ARM patch and the DSP segment - so what differed is something about the
session rather than something either build contains. The reference session runs with the DSP simulator off
(`sim=False`) and the patched one with it on, which is the obvious suspect and is not yet proven.

The lesson is about the shape of the test, not the cause. A comparison of two sessions is only evidence if
they start in the same state, and that precondition should be *checked*, not assumed: P16 now compares the two
boot screens first and says so plainly when they differ, and skips the main-screen comparisons in that case
rather than reporting three failures that name the wrong thing. A test that cannot tell "the patch drew
something" from "the other radio was in a different state" will eventually send someone reading the wrong
code - this time for about twenty minutes.

## The TX-power letter at boot is not a property of the image (2026-12-11)

Chasing P16's three failures turned up the actual variable. The main screen's second row reads `PTT H FM` or
`PTT L FM` - the transmit power the radio will use - and across tonight's runs of the **same** image,
`build/emu/flash.b.bin`, it was `H` in every skeleton, badge and table boot and `L` in the b_cpsr run; the
stock reference session in P16 also booted on `L`. Measured, not guessed: the eight-pixel box just right of
the `PTT` badge holds 152 bright pixels for `H` and 56 for `L`, and the two runs that showed `L` are the two
that boot differently - one with a gdb client attached and breakpoints on twenty sites, the other with the
DSP simulator switched off. What sets it is not yet known (the battery-voltage reading is the obvious
suspect, since the radio limits power on a low supply).

For the tests the conclusion is the same whatever the cause: **a pixel comparison between two sessions must
not assume the two radios booted into the same state.** P16 now checks the boot screens against each other
first and says so when they differ. For the chapter the conclusion is narrower and worth keeping: a
screenshot is a photograph of one run, and two photographs of "the same radio" can legitimately differ in
places the patch never touches.

## A test written for the stock image walks off the patched one (2026-12-11)

`b_cpsr.py` reaches every hook site by keys, and step 6 is `F` then `[*MHz]`, which on Kenwood's firmware is
*rejected* - an error beep, the F list stays open, and the next `F` cancels it. On the patched image that
key pair is the whole feature: it opens the Frank mode list. The script pressed on regardless, and seven
blind `DOWN`s that should have landed on the F list's item 7 (SHIFT) landed on item 6 (Object Beacon); `ENT`
opened the APRS station list, and the run spent its remaining twenty steps in a part of the radio the test
knows nothing about. Five of the twenty-one hook sites were never reached, and audit T1 - *every* hook site
runs in a privileged mode with its stack margin measured - was quietly five sites short.

The fix is the one this project keeps arriving at: read the radio back instead of counting presses. The F
list's cursor is in RAM, so the script now moves it to item 7 and checks it got there, and every later menu
sequence starts with a `to_main()` that backs out of whatever is actually open. The general rule: **a script
that drives the patched radio with a stock radio's key sequence is testing the wrong radio**, and it will
not say so - it will report the sites it missed as failures somewhere else entirely.

## A cache of a decision is not a record of what is on the screen (2026-12-11)

The badge's H4 hook recomputes the decision every 100 ms and posts a redraw *when the decision changes*:

    unsigned b = fv_badge_calc();
    if (b == fv_once.badge[0]) return r;        /* nothing changed                                      */
    fv_once.badge[0] = (uint8_t)b;              /* remember the new decision                            */
    int e = fv_badge_elem_shown();
    if (e) { post NFM off; post e on; commit; } /* ... but only redraw if the tag is on screen           */

Read those five lines together and the hole is plain: when the tag is **not** on screen the cache is advanced
anyway, and the redraw is lost for good - the next tick finds the cache already equal to the new value, so it
posts nothing, and the panel keeps whatever H1 last drew. Row T3 of the behaviour table caught it: a YSF lock
cleared by a channel step that followed a transmission left the radio showing a blue `YSF` badge while
everything behind it said Auto. A probe that printed the counters and the cell confirmed it in one line -
`lock_mode = 0` with the cell still 0x2BFA for sixty seconds - and reading `fv_once` out of the running
emulator gave the proof: `badge[0] = 7` (FRNK), `badge_drawn = 4` (YSF). Decided one thing, drawn another.

Two rules came out of it:

* **Decide nothing while the thing you are deciding about is hidden.** H4 now returns early when band A's tag
  is not on screen, so the decision is taken only when it can also be acted on.
* **Compare against what is on the screen, not against what you last decided.** H4 now posts whenever
  `badge_drawn` disagrees with the decision, not only when the decision changes, and H1 records a `0` when it
  hands band A's own tag back to the stock draw so that `badge_drawn` is never stale. The post sets
  `badge_drawn` optimistically as well, so a post that never reaches H1 cannot turn into a 10 Hz redraw loop.

And the test lesson, which is the happier one: the row that found this is the only one in the suite that reads
the *badge* after every step of the behaviour table rather than the state behind it. The check that passed -
`key_how == 0`, the lock really was clear - would have shipped the bug.

## The emulator's power key writes nothing, so "survives a power cycle" cannot be tested here (2026-12-11)

Audit T1 has reported the two stock block-save sites (0xC001CC0C, 0xC001D0AA) as NOT REACHED since the hook
measurements of 2026-12-10, with the note that the power-off press did not visibly switch the radio off. A
probe tonight turned that note into a measurement: pick NXDN on the VFO, press the power key, and the
session's `flash.bin` is byte-identical thirty seconds later (sha256 prefix `67214e1d` before and after);
reboot from that flash and the route reads `DIRECT / DIRECT`. So what row T13 was doing is a **battery pull**,
not a power cycle, and the VFO route it expected back is the stock working channel - which Kenwood's firmware
writes during its power-off save, the save that never runs.

The distinction is worth keeping because the two halves of Frank's state persist differently. Frank's own
settings block is written by the module as each value is entered, so it is on the flash already and comes back
from a battery pull; the pick lives in the stock working channel and does not. T13 now says exactly that and
leaves the real power cycle to the owner's list (item 15), with the fix named in case it fails there: store
the per-channel mode in Frank's own block as well.

## A diagnostic run is a radio too (2026-12-11)

Two TH-D74 QEMUs may run on this host, and the gate runner uses both for the rows that compare a patched
session with a stock one. Starting a probe beside a gate run therefore spends the runner's second slot, and
tonight gate 3c died on `bemu: two TH-D74 QEMUs already run on this host` - a real row lost to a diagnostic
that had nothing to do with it. The probe was worth running and found a genuine defect, so the rule is not
"never probe during a run"; it is: **a probe started beside the runner has to be counted against the same two
slots**, and the row it displaces has to go back on the re-run list straight away.

## A Full Reset does not clear Frank's settings (audit T7, measured 2026-12-11)

Menu 999 Full Reset, with every Frank value in the store, leaves 0x00FA0-0x00FFF **kept**: the extension
still reads `010001ff00000000...` and the v1 block is still there, the radio boots, and Menu 650 still opens.
Kenwood's reset walks the settings it knows and writes their defaults; it does not erase the block, so the
bytes Frank put in a range the stock firmware never reads survive it.

Two things follow, and both belong in the owner's hands rather than in a comment:

* **Going back to stock is clean.** Kenwood's firmware ignores 0xFA0-0xFFF, so leaving Frank's bytes there
  changes nothing about a stock radio - which is what `stock_with_settings()` in `b_menu.py` already checks
  pixel for pixel.
* **A Full Reset is not a way out of a bad Frank setting.** If a value ever wedges the module, the reset the
  manual points at will not clear it. The way out is Menu 810 from a card backup, or writing the defaults
  from the menu; the start-up check `fv_boot_check()` is what has to catch a value that cannot be entered.

## Two ways to read an instrument wrong (2026-12-11)

The gate run's last two failures were both the test misreading its own instrument, in opposite directions.

**A-T9 sampled something transient.** The row raises the Frank pop-up, photographs the screen a second later,
and compares that with a photograph taken twenty seconds after: different means it cleared. On the final image
the two matched, and the row said the pop-up had never cleared - when in fact it had cleared *before the first
photograph*, so both pictures were of the same empty main screen. A check that only passes while the feature
is slow is not a check. The row now fingerprints the framebuffer below the status bar every 0.3 s from the
moment of the key (pmemsave, not `shot`, which refuses to overwrite and is too slow to catch it) and reports
when the picture changed and when it came back.

**A-T11 counted lines that said nothing.** The DSP watch prints once a second whether or not it caught
anything - `watch c2025a90+7a570: 0 (pc, block) pairs this second` - and the row counted every line that
mentioned the watch. An eighteen-second run on the stock-DSP image therefore reported "18 DSP accesses in
Frank's window", and quoted three lines that each say zero in its own failure message. The failure text
contained its own refutation, which is the useful detail: **print the evidence in the failure, and the next
reader gets the bug for free.**

## A check on bytes nobody changed is not a check (2026-12-11)

Gate B7 saves the settings to the card with Menu 800 and loads them back with Menu 810, and it reported:

    FAIL B7: Menu 810 restored Frank's settings: ffffffffffffffffffffffffffffffff
    PASS B7: Menu 810 restored the Frank extension

Both lines are about the same restore, so one of them is lying. The failing one was right. The row wiped only
the v1 block before the load and left the 80-byte extension alone, so "the extension came back" was a check on
bytes nothing had touched - it would have passed with the card removed. And the restore had indeed never run:
Menu 800 ends on an **information dialog**, `Saving the Data is completed`, whose only softkey is OK, and OK is
`ENT`. `leave_menu()` presses `MENU`, which that dialog ignores, so the radio sat on it for the rest of the row
- the three Menu 810 screenshots are three photographs of the same dialog - and every key meant for the restore
went nowhere. A probe confirmed it from the other side: with both blocks wiped, the flash file does not change
and nothing comes back.

Three things to carry:

* **Wipe everything you are going to ask for back.** A restore test that leaves one value in place is testing
  that value's stubbornness, not the restore.
* **A pass and a fail about the same action deserve a second look.** The pair above is the whole bug, printed.
* **Dialogs are not menus.** `MENU` steps out of lists and pages; an information dialog with an OK softkey
  wants `ENT`, and a helper that only knows `MENU` will leave the radio parked on it without ever saying so.
  The screenshots said so - which is the argument for taking one at every step.

## OK is a short [A/B], and the way to find that out is to press every key (2026-12-11)

Gate B7's restore half was stuck on Menu 800's closing dialog, `Saving the Data is completed`. `MENU` does not
clear it - that much was already known - so the fix pressed `ENT`, on the reasoning that the dialog's only
softkey is `OK` and `OK` is usually `ENT`. The screenshot taken straight afterwards is still the dialog. The
guess was wrong, and it cost a whole gate run to find out.

The second attempt measured it instead. A probe reached the dialog, fingerprinted the framebuffer, then pressed
each of the seventeen keys in turn - short presses first, long presses after - and stopped at the first press
that changed anything:

    on the dialog: screen 0x7 fingerprint 57d194174aa9f21b
    short ENT   -> screen 0x7 fingerprint 57d194174aa9f21b
    short MENU  -> screen 0x7 fingerprint 57d194174aa9f21b
    short AB    -> screen 0x0 fingerprint b685708982a920d9  CHANGED

**OK is a short press of `[A/B]`**, and it goes straight to the main screen rather than back to the menu. That
is the same shape as the text editor's `Back` and `Clear`: the labels on the bottom line are ordinary keys, not
softkeys of their own. This radio has no softkeys, so every label on that line is a key somewhere else on the
body, and the only way to know which is to try them.

Three presses of a seventeen-key sweep against a second lost run: the sweep is cheaper every time.

## Two files, and the check only ever looked at one of each (2026-12-11)

The updater build printed this, and it reads like both files were verified:

    FIRMWARE-OK
    DSP-OK
    DSP-RX-OK

It is three checks over two files, and the pairing is the trap: `FIRMWARE-OK` compared the **full** updater's
ARM segment, `DSP-RX-OK` compared the **receive-only** updater's DSP segment, and nothing ever compared the
receive-only updater's ARM segment to anything. That was the file the owner flashed. (It turned out to be
byte-correct - the radio had been given an older updater by mistake - but the build had no way of knowing that
and said OK regardless.)

Two things to carry:

* **Check every artefact you ship, not every kind of artefact.** Two files with two segments each is four
  comparisons. Three lines of output for four facts should have looked wrong on the page.
* **A green line names what it checked.** `FIRMWARE-OK` said nothing about which file; it now prints
  `FIRMWARE-OK` and `FIRMWARE-RX-OK`, so a missing one is visible rather than inferred.

The related failure at the owner's end is the same shape: three folders on a Desktop named
`TH-D74_FRANK_RX_Update_V1.11`, `TH-D74_FRANK_TX_Test_V1.11` and `TH-D74_FRANK_B_Update_V1.11`, of which only
the third is the current one. Build artefacts handed to a person need names that say which is newest, and the
old ones should be moved out of reach rather than left beside the new one.

## The emulator validated the one code path that cannot fail (2026-12-11, on the air)

Frank Mode's transmitter passed every emulator test of phase E4 - five modes, the DSP's own modulation captured
and host-decoded, speech identical to the host build's - and then, on the owner's radio, produced a carrier that
no receiver could decode in any mode: MMDVMCal logged 606 frames at BER 0.00000% for stock D-STAR from the same
radio minutes earlier, and **nothing at all** for YSF, P25 and NXDN.

Three things made that outcome invisible to the test suite:

* **One function, two paths; the tests took the safe one.** `fv_tx` (`src/fv_engine.h:461`) pulls a sample from
  the 24 kHz ring, and when the ring is empty it substitutes zero and carries on without a word. Two lines
  above, `if (e->work_inline) while (... FV_RN(&e->mod24) == 0 && fv__tx_next(e)) {}` generates on demand - so
  with `work_inline` the ring *cannot* be empty. The host build sets it; the DSP build does not, and fills the
  ring from an idle task with 100 ms queued ahead. Every host and emulator test ran the branch that cannot
  underrun. **Rule: when a function has a branch only one build takes, the other build's failure mode is
  untested by construction. Test it on purpose, or make the silent path loud.**
* **A simulator that is not real time cannot test timing.** The emulator runs at 1.35-1.55x and gives the DSP
  all the wall-clock it wants per block, so a queue that drains on hardware never drains there. The E4 table
  checked the *content* of the modulation (decode, ids, voice frames) and nothing about its *timing*.
* **Nothing counted the failure.** `fv_stat` has counters for a dozen things but not for an empty modulation
  ring, and `fv_stat` is unreadable on a real radio anyway. A fault with no counter and no readout can only be
  found by listening to it.

The transmit path's two unmeasured constants are still unmeasured: `tx_fs_per_khz` is *derived* from an assumed
+-1.2 kHz peak for the stock GMSK capture, and `tx_invert` was never measured at all - `src/fv_engine.h:41`
says so in as many words ("not known until a bench measurement"). **A constant whose comment admits it is a
guess should block the feature that depends on it, not ship inside it.**

## Measure with an instrument that does not need to understand the signal

Most of this session was spent chasing a 50 dB difference in received level that did not exist. MMDVMHost prints
RSSI only while a decoder holds sync, so for an undecodable signal the only RSSI lines it emits come from
noise-triggered false syncs - which is exactly what I compared against a clean D-STAR decode before concluding,
wrongly, that the carrier was 50 dB down. MMDVMCal's RSSI mode (`s`) samples continuously and prints max / min /
ave per second with no decode involved; it showed raw 47 for both stock D-STAR and Frank, `min = max` across
four consecutive seconds, settling in one measurement that the carrier was continuous and full strength.

* **A decode-gated measurement says nothing about a signal that does not decode.** Check what gates the number
  before reading meaning into its absence.
* **MMDVMCal is the hotspot's oscilloscope.** `s` for level, `K` / `J` / `j` / `n` / `b` for per-mode FEC BER,
  `w` for the modem's own sync messages. It needs the serial port, so `mmdvmhost` must be stopped; it takes
  `<speed> <port>` (`115200 /dev/ttyAMA0`) and defaults to 433 MHz, so set the frequency with `e` first.
* **Always run the control.** The 606-frame, zero-error D-STAR BER run is what made YSF's empty output evidence
  rather than an untested instrument.

## A filter that matches nothing reads exactly like a negative result

Twice in one session a wrong search produced a confident wrong answer about the radio. `grep "received RF"`
missed every decode because MMDVMHost writes `RF header received`, which is how "the hotspot has heard nothing
all day" survived for hours while it had in fact heard 17 transmissions. Then `awk '$2 > "22:20:00"'` on a log
whose fields are `M:`, date, time compared a date against a time and silently matched nothing.

**Rule: before reporting that a log contains no evidence of something, prove the query can find it** - run it
over a window that is known to contain a hit, or print the line count the filter saw.

## A long FIFO in front of a hard deadline is not slack (2026-12-11)

`fv_work` did the honest thing in the wrong order: five receivers over a 341 ms receive FIFO, then the voice
decoder, then - last - refill the 24 kHz modulation ring the transmitter reads every 0.5 ms. Everything except
that ring has a soft deadline; the ring is the only thing in the task whose being late is audible, and on the
air it was audible 8.5 times a second. The FIFO's depth, which exists so the task can be late, is exactly what
made the task late.

Two parts to the fix, and the second is the more general one. The ring is filled first; and while transmitting
the receive samples are *dropped*, not merely ignored, because a radio cannot hear anything while it transmits,
so the work was worthless both during the transmission and after the release.

**Rule: in a task that serves more than one consumer, order the work by deadline, not by how the data flows -
and when an input's output is worthless, discard it at the source rather than queueing it.**

## Inlining can cost you the link (2026-12-11)

The engine is a header of `static inline` functions and the DSP module is built `-O3 --opt_for_speed=5`. Adding
a second and third call site for the modulation fill loop - two lines - overflowed the DSP's DDR window, because
each site inlined `fv__tx_next` and everything under it. The error names the section that happened not to fit
(`.switch`, size 0x98) and says nothing about which function tripled in size, so it reads like being 50 bytes
short of a 500 KB region.

Factoring the loop into one `__attribute__((noinline))` helper freed about 15 KB - from a change whose source
diff is smaller than the comment above it. Note `static inline` plus `noinline` draws a warning from TI's
compiler; `static __attribute__((noinline, unused))` is the combination that compiles clean on both cl6x and
gcc.

**Rule: in an inline-everything build, a call site is a copy. If a helper is called from more than one place
and is not on the sample-by-sample path, say `noinline` and say why in a comment** - otherwise the next person
to add a call site pays with a link error that points at the wrong thing.

## A zero region is not free, but a watched zero region is (2026-12-11)

Even after that, the module was 0x23A bytes too big, and the window start moved from 0xC2026000 to 0xC2025AA0.
A region of zeros inside someone else's firmware is the most dangerous kind of free space: zero-initialised data
looks exactly like unused memory. Three things made it safe to take, and all three were needed:

* the last non-zero byte in the stock segment is at 0xC2025A8F, and what ends there is a recognisable table of
  DDR pointers - the region has a visible end, not just a run of zeros;
* audit A-T11 had already watched 0xC2025A90+0x7A570 for DSP accesses through FM receive and transmit, APRS,
  D-STAR transmit and the GPS log, and recorded none;
* `fvseg.py` refuses to write over a stock byte that is not zero, so a wrong start address fails the build
  instead of reaching the radio.

**Rule: before using someone else's memory, find the end of the structure above it, watch the range under real
use, and keep a tool that refuses the write - a static read of "it's all zeros" is not evidence.**

## The control was in the capture, and the explanation still did not use it (2026-12-11)

The off-air capture held a Frank YSF key-up and a stock D-STAR key-up seconds apart, which is why the deviation
error could be measured at all. But the write-up explained the error by guessing that the chapter 24 GMSK
capture's 0.0523 FS peak "must be about 3.0 kHz" - when the D-STAR burst in the same file, measured by the same
script, peaked at -0.92 / +1.42 kHz, exactly the +-1.2 kHz that had been assumed all along. The premise was
right; the hidden assumption was that Frank's samples and Kenwood's are scaled alike on the way to the
modulator. They are not: Frank's arrive with about 2.6x the gain, and nobody knows yet why.

The fix is unaffected, because the constant was calibrated on Frank's own path - FS written in the emulator
against kHz measured on the air. But the wrong explanation hid a real open question, and a constant that
absorbs an unexplained gain is calibrated to *this* radio with *these* settings.

**Rule: when a measurement has a control, make the explanation account for the control's numbers too. An
explanation that would still stand if the control had come out differently is not an explanation.**

## A positional initialiser is invisible to a grep for the field's name (2026-12-11)

The deviation fix was one constant: `FV_TX_FS_PER_KHZ` 0.0436 -> 0.01754, used by `fv_tx_f32` whenever
`cfg.tx_fs_per_khz` is 0. Before building I checked for overrides the obvious way:

    grep -rn "tx_fs_per_khz" --include=*.c --include=*.h . | grep -v fv_engine.h    # no hits

and concluded that the default was what the radio would transmit. It was not. `dsp/hook/fv_hook.c` sets the
field **positionally**:

    static const struct fv_config CFG = { DV_MODE_DMR, 3112345, "N0CALL", 91, 1, 0x293, 1, 0, 0.0436f, 0, 2, 0, 0 };

The ninth value is `tx_fs_per_khz`. The grep could never see it, the host tests all leave the field 0 so they
exercised the new constant and passed, and the updater built, verified and hashed clean. What caught it was
measuring the emulator's own transmit capture and finding the outer symbol level unchanged to five decimals -
0.08559 FS before the fix and 0.08559 FS after.

Two rules, and the second is the one that saved it:

* **A grep for a field's name does not find a positional initialiser.** When a change depends on a default,
  check the type's initialisers, not the field's name - and prefer designated initialisers in new code so that
  the next grep works. `tests/test_txscale.py` now reads the field order out of the header and fails on any
  positional initialiser that sets this field.
* **Verify a constant by measuring the output of the thing that was built**, not by reading the source that
  went into it. The source was right the whole time.

## A loopback cannot test what the receiving half forgives (2026-12-12)

Frank transmitted C4FM **inverted**, on every mode, from the day the transmit path was written. Carrier
present, deviation right, framing right, sync word clean - and upside down, so no standard receiver could sync.
The symptom on the air was "the radio keys up and nothing decodes", which looks like a hundred other faults.

Every test the project had fed Frank's transmit output into Frank's receive input. `src/dv_rx.h:76`:

```c
int pol;   /* +1 normal (+3 = negative sample), -1 inverted, 0 unknown */
```

The receiver **auto-detects polarity**. It decoded the inverted signal perfectly, every time, in the host
self-test and in the emulator, and reported success. The bug was not merely undetected: it was undetectable by
that class of test, and adding more loopback tests would never have found it.

* **When both halves of a test are yours, the test can only find faults that neither half tolerates.** List
  what the receiving half adapts to - polarity, timing offset, gain, frequency offset, bit order - because each
  one of those is a transmit fault the test is structurally blind to.
* **Each of those needs either an external reference or an assertion on the raw output.** The fix here is
  `tests/emu/b_dsp.py` `tx_pol()`: it measures the sign of the sync word in the built image's own McASP
  capture, with a detector that gets no vote on what "normal" is.

## A detector has to pass the reference before its verdict counts (2026-12-12)

`tests/emu/ysf_demod.py` reported 12 framed frames of 89 on Frank's transmission - bad, but the sort of number
that invites tuning. Pointed at an **FT2D** in the same capture, a signal the hotspot decodes at 0.1-0.3 % BER,
it found 4 frames in about 159. Its verdict on Frank had no information in it, and neither did the earlier
polarity verdict that `docs/ONAIR_20261211.md` section 6 had been written around.

* **Measure the known-good signal first.** If the instrument cannot see a signal that works, nothing it says
  about a signal that does not work is evidence. This costs one extra run and it retired two wrong conclusions.
* Related failure in the replacement detector: a **fixed** 100 ms frame grid made the FT2D look unframed (mean
  correlation 0.120, 85 peaks off the grid), because 16 seconds at 100 ppm of symbol-clock error drifts almost
  eight symbols. A free-running transmitter is not locked to your clock - track the grid (+-8 symbols per frame
  in `tools/c4fm_sync.py`), do not assume it.
* And a third, in the same detector, found only once it had tests of its own (`tests/test_c4fm_sync.py`): it
  chose the polarity by the **fixed-grid** score and tracked the grid afterwards. On a signal with 120 ppm of
  drift it therefore chose the **wrong polarity outright**, with 57 of 60 frames sitting in the polarity it had
  rejected. **Never rank candidates by a measure that the artefact you are compensating for degrades** - score
  each candidate the way you will finally measure it. The on-air verdicts did not change, which is luck, not
  design: the instrument that finds a fault is itself a thing that needs a reference and a test.

## A quality number means nothing without the reference beside it (2026-12-12)

Frank's transmissions were judged on zero-deviation gaps: 3.19 % of the burst and 94 holes before the fix,
0.49 % after, with one 361 ms hole left over that went into the plan as a residual underrun. In the capture
that finally held a reference, the **FT2D** - a radio that decodes - measures **0.36 % of its burst in gaps
over 0.5 ms, with a 9.28 ms maximum**, against Frank's steady-state 0.19 %. The metric's floor is set by the
measurement chain, not by the transmitter.

And the 361 ms hole was not an underrun at all: it starts **10 ms into** a 0.95 s key-up, so the carrier was up
and modulation had not started. That is start-up latency (now T9), and it was mis-filed for a day because the
number was read without asking where in the burst it sat.

## A list of mode names, written down twice, defeated the fix and its check together (2026-12-12)

`fv_dev_khz[YSF]` was raised from 1.8 to the 3.0 kHz an FT2D actually transmits. The image was rebuilt and the
radio's output **did not change by one part in ten thousand**: 0.03446 FS before, 0.03446 FS after.

The array is indexed by `DV_MODE_*`, and `franken/dv_tx.h` says
`{ NONE, DMR, P25, NXDN, YSF, M17, DSTAR }` - YSF is **4**, M17 is **5**. `tools/modlevel.py` held that order
in a tuple typed out by hand with those two transposed. So the edit went into M17's row; and the measurement
written the day before specifically to catch a constant that fails to reach the radio **agreed that the fix had
landed**, because its expectation was built from the same wrong tuple. One transposition in a list of seven
strings disabled the change and its verification in the same stroke.

The arithmetic that exposed it is worth keeping, because it is the general shape of an index bug: with the
indices right, the three modes under test read **one** pulse-shape factor (1.084, 1.088, 1.092 for DMR, P25,
YSF) instead of three unrelated ones, and the old YSF figure, 0.819, is exactly 1.092 x 1.8 / 2.4 - the mode's
own level over the neighbouring mode's asked level. **When one row of a table disagrees with its neighbours by
a suspiciously exact ratio, suspect the index, not the physics.**

* **Never write an enum's order down a second time.** `tools/modlevel.py` now parses it out of the header;
  `tests/test_txscale.py` fails if any tool repeats it, if a row of the array loses the comment naming its
  index and mode, or if `fv_a3` drifts from `dv_mod`'s own `a3[]`.
* **A check whose expectation shares an assumption with the code under test is not independent.** This one read
  the deviation from the header - good - and the mode index from a hand-written tuple - fatal.
* **Measure against a radio that works, not against a document.** The 2.4 kHz everyone quotes for YSF was
  wrong twice over: wrong row, and the right row wants 3.0, which is what the radio the hotspot decodes puts on
  the air.
* And the cost of a calibration fitted on top of an index bug: `FV_TX_FS_PER_KHZ` had been derived from a YSF
  burst while YSF's deviation came from M17's row, so it swallowed the 2.4/1.8 error and **every mode had been
  transmitting about 32 % wide for a day** - DMR near 2.57 kHz against a nominal 1.944. Two captures, two days
  apart, agree on the real figure to 0.7 %. **A constant fitted to absorb an unexplained discrepancy hides the
  bug that caused it**; the 2.485 divisor in the old comment was that discrepancy, written down as if it were a
  measurement.

## Do not add variables while diagnosing one (2026-12-12)

Mid-session I enabled all five digital decoders on the hotspot "to see which one caught anything". MMDVMHost
then logged **nothing at all** through two strong transmissions, including ones it had been decoding. Reverting
to YSF only brought the reference's decodes straight back at 0.1-0.3 % BER. An hour of capture was spent on a
confound I had introduced myself, and the honest thing was to say so.

Also void for a related reason: the `RXInvert` test. The FT2D still decoded with `RXInvert=1`, so the setting
never reaches the YSF demodulator on this modem - **verify that a control does something to the reference
before using that control as a test**.

## A transmitter that never sent the frames its own receiver asks for (2026-12-12)

The audit that found it was a plain one: read what a key-up puts on the air, mode by mode, and compare it with
what each mode's standard says a receiver needs. Three findings, in order of how badly they hurt:

* **P25 and NXDN emitted no call setup or release frame at all.** `FV_TX_HEADER`'s switch had a case for DMR,
  YSF and M17 and none for the other two, so a P25 transmission began with an LDU1 and an NXDN one with a voice
  frame. Our own receiver opens a P25 call on an HDU and ends an NXDN call on a TX_REL (`dv_rx.h` reads
  `NXDN_MT_TX_REL` and sets `end = 1`) - **the transmitter was missing frames its own receiver was written to
  wait for**, and neither side's tests could notice, because that receiver also starts on a late voice frame and
  ends on a timeout. Both halves were "correct" and the pair was broken.
* **Every mode sent its setup exactly once, as the very first thing on the air.** That is the worst possible
  place for the one copy: T9 measured 360.9 ms of carrier before any modulation on one key-up, and MMDVMHost's
  default `SelfOnly` drops a transmission whose call sign never arrived *without a log line*. The setup now
  repeats until it covers at least 80 ms (DMR 3, P25 2, NXDN 2, YSF 2, M17 preamble + 2 LSF), and the release
  twice.
* **M17 had no EOT.** The spec's end-of-transmission marker (the sync word repeated for a frame) was never
  defined, let alone sent.

Rules out of it:

* **Test the sequence, not the decode.** `tests/txframes_test.c` drives `fv__tx_hdr` / `fv__tx_term` for all
  five modes and asserts the count, the order, the frame types and that each setup frame decodes back to the
  call it announces. A test that only decodes a transmission end to end says nothing about frames a tolerant
  receiver does not need.
* **When both sides of a protocol are yours, write down which frames each one requires.** A receiver's tolerance
  is a feature for other people's transmitters and a blindfold for your own.

## Assert the ratio, not only the level (2026-12-12)

`tools/modlevel.py` printed outer / inner next to the measurement and exited on the outer level alone, so a
transmitter that had collapsed its four C4FM levels to two - right deviation, right power, undecodable - would
have printed `ratio 1.00` and passed. `tests/emu/b_dsp.py` had the same gap. Both assert the ratio now.

(The afternoon's `ratio 1.01` reading turned out to be the dashboard's own missing DC removal, not the radio.
That is no argument for leaving the hole: the measurement that scared me was the one the tests could not make.)

## The module area, again: a key-up function compiled for speed (2026-12-12)

The five modes' setup builders inlined into `fv__tx_hdr` at `--opt_for_speed=5` made a **9.4 KB function**, the
second largest in the module, and `.const` then missed FVDDR by 0x1257 bytes. `fv__tx_hdr` and `fv__tx_term` run
**once per key-up**; with `#pragma FUNCTION_OPTIONS(..., "--opt_for_speed=0")`, as the part-B functions already
use, the module links with 0xAA1 (2,721) bytes to spare. `fv__tx_voice` keeps speed - it does run every frame.

Rule: in this module, a new function is compiled for size unless it runs per sample or per frame, and
`--gen_func_subsections` plus `readelf -S` names the function to blame in seconds. The 2.7 KB that remain are
not room for the next feature: the next one needs the same treatment or a new region.

## A hook that tests for one value tests for one value

`fv_mode_step` asked `fv_band_class(0) == KW_CLASS_DV` and read that as "is band A digital". It is not: **DR is
digital too**, and a TH-D74 that has used the repeater list sits in DR, not DV. The whole Frank walk was behind
a condition the owner's radio never met, which looked exactly like a dead key.

The same mistake hid the explanation twice over: the band-B pop-up tested only for class 3 as well, so the one
message that might have said something useful could not fire either. When a class, mode or state has a *pair*
(DV/DR, FM/NFM, VFO/MR), a test for one member of the pair is a bug waiting for the user who lives in the other
one.

## The setting you are looking for may not be in the record

Byte 9 of the working record holds the mode nibble, so the DV-or-DR choice looked like it had to be a flag in
the same byte - and bit 3 even exists and even affects the cycle. It is not the one. `DV/DR Select` is a single
**global** byte reached through a pointer (0xC0011E32 reads it, 0xC0011E2A writes it), which is what a setting
in a menu that has no band argument should have looked like from the start. The first version of the emulator
test set bit 3, expected DR and got DV - the cheapest possible way to find out, and the reason to write the
reproduction before the fix.


## A CRC proves the bytes arrived, not that they mean anything

The YSF FICH carried `BN = 2` - block 2 of a total of 0 - in every frame of every transmission for weeks, and the
FICH CRC checked perfectly every time, because the CRC is computed over whatever four bytes we chose. Our
receiver read them back, agreed, and reported a clean decode. `tests/txframes_test.c` asserted `FI`, `DT`, `CS`
and that CRC, and passed. The header and terminator said `FN 4 / FT 2` - frame 4 of two - and nothing noticed.

A checksum answers "did these bytes survive the air". It cannot answer "are these the right bytes". The only
check that can is one that names the expected value of each field, and the only trustworthy source for that
value is a transmitter the target receiver demonstrably accepts. `docs/HEADERS.md` now lists every field of every
mode with where its value came from.

## Nonsense is visible without a specification

`BN = 2, BT = 0` and `FN = 4, FT = 2` need no standards document to condemn: a block numbered 2 out of 0 and a
frame numbered 4 out of 2 are self-contradictory on their face. The same read over the other four modes took
twenty minutes and found no second instance of it - but it did find NXDN announcing a call in a FACCH1 while its
own LICH says "SACCH superframe", which is not nonsense, just wrong, and needed the field constants to see.

Read your own constants aloud as sentences. "Frame four of two" is the sound of a bug.

## An instrument that cannot fail has not been checked either

Two measuring tools were lying while being used to verify the fix, and both had been passing:

* `tools/modlevel.py` clustered the TDMA gaps between DMR bursts as if they were symbols, so DMR's level ratio
  read 5.208 against C4FM's 3.000 while the transmitter was correct. The assertion was added on 2026-12-12 to
  catch a transmitter that emits only the outer two symbols; it was never run against a TDMA capture.
* `tests/emu/bemu.py decode()` discarded the analyser's stderr and exit code. When `analyze.py` died on a
  truncated frame's non-UTF-8 call sign, `b_dsp.py` reported *"no YSF frames decoded"* - which is also what a
  radio that transmitted nothing looks like. **A tool that crashed and a radio that said nothing must not read
  alike.**

## Our receiver cannot sit in judgement on our transmitter

`dv_rx` auto-detects polarity, re-hunts the frame sync word every frame and slices in floating point. A modem
does none of those things. On 2026-12-13 an off-air burst read **zero** FICH, DCH and sequence errors in our
decoder while the hotspot would not touch it, and every physical measurement agreed with our decoder: polarity,
deviation, level symmetry (ours the cleanest of three transmitters), carrier offset, symbol rate, frame period,
envelope continuity and the modulating pulse spectrum. Eight clean measurements in a row, and the radio still
could not be heard.

What ended the guessing was replaying the capture through **the modem's own acquisition code** rather than
measuring the signal again. `tools/mmdvmrx.py` is a transcription of MMDVM's `CYSFRX` - its sync correlator, its
`calculateLevels`, its `samplesToBits` and the 42-tap RRC the YSF path runs first - and it is now a gate in
`b_dsp.py` (`tx_mmdvm`). Its terms are much harsher than ours: initial acquisition allows **two bit errors in the
sync word's forty** (`MAX_SYNC_BIT_START_ERRS`, against four once locked) and it derives its slicing threshold
from the sync word alone, `0.55 x (max - centre)` over those 20 symbols.

The transcription is only worth having because it was validated on signals with a known verdict. The same capture
held the owner's FT2D and the hotspot's own transmission, both of which the hotspot demonstrably decoded; both
acquire in the replay and deliver 40 and 41 frames at exactly 100 ms, and **only in the polarity the firmware's
convention predicts** - `YSF_SYNC_SYMBOLS = 0x7B5AD` is the pattern of *positive* symbol values and `corr -= 3*val`
for a `+3`, so the firmware wants a negative sample where the symbol is +3. A replay that accepted everything
would have proved nothing.

**Write the receiver you must satisfy, not the one you would like to have.** Ours now says the same thing about
Frank's waveform that the modem does - which is how we know the fault is somewhere else.

## A check that measures the span is not measuring the transmission

`span_rec()` takes the first active sample and the last and calls everything between them a transmission. A
transmitter emitting 100 ms of modulation and then going quiet for 600 ms reports its full length and passes
every level, polarity and FICH check with it, because each of those looks only at the modulation that *is* there.
`tx_duty()` now measures the duty cycle inside the span and the longest silence within it.

It is calibrated, not guessed: YSF and P25 run at 99.7 % duty with no silence over 5 ms, while DMR reads 48.3 %
with 62 gaps of exactly 31.1 ms - one TDMA slot, silent by design, which is why DMR is exempt and why adding the
gate everywhere would have manufactured a failure rather than found one.

## The fix that starved the receiver

The dead-carrier fix is four macros, and applying it to all five modes at once broke the radio far worse than
the bug it fixed. Covering 400 ms costs DMR 22 bursts, P25 8, NXDN 8, M17 15 - and the setup sequence emits
frames without consuming speech, so the DSP's work per transmission rose until the receive path starved:
`work_calls` went from 30 893 to 518 495 and the radio stopped registering **any** heard call, YSF and D-STAR
alike. Frank's Auto reply then fell back to DMR, so the YSF test transmitted DMR and failed on deviation,
polarity, duty cycle and the FICH read all at once.

Thirteen failures, one cause, and none of them where the change was. The capture said so plainly once read
properly: duty 48.57 % with 31 ms silences and an outer symbol of 0.02803 FS is *DMR* - step (b) had measured
0.02807 twenty lines earlier. **When a transmit check fails on four unrelated properties at once, ask what mode
the radio actually transmitted before debugging the modulator.**

Narrowed to YSF alone it passes, 56 checks, with `in24_lost 0` and `vq_lost 0`. The other four modes keep counts
that are known to be too short, said so in their own comments, until the cost can be paid somewhere other than
the setup sequence. A fix shipped for one mode and labelled honestly beats a fix for five that deafens the radio.

## Read the receiver's configuration before theorising about its behaviour

Three days of on-air failure were explained, in part, by MMDVM_HS mode scan: a simplex ADF7021 can demodulate
only one mode at a time, so an unlatched hotspot cycles its modes at 200 ms each and delivers roughly one frame
per acquisition. It is a real mechanism, documented by the maintainer, and it does not apply to this hotspot at
all. `/etc/mmdvmhost` on the box enables System Fusion and nothing else:

    [D-Star] Enable=0   [DMR] Enable=0   [System Fusion] Enable=1   [P25] Enable=0   [NXDN] Enable=0

With one mode enabled there is no scan. The modem was demodulating YSF the entire time. Every hour spent on
scan timing was spent on a mechanism that was switched off, and one `grep` of the receiver's own config file
would have said so before the first search. **The receiver's configuration is one command away and outranks any
amount of reasoning about what the receiver's code could do.**

This also narrows the fix's claim honestly: 600 ms of YSF headers is enough for a single-mode hotspot. A
multi-mode hotspot scanning six modes needs the header repeated for its worst-case scan period, which is longer,
so the cover is right for this bench and not yet proven as a general answer.

## A subagent's reading of source code is a hypothesis, not a result

A research pass reported that MMDVMHost has no YSF late entry: that `YSFControl.cpp` leaves `LISTENING` only on
`fi == YSF_FI_HEADER`, with file and line numbers against a named commit. It is wrong. `processDNData` - the
handler for the V/D modes this project transmits - has a late-entry branch at line 568 under the comment
`// Only use clean frames for late entry`, and logs `YSF, received RF late entry`. The claim is true only of
`processVWData` and `processFRData`, which we do not use.

The report was specific, cited and confident, and it took two greps of a checkout already on this machine to
refute. **Check a delegated claim about code against the code before it reaches the owner**, especially one that
contradicts something already measured - the project had been watching for exactly that log line for days.

## 2026-12-13 (evening): six receive hypotheses killed on the bench, and why none of them was the bug

The radio transmits Frank YSF that the hotspot decodes at 0.0 % BER and parrots back, and
decodes nothing at all on receive - not the FT2D, not the hotspot's own echo, not the
BridgeCom. Six hypotheses were tested against **real off-air I/Q** rather than reasoned
about, by converting a captured burst to a 48 kHz discriminator PCM
(`scratchpad/iq2disc.py`) and feeding it to `fv_host rx`:

| hypothesis | test | result |
|---|---|---|
| `dv_rx` cannot decode a standard transmitter | FT2D burst, hotspot burst | **69/69 frames, 0 lost, both** |
| receive polarity inverted (as transmit was) | same burst, negated | **69/69 - auto-detect is real** |
| input gain wrong (transmit has an unexplained 2.6x) | outer symbol 50 .. 27000 | **69/69 at every level, 540:1 range** |
| a tuning error's DC bias on the detector | DC 0 .. 2x outer (6 kHz of error) | **69/69 at every offset** |
| the radio's DV IF filter is too narrow for C4FM | pre-detection bandwidth sweep | needs >=5 kHz; **a 6 kHz D-STAR-grade filter passes both cleanly** |
| our modulator mistunes the carrier | FM vs stock D-STAR vs Frank YSF, one capture | **same frequency to +-10 Hz** |

Two lessons.

* **A receiver that passes its own transmitter's output proves nothing about the air.**
  The selftest feeds `fv_tx`'s modulation into `fv_rx`. Any convention wrong on both
  sides - polarity, scale, sign of the frequency axis - passes 55 of 55 checks and fails
  against every radio on earth. Every one of the tests above should have existed from the
  first on-air day, and all of them together took under an hour once a real burst was in
  hand. **Keep a real off-air burst in `tests/data` and run it in `make test`.**

* **Do not let a measurement chain's drift masquerade as a finding.** The "two radios are
  1.55 kHz apart" figure that sized `RXOffset=-1550` came from differencing windows far
  apart in time in a capture whose dongle drifts 13-18 Hz/s while warming up. The real gap
  is about 850 Hz, the offset overshot, and the FT2D stopped decoding as a direct result.
  Difference only windows a few seconds apart, or fit the drift and quote the residuals.

Still unexplained, and now blocked on instrumentation: why the radio decodes nothing.
`fv_stat` counts sixty things - hook calls per band, `in24_lost`, `vq_lost`, the signal
peak, `band_a_mode`, the lock - and **none of it can be read out of a real radio**. That
was already written down here on 2026-12-11 and ignored twice since. It is now the
critical path.

## 2026-12-13: the start-up cover was paid back at the end, and it cost the terminator

Every Frank transmission ever sent ended without `received RF end of transmission`;
MMDVMHost logged `sync timed out, lost lock` instead, even on the five transmissions it
decoded and parroted at 0 % loss. The release frames are built correctly and had passed
`txframes_test` for weeks, so the frames were never the problem. Where they were in time
was.

The transmit queue `tq` is filled from the microphone from the first sample of the key-up,
but nothing is pulled from it until the first voice frame goes out - which is after
`FV_TX_HOLD_MS` (350 ms of silence so the radio's own modulator is live) and after the
setup frames (300 ms for YSF, 280-360 ms for the others). So by the time speech starts
going out, the queue is holding the whole of that cover, and the engine then runs exactly
one air frame behind per queued frame for the rest of the call. **That backlog is paid back
after the PTT release**, measured on the host:

| | terminator starts | last sample out | queue at release |
|---|---|---|---|
| DMR | +990 ms | +1079 ms | 17 frames |
| P25 | +840 ms | +872 ms | 7 frames |
| NXDN | +670 ms | +833 ms | 5 frames |
| YSF | +650 ms | +852 ms | 2 frames |
| M17 | +710 ms | +792 ms | 5 frames |

The ARM holds the carrier for at most `FV_HOLD_MAX` = 1000 converter blocks = **500 ms**,
and gives up by itself after about 0.7 s. The YSF terminator did not even *begin* until
150 ms after the transmitter had already dropped.

`fv__tx_trim` now cuts the queue to the few frames the framer needs, once when the setup
sequence ends and again while transmitting, in whole air frames. Tails: DMR 299 ms, NXDN
353 ms, YSF 352 ms, M17 232 ms. The speech it throws away is the fraction of a second
spoken over the start-up cover, which every DV radio loses - that is why operators pause
after keying up - and losing it there is far cheaper than losing the release frame.

Three lessons.

* **Every millisecond of start-up cover is a millisecond of extra talk after the release,
  unless something throws the backlog away.** The hold and the repeated setup frames were
  both added to fix a receiver that would not latch, and both were measured at the start
  of the transmission only. Nobody costed the end. **When you buffer to cover a start-up
  gap, measure the tail in the same test.**

* **A queue between a fixed-rate encoder and a fixed-rate framer is a jitter buffer, not a
  recording.** Anything in it beyond the framer's margin is pure delay that will never be
  recovered - and on the host DMR's queue grew from 7 frames to 17 over two seconds,
  because its air cadence came out at 111 ms per 60 ms air frame. The trim bounds the
  damage; the cadence itself is still open (`FV_TX_CADENCE`).

* **A tap that measures the encoder cannot be used to judge the air.** `fv_host selftest`
  compared the frames `fv__tx_encode` produced against the frames the receiver decoded,
  and reported `sent 597, received 558, identical 1 (offset 5)` the moment frames started
  being dropped - looking like a decode failure when nothing about the decode had changed.
  The tap now fires in `fv__tx_voice`, where frames are pulled for a transmit frame, and
  the selftest reads `sent 570, received 570, identical 570 (offset 0)` in every mode -
  which is also what it should have read all along.

P25 is the one mode still over the 500 ms carrier (512 ms): it pads up to a whole LDU pair
at the end (`fv__tx_group`), up to 17 frames of silence the trim cannot touch. Ending P25
on an LDU1 would fix it and is open; `txframes_test` records the exception by name rather
than loosening the threshold for every mode.

## 2026-12-13 (later): three bugs found by checking, before any of them cost a night

The instrument for the receive fault got built (`FK`, chapter 42) and with it the tooling for an unattended run
across every mode. None of that touched a radio yet, and three separate faults in it were found anyway - each one
by testing a piece against the real thing before it was needed.

* **MMDVMHost names its log by UTC, not local date.** At 21:58 local on 2026-12-13 the live file was
  `MMDVM-2026-12-14.log`. `nightrun.py` resolved it with `date +%F` and read a path that does not exist. **An
  empty log is indistinguishable from a radio that said nothing**, so every pass would have reported "did not
  decode", all night, without a single error. Found by running the hotspot half of the runner against the live
  hotspot before the radio was even plugged in. Rule: **a reader whose failure mode looks like a negative result
  must be tested against a known positive**, not against the absence of one.

* **Three of the five modes have no parrot.** `frankmode.sh` arms DMR and M17 *decode only*: WPSD ships parrots
  for YSF, P25 and NXDN, DMR's usual one is BrandMeister TG 9990 (needs the network), and there is no M17 parrot
  at all. The closed loop therefore measures transmit for five modes and receive for three. Left unchecked, two
  of every five rows would have read `rx:False` all night for a test nothing was ever sent for - which is exactly
  the row somebody reads in the morning as a fault. **Know which of your measurements are not measurements.**

* **A helper that checks before each attempt but not after the last one.** `b_badge`'s `to_fm` pressed MODE six
  times, checking band A's class at the top of each iteration, and failed a radio that had arrived on the sixth
  press - printing `class: 0`, which *is* FM, in the same line as "band A is not in FM". Latent for weeks; it
  surfaced only with the emulator at 0.144 DSP seconds per wall second under build load.

And one about the build itself:

* **`mawk` has no `strtonum`, and `$?` after a pipe is the pipe's.** A new assertion in `dsp/hook/build.sh` was
  exiting the build rather than running, and `./build.sh | tail` reported success because `$?` read `tail`. The
  assertion that was meant to prove `fv_stat` had not moved was itself the thing that had quietly stopped
  working. **Check the exit status of the thing you ran, not of the thing you piped it into.**

* **A relocated table is fixed bytes.** The CAT table copy is emitted as `.byte` data by `armhook.py`, so a row
  *inside* it cannot be repointed from `hooks.json`. That is why the stock `TX` row is left as Kenwood ships it
  while `FK T` is gated: not a judgement that it is safe, a limit of the mechanism, written down as such
  (docs/TELEMETRY.md).

## The clock that writes tomorrow's date into today's notes

These files date entries in the owner's local time, which is CST. A `date -u` clock - or a habit of reaching for
UTC because the hotspot's logs use it - is already on tomorrow from 18:00 CST, so an entry written in the
evening gets stamped a day forward. That happened twice in one day: `docs/TELEMETRY.md` recorded an owner
decision made on the 13th as the 14th, and `log/LESSONS_LEARNED.md` ended up with the same evening's CAT work
under both dates, in the same file, a few hundred lines apart.

It is a small error with a disproportionate effect, because these files are the record of *when the owner
decided something*. Reading them later, two dates for one afternoon does not look like a clock mistake; it
looks like the owner was asked twice.

**Date these files from `date`, not `date -u`.** The one place UTC belongs is where UTC is the subject: MMDVMHost
names its log by UTC, and the lesson about that names `MMDVM-2026-12-14.log` correctly.

## 2026-12-14: a null context, a radio that stopped, and three wrong explanations in one night

The first on-air key-up through the new software-PTT gate left the owner's radio powered, USB-enumerated as
`TH-D74 (COM13)`, with no carrier at any receiver, and answering no CAT at all. It had stopped being a radio.
It did it again, on a second build, after a power cycle. Both times on the release, keyed in DV.

**What is certain.** `fv_ptt_tick` released the transmitter with `ptt_release(0)`, and Kenwood's `RX` handler
(0xC002AD4C) ends

    e:  movs r0, #1
    10: strb r0, [r4, #0]    @ r4 = the third argument

unconditionally. Passing a null context therefore stores a byte through a null pointer. That is a real defect
whatever it costs, it is reached only from the ceiling and the dead-man - the two timers that exist to be more
reliable than the host - and it is fixed.

**What is not certain, and what I asserted anyway.** That this is what stopped the radio. Three explanations
were written down that night with more confidence than the evidence carried:

1. *"It writes to address 0, the exception vectors, so the radio faults."* `xp 0` in QEMU answers `Cannot access
   memory`, which looked like confirmation that the address is unmapped. It is not: `xp` reads **physical**
   address 0, and the guest stores to **virtual** 0, which the MMU maps somewhere real. Two different questions,
   and conflating them produced a guard that threw on its first call - so the suite printed "14 passed, 0 failed"
   having never reached the gate rows at all. A green suite that stopped early reads exactly like a green suite.
2. *"`FK R` with a valid context hung it too, so the null pointer is innocent."* It did not. The keepalive
   replies were never checked, so the radio had almost certainly died at the first dead-man run-off two seconds
   in, and every later `ask` silently returned `''`. The tell was in the output the whole time: a four-second
   loop took nine seconds, because each dead ask burned its full timeout.
3. *"QEMU absorbs the store in unassigned memory, so only `-d guest_errors` can see it."* The flag does reach
   QEMU. With the bug deliberately put back, all 42 rows passed and QEMU logged nothing whatsoever.

**The useful conclusions.**

*Test the instrument against a known-bad build before trusting it.* Both guards were written, committed, and
described as protection; the second one survived only because it was then run against the bug it claimed to
catch, and failed to notice it. A row that passes a known-bad build is worse than no row - it is false assurance
with a PASS next to it. The row was removed rather than kept as decoration.

*Coverage was the real gap.* Every gate row keyed the radio in **FM**; the radio is used in **DV**, where the
key-up is a different machine - the DV header, the DSP handshake, and Frank's own PTT-release hold, which defers
the DSP's release so the carrier stays up for the terminator. The ARM-side timer release has to land in the
middle of that, and nothing had ever exercised it. `gate_in_dv` now does, though QEMU reproduces no fault there
either, which is a statement about the emulator and not a pass for the gate.

*When calling into stock firmware, every pointer argument is part of the contract.* Our own code may treat a null
pointer as "not applicable"; a routine that stores through its argument cannot. The disassembly is four
instructions and was as readable before the flash as after it.

*And the diagnostic order for a radio that has gone quiet*: port still in the device tree (powered, USB alive),
no carrier at a receiver (not stuck keyed), then suspect the firmware. All three can be answered without opening
the port - which matters, because the updater wants that port.

## 2026-12-14: "My callsign is not registered" - what an hour of analysis missed and the owner read off the screen

Software-keying the radio in DV hung it, every time. FM was fine, keyed and released. Over about an hour this was
attributed, in order, to: a null context pointer writing to address 0 (a real bug, fixed, and not this one); the
release running in a SWI or clock context (wrong - it runs on task Bb, a task, found by walking the task table);
task Bb overrunning its 0x400 stack into the audio task's (wrong - measured, it grew 0 bytes); and the DV release
path (wrong - the radio dies on the KEY, before any release is asked for).

The owner then looked at the radio and said it had flashed **"My callsign is not registered"** for a few seconds.

Menu 610 `My Callsign` was blank after a Full Reset, and a DV transmission needs it. So the real sequence is:
`FK T` -> the stock `TX` handler -> the firmware begins a DV key-up -> it rejects the key-up for a missing call
sign -> and the radio dies in that **abort** path, with Frank's key-up hooks already latched onto a transmission
that is then torn down. FM never reached it because FM needs no call sign.

**The process mistake is the lesson.** The owner asked "are you setting the D-STAR ID as well?" and the answer was
checked against `fv_stat.my_call`, which read empty. That field is filled in `fv__route_read` - a key-up path - so
it reads empty whenever no DV key-up has completed, which was exactly the situation. That reasoning was right,
and then it was used wrongly: *inconclusive* was treated as *ruled out*, and the question was dropped instead of
being settled by the one direct observation available - asking what Menu 610 actually contained, or what the
radio's screen said.

Two rules out of it:

* **A telemetry field that is only written on a path that has never run tells you nothing. Say so, and then go
  and look at the setting itself.** The instrument was the wrong instrument; the menu was two button presses away.
* **The person holding the radio can see things no amount of disassembly can.** Every hypothesis above was tested
  against memory dumps and firmware listings. The one that was right was on the screen the whole time. Ask what
  the radio is showing before reading what the firmware might be doing.

And a defect to fix regardless of the call sign: **a rejected key-up must not be able to hang the radio.** A user
who has not set a call sign is a completely ordinary state, and the gate's `FK T` should fail the way the front
panel's PTT does - with a message and nothing else.

## Frank inherits every precondition of the mode it pretends to be

Frank Mode's whole design is that it does not key the transmitter. It hands the transmission to the stock
firmware as **D-STAR** and lets Kenwood's own DV path key up, hold the carrier and release it. That is what makes
it small enough to be safe, and it is also a dependency that had never been written down anywhere as a
dependency: **every precondition the stock DV transmitter has, Frank has too.**

The one that bit was Menu 610 `My Callsign`. Blank, the stock DV transmitter refuses to key at all and shows
`My Callsign is / Not registered.` for a few seconds (firmware message records 0xC000C860 and 0xC000C888, 40-byte
entries of 20 bytes English plus 20 bytes Japanese). `docs/MENU.md` listed 610 only against YSF and M17, because
those are the two modes that carry a call sign in the air frames. That is true about the *payload* and wrong
about the *radio*: DMR, P25 and NXDN put no call sign on the air and still cannot transmit without 610.

Three things made it hard to see:

* **A Full Reset clears 610, and the Frank settings block at flash 0x00FF0 survives a Full Reset.** A `set_id`
  written before the reset is still there after it. So the radio reads as fully configured for Frank while being
  unable to transmit a single frame, and every Frank-side check passes - because the missing field is not on the
  Frank side.
* **CAT cannot read it.** `CS` answered `N0CALL` for a whole night while 610 was blank. A CAT read is not a check;
  the radio's own screen is.
* **FM is unaffected**, because FM needs no call sign. "FM keys fine, DV does not" is the signature.

The general lesson is the first paragraph, not the callsign. When a patch borrows a host mechanism instead of
replacing it, the borrowed mechanism's preconditions become the patch's preconditions, and they will not appear
in the patch's own configuration, its own tests, or its own telemetry. They have to be written down on purpose.

### And the failure mode has to be designed, not discovered

Knowing the requirement is not the same as surviving it. When the stock transmitter refused, the gate had already
accepted `FK T` and was counting its 10 s ceiling and 2 s dead-man down against a transmission that did not
exist - and a host doing exactly the right thing, sending `FK K` once a second, held that state up for the full
ceiling. All three of the gate's limits assume the radio **is** transmitting. None of them asks whether it ever
started.

Hence `FV_PTT_START` in `arm/patch/fv_cat.c`: a fourth counter that watches `fv_astat.gate_calls` (entries to
`tx_check`) and releases the transmitter if it has not advanced within 2 s of the key-up. Measured first, as
this kind of thing must be - `gate_calls` advances on every CAT key-up in both FM and DV, about 90 ms in-radio -
and sized about twenty times that, because releasing a transmission that was about to start is much worse than
holding a dead one an extra second.

Worth noting how the emulator row for it failed on the first attempt: the fault was injected by setting
`ptt_gate0` to `0xDEADBEEF`, a value `gate_calls` can never match - which the tick reads as "it has moved, so the
key-up started", the exact opposite of the intended fault. The correct injection is to set `ptt_gate0` to what
`gate_calls` reads *right now*. A test for a watchdog can fail in the direction that silently disables it.

## "It decodes nothing" is a claim about an instrument as much as about a signal

Chasing why the hotspot would not decode Frank's NXDN produced three confident wrong answers in an hour, and every
one of them came from the measurement rather than the radio.

**The log is UTC and `date` is local.** Six hours apart on this hotspot. A modem false-sync at start-up, logged at
12:29:08 UTC, read as a sync *inside* a transmission keyed at 06:29:30 local - so "the modem finds sync and loses
frame lock" was reported as a finding when the lines predated the key-up entirely. Brackets built from timestamps
inherit every clock, timezone and rotation bug in the system. Brackets built from a byte offset - `wc -c` before,
`tail -c +N` after - inherit none of them, and that is what finally produced a clean window.

**The control was never run.** "NXDN decodes nothing" was measured repeatedly before anyone asked whether **YSF**
still decoded on the same configuration. It did not: `RXOffset=0`, set an hour earlier while testing a
narrow-mode theory, had made the hotspot deaf to this radio in every mode. Every NXDN run at that offset was made
on a dead receiver. When an instrument reports absence, the first question is whether the instrument is alive -
and the cheapest way to ask is to re-run the thing that is known to work.

**The experiment was armed for the wrong mode.** An offset sweep was launched while the hotspot was still armed
for System Fusion from that very control, so it would have reported "nothing" at every offset for a reason with
no connection to offsets. The sweep now arms its own mode and aborts if the hotspot disagrees: an experiment that
can be run against the wrong configuration eventually will be.

The pattern underneath all three: each produced a *plausible* negative result, and a negative result is the one
kind that looks identical whether the apparatus works or not.

### And a reasonable theory can be right about the numbers and wrong about the mechanism

The narrow-mode theory was genuinely well-formed: the hotspot needs `RXOffset=-700` for this radio and none for
the owner's FT2D, so ~700 Hz sits on the TH-D74 side; YSF carries +-3000 Hz of deviation and NXDN only +-1050, so
700 Hz is 23 % of one and 67 % of the other, and NXDN should die where YSF survives. Every number in that is
correct. The mechanism is still wrong: `RXOffset` corrects the error *ahead of the demodulator*, so the narrow
mode is no worse off, and the modem in fact syncs on NXDN at a fixed position for 67 consecutive frames. The
theory explained a fact that was not the fact in question.

## 2026-12-14 — measure the instrument's repeatability before believing its answer

An RTL-SDR on the hotspot gave a carrier offset of −546 Hz, which was written up as the radio being −1.22 ppm and
"within spec". Nobody asked what the same measurement gives twice. It gives ±500 Hz: the **modem** — a disciplined
TCXO sending byte-identical frames from one file — read −27595, −28450 and −27374 Hz three times inside a single
capture, and a bare radio carrier, each sample good to 1–8 Hz, wandered 2020 Hz in 81 s. The claim was smaller
than the error bar from the start, and the "one constant explains the whole RXOffset sweep" table that followed
was a free parameter fitting six points.

**The rule:** before a number goes in a document, measure the same quantity twice on something that cannot have
changed. For an SDR the free control is the hotspot's own modem; `tools/iqdrift.py` interleaves it with the radio
inside one `rtl_sdr` run, because each run re-tunes the dongle and carries its own error.

**What was never in doubt:** deviations, level spacings, polarity, DC offsets, frame cadence. Those are
differences taken inside one burst, where the tuner error is common-mode and cancels exactly. The split is not
"SDR good / SDR bad" — it is *differences within a burst* versus *absolute centres*.

## 2026-12-14 — a control burst has to be verified, not assumed

`MD 0,0` was used to get a stock FM carrier to compare Frank against. Once Frank's mode is armed it **overrides
`MD 0,0` and transmits its own mode anyway**; worse, the modem's own transmissions re-seed Frank's recency
mid-capture, so a control that was genuine at the start of a run stops being one partway through. One capture's
"stock FM carrier" was Frank YSF, identified only by a level histogram showing four levels instead of one.
Read `lock_mode` and `ch_recent` back as 0 before trusting a stock control, and histogram the burst afterwards.

## 2026-12-14 (afternoon) - per-mode seeders, and what MMDVMHost actually wants

- **The per-mode network formats differ in KIND, not just in framing.** This is the thing that makes "write a
  seeder for every mode" much more work than it sounds, and it is worth knowing before starting one:
  - **YSF** carries a whole 120-byte air frame. That is why YSF was the only mode a seeder could send without
    any new code, and why it had been the only mode measured.
  - **DMR** carries a whole 264-bit burst in DMRD. A DMR burst is exactly 33 bytes, which is exactly what DMRD
    holds, so the engine's own bursts go on the wire uncut. Easiest of the lot once that is seen.
  - **NXDN** carries a 33-byte *rebuild* form, and its voice payload is raw 49-bit AMBE+2 **parameters with no
    FEC** - the same codec YSF V/D uses, not the 72-bit on-air frame DMR carries. MMDVMHost's CNXDNAudio adds the
    FEC, interleave and PRNG on the way to the air. Hand it the frame instead of the parameters and nothing works.
  - **P25** carries raw **88-bit** IMBE in a sequence of 0x62..0x73 records, one UDP datagram per record - not
    the 144-bit on-air code word the engine's vocoder produces. Still to do.
- **`[DMR Network] Type=Gateway` skips the Homebrew login entirely.** No RPTL/RPTK/RPTC: MMDVMHost announces
  itself with a single DMRC packet and then just exchanges DMRD. Probed rather than assumed, by listening on the
  gateway port and watching what arrived - which took one minute and settled a question that source archaeology
  across WPSD's fork would not have settled cleanly.
- **Arm the mode's NETWORK section, not just its RF section.** `[DMR] Enable=1` with `[DMR Network] Enable=0`
  receives off the air perfectly and transmits no network seed at all. A receive sweep then reports "nothing
  decoded" at every offset, for a reason with no connection to frequency. armmode.py now does both.
- **Give every network transmission a fresh stream id.** Numbering them from a constant meant every run of a
  sweep sent the same id, and MMDVMHost dropped the second transmission as a continuation of one that had already
  ended. It looked like a radio that decoded once and then went deaf (83 frames, then 0).
- **`str.replace` fails silently.** An edit that added a helper anchored on text an earlier edit had already
  changed, so the helper was never inserted and the file shipped calling a function that did not exist. Check for
  the symbol after patching, not just that the patch ran.
- **fkcat's pipe transport leaked its proxy, and the symptom lied.** The child is `/bin/sh -c "ts nc ..."`, so
  `terminate()` killed the shell and left `ts` holding the TCP connection. The bridge serves one client at a time,
  so one leak locked the radio out of every later run - while the bench laptop showed the port LISTENING with one
  ESTABLISHED connection from here, which reads exactly like a bridge that has died. Own process group, killpg on
  close. (And kill by PID, never by pattern: the pattern matched this shell twice earlier today.)

## A gauge is not a counter (2026-12-14, m48)

`fv_stat.pres_frames` is written as `fv_stat.pres_frames = D.nframe` — the frame index of the
presentation *currently in progress*. It is a gauge. I took deltas of it across a seed and read two
large negative values (−382, twice) as "a counter running backwards", which looked like the
presenter being re-initialised mid-call, and spent time on it. It meant only that one read landed
mid-presentation and the next landed at frame 0.

**Why:** `fv_stat` mixes accumulators (`vframes`, `in24_lost`, `pres_calls`) with gauges
(`pres_state`, `pres_frames`, `lock_mode`, `last_mode`) in one flat word array, and the host-side
`LAYOUT` names give no hint which is which.

**How to apply:** before taking a delta of any `fv_stat` field, read its write site in
`dsp/hook/fv_hook.c`. `x++` is a counter and a delta is meaningful; `x = <something>` is a gauge and
a delta is noise. A negative delta on a field you believed was a counter is the tell.

## Run the no-signal control before trusting a load metric (2026-12-14, m48)

`idle_calls` was being used as a CPU-headroom proxy to explain why DMR decodes erratically and NXDN
perfectly. The DMR and NXDN ranges overlapped (16394–24209 vs 19598–25244), which was already weak.
The control settled it: over four identical 18.7 s windows with **nothing on the air**, `idle_calls`
spanned 13114–37676 — a 2.9× spread, wider than the difference it was being asked to measure.

**Why:** the same mistake as m47 in a new costume. A metric's own spread under no load bounds what it
can resolve under load, and that bound costs one idle measurement to establish.

**How to apply:** for any counter used as a load or quality metric, measure its idle spread first. If
the idle spread is comparable to the effect, the metric is retired, not merely noisy. The same
control gave a genuine positive here: `in24_lost` is exactly 0 on all four idle windows, so the mode
hunt alone never overruns the input ring — that result is worth more than the one being chased.

## Measure a carrier on the envelope, never on the discriminator (2026-12-14, m48)

To test whether a simplex hotspot gates the DMR carrier across the unused TDMA slot, I first measured
RMS of the 24 kHz **discriminator** output and found no gaps. That test is worthless — an FM
discriminator outputs full-scale noise with no carrier at all, so its RMS cannot distinguish carrier
from silence. The IQ envelope is the right instrument, and it gave the same answer (0 ms of gap in
8.59 s, envelope flat to ±2%).

**Why:** the wrong method agreed with the right one, which is precisely how a bad method survives to
be reused on a question where it would mislead.

**How to apply:** carrier presence, keying and gating are amplitude questions — measure `abs(iq)`.
Reserve the discriminator for frequency and deviation. Agreement with a known-good method is not
validation of a method; derive why it should work before trusting it.

## A fixture that re-initialises cannot test state left behind (2026-12-14, m48)

`tests/data/air_dmr_mmdvm.pcm` decodes 336 of ~342 frames, 0 lost, one call, on every single run,
while the live radio gives 0–273 from the identical signal. The fixture starts each run with a fresh
`dv_rx`, so `m->pol` is always 0. The leading hypothesis for the live variance is DMR polarity
carried across calls — `dv_rx.h:201` clears `pol` at mode init only, and `dv_rx.h:751` latches it
from any good frame for *every mode but DMR*.

**Why:** the fixture's determinism was read as evidence that the decoder is sound. It is evidence
that the decoder is sound *from a cold start*, which is a strictly weaker claim and not the one the
live fault is about.

**How to apply:** when a regression fixture passes perfectly and the field fails, check what the
harness resets that the field does not. State-carried-across-invocations bugs are invisible to any
test that constructs a fresh object per run; reproducing them needs a fixture that replays two
transmissions back to back without re-initialising between them.

## Polarity is hardware, not a runtime inference (2026-12-14, m49)

Frank determines DMR dibit polarity at runtime, per transmission, from a FEC-bearing burst — and DMR is
the one protocol whose two sync words are each other's exact complement, with no FEC-bearing burst
between header and terminator. Neither comparable project does this. MMDVM's `DMRSlotRX.cpp` knows
about the same ambiguity (its own comment: *"The voice sync is the complement of the data sync"*) and
resolves it **by assumption** — near-zero bit errors means data sync, near-maximum means voice sync —
which is only valid because polarity is the static `RXInvert` setting. Grepping MMDVM's DMR receiver
for invert/polarity/negate returns nothing. DSD enumerates both polarities as distinct sync types and
picks between them with the `inverted_dmr` config flag.

**Why:** a given radio's discriminator polarity is a hardware constant. It cannot change between calls,
let alone within one. Inferring it per call solves a harder problem than exists, in the worst protocol
to attempt it in, and creates carried state that no regression fixture can reproduce.

**How to apply:** determine polarity once on the bench, store it in the settings block at 0x00FF0 via
`frankcfg`, and delete the runtime machinery (`dv_rx.h:337`, `:362`, `:741`, `:751`, and `dv__start`'s
sign override). Removing the state removes the failure mode rather than mitigating it.

## DMR is the only mode that never re-anchors its levels (2026-12-14, m49)

`dv_rx.h:784` reads `if (m->mode != DV_MODE_DMR && m->mode != DV_MODE_M17) { a = c.a; b = c.b; }` —
every mode except DMR and M17 re-derives gain and DC from each sync burst. DMR's only correction is
`dv__levels_refine()`, which is decision-directed, and `dv_rx.h:174` rejects any refit that would flip
the sign. Biased decisions therefore produce a biased refit that confirms the bias, with no path back.

MMDVM re-derives `centre = (max + min) >> 1` and `threshold` from the extremes of **every** detected
sync and slices the payload with a 4-deep moving average of them. DSD does better still: a trimmed
percentile (3rd–5th of a sorted 24-symbol window) moving-averaged, tracked **continuously with no sync
required**, so the levels are valid before the first sync arrives.

**Why:** DMR and YSF are the same modulation — 4FSK at 4800 baud — through the same discriminator,
decimator, correlator and vocoder. YSF re-anchors every 100 ms and decodes at 98%; DMR never re-anchors
and decodes at 49–73%. The difference cannot be RF, filter, deviation or frequency, because YSF shares
all of them. A frequency error reaches an FM discriminator as a DC shift, which is why TXOffset moved
DMR (m48) and nothing else.

**How to apply:** continuous level tracking (R3 in m49) rather than sync-anchored, because it also
addresses m46's "windows opened mid-call decode nothing, ever" — part of that is that levels only exist
once a sync has established them.

## Gate an expensive correlator behind a popcount (2026-12-14, m49)

Frank hunts by running `dv__sync_corr` at every sample for every armed mode: a 24-symbol strided gather,
three accumulators and a division. MMDVM keeps one 32-bit shift register **per sample phase**, pushes
one hard sign bit per sample, and gates the whole expensive path behind
`countBits32((bitBuffer & MASK) ^ SYNC_SYMBOLS)` — a shift, an AND, an XOR and a popcount.

**Why:** the cheap test rejects almost every sample position, so the correlator only runs where it was
going to succeed. This is where the five-mode hunt budget goes, and m48 showed `in24_lost` is a real
input-ring overrun that appears only while decoding.

**How to apply:** the hard bit is `sample < 0`, which assumes a zero DC centre — so the prefilter is
DC-sensitive in exactly the way the lesson above is about. Use `sample < centre` with `centre`
maintained continuously. The efficiency fix and the correctness fix are the same fix; do not port the
prefilter without the level tracking.

## The D-STAR detector already had the technique the hunt needed (2026-12-14, m50)

R4 gates the 4FSK hunt's least-squares fit behind one XOR and a popcount of hard sign bits, held in a shift
register per symbol phase. That is presented in m49 as MMDVM's idea — but `dv__dstar_sample` in the same file
has done exactly this all along:

```c
r->ds_dc += (x - r->ds_dc) * 0.002f;
int ph = (int)(n % 5);
r->ds_reg[ph] = (r->ds_reg[ph] << 1) | (x - r->ds_dc < 0 ? 1u : 0u);
```

Per-phase register, hard slice against a tracked DC, masked to 24 bits. The 4FSK hunt was correlating every
sample for every armed mode one function away from it.

**Why:** prior-art research looked outward and found the technique in MMDVM, when it was already in the file
being changed. Reading our own adjacent code is cheaper than reading someone else's repository.

**How to apply:** before importing a technique, grep the file for it. If a neighbouring detector solves a
similar problem, read how it does so first — it will already fit this codebase's conventions, ring buffers
and sample indexing.

## Measure the optimisation, not just the correctness (2026-12-14, m50)

R4's first correct version was **27% slower** (0.78×). Two causes, both invisible to reasoning about algorithmic
cost: one register set per *mode* meant DMR, P25, YSF and M17 each recomputed the identical sps-5 register off
`r48` four times per sample; and the gate did integer `%` and `/` by a **runtime** divisor (`m->sps`), which the
compiler cannot strength-reduce to a multiply-shift the way it would for a constant. One shared register set per
filter family, running phase counters instead of modulo, and a fast path for the usual case where the hunt has
caught up with the front end: **1.28×**.

**Why:** "a popcount instead of a 24-tap fit" is obviously cheaper per rejected position, which is exactly why it
shipped unmeasured the first time. The saving was real; the fixed overhead added to *every* sample was larger.

**How to apply:** benchmark on input that exercises the path being optimised — here 30 s of noise with five modes
hunting, not the fixture, which is mostly locked and showed only 1.03×. And treat `%` or `/` by a variable on a
per-sample path as a bug to be designed out, not a detail.

## A rejected change is worth more documented than deleted (2026-12-14, m50)

R3 — continuous DSD-style level tracking — was built, measured and rejected: no mid-call benefit at all
(96/93/90/87/81/72/66 with it and without), a small level-step gain, and a real regression (host loopback in task
mode decoded 450 of 570 DMR frames identically, against 570 with the stale fit). Narrowing it to a guard was worse
on both counts.

**Why:** DSD tracks continuously because it has no better alternative. Frank does — for DMR bursts B–F the stale
sync fit is only 60–360 ms old, while `lvl_dev` averages 52 ms of everything *including the gaps*. Copying a good
design out of its context made things worse.

**How to apply:** the measurement is left as a comment where the code would have gone, so the next person does not
re-derive it. Keep the part that earned its place — the front-end tracker stays, because R4's hard slice needs a
centre and it costs four flops a sample.

## The only check that would have caught the 97th word is the one build that needs the CGT (2026-12-14, m50 step 2)

Step 1 appended three words to `fv_stat` (93 → 96) and step 2 added a fourth, `set_rxinv`. Every host test stayed
green, 164 unittests and `make test` included. The module does not link: `FVSTAT` in `dsp/hook/lnk_hook.cmd` is
`0x180` bytes and `.fvstat` had become `0x184` — *placement with alignment fails for section ".fvstat"*. The
region cannot grow, because `fv_pub` is pinned at 0xC209FF00 in the L2 line directly above it. 96 words is a hard
ceiling and step 1 landed exactly on it.

**Why:** the word count was asserted in `dsp/hook/build.sh`, which is a TI-toolchain build and does not run in CI
or in any `make` target. A limit enforced only where the compiler lives is invisible to the tests that are
actually run. Worse, a note written the same day claimed *nothing* asserted the size — removing the one true
pointer to the check that would have explained the failure.

**How to apply:** `tests/test_statlayout.py` now reads the `FVSTAT` origin and length straight out of the linker
command file and fails on the 97th word, in plain Python, everywhere; it also checks `FV_STAT_ADDR` against the
region's origin, and the word count across all four places that state it. Where a hardware constraint is enforced
by a build that cannot run everywhere, re-state it as a test that can — parsing the authoritative file rather
than hard-coding its number.

## The TI compiler was installed the whole time (2026-12-14, m50 step 3)

Step 3 was planned as "compile with the TI cgt — the one build I could not verify, toolchain absent here, same as
CI". `which cl6x` finds nothing, which is where that belief came from. `dsp/hook/build.sh` does not use `$PATH`:
it defaults `CGT` to `/opt/ti/ti-cgt-c6000_8.5.0.LTS`, which exists, and `build/hook/` held a module
built at 03:24 that same morning.

**Why:** the development container keeps only one persistent mount, and a toolchain installed there
survives every rebuild and will never appear on `$PATH`. "Not on `$PATH`" was taken for "not installed" without
reading the script that uses it.

**How to apply:** before reporting a build as unverifiable, read the build script for its toolchain variable and
check that path. Here it meant the difference between an unverified module and a link error found before a flash.

## The same optimisation is +28% on the host and +2.7% on the DSP (2026-12-14, m51)

R4's popcount gate measured 1.28x on the host and was shipped on that number. On the C674x, built
with the TI cgt and profiled on the simulator against the pre-R4 source, it is **-2.71% of whole-run
cycles** — correct, frame-for-frame identical in all five modes, but a fourteenth of the host figure.
The correlator work itself fell as promised (`dv__sync_corr` + `dv__hunt_at` 9.80% -> 6.29% of the
run, 36% of that work gone); it is just that the DSP run is vocoder-dominated — `run20` 11.96%,
`vmbe_synth` 11.22%, `venc_analyse` 6.35% — while the host bench is hunt-dominated.

The win is real, it is simply somewhere else: listening to noise, where Frank spends most of its
life, total load went 26.7% -> 21.9% (-18%), because `fv_work`'s cost on noise is entirely decodes
queued by false sync hits and that fell 21%. The per-sample worst case did not move at all (8233
cycles = 5.7% of the 0.5 ms budget, before and after), so pushing two shift registers on every
sample cost nothing measurable.

**Why:** a speedup is a property of a workload, not of a change. m50's own lesson said to benchmark
on input that exercises the path — and then the figure from that benchmark was carried over to a
different machine with a different bottleneck without re-measuring.

**How to apply:** when an optimisation is destined for the DSP, the number that belongs in the commit
message comes from `dsp/build.sh`, not the host bench — and get it by building the previous source
the same way, not by comparing against a remembered figure. It costs two background runs.

## A full telemetry struct is not a reason to skip the readback (2026-12-14, the TX trim)

`.fvstat` is 96 words and a 97th does not link, so the transmit frequency trim had no word to report
itself through. The first instinct was to ship the field without a readback and say so. The second
was better: `set_adj` is an `int32_t` carrying an `int16_t`, so its high half was free. `set_adj` now
carries `dmr_tx_adj` in its low half and `tx_trim_hz` in its high half, and because `dmr_tx_adj` is
signed 16-bit the word reads **exactly as it always did** whenever the trim is 0.

**Why it mattered here:** the value of a readback is not the number, it is the proof that a *new
settings byte* survived the whole path — `.d74` file, Menu 810, flash, RAM, cache invalidate, parser.
That is what `dmr_pol` did for `rx_invert` in byte +5, and it is what caught the settings path
working end to end before the first DMR call. A new byte with no readback is a byte that can fail
silently, and the failure looks exactly like "the trim did not help".

**How to apply:** at a hard ceiling, look for a field that is wider than the value it holds before
accepting that there is no room. Packing two halves into one word is cheaper than moving `fv_stat`
and every address that follows it, and the only cost is one display rule in `tools/fkcat.py`.

## Derive the number in the file, not from the prose about the number (2026-12-14, the TX trim)

`docs/PRIOR_ART_OPEND74.md` §1 estimated our transmit residual as "roughly 500–650 Hz" and that
sentence was two days old and written by us. Redoing the arithmetic from `m42` and `m44` gives
**451 Hz** (350 commanded × 1.29), with ±113 Hz of uncertainty from the sweep's own 175-commanded
step — so 340–565, and §1's range reads high. Implementing the feature against the prose would have
shipped a value ~30 % too large, which on a mode as intolerant as DMR is a measurable amount of BER.

**Why:** a summary written to make a case rounds in the direction of the case. The measurement files
do not.

**How to apply:** when a design depends on a figure, re-derive it from the raw measurement in the
document that implements it, and record the correction in the summary rather than quietly diverging
from it. `docs/TRIM.md` §2 does both.

## A trim with the sign inverted doubles the error and looks like it works (2026-12-14)

There is no host test that can tell a correct frequency-trim direction from an inverted one: both
produce an exact, clean DC term, and `tests/txframes_test.c` can only pin the arithmetic against the
*convention* `fv_tx_f32` documents. If that convention is wrong, a +450 Hz trim on a radio 451 Hz low
lands it 900 Hz low and every test still passes.

**How to apply:** ship the direction with the measurement that falsifies it, written down before the
first key-up. `docs/TRIM.md` §7 is three key-ups: trim 0 should read ≈0.47 % BER, +450 should read
≈0.00 %, −450 should read ≈2.5 % and drop key-ups. If the last two swap, the sign is inverted — and
the fix goes in `fv_tx_f32`, not in a negated settings value.

## A cheap pre-reject built on the wrong ring index is worse than no pre-reject (2026-12-14, POCSAG)

R4 (m49/m50) added a hard-bit register per symbol phase so that the sync hunt could throw a sample
position away with one XOR and one popcount instead of a 24-tap least-squares fit. It pushed
`r->fe.r24[n]` — but `dv__front24` writes `r24` at index `n - (DV_DELAY24 - DV_DELAY48)`, twenty
samples *behind* `r48`, so that both filter families come out at the same delay. `r24[n]` is a slot
the filter will not write for another twenty samples. **Every bit of `reg24` was therefore a value
from one whole ring ago**, and NXDN — the only `sps == 10` mode — was comparing its frame sync word
against noise for a fortnight.

It was invisible for the worst possible reason: `dv__gate`'s answer is only ever *"worth
correlating"*. Garbage bits made it pass about two thirds of every position instead of rejecting all
but the real ones, so nothing stopped decoding and the gate simply bought nothing. A check that has
never been seen to fire looks exactly like a check that does not exist — CLAUDE.md rule 1, from the
other direction.

Found by writing a *second* such register, for POCSAG at 20 samples a symbol, and having to work out
from first principles which slot was valid in order to decide how far to shift it. Fixed by reading
`r24[n - DV_R24_LAG]` and by passing `dv__gate` the newest sample available **in that mode's ring**
rather than `fe.n - 1`. `air_rx.sh` reports byte-identical DMR afterwards (120 bursts, 336 voice
frames, 96/81/66 mid-call) because DMR runs off `reg48`, which was always right.

**How to apply:** when a buffer is written at an offset so that two consumers line up, write the
offset down as a named constant at the point of the write, and make every reader use the name. The
expression `f->n - (DV_DELAY24 - DV_DELAY48)` appeared once, in the writer, and the reader simply did
not know about it.

## A codeword of all ones can be perfectly valid, and silence decodes as a stream of them (2026-12-14)

POCSAG's BCH(31,21) has `g(1) = 1`, so `g(x)` divides `(x³¹+1)/(x+1)` — the all-ones polynomial.
Thirty-one ones plus an even-parity bit is `0xFFFFFFFF`, a *valid* message codeword carrying twenty
1 bits. A receiver whose slicer sits on a dead carrier therefore produces an unbroken run of valid
codewords and appends them to whatever page is still open, for as long as the silence lasts. The
truncated-batch test caught it doing this twelve codewords past the end of a transmission; the page
came out with 42 characters where 8 had been sent.

**Why it is easy to miss:** every test with a real transmission in it passes, because a real carrier
drop gives noise, and noise is uncorrectable. Only a *synthetic* fixture that ends in digital silence
reproduces it — and a muted or squelched receive path on the radio is exactly that.

**How to apply:** when an error-correcting code is the only thing deciding whether a frame is real,
check what the code says about the constant words. If `0` and all-ones are codewords, a stuck input
is indistinguishable from traffic, and the guard has to come from outside the code.

## The published standard can be wrong, and the code it specifies can prove it (2026-12-14)

ITU-R M.584-2 table 2 prints the POCSAG idle codeword bit by bit, and bit 10 is wrong: the word as
printed is `0x7AC9C197`, which fails *the same Recommendation's* clause 1.4 twice — non-zero BCH
syndrome and odd weight. One bit away is `0x7A89C197`, which satisfies both, is what every
implementation uses, and is what the real off-air recording in `tests/data` transmits twice.

Transcribing the table into a test and watching it fail is how this surfaced; `tests/pocsag_test.c`
check 2b now keeps *both* values and asserts the printed one is invalid, so that nobody later
"corrects" the header back to the document. See `docs/POCSAG.md` §5.

**How to apply:** transcribe a specification's literal tables into the test, not into the header, and
let the header's constant be the thing the test checks. When they disagree, the test says which
witness you are believing and why.

## A nearly-full memory region is a shared resource, and two agents can each fit (2026-12-14)

The DSP module stopped linking with `placement with alignment fails for section ".const" size 0x3e73`
against a `max hole: 0x23d4`. Neither change was at fault on its own: the TX-trim work linked clean,
and the POCSAG receiver linked clean, and the two together did not. FVDDR is 0x7A2E0 = 500,448 bytes
and it was already at 99.7 % before either of them started.

The measured numbers, so nobody has to rediscover them:

| build | `.text` | FVDDR used | FVDDR free |
| --- | --- | --- | --- |
| 76fc873, before both | 0x3AA00 | 0x79DC3 | 0x51D = 1,309 B (99.74 %) |
| trim in, POCSAG guarded out (shipped) | 0x3AA20 | 0x79DE3 | 0x4FD = 1,277 B (99.74 %) |
| both in | 0x3BF60 (+5,472) | — | fails, needs 0x3E73 into a 0x23D4 hole |

`.fvstat` is separately and permanently full at 96 words; this is the *other* region, and it has about
twelve hundred bytes left in it. A 2,472-byte structure field and a few kilobytes of `.const` is all it
takes. The fix was a compile-time guard (`FV_POCSAG`, `docs/POCSAG.md` §10) that defaults off for
`__TI_COMPILER_VERSION__` and on everywhere else, so the feature keeps its tests and its host front end
and costs the image nothing.

**How to apply:** before adding anything to a DSP header that `dsp/hook/build.sh` compiles, run
`bash dsp/hook/build.sh` on an unmodified tree first and write the `unused:` figure down. If it is under
a few kilobytes, treat the region as full: put the new code behind a `FV_*` guard from the start rather
than discovering at link time that someone else spent the same bytes. A host-only feature that compiles
out cleanly is cheap to build and expensive to retrofit. And note which numbers are *per build*, not per
branch: green tests on two branches say nothing about the merge, because the limit is a sum.

## `ofd6x --call_graph` gives per-function stack frames; the call graph is the part it cannot give (2026-12-14)

TI cgt 8.5 does record static stack usage. It is not a compiler option and it is not in the map file -
it is in the object, and the way out is the object file display utility:

```sh
/opt/ti/ti-cgt-c6000_8.5.0.LTS/bin/ofd6x --call_graph build/hook/fv_hook.out
```

Per function that yields `<stack_size>`, `<callee>` edges, `<makes_indirect_call>`,
`<definition_seen>` and `<has_stack_usage_info>`. Summing the deepest chain gives a number in seconds.
For `fv_idle` on `fv_wstack` it is 9,688 bytes of the 16,384 allocated, the deepest chain being
`fv_idle[56] -> fv_work[512] -> dv__mode_sample[224] -> dv__m17_frame[5016] -> m17_stream_decode[3696]
-> dv_conv_dec[184]`; the vocoder is nowhere near it (`o_encode` 4,008, `o_decode` 2,376).

**That number is not a worst case, and saying so is the point.** Three things break soundness, and a
tool that silently ignored them would be worse than no tool:

1. Eighteen functions report `makes_indirect_call`, among them `fv_work`, `fv__voice`, `fv__tx_voice`,
   `fv__mod_fill` and all six `dv__*_frame` handlers. The depth below an indirect call is unknown to
   the analyser; `fv__voice` even carries an unnamed callee edge where the codec table is dispatched.
2. Five symbols have no definition in our objects - `fv_orig_gmsk`, `_disable_interrupts`,
   `_restore_interrupts`, `llabs`, `__local_call_stub`. The first is **stock firmware at a fixed
   address**: no DWARF, no frame size, no callees, and nothing stops it using as much stack as it likes.
3. The graph contains a cycle, `fv_work -> fv__mod_fill -> fv_work`. Any cycle makes "the deepest chain"
   meaningless without an iteration bound, and the figure above was produced by cutting it at zero.

So the honest form of the answer is: closed-world, with every indirect edge resolved by hand and the
stock-firmware callees assumed free, the Frank worker path costs about 9.7 KiB and the allocation is
16 KiB. That is evidence the allocation is not absurd. It is not a licence to cut it, because exactly
the parts the tool cannot see - a call through a table, a call into ROM - are the parts a sound bound
would need.

**How to apply:** reach for `ofd6x --call_graph` before guessing, and read `makes_indirect_call` and
`definition_seen` before believing the total. On this codebase the indirect dispatch is pervasive by
design, so a static bound will always need hand resolution; a watermark fill measured in the emulator
is the stronger evidence and costs about as much.

## Caller ID (2026-12-14)

### Spend RAM to avoid reads, and say what the exchange rate is

A quarter of a million identity records cannot be scanned on this hardware - 7.6 MB a lookup, seconds of it -
and the obvious fix, a sorted array binary-searched on the card, still costs fourteen dependent 512-byte reads.
What turns fourteen into **one** is 62 KB of resident index: one entry per data block, holding that block's
first id, binary searched in RAM. The ARM has 1,099,396 bytes spare and the card is slow, so the trade is
lopsided in exactly the direction that helps.

The part worth writing down is the *second* decision: the reader takes a **stride**, so the same file answers in
1 read with 62,500 B resident, 3 with 15,625, 5 with 3,907 or 7 with 977. The format does not change; only how
much of its index you keep does. Fixing that at build time would have been the easy thing and the wrong one -
`docs/BUDGET.md` numbers move, and a feature that can follow them without a format change is a feature that does
not need a format version 2 later.

Record size is 32 bytes for one reason and it is not tidiness: **512 / 32 = 16 exactly**, so no record straddles
a block, so the block the index names is the only block a lookup ever needs. 33 or 48 bytes would have cost a
second read on some fraction of lookups and a two-block window in the reader, for ever.

### `.bss` is image bytes in this patch, so a buffer is not free

`arm/patch/patch.ld` puts `.bss` **inside** `.data`, because the boot program copies flash to DDR and
`tools/armbuild.py` refuses a NOBITS section. A 62,500-byte resident index is therefore 62,500 bytes added to
the updater's FIRMWARE segment, not 62,500 bytes of free RAM. Not a reason to avoid it - there is a megabyte -
but a reason to say "and that is 5.7 % of the patch region" in the commit message, which the DSP headroom lesson
already taught this repo to do for the other processor.

### A country is arithmetic; an identity is a database. Ship them separately

The flag and the two-letter code come from the leading digits of the DMR ID (DMR-MARC's XXXYZZZ scheme, XXX =
the ITU Mobile Country Code), so they need **no card, no file and no lookup** and are available for every id the
radio ever hears. The call sign and name need 8 MB on a microSD and a filesystem layer nobody has reverse-
engineered yet. Those are not one feature, and treating them as one would have made the half that works wait for
the half that cannot. Layer 2 degrades to layer 2: when the card is missing, corrupt, or simply does not hold
the id, the screen still says where the caller is.

### Decide which flags to draw with a measurement, not with taste

At 16 x 11 most flags are unreadable, and a flag that is unreadable *as itself* but readable as **another
country's flag** is worse than two letters - Italy without the eagle is Mexico, Canada without the leaf is Peru,
Romania is Chad is Andorra is Moldova. `tools/fvflag.py` therefore renders every candidate, reduces it to coarse
colour families (navy and royal blue are one blue at sixteen pixels) and refuses any glyph within 15 % of
another's pixels, transitively; and refuses any two that share a primitive and a colour order whatever the band
widths, because no pixel threshold separates Austria from Latvia honestly. A colliding family keeps its glyph
only if one member has 100x another's registered population - which is how the United States keeps its flag
against Liberia (65,912x) and loses nothing, and how Italy and Mexico (12.9x) both lose theirs.

The result: **33 glyphs ship, covering 63.1 % of the world's registered DMR IDs; the other ~190 countries get an
ISO 3166-1 alpha-2 code in the badge typeface.** The number came out of the rule rather than out of a judgement
about which flags "look fine", and the test re-runs the same measurement, so a later tweak to a colour cannot
quietly admit a flag that reads as somebody else's.

### Fetch an allocation table, do not remember one

The MCC block for the USA is 310-317, not 310-316: DMR-MARC's FAQ says "310-316" and W9CR records 313, 314, 315
and 317 as codes **DMR invented** because the scheme gives a country only ten state digits. Germany has three
(262, 263, 264) for the same reason. Neither fact is guessable, both are published, and both were fetched
from the web rather than recalled. The parser then got Iceland wrong anyway - the ITU table's shared-code
cell lists Faroe Islands and Iceland against 274 and taking the first link made 274 the Faroes - which is the
smaller lesson: **a fetched table still has to be spot-checked against a second source**, and
`tests/test_fvflag.py` pins the dozen entries that matter.

### A test that asserts a defect's output makes the defect permanent

`txframes_test` checked that an NXDN transmission carried source id **32153**. 32153 is 3112345 & 0xFFFF - the
test's own DMR id, masked into NXDN's 16-bit field. Nobody chose 32153; it was read off a failing run once and
written down as the expected value, and from then on the suite's job was to keep the truncation working. On the
owner's radio the same arithmetic gives NNNN, which is issued to `N0OTHR`, so the green test was defending an
impersonation.

The tell is that **the expected value had no derivation**. A real expectation comes from a specification, a
capture or an independent implementation; this one came from the code under test. `docs/HEADERS.md` §8 already
records four defects that shipped past green tests for this reason, and this is the fifth. When writing a check,
ask where the number came from - if the answer is "from running it", it is a change detector, not a test.

### The cause written in STATE.md was a hypothesis, and the code already disagreed

STATE.md said NXDN went out as NNNN because "NXDN's id is 16 bits and 3112345 truncates to it". Plausible,
arithmetically correct, and wrong about this firmware: `fvp_own_id` returns 0 when the NXDN id is unset, the
picker refuses to fall back to the DMR id by design (spec change 14), and `fvp_cfg_missing` blocks the key-up
with "FRANK: set NXDN ID (670)". Both writers take the id explicitly. NNNN was **entered**, not computed.

Half an hour of reading `fv_pick.h`, `fv_menu.c` and `frankcfg.py` answered what no amount of reasoning from the
symptom would have. The lesson is narrower than "read the code": **a recorded cause is evidence about what
somebody believed, not about what the machine does**, and an open item that names a mechanism should say whether
the mechanism was observed or inferred.

### A guard that fails its own premise assert has stopped guarding

`test_txscale.py::test_no_initialiser_overrides_the_measured_scale` exists to stop a per-radio `tx_fs_per_khz`
override reaching the radio. Its scan was a single-line regex, `struct fv_config \w+ = \{([^}]*)\}`, against a
tree in which **every** initialiser is a multi-line designated one - so it matched nothing, fell over on its own
`assert found`, and had never checked an override in its life. Its positional indexing would have misread
designated initialisers even if it had matched, reading `.id = 3112345` as the scale.

It was failing loudly, which is the only reason it was found at all - a silently vacuous guard is worse. After
fixing it, the check that mattered was the one this repo should run on every guard: plant the defect
(`.tx_fs_per_khz = 1.5f` in `dsp/tx_check.c`) and confirm the test fails. `tests/test_noambe2.py` already carries
a `test_without_the_guard_it_fails_so_the_guard_is_not_vacuous`; that pattern belongs on anything whose job is to
refuse something.

### The write path you were told to be afraid of was already in the repo, shipped and proven

Menu 655 (`docs/TRIM.md` §5) was approached as "a wrong flash write bricks the radio, so find out whether a safe
ARM-side write to the settings block exists before inventing one". It exists, it is five lines in
`arm/patch/fv_state.c`, and **items 650-654 have been using it since they shipped**: `fv_settings_save` calls
`kw_set_write` = `0xC00108DA`, the stock firmware's own settings-store write, which takes the lock, copies into the
RAM copy and posts `0x00400061` for the stock journal to flush to NOR. Frank never touches flash on the ARM at all;
it hands the firmware a buffer and lets the firmware's own journal do the dangerous part. The honest reading of the
brick-risk review (`docs/RADIO.md`) is that the settings store was never the hazard — the *updater* was.

So the risky-looking half of the task was free and the cheap-looking half was where the real work sat: the stock
**number** editor truncates its value to a byte before the setter sees it (`$SP/re/MENU_EDITORS.md` §2), which no
amount of care in the descriptor can undo, so a ±1500 Hz field cannot be a stepped number item. The general lesson,
and it is the same one as "read `docs/STATE.md` first": **when a brief names the risk, check whether the risk is
already solved before designing around it** — an hour of fear spent on a solved problem is an hour not spent on the
editor contract that actually constrains the design.

### `docs/MENU.md` claimed a CAT path to the settings block that has never existed

`docs/MENU.md` §3 said `tools/frankcfg.py` "reads and writes the same bytes over the USB CAT port, so a radio can
be set up from a laptop instead of the keypad". It imports no serial module, has never had one, and its own
docstring says it edits a `.d74` file. `docs/STATE.md` and `docs/TRIM.md` §5 both said the opposite and were right;
three documents disagreed and the wrong one was the one a reader would reach for first, because it is the document
about the menu. Corrected in place with the correction left visible.

Two of this repo's own rules caught it, in this order: read the recorded state first (which surfaced the
disagreement), and then **check the thing the document credits before repeating it** — the same rule as rule 1 of
`CLAUDE.md`, pointed the other way. A capability a document asserts and no test exercises is indistinguishable from
one that does not exist.

### The specification everybody assumed was behind a paywall is a public PDF, and the blocker was a reading task

NXDN-1 sat open from 2026-12-13 to 2026-12-15 with the blocker recorded as "it needs a SACCH-NS frame builder,
which means committing to a bit layout for a field this repository has never decoded from a real NXDN radio", and
the LICH numbering carried as "recalled, not verified - three attempts to fetch `NXDNDefines.h` through the
the web scraper timed out on 2026-12-13". Both halves of that were answerable in one fetch. **NXDN TS 1-A
Ver. 1.3** - the Common Air Interface, JVC KENWOOD and Icom, November 2011 - is a public PDF, and
`/v2/scrape` with `parsers: ["pdf"]` returned all 180 pages of it on the first try. The answer was in clause
6.3.3, in one sentence, with the key phrase italicised by the specification's own authors: *for the SACCH without
superframe structure the bit length of the message is substantively 18 bits but not 72 bits*.

Two lessons, and the second is the expensive one:

1. **A failed fetch of a secondary source is not evidence about the primary one.** `NXDNDefines.h` timing out says
   nothing about whether the NXDN Forum's own document is reachable, and the record conflated them. When a fetch
   fails, write down *which* document failed, then go one level up the citation chain rather than sideways.
2. **"We have never decoded this field from a real radio" is a reason to be careful, not a reason to stop.** The
   recorded blocker treated "inventing a layout would be a second `BN = 2`" as the end of the argument. But
   `BN = 2` was not invented from a specification - it was copy-pasted from a neighbouring byte and then frozen by
   a test. Reading a published clause and citing it is the *opposite* failure mode, and the repo had no way to say
   so because nothing distinguished "guessed" from "cited" in its own notes. Every row of `docs/HEADERS.md` §5 now
   carries its clause number for exactly that reason.

### A debug line from the wrong program sent the NXDN diagnosis a day in the wrong direction

`docs/ONAIR_20261214.md` §4 read the hotspot's `NXDNRX: found sync in Data, pos 0` as MMDVMHost "classifying every
frame as `Data`" from its LICH, and that became the on-air confirmation of NXDN-1. `Data` is the name of a *state*
in the modem firmware (`NXDNRXS_DATA`, MMDVM_HS `NXDNRX.cpp`), printed every time the frame sync is re-found while
already locked - including for every frame of a transmission the host decodes perfectly. The modem never reads the
LICH at all. Running the pre-fix frames through a transcription of MMDVMHost then showed that **master would have
opened a call on them**, as a late entry off the FACCH1, so the 67 silent frames are still unexplained and the
leading hypothesis is now `[NXDN] SelfOnly` refusing a source id in silence.

The fix was still right - it is what TS 1-A asks for, and it turns a late entry into a proper header and a timeout
into an end-of-transmission - but it was credited to the wrong evidence for a day. **When a log line is the whole
basis of a diagnosis, find the line in the source of the program that printed it before building on it.** Two
programs were in the chain here, the modem and the host, and the message belonged to the one nobody was accusing.

### Fixing a field correctly can still fail, because the receiver's check is not the specification's

TS 1-A 4.5.3 (2) says the LICH carries one bit of even parity over its four most significant bits. MMDVMHost's
`CNXDNLICH::getParity` is a `switch` that returns true for exactly two high nibbles, `0x80` and `0xB0`. The two
agree for every nibble of even weight and disagree for `0x40` - RTCH + SACCH-NS - which is precisely the LICH the
first draft of this fix would have transmitted. A spec-perfect frame would have been dropped for a bad parity bit
and the fix would have looked wrong on the air.

What saved it was transcribing the receiver rather than only reading the specification, and the general rule is
the one `docs/HEADERS.md` §1 already states from the YSF side, pointed at a different layer: **the target is the
receiver, and where the receiver and the specification differ, the receiver wins.** Here they could be satisfied
at once, by using the RF channel type the specification wanted anyway (RDCH, the conventional system's channel -
we had been claiming a trunked system's traffic channel on a conventional channel since the first NXDN frame).

## An accepted packet is not a confirmed layout (2026-12-15, the M17 seeder)

The M17 network datagram had to be settled by measurement, because MMDVMHost's own implementation is GPL-2.0 and
cannot be read into this tree. The obvious method - send a candidate, see whether it is accepted - would have
produced a layout that was wrong in three places and looked right. MMDVMHost's stream path checks **neither the
trailing CRC** (a packet with CRC `0x0000` was accepted), **nor the length** (10 bytes and 204 bytes were both
parsed, the short one by reading past the end of the datagram), **nor the CAN** (CAN 1 was accepted against
`[M17] CAN=0`). "It took the packet" was worth almost nothing.

What settled it was varying **one field at a time and reading which field came back**: TYPE `0x0003` / `0x0005` /
`0x0007` made it name a data, a voice and a voice + data transmission; deleting the two stream-id bytes slid the
LSF two bytes left and turned both callsigns to garbage; a 6-byte destination whose low two bytes were junk came
back as a two-character callsign, which is what a big-endian field does and nothing else does; and clearing one
bit of the frame number turned an immediate end-of-transmission into a watchdog expiry.

**A permissive receiver is a worse oracle than a strict one, and the way to use it is differential.** Ask it to
*name* what it read - every `%s` and `%u` in its log format is a field it has decoded for you - rather than
asking it whether it approves. The corollary is that the fields it never prints cannot be measured this way at
all: the voice payload's offset in that datagram is still an inference, because MMDVMHost logs nothing about it.

## The host enabling a mode says nothing about the modem (2026-12-15, M17 on the air)

MMDVMHost printed `M17: enabled`, `M17 RF Parameters`, `M17 TX Level: 50.0%` and `Mode set to M17`, accepted
every datagram and reported `received network end of transmission ... 4.0 seconds` to the exact second. Every
one of those is a statement by the **host**. The modem never transmitted a frame: `M17, overflow in the M17 RF
queue` fired once per 40 ms frame and the queue never drained - 42 s after the last call a *single* frame still
overflowed, which is a queue that fills cumulatively and empties never.

The answer was in a line the host prints at every start-up and nobody had read as a date:

```
MMDVM protocol version: 1, description: the hotspot-v1.5.2 20201108 ... FW by CA6JAU
```

**2020-11-08.** M17 was merged into MMDVM_HS on 2021-08-26, with its ADF7021 register values three days earlier.
The modem predates the mode by nine months, which is also why it still speaks protocol version 1. No amount of
network-side work can reach past that, and the whole of the fifth mode's on-air receive test is blocked on a
firmware update to a different processor.

**Read the modem's description line - as a version AND as a date - before planning any test of a mode, and treat
`overflow in the <mode> queue` that never clears as "the modem is not consuming this mode at all", not as a
pacing problem.** The seeder's pacing was the first suspect and it was never the cause.

## A transmit path checked against our own decoder found two bugs our own expectations did not (2026-12-15, CW encode)

`tests/cwtx_test.c` does not check the keyer's output against a table of what the keyer should emit. It keys a
message, synthesises the audio a receiver would hear, and reads it back through the decoder. Three things came
out of that which a schedule comparison could not have found:

* **The decoder put a space in front of every line.** The quiet a receiver sits in before a transmission is
  longer than a word gap, so a space was pending when the first character arrived. 513 receive checks had not
  caught it, because every one of them starts its element stream at a mark.
* **The last character of a transmission is not decoded by the transmitter stopping.** The falling edge of the
  final mark has to be *heard*, and when the keyer stops there are no more samples to hear it in. On the air
  that is automatic. In a test it is a 600 ms tail you have to remember to write.
* **Our own filter is not what rejects the shifted carrier.** Measured: a tone 600 Hz below the pitch is only
  31.5 dB down in the 4 ms window. With a space carrier as strong as the mark carrier that is not enough - the
  decoder latched on at the first space and read nothing at all. The discrimination comes from the receiving
  radio's CW filter, and until the test said so with a number it was quietly assuming our own kernel did it.

**When a transmit path has a receive path next to it, test the loop, not the halves.** And when the loop needs a
receiver model, put the number in the test: `SHIFT_REJECT = 0.01` is a 500 Hz CW filter's stopband 600 Hz out,
and it is an assumption about someone else's radio, which is exactly the kind of thing that must be written down
rather than built in.

## Optimise the DSP for size per file, and check whether a function has to be DSP code at all (2026-12-15, CW budget)

With the keyer added, the two sample loops and their state came to 1,200 of FVDDR's 1,272 contiguous bytes -
72 bytes for glue, which is not a budget. Two measurements fixed it without touching the maths:

* `--opt_for_speed=0` on the CW translation unit alone: `cw_key_block` 512 -> 352 bytes, `cw_tone_block`
  480 -> 416, together 992 -> 768. A block is 24 samples every 0.5 ms, about 144,000 cycles of budget for a few
  hundred operations, so speed was never the scarce thing. Setting the flag per file keeps every other size in
  `docs/BUDGET.md` as measured.
* The element ring lives in shared DDR, so `cw_key_push`, `cw_key_room` and `cw_key_busy` compile into the **ARM
  patch**, which has 1.09 MB free, and the DSP keeps only `cw_key_block`. The question "does this function need
  to see samples?" is worth asking of every function on the DSP, not just of the obvious ones.

976 of 1,272, 296 left for the hook.

## When the telemetry struct is full, the buffer you already have is the next channel (2026-12-15, the CW tap)

The CW tap needed to publish half a second of audio from the DSP, and `fv_stat` has been at its ceiling of 96
words since m50 - a 97th word does not fail a test, it fails the TI link. The answer was not to move `fv_stat`
down and change `FV_STAT_ADDR` with it, which touches the ARM patch, `fkcat.py`, `b_cat.py` and the build
script's assertions. It was `fv_dbg`: 4,000 samples that already exist, already have a CAT command
(`FK D<nn>`), already have a cache-invalidating reader on the ARM, and in a measurement build hold the speaker
instead of transmit voice. Zero new words, zero new commands, one `#if`.

**Before growing a published structure, ask what buffer is already published.** The second half of the lesson
is to keep the measurement build *visibly* separate: `FVCW=1 dsp/hook/build.sh`, `mkupdaters.sh --cwtap`, and a
file called `TH-D74_V111_FRANK_B_CWTAP.exe`, so an image whose debug buffer means something different can never
be mistaken for the one the radio is meant to run.

## A probe that cannot produce the condition is not a probe (2026-12-15, Tier 0 dual receive)

`docs/DUALRX.md` priced the dual-receive question at "one emulator session". Three sessions in, the finding was
that the session could never have answered it: the question is what breaks when both bands are in DV, and the
stock firmware does not offer DV on the second band - not as a refusal, but by leaving it out of the [MODE]
cycle. There is no key sequence that reaches the state. Watching it needs a patched build.

Worse, the first two runs produced a *confident-looking* negative - "the vocoder ring did not change during the
call" - which meant nothing both times, because the call was played into a band that was in FM. The probe only
caught it because it took a screenshot of the radio at the moment it mattered and the screenshot showed `FM`
where the test assumed `DV`.

**Before running a probe, write down the state it has to reach and how it will prove it reached it.** If the
answer is "the screen will say so", take the screenshot *at the moment of the measurement*, not before and
after it - and if the measurement is a negative result, treat the state check as part of the result rather than
as setup. A negative from a receiver that was not listening is indistinguishable from a negative from a
receiver that was.

## A refusal that is only a report is not a refusal (2026-12-15, postflash.py)

`tools/postflash.py` turns the post-flash battery into one command. Its first stage, `wait`, exists precisely
because the firmware updater talks to the radio over the same COM port the tests use, so opening that port
during a flash is the one action that can turn a flash into a brick. The stage never opens the port: it reads
the Windows device tree and the process list, and reports.

Its first run against the real bench laptop found `PROC TH-D74_V111_FRANK_B_CWTAP` - the owner had the updater
open - and `wait` correctly failed. **And then `bridge` started a serial bridge on COM13 anyway**, because
stages were designed to be independent and only `--stop-on-fail` connected them. The bridge happened not to
open the port, because the updater already held it. Nothing was damaged by luck, not by design.

The flaw was in the shape of the thing: a check whose only consequence is a line of output does not protect
anything. `bridge` now re-reads the process list itself and *refuses*, setting a hard stop that skips every
later stage that would touch the port, regardless of what the caller asked for - and `tests/test_postflash.py`
asserts the refusal and the skipping, with `--stop-on-fail` off, so the protection cannot quietly revert to a
report. **A safety check belongs in the stage that would do the damage, not in the stage before it.**

## Reuse the path that has actually worked, or rediscover its bugs (2026-12-15, postflash rx)

`tools/postflash.py`'s receive stage was written fresh: arm with `frankmode.sh MODE`, then send a seed. Five
modes, 0 frames, every one. The radio was healthy by every other measure in the same run - `FK` answering,
96 words, `inited 1`, the DSP block counter turning, stock CAT intact.

The hotspot's log said what had happened and nothing in `fv_stat` could have: a solid wall of `P25, packet
received from an invalid source`. `frankmode.sh` starts WPSD's parrot for the modes that have one, and the
parrot binds the very gateway port a seeder must send FROM - MMDVMHost checks the sender's address *and* port.
The seeder falls back to an ephemeral port and every packet of a perfect seed is rejected.

`tools/rxsweep.py` had been doing it correctly since m46: `armmode.py SECTION`, which arms one RF section and
its network section together and drops ModeHang to 2 s; `MD 0,1` before every seed, because band A must be in
DV or Frank's receive path is not running at all; and a fresh CAT link per mode, because the bridge goes
half-open across a hotspot restart. **Three non-obvious requirements, all already written down, all rebuilt
wrongly from scratch.** The stage now calls the same path, and a test asserts it never reaches for
`frankmode.sh` - which remains right for the transmit stage, where the parrot is the point.

## A restore is a promise about a moment, so capture that moment (2026-12-15, hotspot offsets)

The same run's restore stage called `sudo frankmode.sh restore`, which puts back
`/home/pi-star/frank_backup_20261212` - a copy of `/etc/mmdvmhost` from three days earlier. It reverted
`RXOffset` and `TXOffset` from the −700 this hotspot needs to hear this radio back to 0.

The bill arrived one stage later and pointed somewhere else entirely: the transmit stage keyed YSF and DMR and
the hotspot heard **nothing**, which reads exactly like a transmitter that has stopped working. Two full modes
were spent on a radio that was fine, because the receiver at the other end had been moved by a restore that ran
before them.

**Restore what the run found, not what some earlier run found.** The stage now copies `/etc/mmdvmhost` aside
before the first thing that edits it and puts that copy back, printing the offsets it restored so a wrong one
is visible immediately instead of being inferred from a failure three stages downstream. A canned "restore to
baseline" script is a snapshot with a misleading name; the only safe baseline is the one you measured on
arrival.

## "Has it happened?" is the wrong question when you can ask "could this have come from it?" (2026-12-15, CW tap)

`fv_dbg` is shared three ways. The speaker tap writes it in a `-DFV_CWTAP=1` build, but so do `fv__tx_voc`
(the transmit mic) and `fv__voc_dec` (every frame Frank's vocoder decodes) - the `#if` only *adds* the tap, it
does not remove them - and those two arm at a sample of 100 where the tap needs 2,000. So a capture read after
a DV call could be decoded speech wearing a confident pitch measurement, which is worse than no measurement.

The first guard asked whether any of the four voice counters had moved since power-on and refused if so. The
real radio answered `vframes 6` with `dbg_n 0`: six frames of something far too quiet to arm anything. The
capture was refused and the owner sent off to power-cycle **for nothing** - an empty buffer cannot be holding
voice, whatever the counters say about the past.

Fourteen minutes later the same radio read `vframes 6` with `dbg_n 4000`. The buffer had filled without a
single new decoded frame, so those 4,000 samples *provably* came from somewhere other than the vocoder - and
the guard refused them too, for the same bad reason.

**The useful question is whether what is in the buffer could have come from the thing you are excluding, and
answering it needs a before as well as an after.** The stage now keeps its last look at `fv_dbg` on disk and
accepts a full buffer whose voice counters have not moved since it was last seen empty; it re-reads the
counters after the wait and refuses a buffer that filled *while* voice ran; and it parks band A in FM for the
duration so the vocoder cannot enter the race at all. Prevention first, proof second, refusal last.

## The retry you wrote is not the retry that runs (2026-12-15, CW tap readout)

`fkcat.tap` has taken a `relink` callback since the first capture attempt died on chunk 9 of 250 when the ssh
tunnel dropped: four tries per chunk, reconnect in between, and a comment explaining that the buffer survives
so a drop costs nothing. `postflash.py` called it as `fkcat.tap(self.relink(), wav, pitch)` - handing over a
fresh link and **no callback at all**. The default is `relink=None`, which re-raises. So the 11:43 run read
chunk after chunk, hit a drop, and threw away a capture that had taken fourteen minutes to arm.

Worse, the same run then overwrote the empty-buffer reading that had proved the capture clean with the full
reading it had just used it on, so the obvious retry would have refused the samples it accepted a minute
earlier. **A default argument is a silent opt-out**: grep for the call sites of every retry you add, and when
state exists to prove something, do not let the act of using it destroy it.

## Five careful zeros, and none of the code was in the radio (2026-12-15, the mis-flash)

The owner flashed and said ready. Over the next hour the CW capture was run against band B in CW, then in USB,
then in FM; the hotspot was set to key its callsign in Morse every minute; both bands were confirmed hearing it
at `SM 1,5` with the squelch open; the volume was at maximum and the owner could hear the ID. `dbg_n` stayed 0
through all of it.

Those readings were all correct and they built a confident, completely wrong conclusion: that the speaker
stream `tbl[6]` carries no receive audio on real hardware, and the CW tap - the premise of the whole feature -
was dead. It was one step from being written into the design.

**The radio had been flashed with the RELEASE updater.** `TH-D74_V111_FRANK_B.exe` and
`TH-D74_V111_FRANK_B_CWTAP.exe` differ by one word, and a Desktop folder from two days earlier held its own
copy of the release one with a Recent-list shortcut pointing at it. The release image has no speaker tap
compiled into it at all, so no amount of signal could ever have armed the capture.

What found it was not a hypothesis. It was the bench laptop's file-access times: the release updater had been
opened at 12:17:44, the minute of the flash, by something that was not this side; the measurement build had not
been opened since the second it was copied there.

**Three things follow, and only the last one is worth anything.**

1. Not "be careful with file names". Careful is what the whole hour was.
2. Not "check the flash" either - the flash was checked. `FK` answered `FKH3`, 96 words, module present, which
   is exactly what a correctly flashed radio answers. **The check could not fail**, because both images gave
   the same answer. A verification that cannot distinguish the two cases it exists to distinguish is not a
   verification; it is a ritual.
3. **Make the artefact say what it is.** `fv_stat`'s first word now carries the build: `FKT3` for a measurement
   module, `FKH3` for a release one. The ARM patch takes either - it is the same binary in both - and the tools
   refuse the wrong one by name, before the one-per-power-cycle buffer is spent proving nothing.

The general form: when two builds can be confused, the difference has to be visible *in the thing itself*, not
in the file name, not in the process, and not in the care of the person at the keyboard. Anything that is
identical over the wire will eventually be mistaken over the wire.

And the smaller lesson, worth its own line: **a long run of negative results deserves the same suspicion as a
surprising positive one.** Five zeros in a row that all agree are not five pieces of evidence; they are one
piece of evidence, repeated, and the thing they most often agree about is that the measurement is not wired up.

## A buffer that was never empty, and a counter that was never zero

`fv_dbg` came up on the radio holding a clean 400 Hz tone at ±12,183 — 3,840 samples of it, autocorrelating at
r=0.999, byte-identical across eight seconds of re-reads — while `fv_stat.dbg_n` said 0. Nothing had been
captured. The buffer had simply never been cleared.

The linker map says so in as many words:

```
.far       0    c2060760    00035fd4     UNINITIALIZED
.cinit     0    c2025aa0    00000000     UNINITIALIZED
```

The module is linked `--ram_model`: initialized data is placed in the image at its final address, `.cinit` is
zero bytes long, and there is no C startup code in the module at all. `.fvstat` and `.fardata` are real
initialized sections and arrive from the image — which is why `fv_stat`'s magic reads back correctly. `.far`,
which holds `fv_dbg` and every uninitialized global, is not in the image and nobody zeroes it. Whatever used
that RAM before the module was loaded there is still in it.

Two things in the CW tap had quietly depended on a zero start:

- **`arm_run`, the arming counter.** A `static int` inside the function, so `.far`. If the residue at its
  address happens to be ≥ `FV_CWTAP_RUN`, the capture arms on the very first block whatever is on the stream.
  The "it armed on receiver hiss" readings that produced the duration-based arming fix may never have been
  hiss at all — and the fix for *that* was itself written on the assumption the counter started at zero.
- **The two level meters**, a decay and a rising latch. Started from residue, the latch can only stay at or
  above it, so the documented verdict "peak 0 means the stream is silent" described a state the code could
  never reach. It had already been written into `docs/CW.md` as a fact.

The fix is one word with a non-zero initializer, which is what puts it in `.fardata` and therefore in the
image: `cwtap_fresh = 0x43575431u`. The first call after a DSP load sees it, clears `arm_run` and both meters,
and sets it to 0 so it never happens again.

**The lesson is about the shape of the mistake, not the bug.** Every piece of this was already written down —
the map said UNINITIALIZED, the command file explains at length which sections go where, and `.cinit` has been
zero bytes for the module's whole life. Nobody had to discover anything. What was missing was asking *who
writes the zero* for state that is read before it is written. In hosted C that question has a permanent answer,
so it stops getting asked; in a module injected into somebody else's running program there is no startup code
and the answer is nobody.

And the corollary, which is the practical one: **a debug buffer must never be read without reading its counter
in the same breath.** Had the buffer's contents been trusted on their own, the next write-up would have
reported a confident 400 Hz measurement — the number is clean, stable, reproducible and completely false.

## The staged file replaced under the owner's hands

`FK` said `FKH3` on an image that was supposed to be the measurement build, which looked at first like the
wrong-updater mistake from earlier the same day happening twice. It was not. The owner had started the flash
from the copy on the Desktop, and the `scp` that replaced that copy with a newer build landed at 14:34:57,
while the updater was still running. The flash completed from the file the updater had already opened — the
11:57 build — and the Desktop afterwards held a 14:32 build nobody had flashed.

The file-access-time forensics that caught the earlier mistake said so clearly, once read correctly: no
updater on the machine had been *opened* after 14:34:57, and that timestamp was the `scp`'s own write.

What actually identified the image was `fv_stat`'s `dbg_addr` (word 91), the module's own pointer to `fv_dbg`.
Each build places it differently — release `0xc2091e98`, the 11:57 tap `0xc2091f38`, the 14:32 tap
`0xc2092138` — so the address is a build fingerprint, and a far better one than the magic, which only
distinguishes release from measurement and only in builds new enough to carry it. It is already published in
telemetry and needed no new code.

**The lesson: a staged artifact is not yours to replace once it is somewhere the owner may act on it.** Copying
a better build onto the Desktop looked like pure improvement and was instead a write into a running operation,
with no lock and no way for either side to notice. Stage a new build under a new name, or ask first; and when
an image's identity is in doubt, ask the image what it is rather than asking the filesystem what it holds.

## `pgrep -f` finds the shell that is asking

Three times on 2026-12-15 a pattern matched its own command line. Twice it was a waiter -
`until ! pgrep -f "mkupdaters.sh --cwtap"; do sleep 10; done` - which therefore waited for itself and never
returned; once it was a safety check, `pgrep -f "qemu-system-arm.*-M thd74"`, which reported an emulator
running on a host that had none and nearly stopped a build for no reason.

The mechanism is dull and the consequence is not: `pgrep -f` matches the FULL command line of every process,
and the shell running the check has the pattern in its own. So the check is true whenever it is asked.

`tools/mkupdaters.sh` already had the right idiom and it is worth copying rather than reinventing:

```sh
pgrep -f "^\S*qemu-system-arm\S*\s.*-M thd74"
```

Anchoring at the start means only a real `qemu-system-arm` argv[0] can match, never a `bash -c` line that
mentions one. The alternative, for anything more awkward, is `ps -eo pid,cmd | awk '/[q]emu/ && !/awk/'` - the
bracket stops the pattern matching its own text.

**The lesson is about which way a broken check fails.** A waiter that matches itself hangs, which is annoying
and obvious. A *safety* check that matches itself returns "unsafe" always, which looks like caution and is
indistinguishable from the real thing - and the first instinct on seeing it is to work around the guard. That
is the dangerous one, and it is why the anchored form belongs in every such check, not just the ones that have
already bitten.

## The emulator measurement that would not start, four times

Finding the live VFO frequency needs one differential run in the emulator: set the frequency, dump RAM, change
it, dump again, keep what moved. It is a twenty-minute job and it did not complete, for four unrelated
reasons, all of which are worth writing down because none of them is specific to this measurement.

1. **QEMU's chardev socket server takes one client at a time.** A loop that connects, asks, closes and
   reconnects gets exactly one successful connection and then times out for ever. The symptom looks like the
   guest hanging. Open the connection once and keep it for the whole session.
2. **The emulator's CAT endpoint stayed silent on an image that boots.** `flash.k.bin` boots to the main
   screen and answers nothing on its USB endpoint; `flash.cat.bin`, which earlier chapters used for CAT work,
   now hangs on the Kenwood logo. Neither is understood. The way round it was to stop needing CAT: the keypad
   changes the frequency and a screenshot says what it changed to, which is ground truth either way.
3. **HMP evaluates numeric arguments as expressions.** `pmemsave 0x100000 /tmp/x.bin` parses as a division by
   a variable named `tmp` and answers `invalid char 't' in expression`. The path must be quoted. This cost two
   runs, because the script checked only for the output file and reported "no such file" - *my own lesson from
   six hours earlier, about a guard that fires into /dev/null, reproduced exactly*. A wrapper that throws away
   the tool's own error message will waste the same time twice in one day.
4. **Long runs get killed.** The last attempt died with no traceback, both the script and QEMU gone. A
   measurement that takes minutes needs to checkpoint what it has, not hold everything until the end.

**The lesson is about where the time went.** None of the four was the measurement. Every one was the
scaffolding around it, and three of the four hid their own error message - the socket looked like a hang, the
silent CAT looked like a slow boot, and the quoting bug looked like a missing file. Build the scaffolding so
that it says what went wrong the first time, before building the thing it is scaffolding for.

## M17 needed two fixes, and the second one said nothing at all

M17 had never been on the air from this hotspot. The known cause was the modem firmware: `the hotspot-v1.5.2`
dated **2020-11-08**, where M17 merged into MMDVM_HS on 2021-08-26. The manual said "a modem firmware update is
the whole of the fix" for a year. It was half of it.

**The firmware half.** WPSD ships its own firmware images, so nothing had to be downloaded. Picking the right
one was done by reading the build string out of each candidate rather than trusting the filename:

    mmdvm_hs_hat_fw.bin        MMDVM_HS_Hat-v1.6.3  14.7456MHz  ADF7021       <- matches
    mmdvm_hs_hat_fw-12mhz.bin  MMDVM_HS_Hat-v1.6.3  12.2880MHz  ADF7021       <- wrong TCXO
    mmdvm_hs_dual_hat_fw.bin   MMDVM_HS_Dual_Hat    14.7456MHz  dual ADF7021  <- wrong, two chips

`wpsd-detectmodem` reported GPIO, one ADF7021, 14.7456 MHz, and WPSD's dashboard calls `sbhsdualbandgpio` a
"the hotspot dual-band GPIO HAT", which is what chose the Hat build over the generic one.

**Back out first.** The STM32's flash was read out over the same bootloader sequence the flasher uses
(`stm32flash -r -S 0x08000000:0x20000 -i 20,-21,21:-20,21`), verified by finding the live version string and
50,651 programmed bytes in it, and copied off the device before anything was written. A vendor board flashed
with reference firmware is exactly the case where "there is a way back" has to be established, not assumed.

**The half nobody knew about.** With the new firmware in, M17 still would not key, and the log said
`M17: disabled` - which reads like a mode somebody considered and turned off. There was **no `[M17]` section in
`/etc/mmdvmhost` at all**; that line was MMDVMHost printing its own default. And `armmode.py`, the script whose
entire job is arming one mode, only ever rewrote sections that already existed, so `armmode.py M17` edited
nothing and reported nothing. Two tools agreeing that a thing was off, neither having looked.

It creates the section now and **says that it did**. The ports come from `/etc/m17gateway` - its `RptPort` is
MMDVMHost's `LocalPort` and its `LocalPort` is MMDVMHost's `GatewayPort` - and `SelfOnly=0`, because
`SelfOnly=1` is a silent reject that has cost this project an evening before.

**The lesson is the one this file keeps relearning from a new angle: a no-op that reports nothing is
indistinguishable from a decision.** `armmode.py` had been run for M17 before. Its silence was read as "armed",
and the firmware took the blame alone for a year.

**And the placeholders.** Fixing this turned up `Callsign=M1ABC` in `/etc/m17gateway` and `Id=1234567` in six
places across `/etc/mmdvmhost`, `/etc/dmrgateway` and `/etc/ysfgateway` - the same shape as the `Id=1234567`
found in `/etc/dgidgateway` hours earlier. A config that ships with a working-looking placeholder will keep one
until something forces the question.

---

## A test that does not build is not a test that fails (2026-12-16)

`tests/cwarm_test.c` — the test that compiles the real ARM CW reader, 21 checks — stopped linking on
2026-12-15 when the Menu 170 pitch handoff added `fv_dclean` to `arm/patch/fv_cw.c` with no host stub. It was
noticed on 2026-12-16, a day later, by someone running `make test` for an unrelated reason.

What that day hid was not one broken test. It was three things:

1. **The test had been silently absent from every run since.** `make test` stops at the first failure, so
   everything after `cwarm_test` in the list had not run either.
2. **When it was made to link, it segfaulted immediately.** `cw_pitch_now` dereferences `FVP_SET_RAM + 0x1024`,
   a radio address, and the file's host seam (`FV_CW_PUB_AT`) covered the published block but not the settings
   byte. The pitch handoff had therefore **never executed anywhere** — not on a host, not in a test, and the
   build it shipped in was sitting on the owner's desk waiting to be flashed.
3. **`arm/patch/patch.ld`'s new `ASSERT(fv_cwcfg == 0xC016E100)` broke all 27 `test_armbuild` tests**, which
   build a minimal six-file patch that does not define that symbol. Also unnoticed, for the same reason.

One commit, three dead test paths, and the only symptom was a build log nobody read.

**How to apply.** `make test` must be run and its exit status looked at, not its last few lines. When a file
gains a dependency on the radio — an address, a cache call, a firmware function — the host seam gains it in
the same commit, and the test that covers the file is **run**, not assumed. And a linker `ASSERT` is part of
the script's contract: adding one obliges every build that uses the script to satisfy it.

Two linker-script dead ends, recorded so they are not retried: `ASSERT(!DEFINED(x) || x == n)` does not work
because ld evaluates both arms of `||` and the bare reference *is* the error; `PROVIDE(x = n)` creates a NOTYPE
absolute symbol, which `tools/armbuild.py` rejects by design. The fix was to make the minimal patch satisfy the
contract.

---

## A stub that always succeeds cannot test a failure (2026-12-16)

`tests/cwline_test.c` claimed to cover the bug `arm/patch/fv_badge.c` paid for on 2026-12-11: a shadow advanced
while the element was hidden, so the redraw is lost for good. Seven mutants were injected to check the test
could fail. Six died. **The one that modelled that exact bug survived all 404 checks.**

The reason was the stub. The test's `kw_elem_post` always called through to the draw, so `want` and `drawn`
could never diverge, so comparing the shadow against the decision instead of against the glass looked
identical. The real display handler `0xC0072CA0` **records** a posted state and draws nothing when the screen
is covered by a menu, a pop-up or a transmission — and that gap is the whole bug.

The stub now models it (`t_covered`), and the mutant dies with the message the check was written to print.

**How to apply.** A test for "what happens when X fails" needs a stub that can fail. Write the mutant first and
watch it survive; a test suite that goes green on the first run has not been shown to be a test suite. This is
the same lesson as the `fv_stat` cache-coherency bug from a different direction: the model and the thing being
modelled have to disagree somewhere, or the model is a copy of the assumption.

---

## The Thumb bit is a property of FUNCTIONS, and `& ~1` applied to data is an off-by-one (2026-12-16)

`tests/emu/bemu.py`'s `arm_sym` ended with `& ~1`. That mask is right and necessary for a Thumb **function**,
whose symbol value carries bit 0 set so the processor knows how to branch to it. Applied to a **data** symbol
it is simply wrong: a variable at an odd address comes back one byte lower, pointing at whatever static the
linker put before it, with no error anywhere.

It cost an hour. `tests/emu/b_cwline.py` asked for `fv_cwl_drawn`, a `char[12]` at `0xC0174EB7`, and got the
`uint8_t fv_cwl_band` at `0xC0174EB6`. Every string it read came back with a stray `\x01` on the front — which
is `fv_cwl_band`'s value, 1, read as a character — and the pixel comparison that rendered that string missed
by a whole 6-pixel character cell, so a working feature produced two confident failures that both looked like
bugs in the feature.

Nothing had caught it in the gates that came before because the statics they read happen to be even-aligned.
`read_symbols` already returns the symbol **type**, so the fix is one condition.

**How to apply.** When a helper normalises an address, ask what it is normalising *for*, and apply it only to
the kind of symbol that needs it. And when a measurement comes back with an inexplicable extra byte on the
front, suspect the address before the data: `arm-none-eabi-nm -S -n` on the ELF settles it in one command, and
is the thing to reach for before rereading the code that wrote the bytes.

---

## Two reads of a free-running radio are two moments - but check which moment is actually wrong (2026-12-16)

A gate compared the ARM's record of what it had drawn against the pixels on the glass, and failed. The
explanation written at the time was that the CW decoder never stops - that with no signal it turns noise into
dits several times a second, each one reposting the strip, so the text moved between the two reads. `stop` /
`cont` over HMP was added to make them one moment, and the row passed.

**The explanation was wrong, and it was wrong in the direction that feels right.** A later probe measured the
decoder directly: it decodes a short burst of noise early in the run and then stops dead - the line was
byte-identical over three seconds with the squelch open *and* closed, and a poked line was still sitting there
four seconds later. There was no race. The failure had been an off-by-one in `arm_sym`, fixed in the same
sitting, and the *stale glass* that looked like a race was a real bug in the feature (see the entry below).

The `stop` / `cont` is still the right habit and has been kept: any "A must equal B" read of a free-running
radio should be taken in one frozen moment, because a race that usually passes is worse than one that usually
fails. But it fixed nothing here.

**How to apply.** A plausible mechanism that arrives at the same time as a fix is not evidence - the fix passing
does not confirm it. If the mechanism is going into the written record, measure it on its own: one probe that
watches the thing you claim is moving. Two of this session's three "harness bugs" were real, and the third was
a story about a race that was never happening.

---

## A post that asks for the state an element is already in draws nothing (2026-12-16)

`kw_elem_post(band, elem, state)` writes a state. The firmware's display task draws an element when that state
*changes*, and at no other time. So an element whose **text** changes while its **state** stays at 1 is never
redrawn: the post stores the same value and is silently discarded.

Measured, with the strip up and the decoded line changed underneath it: `cwl_posts` climbed 1 -> 44 at 10 Hz
while `cwl_draws` stayed at 1 and the glass still showed the first line it had ever drawn. On a radio this would
have read as a dead decoder - a line that appears, shows eleven characters, and never moves again - while the
`FK L` CAT query cheerfully reported the correct current text, because that reads the decision and not the
glass. The fix is to drive the transition the radio is known to draw on: force-off, commit, draw, commit. That
is the same 3 -> 1 round trip the APRS yield makes, which was already proven on the glass in the same run.

410 host checks missed it because the test's `kw_elem_post` stub drew on every post. That stub had *already*
been corrected once, five days earlier, to model "a post while the element is covered records the state but does
not draw" - a correction made after a mutant survived 404 checks. The same stub was still wrong in a second way
about the same question, and this time it hid a real bug instead of a mutant.

**How to apply.** A stub for a protocol you did not write is a model, and a model that has been wrong once about
a question is worth re-asking that question to the end. "Does a post always draw?" had two answers - covered,
and unchanged - and finding the first one is what made it feel settled. Enumerate the ways the answer can be no.

---

## A hash pinned in two documents is a hash that goes stale in one of them (2026-12-16)

`docs/STATE.md` named the staged image twice: once in the "Staged, waiting on the owner" table, and once in item
1 of the open list, each with its own sha256 prefix. Staging the card build corrected the table and left the open
list pointing at `3a308692…`, a file that had not been on the Desktop since that morning — and before that, at
`293bcd1b…`, which is why the item already carried a parenthesis explaining its own previous rename. Three
builds, three corrections, two places each.

The table is the right place for a hash: it is the thing that gets checked against the laptop. Everywhere else
should name the **file**, because the filename is what the owner reads off the Desktop and it survives a rebuild
of the same image. Item 1 now does, with the old hashes kept only as a note of what it used to say.

**How to apply.** A fact that must be corrected in two documents on every build will eventually be correct in
one. Give it one home — the one where it is verified — and let every other mention point at the name.

---

## The second instrument is worth more than the third inference (2026-12-16)

The hotspot's transmitter was declared dead this morning from the radio's own S meter — S 0 on 446.550 through a
12-second seed — with a broadcast-FM sweep as the control that proved the receiver was not simply deaf. Sound
reasoning, and it had two soft spots: both halves were measured *by the radio under test*, and the control
exercised a different front end (WFM broadcast, not UHF).

An RTL-SDR already on the hotspot settled it in two captures, same frequency, same gain, eight minutes apart:

| transmitting | 0.1 s blocks on 446.550 |
|---|---|
| the radio, 6 s key-up | floor −3.0 dB → **+36.7 dB for 6.9 s** → floor |
| the hotspot, two P25 calls the host accepted | floor −3.0, peak −3.0, **spread 0.0 dB over 18 s** |

The first capture is what makes the second one evidence: the same instrument, in the same place, saw a
transmitter. No chain of reasoning about the radio's receiver is needed any more, because the radio is not in the
measurement at all.

**How to apply.** When a conclusion rests on the device under test measuring itself, the cheapest strengthening is
a different device, pointed at the same thing, with a known-good case captured on it first. We had one in the
same box the whole time.

---

## A `catbridge` started over SSH outlives the SSH that started it (2026-12-16)

Killing the local `ssh` that launched `python thd74\catbridge.py COM13 5590` does not kill the Windows Python
child. It keeps COM13 open, and the next bridge dies with `could not open port 'COM13':
PermissionError(13, 'Access is denied.')` — which reads exactly like a radio that has gone away, right after a
flash, when a radio going away is entirely plausible.

`postflash.py` is immune by construction: its `bridge` stage kills every process whose command line matches
`*catbridge*` before starting its own, for a different reason (a stale bridge's handle is dead after the radio
re-enumerates). Anything run by hand after `postflash.py` exits inherits the orphan it left behind.

**And the query that finds it matches itself.** `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine
-like '*catbridge*' }` matches the `powershell.exe` running that very query, because the pattern is in its own
command line. Three "kill the stale bridge" rounds in a row each reported a different surviving PID and killed
nothing but their own shell; the port had been free since the first one. `postflash.py`'s `bridge` stage uses the
same pattern, so the PIDs in its `killed` list are not all bridges. Filter on `$_.Name -eq 'python.exe'` as well
when the answer matters.

**How to apply.** Kill the remote process by its command line, not by hanging up the transport. When a port is
suddenly denied rather than missing, look for the holder before suspecting the device. And a process query whose
pattern appears in the query is a mirror: check what it is matching before believing what it reports.

## A counter that is only written at key-up is not a live reading (2026-12-16)

`fv_stat.ch_recent` was built to be read: it is in the CAT word list, it has a name that says "the mode heard
recently", and `postflash.py`'s transmit stage guarded on it so that a key-up could never go out in the wrong
mode. On 2026-12-16 that guard refused all five modes with a message that contradicted itself — *"the radio did
not decode the seed (365 frames), so recency is still none"* — while the receive stage, minutes earlier, had the
same radio decoding 390 of 400 YSF frames off the air.

Polling the one word during a live call settled it: `vframes` climbed 4633 → 5228 and `last_mode` read `YSF`
throughout, and `ch_recent` stayed `none` for all 76 seconds. It was never expiring; it was never being set.
`fv_stat.ch_recent` is assigned in exactly one place, inside `fv__tx_choice` (dsp/hook/fv_hook.c:637), and that
function is called from one place, `tx ? fv__tx_choice(&fv_kcfg) : 0` — **at key-up only**. Before the first
key-up of a session the field reads `none` by construction, so a guard that requires it to be set before keying
can never fire, and the test it protects can never run.

The live recency is not in `fv_stat` at all. `fv__recent_idle()` computes it on every idle call and hands it to
`fv__publish`, which puts it in the published block as `v[2]` for the ARM's PTT gate to read. The emulator can
read that (`Radio.pub()`); nothing over CAT can.

**How to apply.** Before guarding on a counter, find its assignment and the call site of the function that
assigns it — a name in the word list says what a field means, not when it is written. Prefer a field whose
writer runs in the context you are sampling: here `last_mode` plus a frame delta from the seed answers the same
question and tracked the armed mode exactly in both air runs. `ch_recent` is still worth reading, one line
later: after the key-up it is the proof of which mode `fvp_choose` actually picked. And when a refusal's own
message contains the evidence against it ("did not decode" next to "365 frames"), read the condition, not the
sentence.

## The transmitter does not return to idle after a CAT key-up, and the receiver is gated on idle (2026-12-16)

Found while running the first per-mode transmit battery that the repaired hotspot made possible. The first
key-up worked: the radio transmitted YSF and the hotspot logged `YSF, received RF header from N0CALL to
DG-ID 0`. Every seed after it decoded **0 frames in every mode**, while the receive battery minutes earlier
had decoded 390/400 YSF, 396/400 P25, 380/400 M17, 303 DMR off the air.

`fv_stat.tx_state` read **3 = FV_TX_VOICE** and stayed there — through `FK R` (release), `FK Z` (disarm and
release), and a complete fresh arm/key/release cycle, and still 40 minutes later. `in24_lost` was static (so
the input ring was not overflowing) and `blocks_a` climbed steadily (so the DSP was running). Unlike
`ch_recent`, this field is live: `fv_stat.tx_state` is published by `fv__tx_idle()`, which the idle work calls
on every hook call.

The consequence is in one line, `dsp/hook/fv_hook.c:535`:

```c
if (set_rx && E.tx_state == FV_TX_IDLE) fv_rx_f32(&E, buf, 32768.f, 0, 24);
```

**The receivers are fed only while the transmitter is idle.** A transmit state machine stuck anywhere but
IDLE makes the radio permanently deaf, and nothing in the receive counters says why — `vframes` simply stops
moving, exactly as it would for a radio tuned to the wrong frequency or a hotspot that is not transmitting.
Both of those were suspected first.

Where it is stuck: `fv__tx_next` leaves `FV_TX_VOICE` only on `if (drained && ready == 0)`, and
`drained = e->tx_stop && FV_RN(&e->mic) == 0 && e->tx_enc % fv__tx_group(e) == 0` (src/fv_engine.h:596).
`tx_stop` is set only by `fv_tx_stop(&E)`, called only under `if (TX.req_stop && TX.started)`
(dsp/hook/fv_hook.c:828). So a release that never reaches the DSP as a stop request leaves `tx_stop` 0 and
`drained` false for ever. `gate_frank` stayed at 2 across the later key-ups, so those key-ups never reached
the Frank gate either — consistent with the engine still believing it is mid-transmission.

**How to apply.** When receive counters go to zero across *every* mode at once, read `tx_state` before
suspecting the band, the frequency or the other end: one stuck transmit state explains all five modes at
once, and a per-mode explanation cannot. A state machine whose only exit depends on a flag set by another
context needs a timeout on that exit, not just on the key. And a receive path gated on `tx_state ==
FV_TX_IDLE` makes every transmit-side hang present as a receive fault.

## A test that passes because the thing under test never happened

`tests/emu/b_txstuck.py` was written on 2026-12-16 to reproduce the stuck transmitter above: arm over CAT,
key, hold with the dead-man, release with `FK R`, then play a call and see whether the radio still hears. Run
in YSF it passed every row — released to IDLE in 0.2 s, heard 280 frames afterwards — and that was written
down as "the bench does NOT reproduce it", which pointed the next day's work at the radio rather than at the
code.

It was a false pass. The same run's own output said so, two lines up: `tx_state` had returned to IDLE at
+5.6 s **while still keyed**. YSF's transmission had ended on its own before the release arrived, so there
was no live transmission for the release to fail to end. The test exercised a release against an already-idle
transmitter and reported that releases work.

Run in P25 — which does not self-terminate, because `fv__tx_group` makes it pad to a whole LDU pair — the
same script fails both rows: `tx_state 3 (VOICE)` for the full 40 s watch, and 0 frames decoded from a 45 s
call afterwards.

That one line — `check(tx_state != 0)` immediately before `FK R` — then caught a second, separate version of
the same mistake on the very next run, this time on the fixed build. `tx_state` reached IDLE at +5.7 s of a
12 s key-down, and the reason is the radio's own hard ceiling on one key-up, `FV_PTT_CEIL` = 10 seconds
(`arm/patch/fv_cat.c`); `FK K` pushes out the two-second dead-man but deliberately **not** the ceiling. The
emulator's 5 ms badge tick runs faster than real time, so ten radio-seconds arrived 5.7 s into the wall clock
and the transmitter released itself. Everything after that in the test — the `FK R`, the state check, the
"and it still hears" — was measured against a radio that had already gone back to receive on its own.

The fix was to key for 4 s rather than 12, inside the ceiling. Worth noting what this does *not* mean: the
ceiling release goes through the identical path (`ptt_release` → Kenwood's `RX` → 0x22 → the hold → 0x01 [01]
→ `fvt_rx_back`), so the scenario really was exercised and the fix really was proven. But a test must not
depend on a watchdog firing to do the thing it is testing, because the watchdog can stop firing — or start
firing earlier — without anybody touching the feature.

**How to apply.** A test for "X recovers from Y" must assert that Y was still in progress when the recovery
was asked for, not only that X ended up in the right state. More generally, when a reproduction attempt
passes, read the instrumentation for evidence that the scenario was actually set up — a pass is only as good
as the precondition, and "it released cleanly" and "there was nothing to release" produce identical final
states. And when a test holds a resource for a fixed wall-clock time, check it against every timeout the
firmware runs on its own clock: an emulator whose timers do not run at 1:1 turns "hold it for 12 seconds" into
"hold it until the radio's own safety ceiling takes it away from you".

## The host and the radio run the engine in different configurations, and only one of them was tested

`tests/txframes_test.c` section 6 measures the release tail of all five modes and has passed since
2026-12-12. It sets `h.work_inline = 1` and passes `NULL` for the microphone. The radio sets the opposite:
`E.work_inline = 0; E.work_dec_max = 2; E.spk_ext = 1; E.mic_ext = 1; E.tx_ahead = FV_TX_AHEAD`
(`dsp/hook/fv_hook.c`). Those are not cosmetic. With `work_inline` the sample code generates modulation on
demand and the state machine cannot stall; without it, the *only* thing that steps the state machine is
`fv__mod_fill`, and it steps it only while `FV_RN(&e->mod24) < ahead`. A modulation ring that nothing drains
therefore stops the transmitter wherever it stood.

So the release path had 410 host checks behind it and none of them ran the arrangement the radio uses.
`tests/txrel_test.c` now does: the radio's flags, speech through `fv_mic_write8k` in 20 ms frames, `fv_work`
and `fv_tx_f32` per 24-sample converter block, the PTT dropped mid-speech, and — second section — the
converter taken away 0.5 s later, as `fv_t2_01` does when it clears `TX.override`. It runs in milliseconds
where the emulator takes ten minutes a mode.

**How to apply.** When a host test and the hardware disagree, diff the *configuration*, not just the code:
list every field the hook sets on the engine that the test leaves at its default, and set them. A flag like
`work_inline` that changes which context advances a state machine is not a performance switch, it is a
different program.

## A state machine stepped only by "is there room in the output buffer?" stops when the output is taken away

The 2026-12-16 deafness, once the counters were read, was not a protocol bug, a timing bug or a vocoder bug.
It was this, in `src/fv_engine.h`:

```c
FV_OUTLINE void fv__mod_fill(struct fv_engine *e)
{
    if (e->work_inline) return;
    int ahead = e->tx_ahead > 0 ? e->tx_ahead : 6000;
    while (e->tx_state != FV_TX_IDLE && FV_RN(&e->mod24) < ahead && fv__tx_next(e)) {}
}
```

In task mode `fv__tx_next` — the only thing that advances `tx_state` — is called from here and nowhere else,
and the loop runs only while the modulation ring has room. That is correct as flow control and fatal as a
state machine: the moment something stops draining the ring, the transmitter freezes wherever it stands and
stays there for ever. On the radio the thing that stopped draining it was the ARM taking the converter back
0.5 s after the PTT release (`fv_t2_01` → `fvt_rx_back` → `TX.override = 0`, after which `fv_tx_f32` is never
called again). P25 got there because its tail is longer than that 0.5 s; every other mode had already
finished and so never showed it.

The fix is `fv_tx_abort()`: when the output has been taken away, let go of the transmission instead of
holding it. The samples still queued cannot reach the air by definition, so there is nothing to protect.

**How to apply.** Any loop of the form `while (more_work && output_has_room) step()` has two exits and only
one of them is a completion. Ask what happens when the output stops being consumed — if the answer is "the
state machine stops advancing", it needs either a second caller that advances it regardless of the buffer, or
an explicit teardown on the path that removes the consumer. And when a transmit path and a receive path share
one state variable, as here (`if (set_rx && E.tx_state == FV_TX_IDLE)`), that teardown is not a tidiness
matter: it is the difference between one bad transmission and a radio that has to be power-cycled.

## A test that reads pixels is not a test that reads the screen (2026-12-16)

Frank's CW line was drawn, recorded and reported for a week, and the owner could not see it. `FK L` returned
`shown 'N0CALL E E E'` for 65 consecutive reads over 40 s. `cwl_draws` climbed. The emulator gate passed, twice,
on the real flashed image. The strip was blank.

The ink was `#define FV_CWL_INK 0xFFFF` — white, chosen because the frequency digits are white. **Menu 906
Background Color** is Black or White, the owner's radio was set to White, and white glyphs on a white field are
drawn exactly as instructed and invisible. He found it; I had spent the afternoon on three wrong theories
(argument order, a busy squelch repainting the row, another owner stealing the rectangle) and reproduced none
of them.

What let it survive every gate is the shape of the checks, not their number. `b_cwline.py` and `b_cwstay.py`
both measured the strip like this:

```python
bg = px[0][0]                                    # the corner is the background
return sum(1 for row in px for v in row if v != bg)
```

"Pixels differing from their background" is true of white-on-white — all 840 of the rectangle read `0xFFFF`,
the corner included, so the count was *zero* and would have failed — except that no gate ever changed the
setting. Every one of them ran on the default black screen. The emulator was never wrong; it was never asked.

Three things came out of it, and the third is the general one:

* **Read the panel, not the framebuffer, when the question is "can a human see this".** QEMU's `shot` is a
  screendump of what the LCD controller is scanning. `fb_rect` is a `pmemsave` of an address we believe is the
  framebuffer. They agreed here, but only one of them is the claim being made. `b_cwstay.py` C8 uses the shot.
* **Take the background from the rectangle's modal colour, never its corner.** A corner that lands on a glyph
  inverts the answer: a run on 2026-12-16 reported a white background on a black screen and called the fix
  broken when it was not.
* **A display setting is an axis of the test matrix.** Anything the firmware lets the operator change about how
  the screen is drawn — background, brightness, single-band display, the layout variant — is a state your
  drawing code runs in. Colour constants are the obvious casualty, and there were two: the CW ink, and the
  `0x0000` `fv_badge_draw` used for the hollow of an outlined badge, which punched a black hole through the
  pill on a white screen. Both now read the background the firmware's own erase left in the rectangle, which
  is the only value that is right on every setting.

**How to apply.** When code writes pixels, the assertion that matters is about contrast, not about memory. Ask
what the operator can change underneath the drawing, set it in the gate, and measure the result the way an eye
would. And when a readback agrees with the code's own record of what it drew — `fv_cwl_drawn` is written by the
same function that does the drawing — that agreement is worth nothing at all: it is one variable confirming
itself. The same file now samples two pixels it actually inked and reads them back out of the framebuffer, so a
rectangle lost to another owner is noticed instead of assumed away.

---

## `make build/emu/flash.*` has no running-test guard, and `mkupdaters.sh` does

**2026-12-17.** `tools/mkupdaters.sh` refuses to run while an emulator test is alive, which is the rule that
keeps a test from reading an image that changes under it. `make build/emu/flash.b.bin` has no such check. On
2026-12-17 a rebuild was started while `b_dest.py` was running; nothing broke, but only by luck — that run
happened to be using `flash.bcat.bin`, which the rebuild did not touch. Had it been on `flash.b.bin` the
emulator would have been reading a file being rewritten underneath it, and the failure would have looked like
a patch bug rather than a build race.

**How to apply.** Before any `make` that writes into `build/emu/`, check `ps -eo args | grep qemu-system-arm`
the same way `mkupdaters.sh` does. The guard belongs in the Makefile, but until it is there the check is
manual, and "nothing broke" is not evidence that the habit is safe.

---

## A gate that picks a destination but has never heard a call proves less than it looks

**2026-12-17.** `b_dest.py` checked, for every mode, that picking a row wrote the right talkgroup into the
settings and the right route string into the record. Both were right. On the air NXDN still transmitted to
65000 instead of the 10200 that had just been chosen, because `fv_tx_plan` prefers the destination of a call
it has **heard** over the configured one, and the radio had heard NXDN earlier in the session.

The gate could not have caught it. It picks a destination on a radio that has been listening to silence, so
`h->valid` is false for every mode and the heard-call branch is never taken. The settings and the route
string — the two things it measures — are not where the fault is. The fault is in a third place that only
exists once the radio has heard something.

**How to apply.** When a feature chooses a value, find every other source that can supply the same value and
ask which wins. Write the gate so the *competing* source is present, not absent: a destination test should
seed a heard call first, a priority test should have something to be prioritised over. A test that exercises
the easy path of a precedence rule has not tested the rule at all — it has tested the one branch that was
never in doubt. The same reasoning applies to DMR, P25 and M17 here, which passed this run only because
nothing had been heard in those modes yet.

---

## A getter that returns a row, read by a caller that wanted a mode

**2026-12-17.** The owner, on a flashed radio: *"I tried hitting mode and couldnt change the mode ... i tried
mode again it got stuck on DMR mode"*. `fv_mode_step` read the current Frank mode with `fv_pick_get(0)` and
then stepped to `m + 1`. But `fv_pick_get` does not return a mode — it returns the **row** the destination
list should open on, which for DMR is row 11. The range check `m > FVP_M17` called 11 unreadable, treated it
as Auto, and applied Auto + 1 = DMR. Every press. The key could reach exactly one of the five modes.

Nothing about the call site looked wrong, because for most of the feature's life it was not: `fv__dest_row`
returns the mode unchanged when no destination row of that mode exists, so while the table was empty
`fv_pick_get` *was* a mode getter. Adding 21 destination rows silently changed its return type in meaning
while leaving it `int`, and the one caller that wanted the old meaning kept compiling.

**How to apply.** When a function's return value changes meaning — not its type, its **meaning** — the
compiler is no help and the name usually isn't either. Split it: `fv_route_mode` returns the mode,
`fv_pick_get` returns the row, and neither can be mistaken for the other at a call site. Be most suspicious
of a getter whose two meanings agree in the empty or default case, because that is exactly the case the tests
run in.

---

## A gate that is not in the gate list is a gate that passed once

**2026-12-17.** `tests/emu/b_mode.py` walks band A's whole MODE cycle and asserts the mode after every press.
It would have failed on press 3 of its first lap — `want DV 2`, got DMR — the moment the destination rows
landed. It did not fail, because it was never added to `b_gates.py`, and so had not run since the day it was
written. The fault was found instead by the owner, with the radio in his hand, on the air.

The same build had 416 host tests and thirteen emulator gates green. None of that mattered: the one gate that
covered the broken thing was sitting in the directory, correct and unexecuted.

**How to apply.** Writing the gate is half the work; the other half is the line in `b_gates.py`. When a new
`tests/emu/b_*.py` is committed, the same commit adds its row — and if it is too slow for every run, it goes
in `LONG`, not nowhere. Before trusting a green sweep, check that the sweep actually contains a row for the
feature in question; `ls tests/emu/` against the row table costs one command and would have caught this.

---

## A number you read on the radio may be a number the radio HEARD

**2026-12-17.** "NXDN transmitted to 65000 after 10200 was picked" was the whole case for a precedence bug, and
it drove a firmware change, a flash and most of a session. It came from `destrun.py` printing `tx_dst` from the
snapshot it took **before** keying — and `tx_dst` is written by the transmit path, at key-up, so that snapshot
described the *previous* transmission, not the one being labelled.

Then `FK Q` walked the contact log and found an NXDN station, 12177, calling **65000** on this very link, over
and over, all afternoon. 65000 is simply what is on the air here. The number that looked like proof of a
transmit fault was equally consistent with the radio having heard it, and nothing in the report distinguished
the two.

The code fault was real — `fvp_choose` did let a heard call beat a Frank route on the VFO, the source says so
and three checks in `pick_test.c` pin it. But it was never observed happening, and it was written up as though
it had been.

**How to apply.** Before citing a number off a radio as evidence of what it TRANSMITTED, establish that the
field is written by the transmit path and that the read happened after the key-up, not before. A receiver's
state and a transmitter's state use the same words and often the same storage. When a measurement and a
hypothesis agree, ask what else would produce that measurement — here, "somebody else is using that talkgroup"
took one command to check and was never checked.

---

## The hotspot identifies every minute, and it is deaf while it does

**2026-12-17.** A five-mode battery came back with YSF and M17 — the controls — producing no sync at all while
DMR and P25 did, which is the reverse of what the same radio had done twenty minutes earlier. Nothing about the
radio had changed. `[CW Id] Time=1` in `/etc/mmdvmhost`: the hotspot was transmitting its own callsign in Morse
once a minute, and a six-second key-up has a real chance of landing inside one. While it transmits it cannot
receive, and the only trace is a `sending CW ID` line among thousands of RSSI lines.

A second cause sat beside it: `Modem RX Serial buffer overflow, clearing the buffer` had fired ten times that
day, and MMDVMHost had restarted at 17:08, after which the first transmission through it also failed before
everything settled.

**How to apply.** Before reading anything into a mode that "does not work", establish that the hotspot was
listening. Grep the log for `sending CW ID`, `Serial buffer overflow` and `Opening the MMDVM` across the test
window, and raise `[CW Id] Time` for a measurement session. Re-run a failing mode three times before believing
it: YSF went from zero syncs to three clean round trips with no change but time.

---

## A key injected over USB can move the radio off frequency, and nothing says so

**2026-12-17.** Half an hour of transmissions reached nobody. The gate was open, `gate_why` was 0, the voice
counters advanced, and the hotspot heard only its own noise floor at −120 dBm. `FQ 0` answered
`0446575000`: band A was 25 kHz above the hotspot, moved there by one of the `FK Y` presses sent while probing
why the MODE key would not step.

The radio was transmitting perfectly the whole time, into the wrong channel. Every measurement taken in that
window is worthless, and none of them looked wrong — a failed transmission and a transmission nobody can hear
produce the same empty log.

**How to apply.** Read `FQ 0` at the start of a session and again whenever a result changes for no reason, and
always after injecting keys. Treat "the hotspot heard nothing" as a question about the channel before it is a
question about the mode. Injected keys reach the same handlers a finger does, including the ones that tune.

## Reading the radio's memory can reset the radio (2026-12-17)

Measuring the DSP's stack depth meant reading 37 KB of DDR before the first received call. `Radio.xp` prints a
few hundred bytes a time, so that is about a hundred and fifty monitor round trips, each one stopping the
machine for a moment. Twice in a row the run then died partway into DMR receive with

```
qemu-system-arm: thd74: firmware requested a software reset (PLLC0 RSCTRL.SWRST=0)
```

and the same test without the scan passed on the same flash. The reset came roughly fifty seconds *after* the
reads, which is what made it look like an image fault rather than an instrumentation one; the thing that
settled it was running the unmodified gate against the identical flash and watching DMR receive pass.

`pmemsave` writes any region to a file from **one** command. `Radio.fb_rect` had been using it for the
framebuffer all along, and the stack reader now uses `Radio.mem` for the same reason: the radio never notices.

**How to apply.** `xp` for a word or two, `mem`/`pmemsave` for a region. If a long-running emulator test starts
failing somewhere unrelated to what you changed, re-run it with your instrumentation removed before believing
the failure is in the firmware - the measurement is part of the experiment, and on this machine a read is not
free.

## `build/hook/fv_hook.map` describes the last thing compiled, not the flash you are running (2026-12-17)

The DSP stacks are `.usect` allocations in `.fvstack`, which the linker packs after `.text` and `.far`. So every
byte `.text` gains moves all three stacks up. On 2026-12-17 the map on disk was 944 bytes (0x3B0) ahead of
`build/emu/flash.cwrx.bin`, because the map had been rewritten by a later build attempt that never shipped -
and every stack address read out of it pointed 944 bytes below the real thing.

Nothing crashes when that happens. The reader simply returns somebody else's memory and reports a number.

Two defences, both now in `tests/emu/bemu.py`:

1. **Anchor on something the image itself contains.** `fv_idle` paints `FV_PAINT` over the unused part of both
   stacks, which leaves a signature nothing else in the region produces - a painted run of exactly the painted
   word count, a gap of exactly the unpainted remainder where `fv_idle`'s own frame stood, then more paint.
   `Radio.dsp_stack_base` searches for that and derives the addresses from it; the map is only used to centre
   the search window.
2. **Parse the geometry from source.** `Radio.dsp_stack_sizes` reads `FV_*_SIZE` out of `dsp/hook/fv_entry.asm`
   and the paint count out of `dsp/hook/fv_hook.c`, so re-sizing a stack - the whole point of measuring it -
   cannot leave the test reporting the old layout.

Note which addresses this does *not* apply to. `.fvstat` and `.fvpub` are in `MEMORY` ranges of their own at
fixed origins (`dsp/hook/lnk_hook.cmd`) precisely so the ARM's `FK` command can find `fv_stat` without a map;
`docs/TELEMETRY.md` records that it used to live in `.fardata` and moved with every build. Anything in FVDDR
proper has no such guarantee.

**How to apply.** Before trusting any DSP address from the map, check the timestamps of the map and the flash
under test. If they disagree, either rebuild so they match or find an anchor in the image. A fixed origin in
the linker command file is the only address you can read off the map and still believe a week later.

## The same wrong-ID fault happened twice, because nothing checks the IDs against the registry (2026-12-17)

`docs/LICENSE_DECISIONS.md`, `docs/YSF_ROUTING.md` and `docs/YSF_BRANDMEISTER.md` all cite "the NXDN NNNN
incident" - transmitting under an ID issued to somebody else - as a known class of error to avoid. On
2026-12-17 the radio's live settings store was read over CAT and its NXDN unit ID was **XXXXX**, which
`/usr/local/etc/NXDN.csv` gives as **N0OTHR**. A different number, another stranger's licence, the same fault.

Three things made it possible, and all three are general:

1. **A 16-bit field cannot hold a 23-bit ID, so *something* has to be invented.** NXDN's unit ID is 16 bits and
   the owner's RadioID number is 3112345. Every path that needs an NXDN ID therefore needs a *separate*
   registered number, and in its absence somebody types one. `docs/RADIO.md` had even recorded that an NXDN ID
   "has not been requested" - it had been, and it was 1234, sitting in the hotspot's own lookup file all along.
2. **XXXXX is in no source file.** Grepping the repository for it returns nothing. It reached the radio by hand,
   through the settings store, which no test reads and no build checks. A value that only exists in a device's
   RAM is a value nobody reviews.
3. **Nothing validates an ID against the registry, and the registry was already on the premises.** The hotspot
   carries `/usr/local/etc/NXDN.csv` (1 MB, refreshed daily) and `grep -E '^XXXXX,' ` answers the question in
   one command. The check that would have caught this twice costs a grep.

**How to apply.** `tools/idcheck.py PORT --call N0CALL` now does exactly this: it reads the live base and
extended blocks off the radio over `FK G`, pulls every ID out of them, and looks each up in the registries on
the hotspot in one round trip - DMR and P25 in `DMRIds.dat`, NXDN in `NXDN.csv`. It prints whose each number is
and exits non-zero if any belongs to somebody else or to nobody, so it can gate a configuration change. It was
tested against both historical faults and names them correctly: XXXXX as N0OTHR, and NNNN as unissued with a note
that it is the DMR ID truncated. Run it after any settings change and before any first key-up in a new mode.

Treat every ID field as a licence claim, not a configuration value, and check it the way you
would check a call sign: read the live value off the device, look it up, and confirm it names the owner. Do that
for each mode separately - DMR, P25, NXDN and the YSF/BrandMeister gateway IDs are four different numbers in
three different ranges, and only DMR and P25 share one. When a field's width forces a value to be invented,
that is the moment to go and find the real one, not a licence to pick something plausible. And when a document
says a registration "has not been requested", verify that before building on it: this one had been.

## `FK P` writes the byte and sends no reply, and raising on that broke a checksummed block (2026-12-17)

The settings store's compare-and-swap, `FK P<ooooo><cc><nn>`, changes the byte and then answers nothing. Three
measurements settle what it is not:

* **Not a timeout.** No reply at a one-second read timeout, none at six. `arm/patch/fv_cat.c` builds an eleven
  character answer and calls `kw_cat_reply` on the line after `kw_set_write`, so the reply is composed and then
  lost - most likely `kw_set_write` leaves the CAT path busy and the answer is dropped.
* **Not the transport.** An `FK G` at the very next address answers in 0.26 s on the same warm `pipe:` handle,
  and CAT round trips measured 0.31 s throughout.
* **Not a failed write.** The byte reads back changed every time.

What made this expensive was the tool, not the firmware. `fvmenu.py`'s `write` raised a `RuntimeError` on the
missing reply - reporting a *successful* write as a failure - and `cmd_set` then abandoned the rest of a
multi-byte change. Correcting an ID in the extended block takes three bytes: two for the value and one for the
checksum. Stopping after the first leaves the block **invalid**, and the radio ignores a block whose bytes do
not sum to zero. The first attempt did exactly that, and the only reason it was harmless is that the writes
were being verified by reading the whole block back anyway.

`write` now reads the byte back when no reply comes and returns `'R'`, raising only if the byte really did not
change. The compare-and-swap is what makes that safe against `Radio.ask`'s own retry as well: a second `FK P`
carrying the original `cc` finds the byte already changed and returns `'C'` without touching it. Designing the
command as a CAS rather than a plain poke is what kept a no-reply bug from becoming a corruption bug.

**How to apply.** For any write whose acknowledgement can be lost, make the write idempotent or conditional, and
make the client verify rather than assume. And when a write is one of several that must all land - anything
behind a checksum, a CRC or a magic - treat a mid-sequence abort as the dangerous outcome, not the safe one: the
instinct to stop on the first error is wrong when stopping is what leaves the structure inconsistent.

## A log named by a date you computed is a log you may not be reading (2026-12-17)

`destrun.py` resolved the hotspot's log as `/var/log/pi-star/MMDVM-$(date +%Y-%m-%d).log`, evaluated over ssh
on the Pi. MMDVMHost names that file by **UTC** date; the Pi runs **CST**. So from 18:00 local onwards the
computed name is yesterday's file — which still exists, is never appended to again, and reads as perfect
silence.

That failure mode is the dangerous kind: **an empty log is indistinguishable from a radio that transmitted
nothing.** Three NXDN key-ups were reported on the terminal as "the hotspot logged NOTHING" and written to
three JSON files that way, while the live log held
`NXDN, received RF late entry from N0CALL to TG 10200` — the first NXDN call this project has ever had
declared. I had already started reasoning about why the radio had gone deaf.

`nightrun.py` hit this exact thing on 2026-12-14 and fixed it with
`$(ls -t /var/log/pi-star/MMDVM-*.log 2>/dev/null | head -1)`, and left a comment saying why. `destrun.py`
was written separately and never got it. **A lesson fixed in one tool is not fixed in the project.** When a
gotcha is found, grep for every other place that could hit it — `grep -rn 'date +%Y-%m-%d' tools/` would have
taken five seconds and found this the same day.

Rules now:

- Never name a remote log by a date computed anywhere. Resolve it by mtime, newest first.
- Carry the resolved filename into the record alongside the byte offset, so a UTC rollover mid-run is visible
  rather than silent.
- Treat "the hotspot logged nothing" as a **tooling** result until the live file has been read by hand.

## A key the vendor never ships is still a key the binary parses (2026-12-17)

`[NXDN] Id` does not appear in any shipped MMDVM.ini, in any release note, or in any issue or forum thread
anywhere on the public internet — four researchers looked. It exists only in `Conf.cpp`. It is nevertheless
parsed, it defaults to `0`, and with `SelfOnly=1` that default rejects every NXDN call ever received, with no
log line at any level (`docs/HEADERS.md` 5.6).

Two habits come out of this:

- **The absence of a setting from the documentation says nothing about whether the program reads it.** When a
  mode behaves as though it is filtering on an identifier, go and read what the binary parses, not what the
  sample config offers.
- **A startup banner that prints a value is a free assertion, and worth more than the config file.**
  `NXDN RF Parameters / Id: 0` was sitting in the log the whole time, and would have ended this in one grep.
  Before theorising about what a daemon is doing with a value, check what it says it loaded.

## A per-frame RSSI is not a measurement of the transmitter (2026-12-17)

Across five failing NXDN key-ups the hotspot logged two or three frames at **−47 dBm**, a gap of a second or
more, then frames at **−112 to −126 dBm**. I read that as the radio's carrier collapsing 70 dB mid-transmission
and reported it that way, twice, as the leading open fault.

It is not what happened. An I/Q capture of an 8.8 s key-up taken with the hotspot's own RTL-SDR
(`tools/iqcap.py`) shows **one unbroken carrier of 7.34 s**, varying **6.3 dB** end to end, with outer
deviation ±1155 Hz against the 1050 configured and the radio's own `mod_starve` at **0**. The transmitter never
faltered.

`LogDebug("NXDN, raw RSSI: …")` fires for every frame the modem *hands up*, and it sits above every decode and
every gate. When the modem loses lock on a strong signal and then re-syncs on noise, it keeps handing up frames
and keeps printing an RSSI — a noise-floor one. **That reads exactly like a transmitter that died, and it is
the opposite: a receiver that let go of a signal which was still there.**

Rules:

- A per-frame RSSI line means "the modem delivered a frame". Its **value** is meaningful only for a frame that
  decoded.
- Do not infer transmitter behaviour from a receiver's log when an instrument that watches the transmitter is
  available. The SDR was on the hotspot the whole time and settled it in one capture.
- The radio publishes `mod_starve` precisely so this question can be answered from the transmit side. It read
  0. I should have weighed that against the log instead of looking past it.

## The narrowest mode is the one that finds your frequency error (2026-12-17)

NXDN declared 1 key-up in 6, with framing audited against TS 1-B, host configuration proven correct and
`SelfOnly` eliminated by experiment. The cause was `RXOffset`, a hotspot setting that had been **measured as
wrong on 2026-12-14 and deliberately left there**.

NXDN's outer deviation is ±1.05 kHz, several times narrower than YSF or M17. This radio sits about 3 ppm low,
which at 446.55 MHz is **1.3 kHz — larger than NXDN's entire deviation**. `RXOffset=-700` left a residual that
YSF and M17 shrugged off and NXDN could not survive. Six key-ups at each of three offsets: −700 gave 1/6
declared, −875 gave 5/6, −1050 gave **6/6 declared, 4/6 on the header, the terminator every time, and
`transmission lost` gone entirely**.

What this costs in method:

- **A setting known to be off its measured optimum is a suspect in every unexplained failure, in every mode,
  until it is put right or ruled out per mode.** It had been written down as a deliberate compromise, and that
  is exactly why it stopped being re-examined.
- **Rank suspects by each mode's own margin, not by how interesting they are.** The narrow modes should have
  been tested against the known frequency error before the framing was audited against the specification.
- **A symptom shared between modes probably has one cause.** `transmission lost` appears on both NXDN and P25,
  and both are narrow. Having found it was frequency on one, re-run the other before touching its code.
- The hotspot offset is a **workaround**: −1050 commanded is ≈−3.03 ppm, outside the radio's own ±2.5 ppm
  specification, and a shared offset taxes every other radio on the channel. The repair belongs in the radio's
  reference, not the hotspot's config.

## A retest that disproves your hypothesis can still be the most valuable run (2026-12-17)

I predicted that `RXOffset=-1050` would fix P25's `transmission lost`, on the grounds that NXDN's identical
symptom had turned out to be frequency and P25 is also narrow. Six key-ups say **no**: `transmission lost`
still fires 6/6 and `end of transmission` 0/6. The prediction was wrong.

The run was still worth more than most that confirm something, because it **separated two faults that had been
reported as one**. At −700, P25 decoded for 1.1 s at BER 4.2 % and the log read "RSSI collapsed from −47 to
−122 dBm". At −1050 it reads `received RF header` 5/6, BER 1.4–1.8 %, and the voice transmission decodes for
the **full 5.9–6.7 s of the key-up**. The collapse half was the same modem-lock-loss as NXDN, and it is gone.
What is left is only the terminator — and that was already measured, in chapter 42, at **+512 ms against a
500 ms carrier hold**, P25 being the one mode that pads up to a whole LDU pair.

So row 2 of the on-air report had been two problems wearing one log line: a receiver that let go early, and a
release frame twelve milliseconds too late. No amount of staring at the tail timing would have found the first,
and no frequency change will fix the second.

**How to apply:** when one symptom has two plausible causes with very different fixes, find a cheap change that
moves only one of them and run it even if you expect it to settle the whole thing. A partial result that splits
a symptom is worth more than a confirmation that merges two. And write the prediction down first — this one was
wrong, and knowing that is what makes the remaining 12 ms credible as the whole of what is left.

## Three faults, in three modes, debugged separately for a day, were one number (2026-12-17)

**What happened.** NXDN declared one key-up in six. P25 held for a second and then read `transmission lost`.
DMR transmitted and was not demodulated at all. Three modes, three open rows in `docs/ONAIR_20261217b.md`,
and three separate investigations: NXDN got a spec audit of every signalling field against TS 1-A and TS 1-B,
P25 got two tail-timing fixes written and reverted, DMR got five sessions of polarity work with a bench
reproduction and a prior-art survey. All of that was real engineering and some of it shipped. **None of it was
the fault.** The fault was that the hotspot's `RXOffset` was 700 Hz while the radio transmits about 1,355 Hz
low, and raising it to 1,050 took NXDN to 6/6, gave P25 the whole key-up instead of a second of it, and took
DMR from 13.2 % BER to **0.1 %** — the best figure of any mode, from the mode that had been the worst.

**Why three different symptoms.** Each mode fails in the way its own demodulator fails. NXDN's outer deviation
is ±1.05 kHz, so a 1.3 kHz error is larger than the whole signal and the modem never acquires. P25's error
correction holds a carrier that is marginal until the quietest part of the transmission, which is the end.
DMR's eye closes completely. Reading the symptoms as three descriptions of three faults is the natural thing
to do and it was wrong.

**The costly part is not that the offset was unknown — it was recorded.** `RXOffset` and the radio's measured
−3.03 ppm had been in the session memory for this project since 2026-12-14, and
`docs/ONAIR_20261214.md` §9.2 already said DMR was the least frequency-tolerant mode by a wide margin. The
answer was written down in this repository before the questions were asked.

**The lesson for the next fault.** When several independent subsystems fail at once, the shared resource is the
first suspect, not the last — and before reasoning about any of them, read what is already recorded. A fact in
a state document is not a citation to add to a conclusion you reached on your own; it is the place to start.
`CLAUDE.md` says to read `docs/STATE.md` before re-deriving anything, and that rule exists because a session
was once spent rediscovering what this repo already knew. It was broken again here.

**What survives.** The polarity work (R1/R2/R4) is still what makes *our* receiver hear DMR off the air, 399/399
frames, and the `[NXDN] Id` finding was a genuine second fault in the same mode — MMDVMHost compares a Null Unit
ID against every call and rejects them silently. Two real faults and one shared cause, in the order they were
found rather than the order that would have been cheapest.

## A gate that can only be run once has already stopped being a gate (2026-12-18)

Gating the NXDN-preamble build, `tests/emu/b_gates.py --only TX-IDLE,AUD` came back `1 FAILED: AUD`. The
failure had nothing to do with the image:

    bemu: TH-D74/docs/journey/img/audio_dmr_tx.png exists; not overwriting (pick another name)

`Radio.transmit()` takes a `<tag>_tx` screenshot on every call — **unconditionally**, not under the gate's own
`--shots` flag — and `bemu.shot` refuses to overwrite, which is the right refusal: a published chapter's images
must not be silently replaced by a regression run. `BEMU_SHOT_SUFFIX` exists precisely to let a gate run to a
verdict under throwaway names, and `b_sdlog.py` sets it from its `--suffix`. **`b_audio.py` never did.** So from
the moment its first run committed those images, the row could only ever die half way through its first mode.

Two things worth taking from it. First, the obvious one: the harness defect **presented as a build failure**,
which is the worst way for one to present — fifteen minutes went into asking what the preamble had broken before
anything was asked of the file name. `bemu.py:243` already records that `b_badge.py` and `b_skeleton.py` both did
this on 2026-12-16, so this is the third instance of one pattern, and the second time it cost a gating run.

Second, and the reason it is written here rather than fixed quietly: **the row had not actually been protecting
anything since the day its screenshots were committed.** A test that cannot be re-run is not a weak test, it is
an absent one, and it was still being listed in `--list` and still being counted as a row. Any gate that writes
into a published directory needs its run-twice case exercised once, deliberately, before it is trusted —
the same argument as `docs/HEADERS.md` §8, where four green tests watched a defect ship.

## M17 transmit was proven on the air and the status line kept saying otherwise (2026-12-18)

The owner was told, in a wrap-up summary, that *"M17 has never been on the air"*. He answered *"i thought we
fixed m17"*, and he was right.

**M17 transmit has been proven since 2026-12-17.** Row 26 of the destination battery reads `M17, received RF end
of transmission from N0CALL to M17-M17, 5.9 s, BER 0.2%` — our key-up, demodulated by the hotspot, at the
**second-best bit error rate of any of the five modes**. `docs/ONAIR_20261216.md` §9 had already logged the
modem's own `network end of transmission, 6.0 s` for M17 at +39.8 dB the day before that. What has *never*
happened is the reverse path: the hotspot putting M17 on the air for the radio to hear, which the modem firmware
cannot do because it predates M17's merge into MMDVM_HS by nine months.

So the mechanism in `STATE.md` item 5 was entirely correct and its **heading was a year out of date by one day**.
Both halves were re-read repeatedly during the wrap-up and the heading survived every pass, because re-reading
the body confirms the body — the modem really does refuse to key — and nothing in the body contradicts a heading
that fails to say *which direction* the refusal applies to. The `Where Frank Mode stands` bullet had the same
shape: it listed four modes as proven on the air and said *"M17 cannot be"*, written before the test that proved
it could.

**The rule, narrower than "keep docs current":** when a blocker turns out to apply to only one direction of a
two-way feature, the heading must name the direction. An item whose heading asserts a *status* while its body
explains a *mechanism* will keep re-asserting the stale status for as long as the mechanism holds, and no amount
of careful re-reading will catch it — the body is the thing that reads as evidence. See also
[[the one-number lesson]] above: two faults in one session, both of them a recorded fact that had stopped being
true or had never been read.

## A margin measured at one release point is not a margin (2026-12-18)

P25's tail was recorded as "+512 ms against a 500 ms hold — 12 ms, the whole of what is left" and two fixes were
written, measured against that number, and reverted. The number came from one release point, 2.000 s into a
key-up. The padding at the end of a call depends on where in the air frame the release lands, and P25's air frame
is 180 ms: swept over 40 release points the worst was **+702 ms** on the host and **+882 ms** in the radio's own
configuration. The same sweep caught NXDN, recorded as passing, at +503 ms.

Two more things were wrong with the instrument. It ran the engine with `work_inline = 1`, which makes modulation
on demand, while the radio keeps 200 ms plus a whole air frame queued ahead (`tx_ahead`). And every timing check
in `txrel_test` measured `tx_state` reaching IDLE, which is when the terminator goes INTO the ring — up to 380 ms
before the read side reaches it. A check that times the wrong event in the wrong configuration at one point can
pass for ever while the radio fails every time.

**How to apply:** any timing bound on a frame-quantised process gets swept across at least one frame period, in
the radio's own configuration, timing the event the receiver sees (the read side of the ring). And calibrate the
bound against something proven on the air (here: NXDN and YSF ending cleanly at +664 / +642 ms), not against a
constant that was itself an estimate (the 500 ms hold — the ARM cuts later than that, by an amount never measured).
`tests/txrel_test.c` section 5 is the template.

Also: a comment's stated reason is a claim. "P25 sends LDU1 + LDU2 pairs so the link control is whole" sat on
`fv__tx_group` from the first C674x commit; the framer it described puts the whole LC in every LDU1. Nobody had
re-read the framer against it.

## A test threshold set below the bug is a test of the bug (2026-12-18)

`air_dmr_midcall` asked a call joined mid-way for at least 60 voice frames. The receiver passed with 66–96 while
keeping one burst in six: bursts B–F all arrived clean and were all rejected against a colour code that was only
ever learned from a data burst, which a late joiner never hears. The fault had been on record as "70 % loss, a
quality problem" for four days and was found in one `DV_DEBUG` run, because the debug line printed `want 0` next
to `cc=1` on every rejected burst.

**How to apply:** a threshold is derived from what is available (here: the voice left after one superframe), not
from what the code currently produces. And before calling a loss a "quality problem", print why each lost frame
was rejected — a loss that is 5 in 6 exactly is a rule, not noise.

## Borrowing a stock element's state changes what the stock post of it does (2026-12-18)

The caller-country flag (`arm/patch/fv_flag.c`) draws by posting DV element 43 (the `DCS` marker) state 1 while
Menu 620 is Off, and intercepting the draw in H1. That has a side effect that is easy to miss. If the operator then
turns Code Squelch on, the firmware's own `0xC005428E` posts 43 state 1, the state is already 1, and the display
task, which draws only on a change, does nothing. The flag would stay over a mute indicator. `tests/flag_test.c`
models that de-duplication, so the failure is visible on the host. The tick yields explicitly instead: force-off,
commit, then re-post the stock marker. The emulator confirmed it on both backgrounds (`flag_yields +1`, then
`DCS` with 140 px).

**How to apply:** when a patch holds a stock element in a state stock would not have put it in, list every stock
post of that element and ask what each one now fails to change.

A second, smaller one. A generated table that used `int8_t -1` for "none" was refused by armbuild's local-RAM
lint: two adjacent 0xFF bytes next to a small index form `0xFFFF00FF`. The fix is to encode "none" as 0 with a
+1 offset. `tests/test_fvflag.py` now runs the lint on every generated table, so the next encoding change fails
on the host, not in the build.

## A small DSP change is measured per function, because cl6x re-decides the whole file (2026-12-19)

Caller ID step (d) added about 300 bytes of logic to `fv__present` (wait for the ARM's call sign, then fill MY).
`FVDDR` in the CW receiver build lost **1,320 bytes**, and the plain build lost **none**. Neither number was the
cost of the change. Built with `--gen_func_subsections=on` and diffed section by section, the CW build had
re-decided its inlining across the file: `ysf__cc_dec` was now copied into `dv__ysf_frame` (+832), `fvd_message`
and `fv__dec` had come out of line, and `m17_stream_encode` / `p25_ldu_lcs_dec` had swapped places. No line of
that code had changed. Pinning `ysf__cc_dec` back out of line with a pragma made it worse: the CW build then failed
to link (`.const` would not place), and the plain build fell from 3,197 to 2,549 bytes free. Moving the new branch into its own out-of-line function
compiled for size (`fv__start`) brought it to **552 bytes, all of them in the functions that changed** (diffed
the same way), in both builds.

**How to apply:** for any DSP module change, compare `.text:*` per function before and after (`cl6x
--gen_func_subsections=on`, then `ofd6x --obj_display=none,sections`), not only the `FVDDR` total, and in both
builds. If functions you did not touch changed size, the change perturbed the inliner: put the new code in an
out-of-line function and measure again. Do not fight the inliner with pragmas on code you did not change.

A second one, on data. The call sign table is 385 KB of packed bytes in the ARM image, and armbuild refuses any
aligned word that looks like a pointer into ARM local RAM. Random packed data would trip that about once per
60,000 words. Rather than test and retry, the encoding rules it out: the lint needs sixteen 1-bits in a row, and
any 16-bit window of a word contains one whole byte, so a table with no `0xFF` byte cannot trip it at any
alignment. The pages are 250 ids (low bytes 0–249) and the call signs are written in base 255.

## "Fixed when the image is built" was a choice, not a constraint (2026-12-19)

The destination list was one undivided list because `fv_kinds_extra.last` lives in `.rodata` right after the
copy armhook makes of the stock kind table, and two docstrings (`fv_picker.c`, `tests/emu/b_dest.py`) said that
made the row count fixed at build time. It never was: the patch runs from DDR, `.data` sits in the same region,
and the stock picker reads `last` through the relocated table pointer every time it builds, scrolls or wraps. The
favourites needed a row count known only when the list opens, and writing that one byte in `fv_pick_build`
before the stock build runs is all it took (`tests/emu/b_destfav.py` F2: 110 rows with none, 115 with five).

**How to apply:** when a comment says something cannot change at run time, ask what would actually stop the
write — memory protection, a cached copy, a second reader — and look for it. "It is in rodata" names a section,
not a property of the hardware.

A second one, on proving store bytes unused. The extension block could not grow (all 80 bytes assigned, and the
DSP checks its version byte), so the favourites needed bytes the stock firmware provably never touches. Three
kinds of evidence were already on disk and took minutes: the static constant-offset scan from chapter 37, seven
Menu 800 files the owner's radio wrote in 2018-2020 (all `0xFF` from `0x768` to `0xFFF`), and
`settings_store.py dump` of the emulator's flash. The emulator diff then named every byte the stock firmware moved
across menu changes, a background flip, MODE and a VFO step: seven runs, none below `0x0FA0` in chunk `0x00F` -
but two of them were *Frank's own* save at `0x0FA0`, which rewrites the whole chunk. A check on "chunk 0x00F did
not move" would have failed on our own write; the check has to be on the range.

A third, on the emulator. Every **Menu 800 save** ended in `firmware requested a software reset` on 2026-12-19:
on the new image, with no favourites and no CAT traffic, with the DSP simulator off, and on the unchanged HEAD
image built in a separate worktree. B7 had passed on 2026-12-11. Running the HEAD control first, before assuming
the new code was at fault, took ten minutes and is the only reason the gate's P1 is reported as an emulator
fault and not a firmware one. It is open: `b_destfav.py --skip-card` leaves P1 out until it is fixed.

## A crash in the emulator is not a firmware regression until stock has been tried (2026-12-19)

Menu 800 (save to card) reset the firmware in the emulator on every current image, and the favourites gate skipped its
card row. Before bisecting Frank's history, one run of Kenwood's unmodified image answered it: stock resets too, and only
when the emulated USB is on (settings byte 0x4FFF0 = 0, the `bcat` images). Gate B7 had passed on 2026-12-11 because it
runs the non-USB image. **How to apply:** reproduce on stock first, and when a gate row changes image variant (b vs bcat),
say so in the row — the variant is part of the test.

## WIRES-X v1: a few words in a hot function cost a kilobyte somewhere else (2026-12-19)

The radio side of WIRES-X needed about 860 bytes of new DSP code. The first CW receiver build cost **1,544** bytes of
FVDDR and the second did not link at all (**+6,524**): with a WIRES-X branch in `fv__tx_next` and a second call site
for the data channel decoder, cl6x inlined `ysf__cc_dec` into two callers and then `fv__tx_term` into both of its
callers, none of which the change touched. `--gen_func_subsections=on` on one compile of `fv_hook.c` against the
same compile of HEAD (`git archive HEAD dsp src franken`), and `ofd6x --obj_display=none,sections` for the sizes, named
every function that moved in three minutes, where a link only says "does not fit". What fixed it:

* **Keep new code out of the hot functions.** The burst lives entirely in `fv__tx_hdr` (already out of line, compiled
  for size); it finishes by handing `fv__tx_next` a state it already handles (TERM with `tx_rep` at its limit), so
  `fv__tx_next` and `fv_tx_start` are unchanged, and the radio's hook clears `wx_n` at every key-up instead.
* **Put a hook call where little is live.** At the top of `dv__ysf_frame`'s tail the receive hook cost 320 bytes of
  register saves; as the very last statement it made the function 320 bytes *smaller*.
* **Pin what HEAD already had out of line** (`FUNC_CANNOT_INLINE`): `ysf__cc_dec`, `fv__tx_hdr`, `fv__tx_term` - and two
  flips the change provoked, to the cheap side: `p25_ldu_lcs_enc` (its Hamming loop had been unrolled twice inside
  `fv__tx_voice`, +704, found by counting `p25_ham106` relocations per section) and `fv_route_ur`. Result: CW
  build 1,865 -> 1,081 free, plain build 2,645 -> **3,861** (smaller than before the feature).

**How to apply:** before adding anything to the DSP, compile HEAD and the change with `--gen_func_subsections=on`
and diff the per-function sizes; a change in a function you did not touch is the inliner, and a pin is cheaper than
a rewrite. Two more, from the ARM side: the patch holds every function to 256 bytes of stack, so `dv_ysf.h`'s encoder
(600 bytes of bit arrays) could not be reused there - `src/fv_wx.h` re-implements the air coder on packed bytes and a
test proves it bit-exact against the original for 3,000+ frames; and summing a block as `f[0][i]` past the first row
of a 2-D array is undefined - gcc -O2 made the host test's checksum disagree with the ARM's until both used one byte
pointer to the whole array.

**Two more from the WIRES-X gate run (2026-12-20).** AUD's M17 row "no break the host vocoder does not also have"
flips between radio 11 and 12 breaks against a reference of 11 **on HEAD's own image too** (HEAD `3b2c8d5` CW receiver
image: 12/11 FAIL; the v1 image: 12, 11, 12 in three runs), so a single 12 is the emulator, not a change. Before
calling a flipped gate row a regression, run the same row on HEAD built the same way (`git worktree add --detach`,
`FVCWRX=1 sh dsp/hook/build.sh`, `make build/emu/flash.cwrx.bin`, `b_audio.py --modes m17 --flash <that>`). And a gate
queue run as a detached shell script left a QEMU orphaned for 11 hours when its runner died: run the emulator
scripts one at a time in the foreground under `timeout`, so nothing outlives the session.

**Store map for the wizard (W1, 2026-12-21).** Three things that each looked like something else:

* **A reply filter can make a working command look silent.** `fvmenu.Store.write` called `ask()` with the default
  filter (reply must start with the whole command). `FK P`'s reply carries the byte as it now is where the request
  carried the claim, so it never matched: every successful write was retried twice, answered `C`, and reported as
  "no reply" after ~4 s. The 2026-12-17 note that the radio "answers nothing" to `FK P` was written around the bug.
  The test double ignored `want`, which is how it passed; it now applies the same filter. **How to apply:** a fake
  of a transport must reproduce its filtering, not only its replies.
* **"Nothing confirms Menu 999" was a screen that did not change.** A short [A/B] confirms; the emulator just never
  restarts. Store byte 0 going `04` → `FF` is the tell, and a machine reset completes the reset. And A-T7's single
  `DOWN` selects Partial Reset, not Full. **How to apply:** judge a key by the state it changes, not the picture.
* **Menu 800 works in the emulator with the USB CAT off.** The SWRST is tied to the CAT socket, so gates that need
  both use two boots.

## WIRES-X: the answer came while the radio was still transmitting (2026-12-20)

The first on-air WIRES-X commands all worked at the hotspot and all showed `WX no answer` on the radio. The emulator
gate had passed with an answer built by our own encoder, played long after the key-up, into a radio that had
already gone back to receive - so it had tested the decoder and nothing about *when* the radio listens. With the
real answer captured on the hotspot, every receive stage (host, emulator, the DSP code in the disassembly) decoded
it; the failure only appeared when the emulator held the PTT through the answer's arrival time. Nothing ends a
WIRES-X key-up but the operator's PTT, the answer comes ~2 s after the key-up, and the owner's presses ran 1.7-2.9 s.
The fix is the radio going back to receive by itself once the burst is out (`arm/patch/fv_wx.c`).

**How to apply:** a request/answer protocol is a timing test, not a decode test. Gate it with the real answer at the
real delay *after the real key-up length*, including the long press a human makes - "press half a second" in a
manual is not a guarantee about what the hand does. And in the emulator, poll HMP no faster than every 0.2 s: three
probe runs polling `xp` every 30-50 ms each ended in a firmware SWRST about a minute in, and the same runs at
0.2-0.3 s did not (cause not proven; the emulated DSP was running ~50-90 ms behind in all of them).

## WIRES-X: Kenwood's CAT `RX` handler does not end a front-panel key-up (2026-12-21)

The WIP for the WIRES-X auto-unkey called the CAT `RX` handler once the burst was out, on the strength of a comment
saying it "ends a front-panel key-up too". It does not: in the emulator, PTT held, the handler ran (`unkeys 1`) and
the DSP received no type-2 command until the key was let go, so the radio stayed keyed through the answer. Gate W8
caught it; the host test could not, because it stubs `fv_ptt_rx`. What ends a front-panel transmission is the release
message itself, `0x00E00601` to task 0x0E, which the TH-D74 RE log had recorded on 2026-12-06 (journey chapter 7).

**How to apply:** a stub in a host test proves the caller, never the callee. When a fix rests on what a stock routine
does, the emulator row that exercises the real routine is the test; and read the RE log for the message the firmware
itself uses before borrowing a handler written for another path. Also: the emulator probe that showed it polled HMP
every 50 ms and twice ended in the known task-10 watchdog SWRST (fatal 12, a = 10) a minute later; the gate's 0.2 s
polling did not.

---

## A label that names the call you heard is not a bug because you expected a different call (2026-12-21)

**The report (2026-12-20, 14:26:54 UTC):** *"In ysf I just saw /m17 in the receive field."* It was filed as a
mode-suffix bug, with a stale "last heard" mode or a DSP/ARM race as the suspects. Neither exists. The hotspot
log from the same minute reads `14:26:17.899 Mode set to M17` ... `14:26:22.525 Mode set to Idle`: the hotspot was
relaying M17 network traffic (N0OTHR R / OpenRTX, 0.4 s bursts, again at 14:32:16 and 14:32:33) over RF, and the
radio decoded it. `/M17` was a real M17 reception, correctly labelled. "In ysf" was the mode the radio was set to
(the WIRES-X tests); m63 (`docs/ONAIR_20261217b.md` section 4) was the same thing the other way round.

**What the code does.** The suffix is made once per presented call, from the mode of that call:
`fv__start(m)` -> `fv__names(m)` -> `sfx[m]` (`dsp/hook/fv_hook.c`), with MY from `E.heard[m]` of the same mode,
and a mode change mid-presentation stops the old header first (`m != pres_mode`). The ARM draws none of it; the
stock call screen shows the header as it came. `tests/emu/b_sfx.py` proves it on the emulator, Menu 906 Black and
White: M17 alone, M17 then YSF back to back, M17 then YSF 2 s later, and YSF then M17 2 s later (the 12-20
order), with the two stimuli carrying different call signs (`FV_TX_CALL`) so a header built from the wrong call's
record could not pass. Every header the DSP makes is read as `pres_calls` moves; all 8 rows give the right
`MY /SFX` and the screen shows it.

**How to apply.** Before debugging a label, line it up against the other end's log for the same minute: the
hotspot's MMDVMHost log says what was on the air. A report naming the mode the radio was *set to* ("in ysf") and the
label it *showed* is m63's contradiction again; the cure is the hotspot's M17 network off (TODO, owner) and, for
the owner, that the receive field always names what was heard.

## The install guide's screens: two emulator traps, one of them already "fixed" (2026-12-22, W5)

`tests/emu/b_install.py` photographs the radio side of the install wizard (Menu 800, Full Reset, Menu 810, the Frank
menus, the destination list) on Menu 906 Black and White. Two runs were thrown away first:

* **Menu 800 on the `bcat` image ends in a firmware SWRST part way through the save even with no CAT socket.** The
  card held a 314,880-byte file (a whole save is 327,936), and Menu 810 then had nothing to load. W1's note "Menu 800
  works with the USB CAT off" was true of the image it used; the 2026-12-19 entry above already names the real trigger,
  the emulated USB switched on in the store (`0x4FFF0 = 0`, the `bcat` images). On `flash.b.bin` the save is whole.
  The script now checks the file size and `qemu.log` for the SWRST, so a short save fails the run instead of a later
  menu.
* **After a confirmed Full Reset the emulator needs two machine resets.** The first boot holds the DSP in reset and
  sits on the KENWOOD splash (screen byte `0x24`) for minutes; the second boots to the main screen with the store
  re-initialised. After Menu 810's *It will restart now* + [A/B] the dialog stays up and one machine reset finishes the
  load. On the radio both restart by themselves (not yet photographed there). Polling the screen byte for `0`, not
  sleeping a fixed time, is what told a stalled boot from a slow one.

Also measured: a Full Reset sets Menu 906 back to Black, and Menu 810 brings White back. A White user sees a black
radio between steps 4 and 5; the guide says so.

**How to apply.** When a gate changes image variant, re-check every emulator note that was measured on the other one.
Judge a save by its file, not by the dialog.

## The DSP module carried its build directory (2026-12-24, fixed in `dsp/hook/build.sh`)

The public `fv_hook.out` held the path of the directory it was built in 205 times: cl6x's default is full DWARF
(`--symdebug:dwarf`), and every compile unit records its directory and the compiler's include path. Release 3 got
round it by building from `/tmp` with an `/opt/ti` symlink, which only moves the problem to the next release. The
permanent fix has two parts, because the first is not enough:

* **`--symdebug:none`** on both compiles and the assembler. 141 copies of the build path went, but one stayed.
* **The linker writes a DWARF unit of its own** (`__TI_internal`, comp_dir = the directory it runs in), even when
  no input object has debug info. `build.sh` now links from `/` with absolute paths in. After that the module holds
  only TI's own `/scratch/build_jenkins/...` paths from `rts6740_elf.lib`.

The loader never needed any of it: `tools/fvseg.py` (and `web/py/fvweb.py`, which uses it) take only the
SHF_ALLOC sections. All 21 of them are byte-identical with and without the change (name, address, type, flags,
sha256 of contents); the file shrinks 666,664 -> 404,524 B, so its sha256 changes, the segment does not.
`build.sh` now fails if any build-directory, compiler-directory or `/home/` string is left in the module; that check was
seen to fire on the old module before it was trusted.

**How to apply.** Compare an ELF by its loadable sections, never by its file hash. "No debug info" has to be
checked on the linked output, not on the objects: the linker adds its own.
