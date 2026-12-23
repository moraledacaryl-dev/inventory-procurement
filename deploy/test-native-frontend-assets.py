#!/usr/bin/env python3
"""Synthetic local HTTP check reproducing HTML200/static500 outage."""
import importlib.util
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
SPEC=importlib.util.spec_from_file_location('frontend_assets',Path(__file__).with_name('verify-frontend-assets.py'))
mod=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(mod)

class Fixture(BaseHTTPRequestHandler):
    fail_js=False
    def do_GET(self):
        if self.path=='/login':body=b'<link rel="stylesheet" href="/_next/static/demo.css"><script src="/_next/static/demo.js"></script><script src="https://outside.invalid/never.js"></script>';status=200;type_='text/html'
        elif self.path=='/_next/static/demo.css':body=b'body{}';status=200;type_='text/css'
        elif self.path=='/_next/static/demo.js':body=b'/* fixture */';status=500 if self.fail_js else 200;type_='application/javascript'
        else:body=b'not found';status=404;type_='text/plain'
        self.send_response(status);self.send_header('Content-Type',type_);self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass

with ThreadingHTTPServer(('127.0.0.1',0),Fixture) as server:
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        login=f'http://127.0.0.1:{server.server_port}/login';assert mod.verify(login)==2
        Fixture.fail_js=True
        try:mod.verify(login)
        except Exception:pass
        else:raise AssertionError('HTML200 with missing asset must not pass')
        try:mod.referenced_assets(login,'<html>No assets</html>')
        except RuntimeError:pass
        else:raise AssertionError('No assets must not pass')
    finally:server.shutdown();thread.join(3)
print('PASS synthetic HTML200/static500 is rejected; same-origin CSS+JS200 succeeds')
