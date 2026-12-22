"""fvradio.py - the page's radio panel in Python: tools/fvread.py over a WebSerial bridge (docs/WIZARD.md, W2), the
wizard's backup check and .d74 edit, tools/fvd74.py (W3), and step 6's USB write and step 8's check, tools/fvwrite.py
(W4). No radio is involved in the .d74 half: the file the user picked is checked and edited in memory and handed back.

The USB write is two calls, each its own connection: write_plan() reads (read-only guard) and returns the plan the
page shows for confirmation; write() takes that same plan back, puts fvwrite's write guard on the link (store writes to the
plan's offsets only), re-reads the range and aborts if it moved, then writes. The page's own JavaScript gate
(web/writeguard.js) is built from the same plan, independently, before the port is opened.

The protocol is not rewritten for the browser. tools/fkcat.py (framing, retries, reply filters), tools/fvmenu.py
(the store map) and tools/fvread.py (the read path and its allow-list) run verbatim under Pyodide; the only thing
this file adds is a transport: a pyserial-shaped object whose calls go to the JavaScript that owns the SerialPort
(web/radio.js, through web/radio-worker.js). The calls are blocking in Python and asynchronous in the browser, and
pyodide.ffi.run_sync (JavaScript Promise Integration) is what joins them: the Python stack is suspended while the
browser waits on the port, without a busy loop and without SharedArrayBuffer.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json

import fkcat
import fvd74
import fvread
import fvwrite


class JSPort:
    """pyserial's surface, over `bridge`: write(str), readUntil(ms) -> str, drain(ms), reset()."""

    def __init__(self, bridge, timeout=1.0):
        self.b = bridge
        self.timeout = timeout
        self.dtr = True

    def _wait(self, promise):
        from pyodide.ffi import run_sync
        return run_sync(promise)

    def write(self, b):
        self._wait(self.b.write(bytes(b).decode("latin-1")))

    def flush(self):
        pass

    def read_until(self, end=b"\r"):
        return str(self._wait(self.b.readUntil(int(self.timeout * 1000)))).encode("latin-1")

    def reset_input_buffer(self):
        self._wait(self.b.reset())

    def drain(self, quiet=0.25):
        self._wait(self.b.drain(int(quiet * 1000)))

    def close(self):
        pass


def read(bridge, form=None):
    """JSON for the page: {"ok": true, "radio": {...}[, "check": rows]} or {"ok": false, "kind": ..., "message": ...}.
    With step 1's values (form, JSON) the result carries step 8's pass / fail rows (fvwrite.check)."""
    r = fkcat.Radio(JSPort(bridge))
    try:
        out = {"ok": True, "radio": fvread.read_radio(r)}
        if form:
            try:
                out["check"] = fvwrite.check(out["radio"], json.loads(form))
            except ValueError as e:
                out["check_error"] = str(e)
        return json.dumps(out)
    except fvread.ReadError as e:
        return json.dumps({"ok": False, "kind": e.kind, "message": str(e)})
    except fvread.WriteRefused as e:
        return json.dumps({"ok": False, "kind": "refused", "message": str(e)})
    except Exception as e:                       # the link itself failed (the page's Link threw: port lost)
        return json.dumps({"ok": False, "kind": "link", "message": str(e).splitlines()[-1] if str(e) else repr(e)})


def _bytes(data):
    """A Uint8Array from the page (a JsProxy under Pyodide) or bytes (the host tests)."""
    return bytes(data.to_py() if hasattr(data, "to_py") else data)


def d74_inspect(data):
    """JSON: {"ok": true, "backup": fvd74.inspect(...)} or {"ok": false, "message": ...}. Step 2's check."""
    try:
        return json.dumps({"ok": True, "backup": fvd74.inspect(_bytes(data))})
    except fvd74.BadFile as e:
        return json.dumps({"ok": False, "message": str(e)})


def d74_edit(data, form, out_path):
    """Step 6's file route: the backup with the form's values written in, to out_path (Pyodide's in-memory
    filesystem; the page reads it and deletes it). JSON: {"ok": true, "report": ...} or {"ok": false, ...}."""
    try:
        new, rep = fvd74.edit(_bytes(data), json.loads(form))
    except (fvd74.BadFile, ValueError) as e:
        return json.dumps({"ok": False, "message": str(e)})
    with open(out_path, "wb") as f:
        f.write(new)
    return json.dumps({"ok": True, "report": rep})


def _link_error(e):
    msg = str(e).splitlines()[-1] if str(e) else repr(e)
    # the page's last gate (web/writeguard.js / readonly.js) throws "refused: ..." before a byte is sent
    return {"ok": False, "kind": "refused" if "refused:" in msg else "link", "message": msg}


def write_plan(bridge, form):
    """Step 6, phase 1: read the radio (READ-ONLY) and plan. JSON {"ok": true, "plan": {...}} or an error."""
    r = fkcat.Radio(JSPort(bridge))
    try:
        return json.dumps({"ok": True, "plan": fvwrite.plan(r, json.loads(form))})
    except fvread.ReadError as e:
        return json.dumps({"ok": False, "kind": e.kind, "message": str(e)})
    except fvread.WriteRefused as e:
        return json.dumps({"ok": False, "kind": "refused", "message": str(e)})
    except (ValueError, fvd74.BadFile) as e:
        return json.dumps({"ok": False, "kind": "values", "message": str(e)})
    except Exception as e:
        return json.dumps(_link_error(e))


def write(bridge, plan, progress=None):
    """Step 6, phase 2: carry out the confirmed plan (JSON). JSON: fvwrite.execute's result."""
    r = fkcat.Radio(JSPort(bridge))
    p = json.loads(plan)
    try:                                                    # the plan itself must be usable before a byte is sent
        fvwrite.make_plan(fvwrite._snap_from_json(p["snapshot"]), p["raw"])
    except (KeyError, TypeError, ValueError, RuntimeError, fvd74.BadFile) as e:
        return json.dumps({"ok": False, "kind": "bad_plan", "message": "The plan is not usable (%s). Nothing was "
                           "written." % e, "written": 0})
    try:
        cb = (lambda i, n, off: progress(i, n)) if progress else None
        return json.dumps(fvwrite.execute(r, p, cb))
    except fvread.ReadError as e:
        return json.dumps({"ok": False, "kind": e.kind, "message": str(e) + " Nothing was written.", "written": 0})
    except fvread.WriteRefused as e:
        return json.dumps({"ok": False, "kind": "refused", "message": str(e), "written": 0})
    except Exception as e:
        out = _link_error(e)
        out.update(written=None, recovery=fvwrite.RECOVER,
                   message="The radio's USB connection failed during the write (%s). The radio may be partly "
                           "written." % out["message"])
        return json.dumps(out)
