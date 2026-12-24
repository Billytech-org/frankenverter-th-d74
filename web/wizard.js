// wizard.js - the install wizard's own steps (docs/WIZARD.md, W3, W4): 1 your details, 2 the backup (and the Patch
// button's backup gate), 4 and 5 are instructions, 6 the write over USB and the settings file, 7 channels import, 8 the hotspot sheet.
//
// The radio is reached only through radio.js: "Fill from my radio" and step 6's plan are its read-only path (W2);
// step 6's write is radio.js writePlan, the one session with a write gate, and only after the user has seen every
// change old -> new and confirmed it. Step 8 compares the radio with step 1 (radio.js setCheckForm).
// The backup is checked, and the settings file made, by tools/fvd74.py under Pyodide (radio.js backupFile); the
// checks in this file are for the user's convenience while typing, and the Python checks every value again.
// Everything the user types or picks stays in this tab's memory: no storage, no upload, no request.
//
// SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
import { readRadio, backupFile, channelsFile, hasSerial, planWrite, writePlan, radioBusy, setCheckForm, planChannels,
  writeChannels, stopChannels } from "./radio.js";

const $ = (id) => document.getElementById(id);

const W = {
  backup: null,      // { name, size, bytes: Uint8Array, info } after step 2's check passed
  form: null,        // step 1's values when they are all valid, in the shape tools/fvd74.py values() takes
  registry: null,    // Map id -> call sign, from the RadioID files the user picked (optional)
  registryNames: [],
  fileUrl: null,
  plan: null,        // step 6 over USB: the plan read from the radio for exactly W.form, until it is written or dropped
  planKey: "",
};

// ------------------------------------------------------------------------------------ step 1: the rules
// The same limits as the tools: fvmenu.mycall_entry (Menu 610's editor), frankcfg (ids), fvfav.Fav (favourites).
const CALL_KEYS = /^[A-Z0-9/\- ]{1,8}$/;                    // the call-sign editor's keys (fvmenu.CALL_OK)
const CALL_SHAPE = /^[A-Z0-9]{1,4}[0-9][A-Z0-9]{0,3}[A-Z]$/;   // a prefix with a digit, then a suffix ending in a letter
const MEMO_OK = /^[ -~]{0,4}$/;
const M17_OK = /^[A-Z0-9/.\- ]{1,8}$/;
const ID_MAX = 0xffffff, NXDN_MAX = 0xffff;
const FAV = {                                               // fvfav.MODES / MAXV
  DMR: { lo: 1, hi: 0xffffff, what: "talkgroup" },
  P25: { lo: 1, hi: 0xffff, what: "talkgroup (reflector)" },
  NXDN: { lo: 1, hi: 0xffff, what: "talkgroup (reflector)" },
  YSF: { lo: 0, hi: 99, what: "DG-ID" },
  WX: { lo: 0, hi: 99999, what: "WIRES-X room" },
  M17: { what: "destination" },
};
const FAV_MAX = 8, LABEL_MAX = 10;

const digits = (s) => (/^[0-9]+$/.test(s) ? Number(s) : NaN);

function favRows() {
  return [...$("d-favs").querySelectorAll("tr")].map((tr) => ({
    tr,
    mode: tr.querySelector("select").value,
    value: tr.querySelector("input.fv").value.trim().toUpperCase(),
    label: tr.querySelector("input.fl").value,
  }));
}

// Read the form; returns { raw, errors: [{ id, text }], warnings: [text] }.
function collect() {
  const errors = [], warnings = [];
  const val = (id) => $(id).value.trim();
  const call = val("d-call").toUpperCase();
  const memo = $("d-memo").value.replace(/ +$/, "");
  if (!call) errors.push({ id: "d-call", text: "Call sign: needed. Without one the radio will not transmit at all." });
  else if (!CALL_KEYS.test(call)) errors.push({ id: "d-call", text: "Call sign: only A-Z, 0-9, / and -, at most 8 (what Menu 610's editor takes)." });
  else if (!CALL_SHAPE.test(call)) errors.push({ id: "d-call", text: `Call sign: "${call}" does not look like a call sign (letters and digits, a digit, ending in a letter: N0CALL).` });
  if (!MEMO_OK.test(memo)) errors.push({ id: "d-memo", text: "Memo: at most 4 printable characters." });

  const dmrS = val("d-dmr"), p25S = val("d-p25"), nxS = val("d-nxdn"), ccS = val("d-cc");
  const dmr = digits(dmrS), p25 = digits(p25S), nx = digits(nxS), cc = digits(ccS);
  if (!dmrS) errors.push({ id: "d-dmr", text: "DMR id: needed (your RadioID number)." });
  else if (!(dmr >= 1 && dmr <= ID_MAX)) errors.push({ id: "d-dmr", text: "DMR id: a number from 1 to 16777215." });
  else if (dmrS.length !== 7) warnings.push("DMR id: RadioID's DMR ids have 7 digits; check it.");
  if (p25S && !(p25 >= 1 && p25 <= ID_MAX)) errors.push({ id: "d-p25", text: "P25 id: a number from 1 to 16777215, or empty to use the DMR id." });
  if (nxS && !(nx >= 1 && nx <= NXDN_MAX)) errors.push({ id: "d-nxdn", text: "NXDN id: a number from 1 to 65535 (NXDN ids are 16 bits)." });
  else if (nxS && dmr >= 1 && nx === (dmr & 0xffff)) {
    errors.push({ id: "d-nxdn", text: `NXDN id: ${nx} is your DMR id cut to 16 bits. That is not an NXDN id; it is whoever ` +
      "else holds that number. NXDN ids are issued from their own range." });
  }
  if (!nxS) warnings.push("NXDN id: none given, so the radio keeps the one it has. A radio with none sends your DMR id's " +
    "low 16 bits, which belong to someone else: do not transmit NXDN until you have your own.");
  if (!(cc >= 0 && cc <= 15) || !ccS) errors.push({ id: "d-cc", text: "Colour code: 0 to 15 (1 is the usual)." });

  const favs = [];
  const seen = new Map();
  favRows().forEach((f, i) => {
    const n = i + 1, r = FAV[f.mode];
    let bad = null;
    if (f.mode === "M17") {
      if (!M17_OK.test(f.value) || !f.value.trim()) bad = "1-8 characters of A-Z 0-9 - / .";
    } else {
      const v = digits(f.value);
      if (!(v >= r.lo && v <= r.hi)) bad = `a ${r.what} from ${r.lo} to ${r.hi}`;
    }
    if (bad) errors.push({ id: f.tr.querySelector("input.fv"), text: `Favourite ${n} (${f.mode}): ${bad}.` });
    if (f.label.length > LABEL_MAX || /[^ -~]/.test(f.label)) {
      errors.push({ id: f.tr.querySelector("input.fl"), text: `Favourite ${n}: a label is at most ${LABEL_MAX} plain characters.` });
    }
    const key = f.mode + " " + (f.mode === "M17" ? f.value : String(digits(f.value))) + " " + f.label;
    if (!bad && seen.has(key)) errors.push({ id: f.tr.querySelector("input.fv"), text: `Favourite ${n} repeats favourite ${seen.get(key)}.` });
    seen.set(key, n);
    favs.push({ mode: f.mode, value: f.value, label: f.label });
  });

  const raw = {
    call, memo,
    entry: $("d-entry").value || null, dmr_id: dmrS, p25_id: p25S || null, nxdn_id: nxS || null,
    slot: Number($("d-slot").value), cc: ccS, favourites: favs.length ? favs : null,
  };
  if (Number($("d-slot").value) === 1) warnings.push("Timeslot 1 needs a duplex hotspot or a repeater; a simplex hotspot uses timeslot 2.");
  return { raw, errors, warnings, dmr, p25: p25S ? p25 : null, nx: nxS ? nx : null, call };
}

// The RadioID check (tools/idcheck.py's rule): every id must be in the registry and belong to this call sign.
function idcheck(c) {
  const out = [];
  if (!W.registry) return out;
  const look = [["DMR", c.dmr], ["P25", c.p25], ["NXDN", c.nx]];
  for (const [kind, id] of look) {
    if (!(id >= 1)) continue;
    const who = W.registry.get(id);
    if (who === undefined) {
      out.push({ cls: "warn", text: `${kind} ${id}: not in ${W.registryNames.join(", ")} - unissued, or the file is old.` });
    } else if (who !== c.call) {
      out.push({ cls: "bad", text: `${kind} ${id} belongs to ${who}, not ${c.call || "the call sign above"}.` });
    } else {
      out.push({ cls: "ok", text: `${kind} ${id} belongs to ${who}.` });
    }
  }
  return out;
}

function parseRegistry(text, map) {
  // RadioID user.csv / nxdn.csv ("RADIO_ID,CALLSIGN,..."), or a hotspot's DMRIds.dat ("id<TAB>call<TAB>name")
  let n = 0;
  for (const line of text.split(/\r?\n/)) {
    const f = line.split(line.includes("\t") ? "\t" : ",");
    const id = Number(f[0]);
    if (!f[1] || !/^[0-9]+$/.test(f[0].trim()) || !(id > 0)) continue;
    map.set(id, f[1].trim().toUpperCase());
    n++;
  }
  return n;
}

$("d-radioid").addEventListener("change", async (e) => {
  const files = [...(e.target.files || [])];
  W.registry = null;
  W.registryNames = [];
  if (files.length) {
    const map = new Map();
    let n = 0;
    for (const f of files) n += parseRegistry(await f.text(), map);
    W.registry = map;
    W.registryNames = files.map((f) => f.name);
    if (!n) W.registryNames = [files.map((f) => f.name).join(", ") + " (no ids found in it)"];
  }
  update();
});

// ------------------------------------------------------------------------------------ step 1: favourites rows

function addFav(f) {
  if ($("d-favs").children.length >= FAV_MAX) return;
  const tr = document.createElement("tr");
  const sel = document.createElement("select");
  for (const m of Object.keys(FAV)) {
    const o = document.createElement("option");
    o.value = m;
    o.textContent = m === "WX" ? "WIRES-X" : m;
    sel.appendChild(o);
  }
  sel.value = (f && f.mode) || "DMR";
  const v = document.createElement("input");
  v.className = "fv";
  v.autocomplete = "off";
  v.value = f ? String(f.value).trim() : "";
  const l = document.createElement("input");
  l.className = "fl";
  l.autocomplete = "off";
  l.maxLength = 16;
  l.value = (f && f.label) || "";
  const x = document.createElement("button");
  x.type = "button";
  x.className = "x";
  x.textContent = "remove";
  x.addEventListener("click", () => { tr.remove(); update(); });
  const td = (el) => { const t = document.createElement("td"); if (el) t.appendChild(el); return t; };
  tr.append(td(), td(sel), td(v), td(l), td(x));
  $("d-favs").appendChild(tr);
  update();
}

function setFavs(list) {
  $("d-favs").textContent = "";
  for (const f of list.slice(0, FAV_MAX)) addFav(f);
}

$("d-fav-add").addEventListener("click", () => addFav(null));
$("st-1").addEventListener("input", update);
$("st-1").addEventListener("change", update);

// ------------------------------------------------------------------------------------ filling step 1

function setVal(id, v) {
  if (v === null || v === undefined || v === "") return false;
  $(id).value = String(v);
  return true;
}

function fillFrom(src, onlyEmpty) {
  const got = [];
  const put = (id, v, what) => {
    if (onlyEmpty && $(id).value.trim() !== "") return;
    if (setVal(id, v)) got.push(what);
  };
  put("d-call", src.call, "call sign");
  if (src.call && (!onlyEmpty || !$("d-memo").value)) $("d-memo").value = src.memo || "";
  if (!onlyEmpty || !$("d-entry").value) setVal("d-entry", src.entry);
  put("d-dmr", src.dmr_id, "DMR id");
  put("d-p25", src.p25_id, "P25 id");
  put("d-nxdn", src.nxdn_id, "NXDN id");             // only an id set on its own: never the DMR id's low 16 bits
  if ((src.slot === 1 || src.slot === 2) && !onlyEmpty) { $("d-slot").value = String(src.slot); got.push("timeslot"); }
  if (src.cc !== null && src.cc !== undefined) put("d-cc", src.cc, "colour code");
  if (src.favourites && src.favourites.length && (!onlyEmpty || !$("d-favs").children.length)) {
    setFavs(src.favourites);
    got.push(`${src.favourites.length} favourite(s)`);
  }
  update();
  return got;
}

$("d-fill").addEventListener("click", async () => {
  $("d-fill-state").textContent = "reading the radio…";
  const r = await readRadio((t) => { $("d-fill-state").textContent = t; });
  if (!r.ok) {
    $("d-fill-state").textContent = `${r.title}: ${r.message}`;
    return;
  }
  const d = r.radio;
  const got = fillFrom({
    call: d.mycall.call, memo: d.mycall.memo, entry: d.mycall.selected, dmr_id: d.dmr_id, p25_id: d.p25_id,
    nxdn_id: d.nxdn_id, slot: d.slot, cc: null,
    favourites: d.favourites.map((f) => ({ mode: f.mode, value: f.dest, label: f.label })),
  }, false);
  $("d-fill-state").textContent = (got.length ? "Filled from the radio: " + got.join(", ") + "." : "The radio has none of these set.") +
    (d.nxdn_id ? "" : " It has no NXDN id of its own.") + " Nothing was written to the radio.";
});

if (!hasSerial) $("d-fill-state").textContent = "Needs Chrome or Edge on a computer (WebSerial). Type your details instead.";

// ------------------------------------------------------------------------------------ step 2: the backup

function backupGate(ok) {
  document.dispatchEvent(new CustomEvent("fv-backup", { detail: ok ? { ok: true, name: W.backup.name, size: W.backup.size } : { ok: false } }));
}

function li(parent, text, cls) {
  const x = document.createElement("li");
  x.textContent = text;
  if (cls) x.className = cls;
  parent.appendChild(x);
}

function showBackup(info, name, size) {
  $("b-name").textContent = `${name} - ${size.toLocaleString()} bytes, checked, kept in this tab's memory only`;
  $("b-version").textContent = `TH-D74 firmware ${info.version} (identity ${info.identity})`;
  const mc = info.mycall;
  $("b-610").textContent = mc.selected ? `entry ${mc.selected} in use: ${mc.call || "(blank)"}${mc.memo ? " /" + mc.memo : ""}` : "no entry selected";
  const ol = $("b-610-list");
  ol.textContent = "";
  mc.entries.forEach((e, k) => li(ol, (e.call || "-") + (e.memo ? " /" + e.memo : "") + (mc.selected === k + 1 ? "   (in use)" : "")));
  const st = { valid: "valid", absent: "none", bad: "fails its check", foreign: "NOT Frank's (in use)" };
  $("b-frank").textContent = info.frank
    ? `settings block ${st[info.v1]}, extension ${st[info.ext]}, favourites ${st[info.fav_state]}`
    : "none: this backup was made before Frank was installed (normal for a first install)";
  $("b-ids").textContent = [
    `DMR ${info.dmr_id || "-"}`, `slot ${info.slot || "-"}`, `P25 ${info.p25_id || "(the DMR id)"}`,
    `NXDN ${info.nxdn_id || "-"}`, `colour code ${info.cc === null || info.cc === undefined ? "-" : info.cc}`,
  ].join(", ");
  $("b-fav-note").textContent = info.favourites.length ? `${info.favourites.length} saved` : "none";
  const fl = $("b-favs");
  fl.textContent = "";
  for (const f of info.favourites) li(fl, f.row);
  const notes = $("b-notes");
  notes.textContent = "";
  for (const n of info.notes) li(notes, n, "warn");
  $("b-report").hidden = false;
}

$("b-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  W.backup = null;
  backupGate(false);
  $("b-report").hidden = true;
  $("b-error").hidden = true;
  invalidateFile();
  if (!f) {
    $("b-state").textContent = "No backup picked.";
    update();
    return;
  }
  $("b-state").textContent = `checking ${f.name} in this tab (the first time loads Python, about 13 MB)…`;
  const bytes = new Uint8Array(await f.arrayBuffer());
  const r = await backupFile("inspect", bytes);
  if ((e.target.files && e.target.files[0]) !== f) return;            // another file was picked meanwhile
  if (r.ok) {
    W.backup = { name: f.name, size: f.size, bytes, info: r.backup };
    showBackup(r.backup, f.name, f.size);
    $("b-state").textContent = "Backup checked. Step 3's Patch button no longer waits for it.";
    backupGate(true);
  } else {
    $("b-err-msg").textContent = (r.crash ? "The page could not check it (a fault in the page, not a verdict on your file): " : "") + r.message;
    $("b-error").hidden = false;
    $("b-state").textContent = "This file cannot be used. Pick the .d74 that Menu 800 saved.";
  }
  update();
});

$("b-use").addEventListener("click", () => {
  if (!W.backup) return;
  const i = W.backup.info;
  fillFrom({
    call: i.mycall.call, memo: i.mycall.memo, entry: null, dmr_id: i.dmr_id, p25_id: i.p25_id,
    nxdn_id: i.nxdn_id, slot: i.slot, cc: i.cc,
    favourites: i.favourites.map((f) => ({ mode: f.mode, value: f.value.trim(), label: f.label })),
  }, true);
});

// ------------------------------------------------------------------------------------ step 6: the settings file

function invalidateFile() {
  if (W.fileUrl) URL.revokeObjectURL(W.fileUrl);
  W.fileUrl = null;
  W.fileBytes = null;
  $("f-done").hidden = true;
  $("f-error").hidden = true;
  $("nav-6").textContent = "";
}

function stamp(d) {
  // the radio's own name for a save, month first: mmddyyyy_hhmmss.d74 (Menu 810 lists SETTINGS/DATA)
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}${p(d.getDate())}${d.getFullYear()}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}.d74`;
}

$("f-make").addEventListener("click", async () => {
  if (!W.form || !W.backup) return;
  invalidateFile();
  $("f-make").disabled = true;
  $("f-gate").textContent = "writing your details into a copy of the backup, then reading it back…";
  const form = W.form;
  const r = await backupFile("edit", W.backup.bytes, form);
  update();
  if (!r.ok) {
    $("f-err-msg").textContent = (r.crash ? "A fault in the page, not in your file: " : "") + r.message;
    $("f-error").hidden = false;
    return;
  }
  const name = stamp(new Date());
  W.fileBytes = r.bytes;                      // step 7 builds on this file when there is one
  W.fileUrl = URL.createObjectURL(new Blob([r.bytes], { type: "application/octet-stream" }));
  $("f-dl").href = W.fileUrl;
  $("f-dl").download = name;
  $("f-dl-name").textContent = name;
  const rep = r.report, v = rep.values, mc = v.mycall;
  $("f-summary").textContent = `${rep.changed} byte(s) of your backup changed, in ${rep.steps} write(s); the new file was ` +
    "read back and every value below is what it holds.";
  const rows = [
    ["Menu 610 My Callsign", `entry ${mc.selected} in use: ${mc.call}${mc.memo ? " /" + mc.memo : ""}`],
    ["DMR id (650)", v.dmr_id], ["P25 id (660)", v.p25_id || `uses the DMR id (${v.dmr_id})`],
    ["NXDN id (670)", v.nxdn_id || "none - do not transmit NXDN"], ["DMR timeslot (653)", v.slot],
    ["DMR colour code (652)", v.cc === null ? "-" : v.cc], ["Frank receive / transmit", `${v.rx ? "on" : "off"} / ${v.tx ? "on" : "off"}`],
    ["Favourites", v.favourites.length ? v.favourites.map((f) => f.row).join(" · ") : "none"],
  ];
  const dl = $("f-back");
  dl.textContent = "";
  for (const [k, x] of rows) {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = String(x);
    dl.append(dt, dd);
  }
  const notes = $("f-notes");
  notes.textContent = "";
  for (const n of rep.notes) li(notes, n, "warn");
  li(notes, `Copy ${name} to KENWOOD/TH-D74/SETTINGS/DATA/ on the card, then Menu 810 (step 5) and pick it. The radio restarts with it.`, "ok");
  $("f-offsets").textContent = rep.offsets.join(" ");
  $("f-done").hidden = false;
  $("nav-6").textContent = "✓ file made";
});

// ------------------------------------------------------------------------------------ step 6: over USB (W4)
// Two sessions. "Write over USB" reads the radio (read only) and shows the plan: every setting old -> new. Only the
// confirm button writes, and only that plan (radio.js builds the write gate from its steps). A plan is dropped when
// step 1 changes, after any write attempt, and on Cancel, so a write always follows a read made for these values.

function dropPlan() {
  W.plan = null;
  W.planKey = "";
  $("u-plan").hidden = true;
  $("u-ok").checked = false;
  $("u-confirm").disabled = true;
}

function usbReset() {
  dropPlan();
  $("u-error").hidden = true;
  $("u-done").hidden = true;
  $("u-state").textContent = "";
}

function usbError(title, msg, state, recovery) {
  $("u-err-title").textContent = title;
  $("u-err-msg").textContent = msg;
  const ul = $("u-err-state");
  ul.textContent = "";
  for (const x of state || []) li(ul, x, "warn");
  $("u-err-recover").textContent = recovery || "";
  $("u-error").hidden = false;
}

$("u-write").addEventListener("click", async () => {
  if (!W.form) return;
  usbReset();
  const form = W.form, key = JSON.stringify(form);
  const r = await planWrite(form, (t) => { if (typeof t === "string") $("u-state").textContent = t; });
  update();
  if (!r.ok) {
    $("u-state").textContent = "";
    usbError(r.title, r.message + " Nothing was written.");
    return;
  }
  if (key !== JSON.stringify(W.form)) { $("u-state").textContent = "Step 1 changed while reading; press Write over USB again."; return; }
  const p = r.plan;
  if (!p.steps.length) {
    $("u-state").textContent = "The radio already holds every value from step 1. Nothing to write; nothing was written.";
    $("nav-6").textContent = "✓ already set";
    return;
  }
  W.plan = p;
  W.planKey = key;
  $("u-state").textContent = "Read the radio. Nothing has been written yet.";
  $("u-plan-sum").textContent = `${p.changes.length} setting(s) change; ${p.steps.length} single-byte write(s), each ` +
    "checked against what the radio holds now and read back.";
  const tb = $("u-rows");
  tb.textContent = "";
  for (const c of p.changes) {
    const tr = document.createElement("tr");
    [[c.field, ""], [c.old, "old"], ["→", "arrow"], [c.new, "new"]].forEach(([t, cls]) => {
      const td = document.createElement("td");
      td.textContent = t;
      if (cls) td.className = cls;
      tr.appendChild(td);
    });
    tb.appendChild(tr);
  }
  const notes = $("u-notes");
  notes.textContent = "";
  for (const n of p.notes) li(notes, n, "warn");
  $("u-confirm").textContent = `Write these ${p.changes.length} change(s) to the radio`;
  $("u-plan").hidden = false;
});

$("u-ok").addEventListener("change", () => { $("u-confirm").disabled = !$("u-ok").checked || !W.plan; });
$("u-cancel").addEventListener("click", () => { dropPlan(); $("u-state").textContent = "Cancelled. Nothing was written."; });

$("u-confirm").addEventListener("click", async () => {
  const p = W.plan;
  if (!p || !$("u-ok").checked || W.planKey !== JSON.stringify(W.form)) { dropPlan(); return; }
  dropPlan();                                                  // one plan, one write: a retry reads the radio again
  $("u-state").textContent = "writing… do not transmit or touch the radio.";
  const r = await writePlan(p, (i, n) => { $("u-state").textContent = `writing ${i} of ${n}… do not transmit or touch the radio.`; });
  update();
  $("u-state").textContent = "";
  if (!r.ok) {
    usbError(r.title || "The write stopped", r.message, r.state, r.recovery);
    $("nav-6").textContent = "";
    return;
  }
  $("u-done-msg").textContent = r.message;
  const ul = $("u-done-state");
  ul.textContent = "";
  for (const x of r.state || []) li(ul, x, "ok");
  $("u-log").textContent = (r.log || []).join("\n");
  $("u-done").hidden = false;
  $("nav-6").textContent = "✓ written";
});

document.addEventListener("fv-radio-busy", () => update());
setCheckForm(() => W.form);

// ------------------------------------------------------------------------------------ step 7: the hotspot sheet

function sheet(c, valid) {
  const call = c.call || "your call sign";
  $("h-call").textContent = call;
  const info = W.backup && W.backup.info && W.backup.info.ext === "valid" ? W.backup.info : null;
  const nac = info ? info.nac : 0x293, ran = info ? info.ran : 1;
  const favs = (c.raw.favourites || []).filter((f) => f.value !== "");
  const of = (m) => favs.filter((f) => f.mode === m).map((f) => (m === "M17" ? f.value : String(digits(f.value))));
  const dash = (v) => (v === null || v === undefined || v === "" || Number.isNaN(v) ? "-" : String(v));
  const rows = [
    ["General", "Node Callsign", dash(c.call), `[General] Callsign=${dash(c.call)}`],
    ["General", "CCS7/DMR ID", dash(c.dmr), `[General] Id=${dash(c.dmr)}`],
    ["DMR", "DMR Color Code", dash(digits(c.raw.cc)), `[DMR] ColorCode=${dash(digits(c.raw.cc))}`],
    ["DMR", "(the radio's timeslot, Menu 653)", String(c.raw.slot), c.raw.slot === 2 ? "a simplex hotspot uses timeslot 2" : "needs a duplex hotspot"],
  ];
  if (of("DMR").length) rows.push(["DMR", "Talkgroups in your favourites", of("DMR").join(", "), "BrandMeister links them when you key up"]);
  if (of("YSF").length) rows.push(["YSF", "DG-IDs in your favourites", of("YSF").join(", "), "DGIdGateway: each needs a room (/etc/dgidgateway)"]);
  if (of("WX").length) rows.push(["YSF", "YSF Startup Host (WIRES-X room)", of("WX")[0], "YSFGateway [Network] Startup"]);
  rows.push(["P25", "P25 NAC", nac.toString(16).toUpperCase(), `[P25] NAC=${nac.toString(16).toUpperCase()}` + (info ? "" : " (Frank's default)")]);
  if (of("P25").length) rows.push(["P25", "P25 Startup Host", of("P25")[0], "P25Gateway [Network] Startup"]);
  rows.push(["NXDN", "NXDN ID", c.nx ? String(c.nx) : "- (none: your own NXDN id)", `[NXDN] Id=${c.nx ? c.nx : ""}`]);
  rows.push(["NXDN", "NXDN RAN", String(ran), `[NXDN] RAN=${ran}` + (info ? "" : " (Frank's default)")]);
  if (of("NXDN").length) rows.push(["NXDN", "NXDN Startup Host", of("NXDN")[0], "NXDNGateway [Network] Startup"]);
  if (of("M17").length) rows.push(["M17", "Destinations in your favourites", of("M17").join(", "), "M17Gateway"]);
  rows.push(["Modem", "RX Offset / TX Offset", "0 / 0 to start", "[Modem] RXOffset=0  TXOffset=0 - see below"]);
  const tb = $("h-rows");
  tb.textContent = "";
  for (const r of rows) {
    const tr = document.createElement("tr");
    r.forEach((x, i) => {
      const td = document.createElement("td");
      td.className = ["mode", "", "v", "ini"][i];
      td.textContent = x;
      tr.appendChild(td);
    });
    tb.appendChild(tr);
  }
  $("h-foot").textContent = (valid ? "From step 1's values" : "Step 1 is not complete yet: the dashes are missing values") +
    ", " + new Date().toISOString().slice(0, 10) + ". The ids are yours only if RadioID says so.";
}

$("h-print").addEventListener("click", () => {
  document.body.classList.add("print-sheet");
  window.print();
});
window.addEventListener("afterprint", () => document.body.classList.remove("print-sheet"));

// ------------------------------------------------------------------------------------ keeping it all current

let lastForm = "";

function update() {
  [...$("d-favs").querySelectorAll("tr")].forEach((tr, i) => { tr.firstChild.textContent = String(i + 1); });
  $("d-fav-add").disabled = $("d-favs").children.length >= FAV_MAX;
  const c = collect();
  const ids = idcheck(c);
  const bad = ids.filter((x) => x.cls === "bad");
  for (const el of $("st-1").querySelectorAll("input.bad")) el.classList.remove("bad");
  const errs = $("d-errors");
  errs.textContent = "";
  for (const e of c.errors) {
    const el = typeof e.id === "string" ? $(e.id) : e.id;
    if (el) el.classList.add("bad");
    li(errs, e.text, "bad");
  }
  for (const x of bad) li(errs, "RadioID: " + x.text + " Fix the id, or remove the RadioID file if it is out of date.", "bad");
  for (const w of c.warnings) li(errs, w);
  const chk = $("d-idcheck");
  chk.textContent = "";
  for (const x of ids) li(chk, x.text, x.cls);

  const valid = c.errors.length === 0 && bad.length === 0;
  W.form = valid ? c.raw : null;
  $("d-ok").hidden = !valid;
  $("d-ok").textContent = valid ? `Ready: ${c.call}, DMR ${c.dmr}` + (c.p25 ? `, P25 ${c.p25}` : "") +
    (c.nx ? `, NXDN ${c.nx}` : "") + `, timeslot ${c.raw.slot}.` : "";
  $("nav-1").textContent = valid ? "✓" : "";
  $("nav-2").textContent = W.backup ? "✓ checked" : "";

  const key = JSON.stringify(W.form);
  if (key !== lastForm) { lastForm = key; invalidateFile(); if (W.plan) usbReset(); }
  const usbMissing = [];
  if (!valid) usbMissing.push("step 1 complete");
  if (!hasSerial) usbMissing.push("Chrome or Edge on a computer (WebSerial)");
  $("u-write").disabled = usbMissing.length > 0 || radioBusy();
  $("u-gate").textContent = usbMissing.length ? "Waiting for: " + usbMissing.join(", ") : "";
  $("u-gate").classList.toggle("clear", !usbMissing.length);
  const missing = [];
  if (!valid) missing.push("step 1 complete");
  if (!W.backup) missing.push("a checked backup (step 2)");
  $("f-make").disabled = missing.length > 0;
  $("f-gate").textContent = missing.length ? "Waiting for: " + missing.join(", ") : "";
  $("f-gate").classList.toggle("clear", !missing.length);
  sheet(c, valid);
}

// ------------------------------------------------------------------------------------ step 7: channels import
// docs/CHANNELS_IMPORT.md. The files are read here and parsed by web/py/fvchan.py in the page's worker; every change
// sends the whole request again (fvchan.web is stateless). The channels go into a copy of the step-6 file when step 6
// made one, else of the step-2 backup. No radio port is used in this step.
const CH = { files: {}, order: [], off: new Set(), on: new Set(), merge: {}, names: {}, rows: [], url: null, csvUrl: null, seq: 0 };

function chBase() {
  return W.fileBytes || (W.backup && W.backup.bytes) || null;
}

function chReq() {
  const st = $("c-start").value.trim();
  return { files: CH.files, order: CH.order, off: [...CH.off], on: [...CH.on], merge: CH.merge, names: CH.names, start: st === "" ? null : Number(st),
    overwrite: $("c-overwrite").checked, analogue: $("c-analogue").checked };
}

function chDrop() {
  if (CH.url) URL.revokeObjectURL(CH.url);
  CH.url = null;
  $("c-done").hidden = true;
}

async function chRefresh() {
  chDrop();
  if (!Object.keys(CH.files).length) { $("c-work").hidden = true; return; }
  const seq = ++CH.seq;
  const r = await channelsFile(chReq(), chBase(), false);
  if (seq !== CH.seq) return;                 // a newer change is on its way
  const rep = $("c-report");
  rep.textContent = "";
  if (r.crash) { li(rep, "A fault in the page, not in your files: " + r.message, "bad"); return; }
  for (const [name, what] of r.files) li(rep, `${name}: ${what}`, what.startsWith("not read") ? "bad" : "ok");
  CH.rows = r.rows;
  CH.order = r.rows.map((x) => x.i);
  $("c-work").hidden = false;
  // groups
  const gb = $("c-groups");
  gb.textContent = "";
  for (const [zone, g] of Object.entries(r.zones)) {
    const tr = document.createElement("tr"), td = document.createElement("td"), tg = document.createElement("td");
    td.textContent = zone;
    const inp = document.createElement("input");
    Object.assign(inp, { type: "number", min: 0, max: 29, value: g === null ? "" : g });
    inp.addEventListener("change", () => { CH.merge[zone] = Number(inp.value); chRefresh(); });
    tg.append(inp);
    tr.append(td, tg);
    gb.append(tr);
  }
  const nb = $("c-gnames");
  nb.textContent = "";
  for (const x of r.group_names || []) {
    const tr = document.createElement("tr"), cells = [0, 1, 2, 3].map(() => document.createElement("td"));
    cells[0].textContent = x.group;
    const inp = document.createElement("input");
    Object.assign(inp, { type: "text", maxLength: 16, value: x.name, size: 18 });
    inp.dataset.group = x.group;
    inp.addEventListener("change", () => { CH.names[x.group] = inp.value; chRefresh(); });
    cells[1].append(inp);
    cells[2].textContent = x.old === null ? "" : x.old;
    cells[3].textContent = x.warnings.join("; ");
    if (x.warnings.length) cells[3].className = "warn";
    tr.append(...cells);
    nb.append(tr);
  }
  $("c-gerr").textContent = r.group_error || "";
  // channels
  const tb = $("c-rows");
  tb.textContent = "";
  r.rows.forEach((x, pos) => {
    const tr = document.createElement("tr");
    tr.draggable = true;
    tr.dataset.pos = pos;
    const cell = (t) => { const td = document.createElement("td"); td.textContent = t == null ? "" : String(t); tr.append(td); return td; };
    const use = document.createElement("input");
    use.type = "checkbox";
    use.checked = x.on;
    use.disabled = x.errors.length > 0;
    use.addEventListener("change", () => {
      if (use.checked) { CH.off.delete(x.i); CH.on.add(x.i); } else { CH.off.add(x.i); CH.on.delete(x.i); }
      chRefresh();
    });
    cell("").append(use);
    cell(x.number);
    cell(x.name).title = `${x.source_name} (${x.source})`;
    cell(x.rx); cell(x.tx === null ? "RX only" : x.tx); cell(x.mode === "DMR" ? "DMR (DV)" : x.mode); cell(x.route);
    cell(x.group);
    const mv = cell("");
    for (const [label, d] of [["↑", -1], ["↓", 1]]) {
      const b = document.createElement("button");
      Object.assign(b, { type: "button", textContent: label, className: "b2 small" });
      b.setAttribute("aria-label", d < 0 ? "move up" : "move down");
      b.addEventListener("click", () => chMove(pos, pos + d));
      mv.append(b);
    }
    const notes = [...x.errors.map((e) => "✖ " + e), ...x.warnings];
    if (x.replaces != null) notes.unshift(`replaces channel ${x.number} (${x.replaces || "no name"})`);
    cell(notes.join("; ")).className = x.errors.length ? "bad small" : "small";
    tr.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", String(pos)));
    tr.addEventListener("dragover", (e) => e.preventDefault());
    tr.addEventListener("drop", (e) => { e.preventDefault(); chMove(Number(e.dataTransfer.getData("text/plain")), pos); });
    tb.append(tr);
  });
  const errs = r.rows.filter((x) => x.errors.length).length;
  $("c-sum").textContent = `${r.count} channel(s) planned from channel ${r.start}` + (errs ? `; ${errs} row(s) cannot be imported (see Notes)` : "") +
    (r.block_used ? `; of the ${r.block_used} channel(s) already in 500-999, ${r.block_replaced} replaced, ${r.block_kept} kept` : "") +
    (r.plan_error ? `. ${r.plan_error}` : "");
  if (CH.csvUrl) URL.revokeObjectURL(CH.csvUrl);
  CH.csvUrl = r.csv ? URL.createObjectURL(new Blob([r.csv], { type: "text/csv" })) : null;
  $("c-csv").hidden = !CH.csvUrl;
  if (CH.csvUrl) $("c-csv").href = CH.csvUrl;
  const missing = [];
  if (!chBase()) missing.push("a checked backup (step 2)");
  if (!r.ok) missing.push("at least one channel and no group or numbering problem");
  $("c-make").disabled = missing.length > 0;
  $("c-gate").textContent = missing.length ? "Waiting for: " + missing.join(", ") : "";
  $("nav-7").textContent = "";
}

function chMove(from, to) {
  if (to < 0 || to >= CH.order.length || from === to) return;
  const [i] = CH.order.splice(from, 1);
  CH.order.splice(to, 0, i);
  chRefresh();
}

function chSort(key) {
  const rows = [...CH.rows];
  rows.sort((a, b) => (a[key] < b[key] ? -1 : a[key] > b[key] ? 1 : 0));
  CH.order = rows.map((x) => x.i);
  chRefresh();
}

$("c-tpl").href = URL.createObjectURL(new Blob(["Name,RX MHz,TX MHz,Mode,Colour Code,Slot,Talkgroup,Call Type,Group,Group Name,Tone TX,Tone RX\r\n" +
  "N0CALL Local TG,438.5,431.1,DMR,1,2,91,Group,1,Local,,\r\nN0CALL Parrot,438.5,431.1,DMR,1,2,9990,Private,1,Local,,\r\n" +
  "Simplex FM,145.55,145.55,FM,,,,,2,Analogue,,\r\n"], { type: "text/csv" }));
$("c-files").addEventListener("change", async (e) => {
  CH.files = {};
  CH.order = [];
  CH.off = new Set();
  CH.on = new Set();
  CH.merge = {};
  CH.names = {};
  for (const f of e.target.files) CH.files[f.name] = await f.text();
  chRefresh();
});
for (const id of ["c-analogue", "c-overwrite", "c-start"]) $(id).addEventListener("change", chRefresh);
document.addEventListener("fv-backup", () => { if (Object.keys(CH.files).length) chRefresh(); });
$("c-sort-g").addEventListener("click", () => chSort("group"));
$("c-sort-n").addEventListener("click", () => chSort("name"));
$("c-sort-f").addEventListener("click", () => chSort("rx"));
$("c-make").addEventListener("click", async () => {
  $("c-make").disabled = true;
  chDrop();
  const r = await channelsFile(chReq(), chBase(), true);
  $("c-make").disabled = false;
  if (!r.written || !r.bytes) {
    $("c-gate").textContent = r.crash ? "A fault in the page, not in your files: " + r.message : "Nothing was made: " + (r.plan_error || r.group_error || "no channels");
    return;
  }
  const name = stamp(new Date());              // the radio's own save name, so Menu 810 lists it
  CH.url = URL.createObjectURL(new Blob([r.bytes], { type: "application/octet-stream" }));
  $("c-dl").href = CH.url;
  $("c-dl").download = name;
  $("c-dl-name").textContent = name;
  $("c-done-msg").textContent = `${r.count} channel(s) written into a copy of your ${W.fileBytes ? "step-6 file" : "step-2 backup"} ` +
    `from channel ${r.start}, and read back. Copy ${name} to KENWOOD/TH-D74/SETTINGS/DATA/ on the card, then Menu 810 ` +
    "(as in step 5) and pick it. When the load finishes, switch the radio off and on once. It holds everything the step-6 file does, plus the channels. Keep your step-2 backup.";
  $("c-done").hidden = false;
  $("nav-7").textContent = "✓ file made";
});

// ------------------------------------------------------------------------------------ step 7: Write over USB
// docs/CHANNELS_IMPORT.md 5c. Read channels 500-999 + group names (read-only gate), plan with web/py/fvusbch.py
// (tools/fvstore.py), confirm, write byte by byte (compare-and-swap) behind web/writeguard.js storeGuard, read back.
// The plan and every run's journal stay in this tab: Undo writes the plan backwards; the journal file holds the
// old value of every byte the plan touches.
const CU = { plan: null, info: null, journal: [], url: null, stopped: false };

function cuErr(title, msg) {
  $("c-usb-err-t").textContent = title;
  $("c-usb-err-m").textContent = msg;
  $("c-usb-err").hidden = !title;
}

const cuLost = (res) => (res.journal || "").split("\n").filter((l) => / \? /.test(l)).length;
const cuTime = (s) => (s < 90 ? `${Math.max(1, Math.round(s))} s` : `${Math.round(s / 60)} min`);

function cuJournal(res, what) {
  if (res && res.journal) CU.journal.push({ run: what, at: new Date().toISOString(), lines: res.journal.trim().split("\n") });
  if (CU.url) URL.revokeObjectURL(CU.url);
  const doc = { tool: "FrankenVerter wizard step 7, Write over USB", plan: CU.plan, runs: CU.journal,
    note: "plan.writes is [offset, old, new] for every byte; run lines are 'offset old new status time'. " +
      "tools/fvstore.py revert PORT plan.json puts the old values back." };
  CU.url = URL.createObjectURL(new Blob([JSON.stringify(doc)], { type: "application/json" }));
  $("c-usb-jl").href = CU.url;
}

function cuBusy(on, writing) {
  for (const id of ["c-usb-read", "c-usb-go", "c-usb-undo"]) $(id).disabled = on;
  if (!on) $("c-usb-go").disabled = !($("c-usb-ok").checked && CU.plan && CU.info.writes);
  $("c-usb-stop").hidden = !writing;
  $("c-usb-stop").disabled = false;
  $("c-usb-bar").hidden = !writing;
}

$("c-usb-read").addEventListener("click", async () => {
  cuErr("");
  $("c-usb-plan").hidden = true;
  $("c-usb-done").hidden = true;
  CU.plan = null;
  CU.journal = [];
  cuBusy(true);
  const r = await planChannels(chReq(), (t) => { $("c-usb-state").textContent = t; });
  cuBusy(false);
  if (!r.ok) { cuErr(r.title || "Could not plan", r.message); $("c-usb-state").textContent = "Nothing was written."; return; }
  CU.plan = r.plan;
  CU.info = r;
  $("c-usb-state").textContent = `read ${r.read.windows} windows in ${cuTime(r.read.seconds)}. Nothing was written.`;
  $("c-usb-sum").textContent = r.writes
    ? `${r.count} channel(s) from channel ${r.start}: ${r.changed.length} channel(s) (${r.changed[0]}-` +
      `${r.changed[r.changed.length - 1]}) and ${r.groups.length} group name(s)${r.groups.length ? " (" + r.groups.join(", ") + ")" : ""} ` +
      `differ from the radio: ${r.writes} byte write(s), about ${cuTime(r.seconds)} including the read-back.`
    : "The radio already holds every one of these channels and names: nothing to write.";
  $("c-usb-plan").hidden = false;
  cuBusy(false);
});
$("c-usb-ok").addEventListener("change", () => cuBusy(false));

async function cuRun(revert) {
  cuErr("");
  cuBusy(true, true);
  const t0 = Date.now();
  $("c-usb-bar").value = 0;
  const res = await writeChannels(CU.plan, revert, (i, n) => {
    $("c-usb-bar").value = i / n;
    const left = ((Date.now() - t0) / i) * (n - i) / 1000;
    $("c-usb-pct").textContent = `${i} of ${n}, about ${cuTime(left)} left`;
  });
  cuBusy(false);
  $("c-usb-pct").textContent = "";
  cuJournal(res, revert ? "undo" : "write");
  const what = revert ? "Undo" : "The write";
  if (res.ok && res.kind === "done") {
    $("c-usb-msg").textContent = (revert
      ? `Undone: ${res.sent} byte(s) put back and every touched part read back as it was before. `
      : `${res.sent} byte(s) written` + (cuLost(res) ? ` (${cuLost(res)} lost repl${cuLost(res) === 1 ? "y" : "ies"} ` +
        "settled by reading the byte back)" : "") + " and every touched part read back: the radio holds the plan. ") +
      "Now switch the radio off and on once: the channels appear after the restart.";
  } else if (res.kind === "stopped") {
    $("c-usb-msg").textContent = `${what} stopped after ${res.done} of ${res.todo} byte(s). Every channel is either ` +
      "as it was or complete except for one that is not yet marked in use. Press the same button again to carry on " +
      "from there, or Undo to put back what was written.";
  } else {
    cuErr(res.kind === "refused" ? "A write was refused" : res.kind === "mismatch" ? "The read-back does not match"
      : "The write did not finish", (res.message || "") + (res.mismatch && res.mismatch.length
      ? ` ${res.mismatch.length} byte(s) differ.` : "") + " The journal below holds every byte sent; Undo puts them back.");
  }
  $("c-usb-done").hidden = !CU.journal.length && !res.ok;
  $("c-usb-undo").hidden = !CU.journal.length;
  $("nav-7").textContent = res.ok && res.kind === "done" && !revert ? "✓ written" : "";
}
$("c-usb-go").addEventListener("click", () => cuRun(false));
$("c-usb-undo").addEventListener("click", () => cuRun(true));
$("c-usb-stop").addEventListener("click", () => { $("c-usb-stop").disabled = true; stopChannels(); });
if (!hasSerial) {
  $("c-usb-read").disabled = true;
  $("c-usb-state").textContent = "This browser has no WebSerial: use Chrome or Edge, or the .d74 file above.";
}

document.addEventListener("fv-patched", () => { $("nav-3").textContent = "✓ patched"; });

update();
