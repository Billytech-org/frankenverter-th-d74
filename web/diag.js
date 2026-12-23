// "Copy diagnostics" for bug reports. A plain script (not a module) loaded first, so it catches errors from
// the rest of the page. It reads only what the page already shows about the build, the browser and any
// failure, never the form: no call sign, ids, favourites or file contents leave the tab unless you paste them.
// Anything that looks like the call sign or an id typed into step 1 is masked before it is shown.
(function () {
  "use strict";
  var errs = [];
  function keep(kind, text) {
    errs.push(new Date().toISOString().slice(11, 19) + " " + kind + ": " + String(text).slice(0, 400));
    if (errs.length > 25) errs.shift();
  }
  window.addEventListener("error", function (e) {
    keep("error", (e.message || "?") + (e.filename ? " @" + e.filename.split("/").pop() + ":" + e.lineno : ""));
  });
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason;
    keep("promise", (r && (r.stack || r.message)) || r);
  });
  var ce = console.error;
  console.error = function () {
    try { keep("console", Array.prototype.map.call(arguments, String).join(" ")); } catch (x) { /* ignore */ }
    return ce.apply(console, arguments);
  };

  function el(id) { return document.getElementById(id); }
  function txt(id) {
    var e = el(id);
    var t = e ? (e.textContent || "").replace(/\s+/g, " ").trim() : "";
    return t === "\u2026" ? "" : t;
  }
  function shown(id) {
    var e = el(id);
    return !!e && !e.hidden && e.offsetParent !== null;
  }
  function secrets() {
    var out = [];
    ["d-call", "d-dmr", "d-p25", "d-nxdn"].forEach(function (id) {
      var e = el(id);
      var v = e && e.value ? e.value.trim() : "";
      if (v.length >= 3) out.push(v);
    });
    return out;
  }
  function mask(s, sec) {
    sec.forEach(function (v) { s = s.split(v).join("[masked]"); });
    return s;
  }

  async function build() {
    var L = [];
    L.push("Frank Mode web patcher diagnostics");
    L.push("time: " + new Date().toISOString());
    L.push("page: " + location.origin + location.pathname);
    try {
      var b = await (await fetch("payload/BUILD.json", { cache: "no-store" })).json();
      L.push("build: " + (b.commit || "?").slice(0, 12) + " firmware " + (b.firmware || "?") + " dsp " + (b.dsp_variant || "?") +
             " ambe2 " + b.ambe2 + " callsigns " + (b.callsigns || "?"));
    } catch (x) { L.push("build: BUILD.json not readable (" + x + ")"); }
    L.push("target: " + (txt("pv-target") || "(not loaded yet)"));
    L.push("python: " + (txt("pv-python") || "(not loaded yet)"));
    L.push("browser: " + navigator.userAgent);
    L.push("webserial: " + ("serial" in navigator ? "yes" : "no") + ", secure context: " + window.isSecureContext);
    var nav = document.querySelector("#steps a[aria-current], #steps .on, #steps .current");
    if (nav) L.push("step: " + (nav.textContent || "").trim());
    L.push("radio firmware seen: " + (txt("b-version") || "(no backup checked)"));
    L.push("patch stage: " + (txt("stage") || "-") + (txt("elapsed") ? " (" + txt("elapsed") + ")" : ""));
    [["error", "err-title", "err-msg", "err-hint"], ["b-error", null, "b-err-msg"], ["u-error", "u-err-title", "u-err-msg", "u-err-recover"],
     ["f-error", null, "f-err-msg"], ["rp-error", "rp-err-title", "rp-err-msg"]].forEach(function (g) {
      if (shown(g[0])) L.push("SHOWN " + g[0] + ": " + [g[1] && txt(g[1]), txt(g[2]), g[3] && txt(g[3])].filter(Boolean).join(" | "));
    });
    if (shown("done")) L.push("patch done: " + txt("done-msg"));
    if (shown("u-done")) L.push("upload done: " + txt("u-done-msg"));
    var log = txt("log");
    if (log) L.push("patch log (last 1500 chars): " + log.slice(-1500));
    L.push("page errors: " + (errs.length ? "\n  " + errs.join("\n  ") : "none"));
    return mask(L.join("\n"), secrets());
  }

  function ui() {
    var s = document.createElement("section");
    s.id = "diag";
    s.innerHTML =
      '<h2>Something went wrong?</h2>' +
      '<p>Press the button, then paste the text into your report. It lists this page\'s build, your browser and ' +
      'any error the page has shown. It leaves out your call sign, ids and favourites, and nothing is sent anywhere.</p>' +
      '<p><button id="diag-copy" type="button" class="b2">Copy diagnostics</button> <span id="diag-state" class="note"></span></p>' +
      '<textarea id="diag-text" readonly rows="10" style="width:100%;font-family:monospace;font-size:.8rem" hidden></textarea>' +
      '<p class="note">Report it here: <a href="https://billytech.org/report/?project=th-d74" target="_blank" rel="noopener">billytech.org/report</a> ' +
      '(no account needed) or <a href="https://github.com/Billytech-org/frankenverter-th-d74/issues/new/choose" target="_blank" rel="noopener">on GitHub</a>. ' +
      'If the radio will not start, stop re-flashing: programming mode (hold PTT and 1 at power-on) and Kenwood\'s stock updater should bring it back.</p>';
    var f = document.querySelector("footer");
    f ? f.parentNode.insertBefore(s, f) : document.body.appendChild(s);
    el("diag-copy").addEventListener("click", async function () {
      var t = await build(), ta = el("diag-text");
      ta.value = t; ta.hidden = false;
      try { await navigator.clipboard.writeText(t); el("diag-state").textContent = "Copied. Paste it into your report."; }
      catch (x) { ta.select(); el("diag-state").textContent = "Select the text below and copy it (Ctrl+C)."; }
    });
  }
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", ui) : ui();
})();
