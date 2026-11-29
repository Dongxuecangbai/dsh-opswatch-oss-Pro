#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最小文件接收端：只认 token 路径，只收 POST，取完可删。

用法:
  TOKEN=随机串 DEST=/tmp/inbox PORT=8089 python3 recv.py
  curl -T 文件 http://host:8089/up/<token>          # PUT
  curl -F file=@文件 http://host:8089/up/<token>     # 表单
  浏览器打开 http://host:8089/up/<token>              # 选文件上传
"""
import os, sys, cgi, shutil, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("TOKEN") or ""
DEST = os.environ.get("DEST") or "/tmp/inbox"
PORT = int(os.environ.get("PORT") or "8089")
MAX = 64 * 1024 * 1024

if not TOKEN or len(TOKEN) < 16:
    sys.exit("TOKEN 必须给够长（≥16 位）")

os.makedirs(DEST, exist_ok=True)


def safe(name):
    name = os.path.basename(name or "upload.bin")
    return "".join(ch for ch in name if ch.isalnum() or ch in "._- ")[:120] or "upload.bin"


PAGE = """<!doctype html><meta charset=utf-8><title>上传</title>
<style>body{font-family:sans-serif;padding:24px;background:#111;color:#eee}
input,button{font-size:18px;margin:8px 0}</style>
<h3>文件接收</h3>
<form method=post enctype=multipart/form-data>
<input type=file name=file required><br>
<button type=submit>上传</button>
</form>
<p style="opacity:.6">只收一个文件，≤64MB</p>"""


class H(BaseHTTPRequestHandler):
    def _ok(self, msg="ok"):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(("<meta charset=utf-8><pre>" + msg + "</pre>").encode())

    def do_GET(self):
        if self.path == "/up/" + TOKEN:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.encode())
        else:
            self.send_error(404)

    def do_PUT(self):
        if self.path != "/up/" + TOKEN:
            return self.send_error(404)
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX:
            return self.send_error(413)
        name = safe(self.headers.get("X-Filename") or os.path.basename(self.path) or "up.bin")
        out = os.path.join(DEST, time.strftime("%H%M%S-") + name)
        with open(out, "wb") as f:
            left = n
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        print("PUT", out, n, flush=True)
        self._ok("saved: " + os.path.basename(out))

    def do_POST(self):
        if self.path != "/up/" + TOKEN:
            return self.send_error(404)
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("multipart/form-data"):
            return self.send_error(415)
        form = cgi.FieldStorage(fp=self.rfile, headers=self.headers,
                                environ={"REQUEST_METHOD": "POST",
                                         "CONTENT_TYPE": ctype,
                                         "CONTENT_LENGTH": self.headers.get("Content-Length", "0")})
        item = form["file"] if "file" in form else None
        if item is None or not getattr(item, "filename", ""):
            return self.send_error(400)
        out = os.path.join(DEST, time.strftime("%H%M%S-") + safe(item.filename))
        with open(out, "wb") as f:
            shutil.copyfileobj(item.file, f)
        print("POST", out, os.path.getsize(out), flush=True)
        self._ok("saved: " + os.path.basename(out))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"listening 0.0.0.0:{PORT} → {DEST}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
