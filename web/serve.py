#!/usr/bin/env python3
"""Serve web/ locally, with the MIME types a module worker and WebAssembly need.

    web/serve.py [--port 8787] [--bind 127.0.0.1] [--prefix /ham/kenwood/th-d74/frank/]

Static files only, by design: there is no endpoint here that accepts anything, because the patcher has
nothing to send. Python's own http.server does not know `.mjs`, and a module worker will not load a
script served as application/octet-stream, which is the whole reason this file exists.

--prefix serves the page under a sub-path, as billytech.org does (https://billytech.org/ham/kenwood/th-d74/frank/),
so the tests can prove every URL the page uses is relative. Anything outside the prefix is a 404.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import functools
import http.server
import os

ROOT = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    prefix = "/"
    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map)
    extensions_map.update({
        ".mjs": "text/javascript",
        ".js": "text/javascript",
        ".wasm": "application/wasm",
        ".py": "text/plain",
        ".out": "application/octet-stream",
        ".bin": "application/octet-stream",
    })

    def end_headers(self):
        # No third-party anything, no inline script, and nothing this page could be made to send out.
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                         "worker-src 'self' blob:; connect-src 'self'; img-src 'self' data:; "
                         "style-src 'self'; form-action 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def translate_path(self, path):
        if self.prefix != "/":
            if not path.startswith(self.prefix):
                return os.path.join(self.directory, "__not_under_prefix__")   # no such file: 404
            path = "/" + path[len(self.prefix):]
        return super().translate_path(path)

    def log_message(self, fmt, *args):
        if os.environ.get("FVWEB_QUIET") != "1":
            super().log_message(fmt, *args)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--prefix", default="/", help="serve under this sub-path, e.g. /ham/kenwood/th-d74/frank/")
    a = ap.parse_args()
    Handler.prefix = "/" + a.prefix.strip("/") + "/" if a.prefix.strip("/") else "/"
    handler = functools.partial(Handler, directory=ROOT)
    with http.server.ThreadingHTTPServer((a.bind, a.port), handler) as httpd:
        print(f"serving {ROOT} at http://{a.bind}:{a.port}{Handler.prefix}  (ctrl-c to stop)")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
