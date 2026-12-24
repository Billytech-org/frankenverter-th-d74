// radio.js - the page's USB link to the TH-D74 (WebSerial): step 9's "Your radio now" panel and step 1's "Fill
// from my radio" (read only), and step 6's write (W4).
//
// The SerialPort lives here, on the page, because choosing a port needs the user's click. The protocol does
// not: radio-worker.js runs tools/fvread.py / tools/fvwrite.py under Pyodide, and every byte it wants to send
// arrives here as a message and goes through the SESSION'S GATE before it reaches the port. Every session opens
// the port, runs one Python call, and closes it again, and each has its own gate:
//   read, plan, check   assertReadOnly (readonly.js): reads only - the default, unchanged since W2;
//   write               writeGuard(plan.steps) (writeguard.js): reads, plus store writes to the offsets of the plan the
//                       user confirmed, and nothing else. Built from the plan BEFORE the port is opened.
// A key press, a transmit command or a store write the plan does not name is refused here even if everything above
// were wrong.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
import { assertReadOnly } from "./readonly.js";
import { writeGuard, storeGuard } from "./writeguard.js";

const $ = (id) => document.getElementById(id);
const OVERALL_MS = 120000;           // Pyodide's first load plus a silent radio's retries fit well inside this
const WRITE_MS = 900000;             // a write: about half a second a byte on the radio, a few hundred bytes at most

// ------------------------------------------------------------------------------------ the serial link

class Link {
  constructor(port, gate) {
    this.port = port;
    this.gate = gate;                                         // throws before a byte is sent
    this.buf = "";
    this.waiters = [];
    this.closed = false;
    this.sent = [];
    this.writer = port.writable.getWriter();
    this.reader = port.readable.getReader();
    this.pump();
  }

  async pump() {
    try {
      for (;;) {
        const { value, done } = await this.reader.read();
        if (done) break;
        if (value && value.length) {
          this.buf += String.fromCharCode(...value);        // latin-1, byte for byte, as fkcat decodes it
          this.wake();
        }
      }
    } catch (e) {
      this.error = e;
    } finally {
      this.closed = true;
      this.wake();
    }
  }

  wake() {
    const w = this.waiters;
    this.waiters = [];
    for (const f of w) f();
  }

  // true if anything arrived (or the link closed) within ms, false on a quiet timeout
  wait(ms) {
    return new Promise((resolve) => {
      const g = () => { clearTimeout(t); resolve(true); };
      const t = setTimeout(() => { this.waiters = this.waiters.filter((f) => f !== g); resolve(false); }, ms);
      this.waiters.push(g);
    });
  }

  lost() {
    return new Error("the radio's USB connection was lost" + (this.error ? ` (${this.error.message})` : ""));
  }

  async write(text) {
    this.gate(text);                                          // throws before a byte is sent
    if (this.closed) throw this.lost();
    this.sent.push(text);
    const bytes = new Uint8Array([...text].map((c) => c.charCodeAt(0) & 0xff));
    await this.writer.write(bytes);
  }

  async readUntil(ms) {
    const end = Date.now() + ms;
    for (;;) {
      const i = this.buf.indexOf("\r");
      if (i >= 0) {
        const s = this.buf.slice(0, i + 1);
        this.buf = this.buf.slice(i + 1);
        return s;
      }
      if (this.closed) throw this.lost();
      const left = end - Date.now();
      if (left <= 0) {                                        // a timeout returns what is there, like pyserial
        const s = this.buf;
        this.buf = "";
        return s;
      }
      await this.wait(left);
    }
  }

  // discard input until the radio has been quiet for ms (fkcat.Radio.drain); never longer than 3 s
  async drain(ms) {
    const cap = Date.now() + 3000;
    this.buf = "";
    while (Date.now() < cap && !this.closed) {
      if (!(await this.wait(ms))) break;
      this.buf = "";
    }
    this.buf = "";
    return null;
  }

  reset() {
    this.buf = "";
    return null;
  }

  async close() {
    try { await this.reader.cancel(); } catch (e) { /* already gone */ }
    try { this.reader.releaseLock(); } catch (e) { /* already released */ }
    try { this.writer.releaseLock(); } catch (e) { /* already released */ }
    try { await this.port.close(); } catch (e) { /* unplugged */ }
  }
}

// ------------------------------------------------------------------------------------ the worker

let worker = null;
let link = null;
let finish = null;
let onProgress = null;
const calls = new Map();             // backup-file requests waiting for the worker, by id
let callSeq = 0;
let queue = Promise.resolve();       // one Python call at a time: a radio read and a backup check never overlap

function startWorker() {
  worker = new Worker(new URL("./radio-worker.js", import.meta.url), { type: "module" });
  worker.onmessage = async (ev) => {
    const m = ev.data;
    if (m.type === "serial") {
      let reply;
      try {
        if (!link || !(m.op in OPS)) throw new Error("no radio connected");
        reply = { cmd: "serial-reply", id: m.id, value: await OPS[m.op](m.arg) };
      } catch (e) {
        reply = { cmd: "serial-reply", id: m.id, error: String(e && e.message ? e.message : e) };
      }
      worker.postMessage(reply);
    } else if (m.type === "d74-result" || m.type === "chan-result") {
      const done = calls.get(m.id);
      calls.delete(m.id);
      if (done) done(Object.assign({}, m.result, m.bytes ? { bytes: m.bytes } : {}));
    } else if (m.type === "progress") {
      if (onProgress) onProgress(m);
    } else if (finish) {
      finish(m);
    }
  };
}

function serialised(fn) {
  const run = queue.then(fn, fn);
  queue = run.catch(() => {});
  return run;
}

// The wizard's backup file (web/wizard.js): op "inspect" checks it, op "edit" writes the form's values into a copy
// (tools/fvd74.py under Pyodide). The page keeps its own copy of the bytes; the worker gets one and keeps nothing.
// Resolves with the worker's answer: { ok, backup | report, bytes, message }.
export function backupFile(op, bytes, form) {
  return serialised(() => new Promise((resolve) => {
    if (!worker) startWorker();
    const id = ++callSeq;
    const t = setTimeout(() => {
      calls.delete(id);
      resolve({ ok: false, crash: true, message: "timed out: the page's Python did not answer in 2 minutes" });
    }, OVERALL_MS);
    calls.set(id, (r) => { clearTimeout(t); resolve(r); });
    const buf = new Uint8Array(bytes).slice().buffer;
    worker.postMessage({ cmd: "d74", op, id, buf, form: form || null }, [buf]);
  }));
}

// Step 7: the channels import. `req` is fvchan.web's request; `bytes` the .d74 the channels go into (or null);
// with `make` the result carries the finished .d74 as `bytes`. No radio port is involved.
export function channelsFile(req, bytes, make) {
  return serialised(() => new Promise((resolve) => {
    if (!worker) startWorker();
    const id = ++callSeq;
    const t = setTimeout(() => {
      calls.delete(id);
      resolve({ ok: false, crash: true, message: "timed out: the page's Python did not answer in 2 minutes" });
    }, OVERALL_MS);
    calls.set(id, (r) => { clearTimeout(t); resolve(r); });
    const buf = bytes ? new Uint8Array(bytes).slice().buffer : null;
    worker.postMessage({ cmd: "chan", id, req, buf, make: !!make }, buf ? [buf] : []);
  }));
}

const OPS = {
  write: (t) => link.write(t),
  readUntil: (ms) => link.readUntil(ms),
  drain: (ms) => link.drain(ms),
  reset: () => link.reset(),
};

// ------------------------------------------------------------------------------------ the panel

function state(text) {
  $("rp-state").textContent = text;
}

function fail(title, message) {
  $("rp-err-title").textContent = title;
  $("rp-err-msg").textContent = message;
  $("rp-error").hidden = false;
  $("rp-values").hidden = true;
  state("");
}

const ERRORS = {
  no_answer: "No answer from the radio",
  not_thd74: "Not a TH-D74",
  no_frank: "Frank not installed",
  no_store: "This Frank build is too old for this page",
  refused: "A write was refused",
};

const onoff = (v, why) => (v === null || v === undefined ? why : v ? "on" : "off");

function show(r) {
  const mc = r.mycall;
  const set = (id, v) => { $(id).textContent = String(v); };
  set("rp-model", r.model);
  set("rp-frank", `installed - ${r.frank.words} status words, DSP module ${r.frank.module ? "running" : "NOT running"}`);
  set("rp-610", mc.selected
    ? `entry ${mc.selected} of 6: ${mc.call || "(blank)"}${mc.memo ? " /" + mc.memo : ""}` +
      (mc.call ? "" : " - blank: the radio will refuse to transmit until Menu 610 has a call sign")
    : "selection byte out of range");
  set("rp-dmr", r.dmr_id || (r.v1 === "valid" ? "not set" : "not set (Frank settings never saved)"));
  set("rp-p25", r.p25_id || `uses the DMR id (${r.p25_id_used || "not set"})`);
  set("rp-nxdn", r.nxdn_id || `uses the DMR id's low 16 bits (${r.nxdn_id_used || "not set"})`);
  set("rp-slot", r.slot || "-");
  const never = r.v1 === "absent" ? "never saved (built-in default)" : "-";
  set("rp-rx", onoff(r.rx, never));
  set("rp-tx", onoff(r.tx, never));
  set("rp-blocks", {
    valid: "valid", absent: "never saved", bad: "CHECK FAILS - the radio reads it as receive on, transmit off",
  }[r.v1] + " / extension " + { valid: "valid", absent: "never saved", bad: "CHECK FAILS" }[r.ext]);
  const ol = $("rp-favs");
  ol.textContent = "";
  for (const f of r.favourites) {
    const li = document.createElement("li");
    li.textContent = f.row;
    ol.appendChild(li);
  }
  set("rp-fav-note", r.favourites.length ? `${r.favourites.length} saved`
    : r.fav_state === "absent" ? "none saved" : r.fav_state === "bad" ? "block fails its check - the radio shows none" : "none");
  set("rp-sent", r.sent.join(", "));
  $("rp-error").hidden = true;
  $("rp-values").hidden = false;
}

// A TH-D74 on USB is JVCKENWOOD 0x2166:0x600B. If the browser already allows this page that one radio (picked
// once before, or granted by the SerialAllowUsbDevicesForUrls policy), use it without asking again; otherwise ask,
// listing Kenwood devices only.
const KW_VENDOR = 0x2166, D74_PRODUCT = 0x600b;
async function pickPort() {
  const granted = (await navigator.serial.getPorts()).filter((p) => {
    const i = p.getInfo ? p.getInfo() : {};
    return i.usbVendorId === KW_VENDOR && i.usbProductId === D74_PRODUCT;
  });
  if (granted.length === 1) return granted[0];
  return navigator.serial.requestPort({ filters: [{ usbVendorId: KW_VENDOR }] });
}

export const hasSerial = "serial" in navigator;
const BUTTONS = ["rp-connect", "d-fill"];
let busy = false;

function buttons(on) {
  for (const id of BUTTONS) if ($(id)) $(id).disabled = on || !hasSerial;
  document.dispatchEvent(new CustomEvent("fv-radio-busy", { detail: on }));
}

export const radioBusy = () => busy;

// ONE session: pick and open the port, put `gate` on it, run one worker call (msg), close the port. Resolves with
// { ok: true, result } (the worker's JSON, ok or not) or { ok: false, title, message } (no port, busy port, the
// page's own fault, a timeout); never throws. Only one session at a time.
function session(msg, gate, progress, ms) {
  if (busy) return Promise.resolve({ ok: false, title: "Already busy", message: "The page is already talking to the radio." });
  busy = true;
  buttons(true);
  return serialised(() => sessionOnce(msg, gate, progress || (() => {}), ms || OVERALL_MS))
    .finally(() => { busy = false; onProgress = null; buttons(false); });
}

async function sessionOnce(msg, gate, progress, ms) {
  let port = null;
  try {
    try {
      port = await pickPort();
    } catch (e) {
      return { ok: false, title: "No port chosen", message: "Pick the radio's port in the browser's list (it shows as " +
        `a USB serial device). (${e.message || e.name})` };
    }
    try {
      await port.open({ baudRate: 9600 });
    } catch (e) {
      return { ok: false, title: "The port is busy", message: "The browser could not open the radio's port. Close " +
        "anything else using it (MCP-D74, a CAT bridge, a terminal, another tab with this page) and try again. " +
        `(${e.message || e.name})` };
    }
    try { if (port.setSignals) await port.setSignals({ dataTerminalReady: true }); } catch (e) { /* optional */ }
    link = new Link(port, gate);
    progress("talking to the radio (the first time loads Python, about 13 MB, then it is cached)…");
    if (!worker) startWorker();
    onProgress = (p) => progress(p);
    const m = await new Promise((resolve) => {
      const t = setTimeout(() => resolve({ type: "crash", message: `timed out: no result in ${ms / 60000} minutes` }), ms);
      finish = (r) => { clearTimeout(t); resolve(r); };
      worker.postMessage(msg);
    });
    finish = null;
    if (m.type === "result") return { ok: true, result: m.result, sent: link.sent.slice() };
    if (/timed out/.test(m.message)) {
      if (worker) { worker.terminate(); worker = null; }
      for (const done of calls.values()) done({ ok: false, crash: true, message: "the page's Python was restarted" });
      calls.clear();
      return { ok: false, title: "Timed out", timeout: true, message: "The radio did not finish answering. Unplug and replug the cable, then try again." };
    }
    return { ok: false, title: "The page broke", message: "This is a fault in the page, not in your radio. " +
      (gate === assertReadOnly ? "Nothing was written. " : "") + m.message };
  } finally {
    if (link) { await link.close(); link = null; }
    else if (port) { try { await port.close(); } catch (e) { /* not open */ } }
  }
}

// What a read-type session's failure means for the user.
function readFailure(res) {
  const r = res.result;
  if (r.kind === "link") {
    return { ok: false, title: /lost/.test(r.message) ? "Connection lost" : "Could not read the radio",
      message: "The radio's USB connection failed while reading. Check the cable and that the radio is on, then " +
      "connect again. (" + r.message + ")" };
  }
  return { ok: false, title: ERRORS[r.kind] || "Could not read the radio", message: r.message };
}

// Open the radio, read it with tools/fvread.py, close it. Used by section 8's panel and by step 1's "Fill from my
// radio". With step 1's values (form), the result also carries step 9's pass / fail rows (tools/fvwrite.py check).
// Resolves with { ok: true, radio[, check] } or { ok: false, title, message }; never throws, never writes.
export async function readRadio(progress, form) {
  const res = await session({ cmd: "read", form: form ? JSON.stringify(form) : null }, assertReadOnly, progress);
  if (!res.ok) return res;
  if (!res.result.ok) return readFailure(res);
  return { ok: true, radio: res.result.radio, check: res.result.check || null, checkError: res.result.check_error || null };
}

// Step 6, first half: read the radio (READ ONLY) and plan the write (tools/fvwrite.py plan). Resolves with
// { ok: true, plan } - plan.changes is every field old -> new, plan.steps the (offset, byte) list - or a failure.
export async function planWrite(form, progress) {
  const res = await session({ cmd: "plan", form: JSON.stringify(form) }, assertReadOnly, progress);
  if (!res.ok) return res;
  if (!res.result.ok) {
    if (res.result.kind === "values" || res.result.kind === "foreign") {
      return { ok: false, title: "These values cannot be written", message: res.result.message };
    }
    return readFailure(res);
  }
  return { ok: true, plan: res.result.plan };
}

// Step 6, second half: carry out a plan the user confirmed. The gate is built from the plan's own steps before the
// port is opened (a plan that writes outside the wizard's store map is refused here, nothing opened). Resolves with
// tools/fvwrite.py execute()'s result ({ ok, kind, message, written, total, state, recovery, ... }) plus `sent`, or
// a session failure. progress(i, n) as the bytes go.
export async function writePlan(plan, progress) {
  let gate;
  try {
    gate = writeGuard(plan.steps);
  } catch (e) {
    return { ok: false, kind: "refused", title: "A write was refused", message: e.message, written: 0 };
  }
  if (!plan.steps.length) return { ok: true, kind: "done", written: 0, total: 0, message: "Nothing to write." };
  const res = await session({ cmd: "write", plan: JSON.stringify(plan) }, gate,
    (p) => { if (typeof p === "object") progress(p.i, p.n); }, WRITE_MS);
  if (!res.ok) {
    const opened = res.timeout || res.title === "The page broke";      // the worker had the port: bytes may have gone
    return Object.assign(res, { kind: opened ? "interrupted" : "not_started", written: opened ? null : 0,
      recovery: opened ? RECOVER_JS : "",
      message: res.message + (opened ? " The radio may be partly written." : " Nothing was written.") });
  }
  return Object.assign(res.result, { sent: res.sent });
}

// Step 7 over USB, first half: read channels 500-999 and the group names (READ ONLY, twice per window) and plan the
// byte writes (web/py/fvusbch.py plan). Resolves with the worker's { ok, plan, writes, seconds, changed, groups, ... }
// or a failure. progress(text) while it reads.
export async function planChannels(req, progress) {
  const res = await session({ cmd: "chplan", req: JSON.stringify(req) }, assertReadOnly,
    (p) => progress(typeof p === "object" ? p.text || "" : p), WRITE_MS);
  if (!res.ok) return res;
  if (!res.result.ok) {
    if (res.result.kind === "values") return { ok: false, title: "These channels cannot be written", message: res.result.message };
    return readFailure(res);
  }
  return res.result;
}

// Step 7 over USB, second half: write the confirmed plan (revert: its undo) behind storeGuard, built from the plan's
// own writes before the port is opened. Resolves with fvusbch.write's result ({ ok, kind: done | stopped | mismatch
// | refused | link, sent, lost, done, todo, journal, mismatch }) plus `sent_lines`, or a session failure.
// progress(i, n) per byte. stopChannels() asks the running write to end before its next byte.
export async function writeChannels(plan, revert, progress) {
  let gate;
  try {
    gate = storeGuard(plan.writes, !!revert);
  } catch (e) {
    return { ok: false, kind: "refused", title: "A write was refused", message: e.message, journal: "" };
  }
  const res = await session({ cmd: "chwrite", plan: JSON.stringify(plan), revert: !!revert }, gate,
    (p) => { if (typeof p === "object" && p.n) progress(p.i, p.n); }, WRITE_MS * 4);
  if (!res.ok) return Object.assign(res, { kind: "interrupted", journal: "" });
  return Object.assign(res.result, { sent_lines: res.sent });
}

export function stopChannels() {
  if (worker && busy) worker.postMessage({ cmd: "chstop" });
}

const RECOVER_JS = "Read the radio again in step 9, then press Write over USB again: it writes only what is still " +
  "different. To put the radio back exactly as it was: Menu 810 and the backup you saved with Menu 800 in step 2.";

// step 9 compares with step 1's values when there are any (wizard.js tells this panel where to find them)
let formSource = () => null;
export function setCheckForm(fn) { formSource = fn; }

// Step 8's table: every value entered in step 1 against what the radio holds.
function showCheck(r) {
  const tb = $("rp-check-rows");
  tb.textContent = "";
  const rows = r.check || [];
  for (const x of rows) {
    const tr = document.createElement("tr");
    tr.className = x.ok ? "pass" : "fail";
    for (const t of [x.ok ? "PASS" : "FAIL", x.field, x.want, x.got]) {
      const td = document.createElement("td");
      td.textContent = String(t);
      tr.appendChild(td);
    }
    tb.appendChild(tr);
  }
  const bad = rows.filter((x) => !x.ok).length;
  $("rp-check").hidden = !rows.length;
  $("rp-check-sum").textContent = r.checkError ? "Step 1's values could not be compared: " + r.checkError
    : !rows.length ? "Fill in step 1 to compare the radio with your values."
    : bad ? `${bad} of ${rows.length} FAIL: the radio does not hold what step 1 says. Write over USB again (step 6), ` +
      "or use the settings file." : `All ${rows.length} PASS: the radio holds every value from step 1.`;
  $("rp-check-sum").className = "note " + (rows.length ? (bad ? "fail" : "pass") : "");
}

async function connect() {
  $("rp-error").hidden = true;
  const r = await readRadio(state, formSource());
  if (r.ok) {
    show(r.radio);
    showCheck(r);
    state("read at " + new Date().toLocaleTimeString() + ". Nothing was written to the radio.");
  } else {
    fail(r.title, r.message);
  }
}

if (!hasSerial) {
  buttons(true);
  fail("This browser cannot talk to the radio",
    window.isSecureContext
      ? "It has no WebSerial. Firefox and Safari do not offer it; use Chrome or Edge on a desktop computer. " +
        "Everything else on this page works without it."
      : "WebSerial needs a secure page (https or localhost). Open this page over https.");
} else {
  $("rp-connect").addEventListener("click", connect);
}
