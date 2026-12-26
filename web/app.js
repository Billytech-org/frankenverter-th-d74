// app.js - the page. It owns the waiver gate, the file picker and the downloads; all the real work
// happens in patch-worker.js, which runs the project's own Python tools under Pyodide.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
const $ = (id) => document.getElementById(id);

const WAIVERS = {
  w1: "1 - Licence and operating responsibility",
  w2: "2 - Damage, warranty and recovery",
  w3: "3 - Copyright and patents (incl. US 8,359,197, active to 2028-05-20)",
  w4: "4 - Your install is your responsibility (own risk, no support; FrankenVerter Personal-Use Licence 1.0 read and accepted)",
};

const state = {
  ready: false,
  running: false,
  file: null,
  backup: null,      // the backup the wizard checked in step 2 (web/wizard.js): { name, size }. The backup gate.
  accepted: {},      // id -> ISO timestamp of the tick that is currently standing
  urls: [],
};

// ------------------------------------------------------------------------------------ the gate

function gate() {
  const missing = [];
  for (const id of Object.keys(WAIVERS)) {
    if (!$(id).checked) missing.push(`waiver ${id.slice(1)}`);
  }
  if (!state.backup) missing.push("a checked backup of your radio (step 2)");
  if (!state.file) missing.push("your firmware file");
  if (!state.ready) missing.push("the patch tools to finish loading");
  const ok = missing.length === 0 && !state.running;
  $("go").disabled = !ok;
  $("gate").classList.toggle("clear", missing.length === 0);
  if (state.running) {
    $("gate").firstChild.textContent = "Working. ";
    $("gate-list").textContent = "this takes a few minutes; the tab stays usable";
  } else if (missing.length) {
    $("gate").firstChild.textContent = "Waiting for: ";
    $("gate-list").textContent = missing.join(", ");
  } else {
    $("gate").firstChild.textContent = "Ready — ";
    $("gate-list").textContent = "all four waivers accepted, your backup checked and a file chosen.";
  }
  return ok;
}

for (const id of Object.keys(WAIVERS)) {
  $(id).addEventListener("change", (e) => {
    // Each tick is recorded with its own time; untick and the record goes with it. The four are
    // independent by construction - there is no code path here that sets more than one.
    if (e.target.checked) state.accepted[id] = new Date().toISOString();
    else delete state.accepted[id];
    $(id + "-box").classList.toggle("on", e.target.checked);
    gate();
  });
}

// Step 2 of the wizard: the Patch button waits for a backup that passed the check (docs/WIZARD.md, W3). wizard.js
// says so with this event, and says so again (null) when the backup is removed or fails.
document.addEventListener("fv-backup", (e) => {
  state.backup = e.detail && e.detail.ok ? { name: e.detail.name, size: e.detail.size } : null;
  gate();
});

$("file").addEventListener("change", (e) => {
  state.file = e.target.files && e.target.files[0] ? e.target.files[0] : null;
  $("file-note").textContent = state.file
    ? `${state.file.name} - ${state.file.size.toLocaleString()} bytes, read in this tab only.`
    : "Choose your TH-D74_V111_e.exe. It is read in this tab and goes nowhere else.";
  gate();
});

// Sky Command transmits commands to an HF station, so it and "receive only" exclude each other (fvweb.py refuses the pair too).
$("sky").addEventListener("change", () => { if ($("sky").checked) $("rxonly").checked = false; $("sky-info").hidden = !$("sky").checked; });
$("rxonly").addEventListener("change", () => { if ($("rxonly").checked) { $("sky").checked = false; $("sky-info").hidden = true; } });

// ------------------------------------------------------------------------------------ the worker

const worker = new Worker(new URL("./patch-worker.js", import.meta.url), { type: "module" });
const log = (line) => { $("log").textContent += line + "\n"; $("log").scrollTop = 1e9; };

let started = 0, ticker = null;

worker.onmessage = (ev) => {
  const m = ev.data;
  if (m.type === "stage") {
    $("stage").textContent = m.text;
    if (m.log) log(m.text);
    const n = (Number($("bar-in").dataset.n || 0) + 1);
    $("bar-in").dataset.n = n;
    $("bar-in").style.width = Math.min(92, 8 + n * 7) + "%";
  } else if (m.type === "ready") {
    state.ready = true;
    $("file").disabled = false;
    $("stage").textContent = "ready";
    const i = m.info;
    $("pv-python").textContent = "CPython " + i.python + " on Pyodide (WebAssembly)";
    $("pv-firmware").textContent = i.firmware || "(unspecified)";
    $("pv-target").textContent =
      `${i.firmware} - FIRMWARE word sums CA 0x${(i.fw_ca >>> 0).toString(16).toUpperCase().padStart(4, "0")}` +
      ` / CB 0x${(i.fw_cb >>> 0).toString(16).toUpperCase().padStart(4, "0")}, ${i.sites} patch sites`;
    $("pv-patchbin").textContent = i.patch_bin_sha256;
    $("pv-skybin").textContent = i.sky ? i.sky.patch_bin_sha256 : "(not in this payload)";
    $("sky").disabled = !i.sky;
    $("pv-hook").textContent = i.fv_hook_sha256;
    $("pv-commit").textContent = i.commit ? i.commit + (i.tree_clean === false ? " (with uncommitted changes)" : "") : "(no build record)";
    $("pv-ambe2").textContent = i.ambe2 === true ? "included (US 8,359,197 - see waiver 3)" : i.ambe2 === false ? "not included" : "(no build record)";
    $("pv-cs").textContent = i.callsigns === "none" ? "empty - caller ID shows the DMR id" : (i.callsigns || "(no build record)");
    gate();
  } else if (m.type === "refused") {
    finish();
    $("err-title").textContent = `Refused by ${m.stage}`;
    $("err-msg").textContent = m.message;
    $("err-hint").textContent = m.hint || "";
    $("err-hint").hidden = !m.hint;
    $("error").hidden = false;
    log(`REFUSED (${m.stage}): ${m.message}`);
  } else if (m.type === "crash") {
    finish();
    $("err-title").textContent = "The patcher broke";
    $("err-msg").textContent = m.message;
    $("err-hint").textContent =
      "This is a fault in the page, not a refusal by the tools, and it is not a diagnosis of your file. " +
      "Nothing was written. Nothing was sent anywhere: there is no error reporting here either.";
    $("err-hint").hidden = false;
    $("error").hidden = false;
    log("CRASH: " + m.message);
  } else if (m.type === "done") {
    finish();
    const name = (state.file.name.replace(/\.exe$/i, "") || "TH-D74") +
      (state.sky ? "_FRANK_SKY.exe" : state.rxOnly ? "_FRANK_RX.exe" : "_FRANK.exe");
    offer($("dl-exe"), m.exe, name, "application/octet-stream");
    offer($("dl-log"), m.log, name.replace(/\.exe$/i, "") + "_build-record.txt", "text/plain");
    $("done-msg").textContent =
      `${name} - ${m.size.toLocaleString()} bytes, sha256 ${m.sha256}. Built from your ${m.version.trim()} ` +
      `firmware. Every segment of it was decoded again and checked before this download was offered.`;
    $("done").hidden = false;
    $("bar-in").style.width = "100%";
    document.dispatchEvent(new CustomEvent("fv-patched"));
    log("sha256 " + m.sha256);
  }
};

function offer(a, bytes, name, mime) {
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  state.urls.push(url);
  a.href = url;
  a.download = name;
}

function finish() {
  state.running = false;
  if (ticker) { clearInterval(ticker); ticker = null; }
  gate();
}

// ------------------------------------------------------------------------------------ the run

$("go").addEventListener("click", async () => {
  if (!gate()) return;
  state.running = true;
  for (const u of state.urls) URL.revokeObjectURL(u);
  state.urls = [];
  $("error").hidden = true;
  $("done").hidden = true;
  $("progress").hidden = false;
  $("log-box").open = true;
  $("bar-in").dataset.n = 0;
  $("log").textContent = "";
  gate();

  state.sky = $("sky").checked;             // what THIS run builds, whatever is ticked while it runs
  state.rxOnly = $("rxonly").checked;
  started = Date.now();
  ticker = setInterval(() => {
    $("elapsed").textContent = `${Math.round((Date.now() - started) / 1000)} s elapsed`;
  }, 1000);

  // The acceptance record that goes into the build record the user downloads.
  const waivers = Object.keys(WAIVERS)
    .filter((id) => $(id).checked)
    .map((id) => `  [accepted ${state.accepted[id]}]  ${WAIVERS[id]}`);
  waivers.push("  Each box was ticked separately; the page offers no \"accept all\".");
  waivers.push("  Accepting a waiver reduces risk. It is not immunity, and it is not legal advice.");

  log(`reading ${state.file.name} (${state.file.size.toLocaleString()} bytes) in this tab`);
  const buf = await state.file.arrayBuffer();
  worker.postMessage({ cmd: "patch", buf, rxOnly: state.rxOnly, sky: state.sky, waivers }, [buf]);
});

gate();
worker.postMessage({ cmd: "boot" });
