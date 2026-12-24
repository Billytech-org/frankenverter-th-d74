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
