// readonly.js - the commands the page may send to the radio. Reads only, nothing else.
//
// This is the LAST gate before the USB port: radio.js calls assertReadOnly() on every byte string before it
// is written, so even a fault in the Python layer above cannot put a store write, a key press or a transmit
// command on the wire. tools/fvread.py holds the same list as the first gate (READ_ONLY there), and
// tests/test_fvread.py fails if the two lists differ. Each pattern must match a whole line.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
export const READ_ONLY = ["ID", "TY", "FV", "FV [0-9]", "MD [01]", "FK", "FK G[0-9A-F]{5}", "FK S[0-9A-F]{2}"];

const PATTERNS = READ_ONLY.map((p) => new RegExp("^(?:" + p + ")$"));

export function allowed(cmd) {
  return PATTERNS.some((re) => re.test(cmd));
}

// Every CR-terminated line in `text` must be an allowed read, and the text must end with CR.
export function assertReadOnly(text) {
  const lines = String(text).split("\r");
  if (lines[lines.length - 1] !== "") {
    throw new Error(`refused: unterminated command ${JSON.stringify(lines[lines.length - 1])}; nothing was sent`);
  }
  for (const line of lines.slice(0, -1)) {
    if (!allowed(line)) {
      throw new Error(`refused: ${JSON.stringify(line)} is not a read command; nothing was sent`);
    }
  }
}
