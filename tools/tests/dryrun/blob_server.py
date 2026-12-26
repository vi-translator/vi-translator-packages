#!/usr/bin/env python3
"""A TEST-ONLY blob host for the local publish.yml dry run (plans L27, L30): 127.0.0.1 only.

    python blob_server.py --dir <storage> --port <n> --token-file <f> [--tamper <sha256>]

- PUT /<prefix>/<sha256> with `Authorization: Bearer <token>` stores the body (401 without the token,
  400 when the name is not a sha256);
- GET /<prefix>/<sha256> serves it (404 when absent). With --tamper, that blob is served with one byte
  changed, to test that publish.yml refuses a host that does not serve what was uploaded.
- Each request is appended to <storage>/requests.log (method, path, status; never the token).

Stands in for whatever store the owner picks (B6 q5); nothing here talks to the network.
"""

import argparse
import hashlib
import http.server
import os
import re

NAME = re.compile(r"^/(?:[A-Za-z0-9_.-]+/)*([0-9a-f]{64})$")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--tamper", default="")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    with open(a.token_file, encoding="utf-8") as f:
        token = f.read().strip()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def note(self, status):
            with open(os.path.join(a.dir, "requests.log"), "a", encoding="utf-8") as f:
                f.write("%s %s %d\n" % (self.command, self.path, status))

        def reply(self, status, body=b""):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            self.note(status)

        def do_GET(self):
            m = NAME.match(self.path)
            p = m and os.path.join(a.dir, m.group(1))
            if not p or not os.path.isfile(p):
                return self.reply(404)
            with open(p, "rb") as f:
                b = f.read()
            if m.group(1) == a.tamper and b:
                b = bytes([b[0] ^ 1]) + b[1:]
            self.reply(200, b)

        def do_PUT(self):
            if self.headers.get("Authorization") != "Bearer " + token:
                return self.reply(401)
            m = NAME.match(self.path)
            if not m:
                return self.reply(400)
            n = int(self.headers.get("Content-Length", "0"))
            b = self.rfile.read(n)
            if hashlib.sha256(b).hexdigest() != m.group(1):
                return self.reply(400)
            with open(os.path.join(a.dir, m.group(1)), "wb") as f:
                f.write(b)
            self.reply(201)

    http.server.ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
