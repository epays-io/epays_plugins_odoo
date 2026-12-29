# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.
""" The ePays API as Odoo's container sees it: `localhost:7124` forwarded to the local ePays API on
the host, so that the addon's fixed Localhost URL works unchanged; and an HTTPS proxy on port 3128,
through which a shop on the ePays sandbox calls it.

TLS passes through untouched. While the shop's flag file exists, the answer to a request sent on a
new connection is held for `DELAY` seconds, longer than the addon's payment request timeout: ePays
receives and runs the request, and Odoo times out, as with a slow server.

While the shop's rules file exists, a new connection to the local API ends here instead: each
request is still sent to the real API, and its answer is changed as the rules say. This is how a
test gets what a real API does not hold on demand, such as a payment at the bank or charged after
its void:

    {"payments": {"<payment id>": {
        "details": {...},   # Fields put over the payment's own when it is read.
        "readStatus": 503,  # Fail its reads with this HTTP status.
        "void": {"status": 409, "code": "...", "details": {...}}}},  # Refuse its void without
                            # sending it to ePays, and change what the next reads return.
     "gatewayPages": 3}  # List the merchant's gateways on this many pages: ePays's own, then one
                         # made-up gateway a page.

The requests of these connections are recorded next to the rules, without their headers, which hold
the credentials.
"""

import contextlib
import http.client
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl, urlsplit

LISTEN = ('127.0.0.1', 7124)
TARGET = ('host.docker.internal', 7124)
PROXY = ('127.0.0.1', 3128)
DELAY = 40
TLS_APPLICATION_DATA = 23
PAYMENT_PATH = re.compile(r'^/api/v2/Payments/([^/]+)$')
GATEWAYS_PATH = '/api/v2/gateways'
# Made by `shops.py` when the container starts. Odoo trusts it as it trusts the API's.
CERTIFICATE, CERTIFICATE_KEY = '/tmp/forward.crt', '/tmp/forward.key'
API_CERTIFICATE = '/e2e/state/ca.pem'


class Hold:
    """ When to release the server's bytes of one connection.

    Only what the server sends after the client's first encrypted record (TLS content type 23: its
    Finished in TLS 1.3, its request in TLS 1.2) is held, so the handshake completes and the request
    reaches ePays.
    """

    def __init__(self, active):
        self.active = active
        self.until = 0.0
        self.buffer = b''

    def client_sent(self, data):
        if not self.active or self.until:
            return
        self.buffer += data
        while len(self.buffer) >= 5:
            content_type, length = self.buffer[0], int.from_bytes(self.buffer[3:5], 'big')
            if content_type == TLS_APPLICATION_DATA:
                self.until = time.time() + DELAY
                print(f"request sent: holding the answer for {DELAY}s", flush=True)
                return
            if len(self.buffer) < 5 + length:
                return
            self.buffer = self.buffer[5 + length:]

    def wait(self):
        remaining = self.until - time.time()
        if remaining > 0:
            time.sleep(remaining)


def pipe(source, target, hold, from_server):
    try:
        while data := source.recv(65536):
            if from_server:
                hold.wait()
            else:
                hold.client_sent(data)
            target.sendall(data)
    except OSError:
        pass
    finally:
        with contextlib.suppress(OSError):
            source.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            target.shutdown(socket.SHUT_RDWR)


def tunnel(client, upstream, flag):
    hold = Hold(os.path.exists(flag))
    threading.Thread(target=pipe, args=(client, upstream, hold, False), daemon=True).start()
    threading.Thread(target=pipe, args=(upstream, client, hold, True), daemon=True).start()


class RuledHandler(BaseHTTPRequestHandler):
    """ One request of Odoo to the local API, answered as the rules say. """

    rules_path = ''
    # The payments whose void was refused, for the rules' `void.details`.
    refused_voids = set()

    def handle_request(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else None
        rules = self.read_rules()
        url = urlsplit(self.path)
        match = PAYMENT_PATH.match(url.path)
        payment_id = match and match.group(1)
        rule = rules.get('payments', {}).get(payment_id) or {}
        self.record(body)

        if self.command == 'DELETE' and 'void' in rule:
            self.refused_voids.add(payment_id)
            self.send_error_envelope(rule['void']['status'], rule['void']['code'])
            return
        if self.command == 'GET' and rule.get('readStatus'):
            self.send_error_envelope(rule['readStatus'], 'E2E_READ_FAILED')
            return

        if url.path == GATEWAYS_PATH and rules.get('gatewayPages'):
            self.send_gateway_page(dict(parse_qsl(url.query)).get('cursor'), rules['gatewayPages'])
            return

        status, answer = self.call_epays(self.path, body)
        if self.command == 'GET' and rule and status == 200:
            changes = dict(rule.get('details') or {})
            if payment_id in self.refused_voids:
                changes.update(rule.get('void', {}).get('details') or {})
            envelope = json.loads(answer)
            envelope['data'].update(changes)
            answer = json.dumps(envelope).encode()
        self.send_json(status, answer)

    do_GET = do_POST = do_DELETE = handle_request

    def send_gateway_page(self, cursor, pages):
        page = int(cursor.removeprefix('e2e-')) if cursor else 1
        if page == 1:
            envelope = json.loads(self.call_epays(self.path, None)[1])
        else:
            envelope = {'status': 'SUCCESS', 'data': {'gateways': [{
                'subscriptionId': f'e2e-{page}', 'gatewayTypeId': 2, 'gatewayName': f'E2E {page}',
                'gatewayClass': 'E2E', 'status': 'inactive',
            }]}}
        envelope['data']['nextCursor'] = f'e2e-{page + 1}' if page < pages else None
        self.send_json(200, json.dumps(envelope).encode())

    def read_rules(self):
        try:
            with open(self.rules_path, encoding='utf-8') as file:
                return json.load(file)
        except FileNotFoundError:  # Removed since the connection was opened.
            return {}

    def record(self, body):
        with open(f'{self.rules_path}.requests', 'a', encoding='utf-8') as file:
            file.write(json.dumps({
                'method': self.command, 'path': self.path, 'body': json.loads(body or 'null'),
            }) + '\n')

    def call_epays(self, path, body):
        context = ssl.create_default_context(cafile=API_CERTIFICATE)
        connection = http.client.HTTPConnection('localhost', TARGET[1])
        connection.sock = context.wrap_socket(
            socket.create_connection(TARGET, timeout=60), server_hostname='localhost'
        )
        with contextlib.closing(connection):
            headers = {
                key: value for key, value in self.headers.items()
                if key.lower() not in ('accept-encoding', 'connection')
            }
            connection.request(self.command, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()

    def send_error_envelope(self, status, code):
        self.send_json(status, json.dumps({
            'status': 'ERROR', 'error': {'code': code, 'message': 'Answered by the e2e forwarder'},
        }).encode())

    def send_json(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def handle_ruled(client):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERTIFICATE, CERTIFICATE_KEY)
    with context.wrap_socket(client, server_side=True) as connection:
        RuledHandler(connection, ('odoo', 0), None)


def handle_forward(client, flag):
    # A held answer is held on the untouched connection, whatever the rules.
    if os.path.exists(RuledHandler.rules_path) and not os.path.exists(flag):
        handle_ruled(client)
    else:
        tunnel(client, socket.create_connection(TARGET), flag)


def handle_proxy(client, flag):
    """ An HTTPS proxy (`CONNECT host:port`), for a shop that calls the ePays sandbox: Odoo reaches
    it through `HTTPS_PROXY`, and its answers can be held like the local API's. """
    request = b''
    while b'\r\n\r\n' not in request:
        data = client.recv(4096)
        if not data:
            client.close()
            return
        request += data
    method, address = request.split(b' ', 2)[:2]
    if method != b'CONNECT':
        client.sendall(b'HTTP/1.1 405 Method Not Allowed\r\n\r\n')
        client.close()
        return
    host, port = address.decode().rsplit(':', 1)
    upstream = socket.create_connection((host, int(port)))
    client.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
    tunnel(client, upstream, flag)


def serve(address, handler, flag):
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(address)
    server.listen(64)
    while True:
        connection, _address = server.accept()
        threading.Thread(target=handler, args=(connection, flag), daemon=True).start()


def main():
    flag, RuledHandler.rules_path = sys.argv[1:3]
    print(f"forwarding {LISTEN} -> {TARGET} and proxying HTTPS on {PROXY}, holding answers while "
          f"{flag} exists, changing them while {RuledHandler.rules_path} exists", flush=True)
    threading.Thread(target=serve, args=(PROXY, handle_proxy, flag), daemon=True).start()
    serve(LISTEN, handle_forward, flag)


if __name__ == '__main__':
    main()
