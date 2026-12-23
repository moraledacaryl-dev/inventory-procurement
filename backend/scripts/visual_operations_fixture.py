"""CI-only, loopback, read-only synthetic Operations service for visual capture.

Never contacts another service, never handles mutation/receipt commands, and never
uses live data. It validates the two independent source read credentials just as
Operations does, so a missing/wrong key cannot make visual certification green.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os


ROSTER_PATH = '/api/integrations/delivery-receivers/roster'
STAFF_PATH = '/api/integrations/staff-supply-purchase-review/list'
ROSTER = [{'operations_user_id': 9001, 'display_name': 'Visual Reception (synthetic)', 'grant_revision': 1}]
STAFF_PURCHASES = [{
    'id': 9002,
    'submitted_by_id': 9003,
    'submitted_by_name': 'Visual Housekeeping (synthetic)',
    'reviewed_by_owner_id': 9004,
    'reviewed_by_owner_name': 'Visual Owner (synthetic)',
    'reviewed_at': '2026-01-01T00:00:00Z',
    'status': 'approved_for_followup',
    'item_description': 'Synthetic guest amenities — visual example',
    'actual_amount': '75.00',
    'paid': True,
    'supplier_name': 'Visual Supplier (synthetic)',
    'receipt_reference': 'VISUAL-FIXTURE-RECEIPT',
    'payment_reference': 'VISUAL-FIXTURE-PAYMENT',
    'source_event_id': 'staff-supply-purchase:9002:owner-approved',
    'currency': 'PHP',
}]


def make_server(port: int, roster_key: str, staff_key: str) -> ThreadingHTTPServer:
    if len(roster_key) < 32 or len(staff_key) < 32 or hmac.compare_digest(roster_key, staff_key):
        raise ValueError('Synthetic visual fixture requires distinct scoped credentials (32+ characters)')
    routes = {ROSTER_PATH: (roster_key, ROSTER), STAFF_PATH: (staff_key, STAFF_PURCHASES)}

    class Handler(BaseHTTPRequestHandler):
        def _json(self, status: int, payload: object) -> None:
            content = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.path == '/health':
                self._json(200, {'status': 'synthetic-ready'})
            else:
                self._json(404, {'detail': 'Only synthetic source-read endpoints are available'})

        def do_POST(self):
            target = routes.get(self.path)
            if target is None:
                self._json(404, {'detail': 'Only synthetic source-read endpoints are available'})
                return
            key, payload = target
            if not hmac.compare_digest(self.headers.get('X-Integration-Api-Key', '').encode(), key.encode()):
                self._json(401, {'detail': 'Invalid scoped fixture credential'})
                return
            if self.headers.get('Content-Length', '0') != '0':
                self._json(400, {'detail': 'Read-only fixture accepts no request body'})
                return
            self._json(200, payload)

        def log_message(self, *args):
            # No request logging: never emit headers, private evidence or query data.
            pass

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    if os.environ.get('VISUAL_CAPTURE') != '1':
        raise SystemExit('This synthetic fixture is only for isolated visual capture')
    with make_server(
        int(os.environ.get('VISUAL_OPERATIONS_PORT', '8301')),
        os.environ.get('INVENTORY_DELIVERY_ROSTER_KEY', ''),
        os.environ.get('INVENTORY_STAFF_PURCHASE_REVIEW_KEY', ''),
    ) as server:
        print('Synthetic Operations visual read fixture ready on loopback', flush=True)
        server.serve_forever()
