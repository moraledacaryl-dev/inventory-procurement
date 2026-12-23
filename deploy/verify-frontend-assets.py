#!/usr/bin/env python3
"""Require the actual login page's same-origin Next CSS and JS assets to load."""
import argparse
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class LoginAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = set()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        ref = fields.get('src') if tag == 'script' else fields.get('href') if tag == 'link' else None
        if ref:
            self.references.add(ref)


def referenced_assets(url, html):
    page = urlsplit(url)
    parser = LoginAssets()
    parser.feed(html)
    matches = set()
    for ref in parser.references:
        candidate = urljoin(url, ref)
        asset = urlsplit(candidate)
        if (asset.scheme, asset.netloc) != (page.scheme, page.netloc):
            continue
        if asset.path.startswith('/_next/static/') and asset.path.lower().endswith(('.js', '.css')):
            matches.add(candidate)
    if not any(urlsplit(x).path.endswith('.js') for x in matches) or not any(urlsplit(x).path.endswith('.css') for x in matches):
        raise RuntimeError('Login page does not reference both same-origin Next CSS and JS assets')
    return sorted(matches)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify(url):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(Request(url, headers={'User-Agent': 'Inventory deployment asset smoke'}), timeout=15) as response:
        if response.status != 200:
            raise RuntimeError('Login page did not return HTTP 200')
        html = response.read(4 * 1024 * 1024).decode('utf-8')
    assets = referenced_assets(url, html)
    for asset in assets:
        with opener.open(Request(asset, headers={'User-Agent': 'Inventory deployment asset smoke'}), timeout=15) as response:
            if response.status != 200 or not response.read(1):
                raise RuntimeError(f'Asset not usable: {urlsplit(asset).path}')
            if urlsplit(asset).path.endswith('.css') and response.headers.get_content_type() != 'text/css':
                raise RuntimeError(f'CSS asset returned unexpected content type: {urlsplit(asset).path}')
            if urlsplit(asset).path.endswith('.js') and response.headers.get_content_type() not in ('application/javascript', 'text/javascript', 'application/x-javascript'):
                raise RuntimeError(f'JS asset returned unexpected content type: {urlsplit(asset).path}')
    return len(assets)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('login_url')
    args = parser.parse_args()
    try:
        count = verify(args.login_url)
    except Exception as exc:
        raise SystemExit(f'INVENTORY FRONTEND ASSET GATE: FAIL | {exc}') from exc
    print(f'INVENTORY FRONTEND ASSET GATE: PASS | {count} CSS/JS assets | {args.login_url}')
