"""Exercise the production access-log format with synthetic credential canaries."""
import pathlib,re,shutil,socket,subprocess,tempfile,time,urllib.request

source=(pathlib.Path(__file__).parent/'nginx/inventory-hiddenoasis.conf').read_text()
format_match=re.search(r'log_format\s+inventory_private\s+.*?;',source,re.S)
assert format_match,'Inventory privacy log format missing'
directives=re.findall(r'access_log\s+([^;]+);',source)
assert directives==['/var/log/nginx/inventory-access.log inventory_private']*2,'Both Inventory vhosts must use the private format'
nginx=shutil.which('nginx')
assert nginx,'nginx is required'
with tempfile.TemporaryDirectory(prefix='inventory-nginx-privacy-') as directory:
    root=pathlib.Path(directory)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    (root/'nginx.conf').write_text(f'''pid {root}/nginx.pid;
error_log {root}/error.log;
events {{ worker_connections 32; }}
http {{
  {format_match.group()}
  server {{
    listen 127.0.0.1:{port};
    access_log {root}/access.log inventory_private;
    location / {{ return 204; }}
  }}
}}
''')
    command=[nginx,'-p',directory+'/', '-c',str(root/'nginx.conf')]
    subprocess.run([*command,'-t'],check=True)
    process=subprocess.Popen([*command,'-g','daemon off;'])
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/ready',timeout=1): pass
                break
            except OSError:
                if process.poll() is not None: raise RuntimeError('Isolated nginx exited')
                time.sleep(.05)
        canary='SYNTHETIC-INVENTORY-QUERY-CANARY'
        referer='SYNTHETIC-INVENTORY-REFERRER-CANARY'
        request=urllib.request.Request(f'http://127.0.0.1:{port}/login?email=synthetic%40example.com&password={canary}',headers={'Referer':f'http://127.0.0.1:{port}/login?password={referer}'})
        with urllib.request.urlopen(request,timeout=2) as response: assert response.status==204
        for _ in range(100):
            logged=(root/'access.log').read_text()
            if 'GET /login HTTP/1.1' in logged: break
            time.sleep(.02)
        assert 'GET /login HTTP/1.1' in logged,'Request path must remain available for diagnostics'
        assert all(secret not in logged for secret in [canary,referer,'password=','email=','synthetic%40example.com']),'Credential query/referrer leaked into access log'
        print('Inventory nginx privacy: PASS — real requests retain the path and omit credential query/referrer values')
    finally:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired: process.kill();process.wait()
