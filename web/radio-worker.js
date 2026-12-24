// radio-worker.js - Pyodide for the "Your radio now" panel, the wizard's backup file (check it, write the new
// settings into a copy: tools/fvd74.py) and step 6's USB write (tools/fvwrite.py), separate from the patcher's worker
// so the patch flow is untouched. It runs tools/fvread.py, tools/fvd74.py and tools/fvwrite.py (with fkcat.py,
// fvmenu.py, frankcfg.py, fvfav.py) verbatim; the SerialPort itself stays on the page (radio.js), and every byte
// goes through it - and through its gate, read-only unless the user confirmed a write plan - by message.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
import { loadPyodide } from "./vendor/pyodide/pyodide.mjs";

const TOOLS = "/fv/tools";
// Every file this worker fetches: eight tool scripts (fvstore.py: step 7's USB write; it imports fvchan and fkcat), verbatim copies of tools/ (web/tools/sync-payload.sh),
// and the transport glue. Nothing else.
const TOOL_FILES = ["fkcat.py", "fvmenu.py", "frankcfg.py", "fvfav.py", "fvread.py", "fvd74.py", "fvwrite.py",
  "fvstore.py"];
const OUT = "/fv/work/settings.d74";

let py = null;
let fvradio = null;
let seq = 0;
const pending = new Map();

function say(type, extra) {
  self.postMessage(Object.assign({ type }, extra || {}));
}

// One request to the page's serial link; resolves with its answer. Python waits on it with run_sync.
function link(op, arg) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    say("serial", { id, op, arg });
  });
}

const bridge = {
  write: (text) => link("write", text),
  readUntil: (ms) => link("readUntil", ms),
  drain: (ms) => link("drain", ms),
  reset: () => link("reset", 0),
};

async function grab(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return new Uint8Array(await r.arrayBuffer());
}

async function boot() {
  py = await loadPyodide({ indexURL: "./vendor/pyodide/", stdout: () => {}, stderr: () => {} });
  py.FS.mkdirTree(TOOLS);
  py.FS.mkdirTree("/fv/work");
  for (const f of TOOL_FILES) py.FS.writeFile(`${TOOLS}/${f}`, await grab(`payload/tools/${f}`));
  py.FS.writeFile(`${TOOLS}/fvradio.py`, await grab("py/fvradio.py"));
  py.FS.writeFile(`${TOOLS}/fvchan.py`, await grab("py/fvchan.py"));
  py.FS.writeFile(`${TOOLS}/fvusbch.py`, await grab("py/fvusbch.py"));
  py.runPython(`import sys\nsys.path.insert(0, "${TOOLS}")`);
  fvradio = py.pyimport("fvradio");
}

async function read(m) {
  if (!fvradio) await boot();
  // callPromising: the call runs on a stack that run_sync may suspend (JavaScript Promise Integration).
  const res = await fvradio.read.callPromising(bridge, m.form || null);
  say("result", { result: JSON.parse(res) });
}

// Step 6 over USB: "plan" reads and plans (fvwrite.plan, read-only guard); "write" carries out the plan the user
// confirmed (fvwrite.execute). The page has already put the matching gate on its side of the port.
async function plan(m) {
  if (!fvradio) await boot();
  const res = await fvradio.write_plan.callPromising(bridge, m.form);
  say("result", { result: JSON.parse(res) });
}

async function write(m) {
  if (!fvradio) await boot();
  const progress = (i, n) => say("progress", { i, n });
  const res = await fvradio.write.callPromising(bridge, m.plan, progress);
  say("result", { result: JSON.parse(res) });
}

// The wizard's backup: checked, or edited into a new file, in memory. The bytes come back to the page and the copy
// in Pyodide's (in-memory) filesystem is deleted at once.
async function d74(m) {
  if (!fvradio) await boot();
  let res;
  if (m.op === "inspect") {
    res = JSON.parse(fvradio.d74_inspect(new Uint8Array(m.buf)));
  } else {
    res = JSON.parse(fvradio.d74_edit(new Uint8Array(m.buf), JSON.stringify(m.form), OUT));
    if (res.ok) {
      const bytes = py.FS.readFile(OUT);
      py.FS.unlink(OUT);
      self.postMessage({ type: "d74-result", id: m.id, result: res, bytes }, [bytes.buffer]);
      return;
    }
  }
  say("d74-result", { id: m.id, result: res });
}

// Step 7: the channels import (web/py/fvchan.py). Stateless: every change on the page sends the whole request; with
// `make` the finished .d74 comes back as bytes and the copy in Pyodide's filesystem is deleted at once.
const CH_OUT = "/fv/work/channels.d74";
async function chan(m) {
  if (!fvradio) await boot();
  const fvchan = py.pyimport("fvchan");
  const base = m.buf ? new Uint8Array(m.buf) : undefined;          // undefined reaches Python as None (null does not)
  const res = JSON.parse(fvchan.web(JSON.stringify(m.req), base, m.make && base ? CH_OUT : undefined));
  if (res.written) {
    const bytes = py.FS.readFile(CH_OUT);
    py.FS.unlink(CH_OUT);
    self.postMessage({ type: "chan-result", id: m.id, result: res, bytes }, [bytes.buffer]);
    return;
  }
  say("chan-result", { id: m.id, result: res });
}

// Step 7 over USB (web/py/fvusbch.py): "chplan" reads channels 500-999 and the group names (read-only gate on the
// page) and plans; "chwrite" writes the confirmed plan, or with revert its undo, behind the page's storeGuard.
// "chstop" (sent while chwrite runs: Python is suspended on the port, so this handler still runs) ends the write
// before its next byte; the result says how far it got and the journal holds every byte sent.
let stopFlag = false;
async function chplan(m) {
  if (!fvradio) await boot();
  const res = await py.pyimport("fvusbch").plan.callPromising(bridge, m.req, (s) => say("progress", { text: s }));
  say("result", { result: JSON.parse(res) });
}

async function chwrite(m) {
  if (!fvradio) await boot();
  stopFlag = false;
  const progress = (i, n) => say("progress", { i, n });
  const res = await py.pyimport("fvusbch").write.callPromising(bridge, m.plan, !!m.revert, progress, () => stopFlag);
  say("result", { result: JSON.parse(res) });
}

self.onmessage = async (ev) => {
  const m = ev.data;
  if (m.cmd === "chstop") { stopFlag = true; return; }
  if (m.cmd === "serial-reply") {
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.error) p.reject(new Error(m.error));
    else p.resolve(m.value);
    return;
  }
  try {
    if (m.cmd === "read") await read(m);
    else if (m.cmd === "plan") await plan(m);
    else if (m.cmd === "write") await write(m);
    else if (m.cmd === "d74") await d74(m);
    else if (m.cmd === "chan") await chan(m);
    else if (m.cmd === "chplan") await chplan(m);
    else if (m.cmd === "chwrite") await chwrite(m);
  } catch (e) {
    if (m.cmd === "chan") say("chan-result", { id: m.id, result: { ok: false, crash: true,
      message: String(e && e.message ? e.message : e) } });
    else if (m.cmd === "d74") say("d74-result", { id: m.id, result: { ok: false, crash: true,
      message: String(e && e.message ? e.message : e) } });
    else say("crash", { message: String(e && e.message ? e.message : e) });
  }
};
