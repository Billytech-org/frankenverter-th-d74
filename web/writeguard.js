// writeguard.js - the ONE write the page may make: FK P (store compare-and-swap) to the offsets of the plan the user
// confirmed, inside the wizard's store map, and nothing else (docs/WIZARD.md, W4).
//
// Read-only stays the default: radio.js uses readonly.js's assertReadOnly for every connection except a confirmed
// write session, and only for that one does it build this guard, from the plan's own steps. tools/fvwrite.py holds
// the same rule (REGIONS, WRITE_ONE) as the first gate; tests/test_fvwrite.py fails if the two differ. Transmit
// (FK A/T/K), destination (FK N), key (FK Y/U) and every stock set command are refused here as they are in
// readonly.js; FK P to any offset the plan did not compute is refused too.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
import { allowed as readAllowed } from "./readonly.js";

// [store offset, length]: Menu 610 (selection + six entries), and favourites + extension + v1 block
export const REGIONS = [[0x2b0, 73], [0xf00, 256]];
export const WRITE_ONE = "FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})";

const WRITE_RE = new RegExp("^(?:" + WRITE_ONE + ")$");

export function inRegions(off) {
  return REGIONS.some(([a, n]) => off >= a && off < a + n);
}

// A guard for one write session: a function that throws before a byte is sent unless every CR-terminated line is
// an allowed read or FK P to one of the plan's offsets. Throws at once if the plan writes outside REGIONS.
export function writeGuard(steps) {
  const offs = new Set();
  for (const s of steps) {
    const off = Number(s[0]);
    if (!Number.isInteger(off) || !inRegions(off)) {
      throw new Error(`refused: the plan writes outside the wizard's settings (${off}); nothing was sent`);
    }
    offs.add(off);
  }
  const ok = (line) => {
    if (readAllowed(line)) return true;
    const m = WRITE_RE.exec(line);
    return !!m && offs.has(parseInt(m[1], 16));
  };
  const guard = (text) => {
    const lines = String(text).split("\r");
    if (lines[lines.length - 1] !== "") {
      throw new Error(`refused: unterminated command ${JSON.stringify(lines[lines.length - 1])}; nothing was sent`);
    }
    for (const line of lines.slice(0, -1)) {
      if (!ok(line)) throw new Error(`refused: ${JSON.stringify(line)} is not a read or a planned store write; nothing was sent`);
    }
  };
  guard.allowed = ok;
  guard.offsets = offs;
  return guard;
}

// ---- channel writes (wizard step 7, docs/CHANNELS_IMPORT.md section 5) --------------------------------------------
// A SEPARATE session from the FK P one, with its own confirm. Built from the exact `ME nnn,...` lines of the plan the
// user confirmed: a line passes if it is an allowed read (readonly.js), `ME nnn` (read back) for a planned number, or
// byte-for-byte the planned write line for that number. FK P, every other set command, transmit, and any ME line the
// plan did not hold are refused. tools/fvwrite.py carries the same three constants (CHANNEL_*), and
// tests/test_fvwrite.py fails if they differ.
export const CHANNEL_READ = "ME ([0-9]{3})";
export const CHANNEL_WRITE = "ME ([0-9]{3}),([^\\r]*)";
export const CHANNEL_MIN_FIELDS = 21;   // the radio's ME reply has 21 fields after the number; a write has more

const CH_READ_RE = new RegExp("^(?:" + CHANNEL_READ + ")$");
const CH_WRITE_RE = new RegExp("^(?:" + CHANNEL_WRITE + ")$");

export function channelGuard(lines) {
  const planned = new Map();
  for (const l of lines) {
    const m = CH_WRITE_RE.exec(String(l));
    if (!m) throw new Error(`refused: ${JSON.stringify(l)} is not a channel write; nothing was sent`);
    const n = parseInt(m[1], 10);
    if (n > 999) throw new Error(`refused: channel ${m[1]} is past 999; nothing was sent`);
    if (m[2].split(",").length < CHANNEL_MIN_FIELDS) {
      throw new Error(`refused: the plan's line for channel ${m[1]} is too short to be a whole channel; nothing was sent`);
    }
    if (planned.has(n)) throw new Error(`refused: channel ${m[1]} is planned twice; nothing was sent`);
    planned.set(n, String(l));
  }
  const ok = (line) => {
    if (readAllowed(line)) return true;
    const r = CH_READ_RE.exec(line);
    if (r) return planned.has(parseInt(r[1], 10));
    const w = CH_WRITE_RE.exec(line);
    return !!w && planned.get(parseInt(w[1], 10)) === line;
  };
  const guard = (text) => {
    const parts = String(text).split("\r");
    if (parts[parts.length - 1] !== "") {
      throw new Error(`refused: unterminated command ${JSON.stringify(parts[parts.length - 1])}; nothing was sent`);
    }
    for (const line of parts.slice(0, -1)) {
      if (!ok(line)) throw new Error(`refused: ${JSON.stringify(line)} is not a read or a planned channel write; nothing was sent`);
    }
  };
  guard.allowed = ok;
  guard.channels = planned;
  return guard;
}

// ---- channel store writes (wizard step 7 "Write over USB", docs/CHANNELS_IMPORT.md section 5c) -------------------
// tools/fvstore.py / web/py/fvusbch.py write channels as FK P byte compare-and-swaps. The page may touch the record
// (40 B), flag (4 B) and name (16 B) of channels 500-999 (the Frank block) and the 16-byte name slots of groups 0-29,
// never group slot 30 (Weather) and nothing else. tests/test_fvusbch.py compares this whitelist with fvstore's
// allowed_offsets byte for byte and these constants with web/py/fvchan.py.
export const FLAGS_OFFSET = 0x2000, FLAG_LEN = 4;
export const RECORD_OFFSET = 0x4000, RECORD_LEN = 40, RECORDS_PER_BLOCK = 6, BLOCK_LEN = 0x100;
export const NAME_OFFSET = 0x10000, NAME_LEN = 16;
export const GROUP_NAME_OFFSET = 0x14800, GROUP_NAME_LEN = 16, GROUP_SLOTS = 30;
export const STORE_FIRST = 500, STORE_LAST = 999;

const STORE_OK = (() => {
  const s = new Set();
  const add = (a, n) => { for (let i = 0; i < n; i++) s.add(a + i); };
  for (let n = STORE_FIRST; n <= STORE_LAST; n++) {
    add(FLAGS_OFFSET + n * FLAG_LEN, FLAG_LEN);
    add(RECORD_OFFSET + Math.floor(n / RECORDS_PER_BLOCK) * BLOCK_LEN + (n % RECORDS_PER_BLOCK) * RECORD_LEN, RECORD_LEN);
    add(NAME_OFFSET + n * NAME_LEN, NAME_LEN);
  }
  add(GROUP_NAME_OFFSET, GROUP_NAME_LEN * GROUP_SLOTS);
  return s;
})();

export function storeAllowed(off) {
  return STORE_OK.has(off);
}

// A guard for one channel write session, from the plan's writes [[off, old, new], ...]: a line passes if it is an
// allowed read or exactly `FK P<off><old><new>` of a planned write (with `revert`, `FK P<off><new><old>`: the undo).
// Throws at once if the plan names a byte outside the whitelist.
export function storeGuard(writes, revert) {
  const lines = new Set();
  for (const w of writes) {
    const [off, a, b] = w.map(Number);
    if (!Number.isInteger(off) || !storeAllowed(off)) {
      throw new Error(`refused: the plan writes outside channels 500-999 and group names 0-29 (0x${Number(off).toString(16)}); nothing was sent`);
    }
    if (![a, b].every((x) => Number.isInteger(x) && x >= 0 && x <= 255)) {
      throw new Error("refused: a planned byte is not 0-255; nothing was sent");
    }
    const hx = (n, d) => n.toString(16).toUpperCase().padStart(d, "0");
    lines.add("FK P" + hx(off, 5) + (revert ? hx(b, 2) + hx(a, 2) : hx(a, 2) + hx(b, 2)));
  }
  const ok = (line) => readAllowed(line) || lines.has(line);
  const guard = (text) => {
    const parts = String(text).split("\r");
    if (parts[parts.length - 1] !== "") {
      throw new Error(`refused: unterminated command ${JSON.stringify(parts[parts.length - 1])}; nothing was sent`);
    }
    for (const line of parts.slice(0, -1)) {
      if (!ok(line)) throw new Error(`refused: ${JSON.stringify(line)} is not a read or a planned channel byte; nothing was sent`);
    }
  };
  guard.allowed = ok;
  guard.lines = lines;
  return guard;
}
