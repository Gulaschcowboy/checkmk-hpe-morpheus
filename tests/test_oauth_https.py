# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
"""End-to-end HTTPS tests against a local rotating OAuth provider, not Morpheus."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from test_morpheus import ROOT, load

agent = load('https_oauth_collector', ROOT / 'src/morpheus/libexec/agent_morpheus')


@unittest.skipUnless(shutil.which('openssl'), 'openssl is required to generate a temporary TLS test certificate')
class OAuthHTTPSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        directory = Path(cls.temporary.name)
        certificate, key = directory / 'certificate.pem', directory / 'key.pem'
        subprocess.run([
            'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
            '-subj', '/CN=localhost', '-keyout', str(key), '-out', str(certificate),
        ], check=True, capture_output=True, timeout=20)
        key.chmod(0o600)
        cls.provider = {'access': 'example-bootstrap-access', 'refresh': 'example-bootstrap-refresh',
                        'generation': 0, 'redirect_refresh': False, 'requests': []}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, payload, **headers):
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                provider = cls.provider
                path, _, query = self.path.partition('?')
                provider['requests'].append(('POST', path))
                form = parse_qs(self.rfile.read(int(self.headers.get('Content-Length', '0'))).decode())
                params = parse_qs(query)
                if provider['redirect_refresh']:
                    return self.reply(307, {}, Location='/api/leak')
                if (path != '/oauth/token' or params.get('grant_type') != ['refresh_token']
                        or params.get('client_id') != ['morph-api'] or params.get('scope') != ['write']
                        or 'refresh_token' in params
                        or form.get('refresh_token') != [provider['refresh']]):
                    return self.reply(400, {'error': 'invalid_grant'})
                provider['generation'] += 1
                provider['access'] = f"example-access-{provider['generation']}"
                provider['refresh'] = f"example-refresh-{provider['generation']}"
                return self.reply(200, {'access_token': provider['access'],
                                        'refresh_token': provider['refresh'],
                                        'expires_in': 2592000, 'token_type': 'Bearer'})

            def do_GET(self):
                provider = cls.provider
                provider['requests'].append(('GET', self.path))
                if self.path == '/api/redirect':
                    return self.reply(302, {}, Location='/api/leak')
                if self.path == '/api/denied':
                    return self.reply(403, {'success': False, 'msg': 'Feature Not Included for the Applied License'})
                if self.headers.get('Authorization') != 'Bearer ' + provider['access']:
                    return self.reply(401, {'error': 'invalid_token'})
                return self.reply(200, {'health': {'status': 'ok'}})

        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f'https://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temporary.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.provider.update(access='example-bootstrap-access', refresh='example-bootstrap-refresh',
                             generation=0, redirect_refresh=False, requests=[])

    def api(self, insecure=True):
        with patch.dict(os.environ, {'OMD_ROOT': self.directory.name}):
            return agent.API(self.url, 'example-bootstrap-access', insecure=insecure, timeout=3,
                             refresh_token='example-bootstrap-refresh')

    def test_refresh_persists_across_new_collector_instances(self):
        first = self.api()
        self.assertEqual(first.get('health'), {'health': {'status': 'ok'}})
        self.assertEqual(self.provider['generation'], 1)
        second = self.api()
        self.assertEqual(second.get('health'), {'health': {'status': 'ok'}})
        self.assertEqual(self.provider['generation'], 1)
        self.assertEqual(second.auth.diagnostics()['rotation'], 'rotated')

    def test_revoked_access_is_replaced_using_rotated_refresh(self):
        self.api().get('health')
        self.provider['access'] = 'example-revoked'
        self.assertEqual(self.api().get('health'), {'health': {'status': 'ok'}})
        self.assertEqual(self.provider['generation'], 2)
        self.assertEqual(self.provider['requests'][-3:], [
            ('GET', '/api/health'), ('POST', '/oauth/token'), ('GET', '/api/health')])

    def test_license_denial_never_triggers_extra_refresh(self):
        api = self.api()
        api.get('health')
        with self.assertRaises(agent.CollectionError):
            api.get('denied')
        self.assertEqual(self.provider['generation'], 1)

    def test_refresh_redirect_is_blocked_before_posting_to_target(self):
        self.provider['redirect_refresh'] = True
        api = self.api()
        self.assertEqual(api.get('health'), {'health': {'status': 'ok'}})
        self.assertEqual(api.auth.diagnostics()['status'], 'warning')
        self.assertNotIn(('POST', '/api/leak'), self.provider['requests'])
        self.assertNotIn(('GET', '/api/leak'), self.provider['requests'])

    def test_authenticated_get_redirect_is_blocked(self):
        api = self.api()
        with self.assertRaises(agent.CollectionError):
            api.get('redirect')
        self.assertNotIn(('GET', '/api/leak'), self.provider['requests'])

    def test_tls_verification_stays_enabled_by_default(self):
        api = self.api(insecure=False)
        with self.assertRaises(agent.CollectionError):
            api.get('health')
        self.assertEqual(self.provider['requests'], [])


if __name__ == '__main__':
    unittest.main()
