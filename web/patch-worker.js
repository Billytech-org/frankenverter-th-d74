// patch-worker.js - Pyodide lives here, so the page never freezes and the firmware never touches the
// main thread's heap for longer than it takes to hand the ArrayBuffer over.
//
// It fetches the tools and the payload once, writes them into Pyodide's in-memory filesystem, and then
// calls fvweb.py. Every refusal comes back as a message; nothing is rewritten in JavaScript.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
import { loadPyodide } from "./vendor/pyodide/pyodide.mjs";

// The tools live beside the manifest, exactly as web/payload/ is laid out and exactly as the native
// tests run them, so there is one layout and not two.
const PAYLOAD = "/fv/payload";
const TOOLS = PAYLOAD + "/tools";
const WORK = "/fv/work";

// Every file this page will ever fetch. Listed here so the set is auditable at a glance: five tool
// scripts, the payload files (the standard ARM patch, the same with Sky Command, the DSP module, the build record),
// one orchestration script. No firmware, no telemetry, no CDN.
const TOOL_FILES = ["fvupdater.py", "fvseg.py", "armpatch.py", "armfw.py", "fvlogo.py"];   // fvupdater imports fvlogo (--img)
const PAYLOAD_FILES = ["patch.json", "patch.bin", "fv_hook.out", "BUILD.json",
  "sky/patch.json", "sky/patch.bin"];

let py = null;
let fvweb = null;

function say(type, extra) {
  self.postMessage(Object.assign({ type }, extra || {}));
}

async function grab(url) {
  // Deliberately the default cache mode: `force-cache` would hand a user a stale payload after a
  // rebuild, since these filenames do not carry a hash. If the payload is ever served from a CDN,
  // fingerprint the names instead of weakening this.
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return new Uint8Array(await r.arrayBuffer());
}

async function boot() {
  say("stage", { text: "loading CPython (Pyodide, about 13 MB; cached after the first time)" });
  py = await loadPyodide({ indexURL: "./vendor/pyodide/", stdout: () => {}, stderr: () => {} });
  py.FS.mkdirTree(TOOLS);
  py.FS.mkdirTree(PAYLOAD + "/sky");
  py.FS.mkdirTree(WORK);

  say("stage", { text: "loading the patch tools and the payload" });
  for (const f of TOOL_FILES) {
    py.FS.writeFile(`${TOOLS}/${f}`, await grab(`payload/tools/${f}`));
  }
  for (const f of PAYLOAD_FILES) {
    py.FS.writeFile(`${PAYLOAD}/${f}`, await grab(`payload/${f}`));
  }
  py.FS.writeFile("/fv/fvweb.py", await grab("py/fvweb.py"));

  py.runPython(`import sys\nsys.path.insert(0, "/fv")`);
  fvweb = py.pyimport("fvweb");
  const info = JSON.parse(fvweb.js_setup(TOOLS, PAYLOAD, WORK));
  say("ready", { info });
}

async function patch(buf, rxOnly, waivers, sky) {
  const bytes = new Uint8Array(buf);
  const progress = (line) => say("stage", { text: String(line), log: true });
  let res;
  try {
    res = JSON.parse(fvweb.js_patch(bytes, rxOnly, progress, waivers, sky));
  } catch (e) {
    // A Python-level crash rather than a refusal: say so plainly instead of pretending it was a refusal.
    say("crash", { message: String(e && e.message ? e.message : e) });
    return;
  }
  if (!res.ok) {
    try { fvweb.js_cleanup(); } catch (e) { /* nothing to clean */ }
    say("refused", { stage: res.stage, message: res.message, hint: res.hint || "" });
    return;
  }
  const exe = py.FS.readFile(res.out_path);
  const log = py.FS.readFile(res.log_path);
  fvweb.js_cleanup();
  say("done", { sha256: res.sha256, size: res.size, version: res.version, exe, log },
      );
}

self.onmessage = async (ev) => {
  const m = ev.data;
  try {
    if (m.cmd === "boot") await boot();
    else if (m.cmd === "patch") await patch(m.buf, !!m.rxOnly, m.waivers || [], !!m.sky);
  } catch (e) {
    say("crash", { message: String(e && e.stack ? e.stack : e) });
  }
};
