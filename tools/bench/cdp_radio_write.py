#!/usr/bin/env python3
"""cdp_radio_write.py - drive the wizard's step 6 (write over USB) and step 8 (check) in a Chrome started with
--remote-debugging-port, and report the plan, the bytes written and the step-8 table as JSON. Runs on the bench
laptop (stdlib only), started by tools/bench/radio_write_check.ps1, which also grants the page the radio by policy.

    python cdp_radio_write.py PORT OUT_DIR --call C --dmr-id N [--nxdn-id N] [--p25-id N] [--slot 1|2] [--cc N]
                              [--memo M] [--entry 1-6] [--fav MODE:VALUE[:LABEL]]... [--dry-run]

The values come from the command line at run time and are never written to a file. --dry-run reads the radio,
shows the plan (every change old -> new), presses Cancel, runs step 8 (read only), and writes NOTHING: the confirm
box is never ticked. Without it, the page's own confirm box is ticked and its confirm button pressed, exactly once.
Prints one JSON object {state, dry_run, step1, plan, write, check}; exit 0 only if every step-8 row passes (or, in
a dry run, the plan was shown). Screenshots: OUT_DIR/step6_plan.png, step6_result.png, step8_check.png.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""
import argparse, base64, json, os, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_radio_check import WS, js  # noqa: E402

STEP1 = """((v) => {
  const set = (id, x) => { const e = document.getElementById(id); e.value = x; e.dispatchEvent(new Event("input", { bubbles: true })); };
  set("d-call", v.call); set("d-memo", v.memo || ""); set("d-dmr", v.dmr_id); set("d-p25", v.p25_id || "");
  set("d-nxdn", v.nxdn_id || ""); set("d-cc", v.cc);
  const sl = document.getElementById("d-slot"); sl.value = String(v.slot); sl.dispatchEvent(new Event("change", { bubbles: true }));
  const en = document.getElementById("d-entry"); en.value = v.entry ? String(v.entry) : ""; en.dispatchEvent(new Event("change", { bubbles: true }));
  for (const b of [...document.querySelectorAll("#d-favs tr button.x")]) b.click();
  v.favs.forEach((f, i) => {
    document.getElementById("d-fav-add").click();
    const tr = document.querySelectorAll("#d-favs tr")[i];
    const s = tr.querySelector("select"); s.value = f[0]; s.dispatchEvent(new Event("change", { bubbles: true }));
    tr.querySelector("input.fv").value = f[1]; tr.querySelector("input.fl").value = f[2] || "";
    tr.querySelector("input.fl").dispatchEvent(new Event("input", { bubbles: true }));
  });
  const ok = document.getElementById("d-ok");
  return { ok: !ok.hidden, ready: ok.innerText.trim(),
           errors: [...document.querySelectorAll("#d-errors li")].map((x) => x.innerText.trim()) };
})(%s)"""

STATE = """(() => {
  const g = (id) => { const e = document.getElementById(id); return e ? e.innerText.trim() : null; };
  const vis = (id) => { const e = document.getElementById(id); return !!e && !e.hidden && e.offsetParent !== null; };
  const rows = (sel) => [...document.querySelectorAll(sel)].map((r) => [...r.cells].map((c) => c.innerText.trim()));
  const lis = (sel) => [...document.querySelectorAll(sel)].map((x) => x.innerText.trim());
  return {
    u_write_enabled: !document.getElementById("u-write").disabled, u_state: g("u-state"), u_gate: g("u-gate"),
    plan_shown: vis("u-plan"), plan_sum: g("u-plan-sum"), changes: rows("#u-rows tr"), notes: lis("#u-notes li"),
    error: vis("u-error"), err_title: g("u-err-title"), err_msg: g("u-err-msg"), err_state: lis("#u-err-state li"),
    err_recover: g("u-err-recover"), done: vis("u-done"), done_msg: g("u-done-msg"), done_state: lis("#u-done-state li"),
    log: (document.getElementById("u-log").textContent || "").split("\\n").filter(Boolean),
    rp_values: vis("rp-values"), rp_error: vis("rp-error"), rp_err: g("rp-err-title") + ": " + g("rp-err-msg"),
    rp_connect_enabled: !document.getElementById("rp-connect").disabled,
    check: rows("#rp-check-rows tr"), check_sum: g("rp-check-sum"), sent: g("rp-sent"),
  };
})()"""


def shot(ws, out, name, sel):
    js(ws, "document.getElementById(%s).scrollIntoView(); true" % json.dumps(sel))
    time.sleep(0.5)
    png = ws.call("Page.captureScreenshot", format="png")["data"]
    open(os.path.join(out, name), "wb").write(base64.b64decode(png))


def wait(ws, cond, secs):
    st = js(ws, STATE)
    for _ in range(int(secs * 2)):
        if cond(st):
            return st, True
        time.sleep(0.5)
        st = js(ws, STATE)
    return st, cond(st)


def click(ws, el):
    js(ws, "document.getElementById(%s).click(); true" % json.dumps(el), gesture=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("port", type=int)
    ap.add_argument("out")
    ap.add_argument("--call", required=True)
    ap.add_argument("--dmr-id", dest="dmr_id", required=True)
    ap.add_argument("--nxdn-id", dest="nxdn_id")
    ap.add_argument("--p25-id", dest="p25_id")
    ap.add_argument("--slot", type=int, default=2, choices=(1, 2))
    ap.add_argument("--cc", default="1")
    ap.add_argument("--memo")
    ap.add_argument("--entry", type=int)
    ap.add_argument("--fav", action="append", default=[])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    res = {"state": "started", "dry_run": a.dry_run}

    def done(state, code):
        res["state"] = state
        print(json.dumps(res, indent=1))
        sys.exit(code)

    t0 = time.time()
    while True:
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{a.port}/json/list", timeout=5))
            page = [t for t in tabs if t.get("type") == "page" and "8787" in t.get("url", "")]
            if page:
                break
        except OSError:
            pass
        if time.time() - t0 > 60:
            done("no-chrome", 3)
        time.sleep(1)
    ws = WS(page[0]["webSocketDebuggerUrl"])
    ws.call("Runtime.enable")
    ws.call("Emulation.setDeviceMetricsOverride", width=1100, height=1600, deviceScaleFactor=1, mobile=False)
    for _ in range(120):
        if js(ws, "!!document.getElementById('u-write') && !!document.getElementById('d-call') && 'serial' in navigator"):
            break
        time.sleep(0.5)

    # step 1
    favs = [(f.split(":") + ["", ""])[:3] for f in a.fav]
    v = {"call": a.call.upper(), "memo": a.memo, "dmr_id": a.dmr_id, "p25_id": a.p25_id, "nxdn_id": a.nxdn_id,
         "slot": a.slot, "cc": a.cc, "entry": a.entry, "favs": [[m.upper(), x, l] for m, x, l in favs]}
    s1 = js(ws, STEP1 % json.dumps(v))
    res["step1"] = s1
    if not s1["ok"]:
        done("values-refused", 2)

    # step 6, the plan (read only)
    st, _ = wait(ws, lambda s: s["u_write_enabled"], 10)
    click(ws, "u-write")
    st, ok = wait(ws, lambda s: s["plan_shown"] or s["error"] or "othing" in (s["u_state"] or "")
                  and "talking" not in (s["u_state"] or ""), 300)
    res["plan"] = {k: st[k] for k in ("plan_sum", "changes", "notes", "u_state")}
    if st["error"]:
        res["plan"]["error"] = {k: st[k] for k in ("err_title", "err_msg")}
        shot(ws, a.out, "step6_plan.png", "st-6")
        done("plan-failed", 1)
    shot(ws, a.out, "step6_plan.png", "st-6")
    nothing = not st["plan_shown"]

    # step 6, the write
    if a.dry_run or nothing:
        if st["plan_shown"]:
            click(ws, "u-cancel")
        res["write"] = {"written": 0, "message": "dry run: the plan was shown and cancelled; nothing was written"
                        if a.dry_run else st["u_state"]}
    else:
        click(ws, "u-ok")
        time.sleep(0.3)
        click(ws, "u-confirm")
        st, ok = wait(ws, lambda s: s["done"] or s["error"], 900)
        shot(ws, a.out, "step6_result.png", "st-6")
        if st["done"]:
            res["write"] = {"ok": True, "message": st["done_msg"], "state": st["done_state"], "bytes": st["log"]}
        else:
            res["write"] = {"ok": False, "title": st["err_title"], "message": st["err_msg"], "state": st["err_state"],
                            "recovery": st["err_recover"], "timeout": not ok}

    # step 8 (read only)
    st, _ = wait(ws, lambda s: s["rp_connect_enabled"], 30)
    click(ws, "rp-connect")
    st, ok = wait(ws, lambda s: (s["rp_values"] or s["rp_error"]) and s["rp_connect_enabled"], 300)
    shot(ws, a.out, "step8_check.png", "s-radio")
    res["check"] = {"summary": st["check_sum"], "rows": st["check"], "sent": st["sent"]} if st["rp_values"] \
        else {"error": st["rp_err"]}
    passed = st["rp_values"] and st["check"] and all(r[0] == "PASS" for r in st["check"])
    if a.dry_run:
        done("dry-run", 0)
    if res["write"].get("ok") is False:
        done("write-stopped", 1)
    done("pass" if passed else "check-failed", 0 if passed else 1)


if __name__ == "__main__":
    main()
