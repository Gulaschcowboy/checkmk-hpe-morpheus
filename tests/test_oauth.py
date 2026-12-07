# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
"""OAuth protocol, persistence, retry, concurrency and redaction regressions."""
import copy
import io
import json
import multiprocessing
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

from test_morpheus import ROOT, FIXTURE, load

agent = load('oauth_collector', ROOT / 'src/morpheus/libexec/agent_morpheus')
from morpheus.lib import oauth

checks = load('oauth_checks', ROOT / 'src/morpheus/agent_based/morpheus.py')

URL = 'https://morpheus.example.com'
ACCESS = 'example-bootstrap-access'
REFRESH = 'example-bootstrap-refresh'


class Reply(io.BytesIO):
    def __init__(self, payload):
        super().__init__(payload if isinstance(payload, bytes) else json.dumps(payload).encode())


class Opener:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        if not self.replies:
            raise AssertionError('Unexpected network request: ' + request.full_url)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply)


def tokens(number=1, ttl=2592000, **extra):
    return dict(access_token=f'example-access-{number}', refresh_token=f'example-refresh-{number}',
                expires_in=ttl, token_type='Bearer', **extra)


def http_error(code):
    return HTTPError(URL, code, 'untrusted error text: ' + REFRESH, {}, io.BytesIO(REFRESH.encode()))


class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / 'oauth'
        self.now = time.time()
        self.clock = patch.object(oauth.time, 'time', side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def session(self, opener, **kwargs):
        return oauth.OAuthSession(URL, ACCESS, REFRESH, opener,
                                  state_directory=self.directory, **kwargs)

    def api(self, opener):
        with patch.dict(os.environ, {'OMD_ROOT': self.temporary.name}):
            api = agent.API(URL, ACCESS, refresh_token=REFRESH,
                            oauth_state_dir=self.directory)
        api.opener = api.auth.opener = opener
        return api

    def test_initial_refresh_is_saved_privately_before_use(self):
        opener = Opener(tokens())
        session = self.session(opener)
        self.assertEqual(session.token(), 'example-access-1')
        saved = json.loads(session.path.read_text())
        self.assertEqual(saved['refresh_token'], 'example-refresh-1')
        self.assertEqual(stat.S_IMODE(session.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(session.lock_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(session.directory.stat().st_mode), 0o700)
        self.assertNotIn(REFRESH, session.path.name)
        self.assertFalse(session.pending.exists())
        request, timeout = opener.calls[0]
        # Documented Morpheus shape: grant/client/scope in the query, secrets in the body.
        self.assertEqual(request.full_url, URL + '/oauth/token?grant_type=refresh_token&client_id=morph-api&scope=write')
        self.assertEqual(request.get_method(), 'POST')
        self.assertNotIn(REFRESH, request.full_url)
        self.assertEqual(parse_qs(request.data.decode()), {'refresh_token': [REFRESH]})
        self.assertEqual(request.get_header('Content-type'), 'application/x-www-form-urlencoded')
        self.assertLessEqual(timeout, 20)

    def test_restart_uses_rotated_pair_instead_of_bootstrap(self):
        self.session(Opener(tokens())).token()
        opener = Opener()
        self.assertEqual(self.session(opener).token(), 'example-access-1')
        self.assertFalse(opener.calls)

    def test_daily_refresh_uses_latest_refresh_token(self):
        self.session(Opener(tokens())).token()
        self.now += 86400
        opener = Opener(tokens(2))
        session = self.session(opener)
        self.assertEqual(session.token(), 'example-access-2')
        self.assertEqual(parse_qs(opener.calls[0][0].data.decode())['refresh_token'], ['example-refresh-1'])
        self.assertEqual(session.diagnostics()['rotation'], 'rotated')
        self.assertEqual(session.diagnostics()['status'], 'ok')

    def test_refresh_is_before_short_access_token_expiry(self):
        session = self.session(Opener(tokens(ttl=60)))
        session.token()
        self.assertAlmostEqual(session.state['refresh_at'] - self.now, 48)
        self.assertAlmostEqual(session.state['expires_at'] - self.now, 60)

    def test_string_expiration_is_supported(self):
        session = self.session(Opener(tokens(ttl='3600')))
        session.token()
        self.assertAlmostEqual(session.state['expires_at'] - self.now, 3600)

    def test_optional_client_secret_is_form_encoded(self):
        opener = Opener(tokens())
        self.session(opener, client_id='example-client', client_secret='example:secret+&value').token()
        request = opener.calls[0][0]
        body = parse_qs(request.data.decode())
        self.assertEqual(parse_qs(request.full_url.partition('?')[2])['client_id'], ['example-client'])
        self.assertEqual(body['client_secret'], ['example:secret+&value'])
        self.assertNotIn('secret', request.full_url)

    def test_omitted_refresh_token_keeps_current_value(self):
        response = tokens()
        del response['refresh_token']
        session = self.session(Opener(response))
        session.token()
        self.assertEqual(session.state['refresh_token'], REFRESH)
        self.assertEqual(session.diagnostics()['rotation'], 'not_returned')

    def test_unchanged_refresh_is_reported_honestly(self):
        response = tokens()
        response['refresh_token'] = REFRESH
        session = self.session(Opener(response))
        session.token()
        self.assertEqual(session.diagnostics()['rotation'], 'unchanged')
        self.assertNotIn('refresh_token', session.diagnostics())

    def test_refresh_failure_preserves_still_valid_access_and_retries_later(self):
        session = self.session(Opener(tokens()))
        session.token()
        self.now += 86400
        opener = Opener(http_error(503), tokens(2))
        session = self.session(opener)
        self.assertEqual(session.token(), 'example-access-1')
        self.assertEqual(session.diagnostics()['status'], 'warning')
        self.assertEqual(session.token(), 'example-access-1')
        self.assertEqual(len(opener.calls), 1)
        self.now += 300
        self.assertEqual(session.token(), 'example-access-2')
        self.assertEqual(session.diagnostics()['status'], 'ok')

    def test_initial_rejected_refresh_keeps_bootstrap_access_with_warning(self):
        session = self.session(Opener(http_error(400)))
        self.assertEqual(session.token(), ACCESS)
        self.assertEqual(session.diagnostics()['status'], 'warning')
        self.assertIn('Refresh rejected', session.diagnostics()['message'])

    def test_expired_access_and_failed_refresh_is_critical(self):
        self.session(Opener(tokens(ttl=60))).token()
        self.now += 61
        session = self.session(Opener(http_error(400)))
        with self.assertRaises(oauth.OAuthError):
            session.token()
        self.assertEqual(session.diagnostics()['status'], 'critical')
        with self.assertRaises(oauth.OAuthError):
            session.token()

    def test_401_refreshes_once_and_retries_get(self):
        self.session(Opener(tokens())).token()
        opener = Opener(http_error(401), tokens(2), {'health': {}})
        api = self.api(opener)
        self.assertEqual(api.get('health'), {'health': {}})
        self.assertEqual([r.get_method() for r, _ in opener.calls], ['GET', 'POST', 'GET'])
        self.assertEqual(opener.calls[2][0].get_header('Authorization'), 'Bearer example-access-2')

    def test_second_401_stops_without_refresh_loop(self):
        self.session(Opener(tokens())).token()
        opener = Opener(http_error(401), tokens(2), http_error(401))
        api = self.api(opener)
        with self.assertRaises(agent.CollectionError):
            api.get('health')
        self.assertEqual(len(opener.calls), 3)
        self.assertEqual(api.auth.diagnostics()['status'], 'critical')

    def test_403_does_not_refresh(self):
        self.session(Opener(tokens())).token()
        opener = Opener(http_error(403))
        api = self.api(opener)
        with self.assertRaises(agent.CollectionError):
            api.get('health')
        self.assertEqual([r.get_method() for r, _ in opener.calls], ['GET'])

    def test_reactive_refresh_is_bounded_across_all_endpoints_in_a_run(self):
        self.session(Opener(tokens())).token()
        opener = Opener(http_error(401), tokens(2), {'health': {}}, http_error(401))
        api = self.api(opener)
        api.get('health')
        with self.assertRaises(agent.CollectionError):
            api.get('license')
        self.assertEqual([r.get_method() for r, _ in opener.calls], ['GET', 'POST', 'GET', 'GET'])

    def test_static_mode_retains_401_behavior(self):
        opener = Opener(http_error(401))
        api = agent.API(URL, ACCESS)
        api.opener = opener
        with self.assertRaises(agent.CollectionError):
            api.get('health')
        self.assertIsNone(api.auth)
        self.assertEqual(len(opener.calls), 1)

    def test_a_concurrent_401_uses_other_collectors_new_token(self):
        session = self.session(Opener(tokens()))
        old = session.token()
        self.now += 86400
        self.session(Opener(tokens(2))).token()
        opener = Opener()
        session = self.session(opener)
        self.assertEqual(session.token(rejected_token=old), 'example-access-2')
        self.assertFalse(opener.calls)

    def test_network_failure_is_sanitized(self):
        session = self.session(Opener(URLError('secret ' + REFRESH)))
        self.assertEqual(session.token(), ACCESS)
        self.assertNotIn(REFRESH, json.dumps(session.diagnostics()))

    def test_transport_failures_are_classified(self):
        import ssl
        variants = [(http_error(302), 'refresh_redirect'),
                    (http_error(404), 'refresh_not_found'),
                    (http_error(502), 'refresh_server_error'),
                    (http_error(418), 'refresh_http_error'),
                    (URLError(ssl.SSLError('secret ' + REFRESH)), 'refresh_tls'),
                    (URLError(TimeoutError('secret ' + REFRESH)), 'refresh_timeout'),
                    (TimeoutError(), 'refresh_timeout'),
                    (URLError(ConnectionRefusedError('secret ' + REFRESH)), 'refresh_connection')]
        for index, (failure, expected) in enumerate(variants):
            with self.subTest(expected=expected):
                self.directory = Path(self.temporary.name) / f'transport-{index}'
                session = self.session(Opener(failure))
                self.assertEqual(session.token(), ACCESS)
                diagnostics = session.diagnostics()
                self.assertEqual(diagnostics['message'], oauth.OAuthSession.ERROR_MESSAGES[expected])
                self.assertEqual(diagnostics['status'], 'warning')
                self.assertNotIn(REFRESH, json.dumps(diagnostics))

    def test_provider_error_codes_are_translated_without_raw_messages(self):
        variants = [({'error': 'invalid_grant'}, 'refresh_invalid_grant'),
                    ({'error': 'invalid_client'}, 'refresh_invalid_client'),
                    ({'error': 'unsupported_grant_type'}, 'refresh_unsupported_grant'),
                    ({'msg': 'Feature Not Included for the Applied License'}, 'refresh_license_denied')]
        for index, (body, expected) in enumerate(variants):
            with self.subTest(expected=expected):
                body['error_description'] = REFRESH
                response = HTTPError(URL, 403, REFRESH, {}, io.BytesIO(json.dumps(body).encode()))
                session = oauth.OAuthSession(URL, ACCESS, REFRESH, Opener(response),
                                            state_directory=self.directory / str(index))
                self.assertEqual(session.token(), ACCESS)
                self.assertEqual(session.state['error'], expected)
                self.assertNotIn(REFRESH, json.dumps(session.diagnostics()))

    def test_malformed_responses_do_not_replace_credentials(self):
        variants = [b'not-json', [], {'error': REFRESH}, tokens(ttl=0), tokens(ttl=-1),
                    tokens(ttl=True), tokens(ttl=float('nan')), tokens(ttl='inf'),
                    dict(tokens(), token_type='Basic'), dict(tokens(), access_token='x\nsecret'),
                    dict(tokens(), access_token=''), dict(tokens(), refresh_token=False),
                    dict(tokens(), success=False), dict(tokens(), error='invalid_grant'),
                    b' ' * (oauth.OAuthSession.MAX_STATE_BYTES + 1)]
        missing_ttl = tokens()
        del missing_ttl['expires_in']
        variants.append(missing_ttl)
        for index, response in enumerate(variants):
            with self.subTest(index=index):
                session = oauth.OAuthSession(URL, ACCESS, REFRESH, Opener(response),
                                            state_directory=self.directory / str(index))
                self.assertEqual(session.token(), ACCESS)
                saved = json.loads(session.path.read_text())
                self.assertEqual(saved['access_token'], ACCESS)
                self.assertEqual(saved['refresh_token'], REFRESH)
                self.assertEqual(session.diagnostics()['status'], 'warning')

    def test_tokens_with_control_characters_are_rejected(self):
        for token in ('', 'x\nsecret', 'x\rsecret', 'x\tsecret', 'x secret', '\x00', 'x\x7f', 'x' * 8193):
            with self.subTest(token_length=len(token)):
                with self.assertRaises(oauth.OAuthError):
                    oauth.OAuthSession(URL, ACCESS, token, Opener(), state_directory=self.directory)

    def test_credentials_and_appliance_isolate_sessions(self):
        paths = {self.session(Opener()).path}
        for url, access, refresh, client in (
                ('https://another.example.com', ACCESS, REFRESH, 'morph-api'),
                (URL, ACCESS + '-new', REFRESH, 'morph-api'),
                (URL, ACCESS, REFRESH + '-new', 'morph-api'),
                (URL, ACCESS, REFRESH, 'another-client')):
            paths.add(oauth.OAuthSession(url, access, refresh, Opener(), client_id=client,
                                        state_directory=self.directory).path)
        self.assertEqual(len(paths), 5)

    def test_oauth_does_not_invalidate_vm_or_hardware_caches(self):
        with patch.dict(os.environ, {'OMD_ROOT': self.temporary.name}):
            static = agent.API(URL, ACCESS)
            rolling = agent.API(URL, ACCESS, refresh_token=REFRESH, oauth_state_dir=self.directory)
        rolling.auth.opener = Opener(tokens())
        rolling.auth.token()
        self.assertEqual(static.vm_stats_cache.directory, rolling.vm_stats_cache.directory)
        self.assertEqual(static.hardware_cache.directory, rolling.hardware_cache.directory)

    def test_corrupt_state_is_not_silently_reset(self):
        session = self.session(Opener(tokens()))
        session.token()
        session.path.write_text('{broken')
        opener = Opener()
        with self.assertRaises(oauth.OAuthError):
            self.session(opener).token()
        self.assertFalse(opener.calls)
        self.assertEqual(session.path.read_text(), '{broken')

    def test_tampered_metadata_cannot_leak_as_diagnostics(self):
        session = self.session(Opener(tokens()))
        session.token()
        state = json.loads(session.path.read_text())
        for field in ('error', 'rotation', 'retry_at'):
            with self.subTest(field=field):
                changed = dict(state, **{field: REFRESH})
                session.path.write_text(json.dumps(changed))
                with self.assertRaises(oauth.OAuthError):
                    self.session(Opener()).token()

    def test_state_directory_symlink_is_rejected(self):
        target = Path(self.temporary.name) / 'target'
        target.mkdir(mode=0o700)
        self.directory.symlink_to(target, target_is_directory=True)
        with self.assertRaises(oauth.OAuthError):
            self.session(Opener()).token()

    def test_state_file_symlink_is_rejected(self):
        session = self.session(Opener(tokens()))
        session.token()
        target = session.path.with_suffix('.other')
        session.path.rename(target)
        session.path.symlink_to(target)
        with self.assertRaises(oauth.OAuthError):
            self.session(Opener()).token()

    def test_hardlinked_state_file_is_rejected(self):
        session = self.session(Opener(tokens()))
        session.token()
        os.link(session.path, session.path.with_suffix('.other'))
        with self.assertRaises(oauth.OAuthError):
            self.session(Opener()).token()

    def test_insecure_directory_and_file_modes_are_rejected(self):
        session = self.session(Opener(tokens()))
        session.token()
        session.directory.chmod(0o755)
        with self.assertRaises(oauth.OAuthError):
            self.session(Opener()).token()
        session.directory.chmod(0o700)
        session.path.chmod(0o644)
        with self.assertRaises(oauth.OAuthError):
            self.session(Opener()).token()

    def test_wrong_owner_is_rejected(self):
        session = self.session(Opener(tokens()))
        session.token()
        with patch.object(oauth.os, 'geteuid', return_value=os.geteuid() + 1):
            with self.assertRaises(oauth.OAuthError):
                self.session(Opener()).token()

    def test_lock_wait_is_bounded(self):
        session = self.session(Opener(tokens()))
        session.token()
        with session.lock_path.open('r+') as lock:
            oauth.fcntl.flock(lock, oauth.fcntl.LOCK_EX)
            waiting = self.session(Opener(), deadline=time.monotonic() + 0.04)
            with self.assertRaises(oauth.OAuthError):
                waiting.token()

    def test_exhausted_collection_budget_prevents_refresh_request(self):
        opener = Opener()
        session = self.session(opener, deadline=time.monotonic() - 1)
        with self.assertRaises(oauth.OAuthError):
            session.token()
        self.assertFalse(opener.calls)

    def test_no_state_location_outside_site_requires_explicit_directory(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(oauth.OAuthError):
                oauth.OAuthSession(URL, ACCESS, REFRESH, Opener())

    def test_pending_rotation_survives_final_rename_failure(self):
        session = self.session(Opener(tokens()))
        replace = os.replace
        count = 0
        def fail_final_once(source, destination):
            nonlocal count
            if Path(source) == session.pending:
                count += 1
                if count == 2:
                    raise OSError('simulated final rename failure')
            return replace(source, destination)
        with patch.object(oauth.os, 'replace', side_effect=fail_final_once):
            with self.assertRaises(oauth.OAuthError):
                session.token()
        self.assertEqual(json.loads(session.pending.read_text())['refresh_token'], 'example-refresh-1')
        recovered = self.session(Opener())
        self.assertEqual(recovered.token(), 'example-access-1')
        self.assertFalse(session.pending.exists())

    def test_persistence_failure_before_refresh_never_sends_tokens(self):
        opener = Opener()
        session = self.session(opener)
        with patch.object(session, '_save', side_effect=oauth.OAuthError('Cannot persist OAuth credentials')):
            with self.assertRaises(oauth.OAuthError):
                session.token()
        self.assertFalse(opener.calls)

    def test_clock_rollback_forces_a_refresh(self):
        self.session(Opener(tokens())).token()
        self.now -= 600
        session = self.session(Opener(tokens(2)))
        self.assertEqual(session.token(), 'example-access-2')

    def test_metadata_contains_no_credentials(self):
        session = self.session(Opener(tokens()))
        session.token()
        text = json.dumps(session.diagnostics())
        for secret in (ACCESS, REFRESH, 'example-access-1', 'example-refresh-1'):
            self.assertNotIn(secret, text)

    def test_only_one_refresh_across_competing_processes(self):
        context = multiprocessing.get_context('fork')
        counter = context.Value('i', 0)
        barrier = context.Barrier(3)
        output = context.Queue()
        directory = self.directory
        class SharedOpener:
            def open(self, request, timeout):
                with counter.get_lock():
                    counter.value += 1
                time.sleep(0.05)
                return Reply(tokens())
        def worker():
            try:
                barrier.wait(timeout=5)
                session = oauth.OAuthSession(URL, ACCESS, REFRESH, SharedOpener(), state_directory=directory)
                output.put(session.token())
            except Exception as exc:
                output.put(type(exc).__name__)
        processes = [context.Process(target=worker) for _ in range(3)]
        for process in processes:
            process.start()
        try:
            results = [output.get(timeout=8) for _ in processes]
        finally:
            for process in processes:
                process.join(timeout=8)
                if process.is_alive():
                    process.terminate()
        self.assertEqual(results, ['example-access-1'] * 3)
        self.assertEqual(counter.value, 1)

    def test_authentication_discovery_and_severity(self):
        self.assertEqual(len(list(checks.discover_auth({'mode': 'oauth_refresh'}))), 1)
        self.assertFalse(list(checks.discover_auth({'mode': 'static'})))
        for status, expected in (('ok', 0), ('warning', 1), ('critical', 2), ('bad', 3)):
            rows = list(checks.check_auth({'status': status, 'message': 'Example authentication state'}))
            self.assertEqual(rows[0].state, expected)

    def test_expired_token_never_reports_healthy(self):
        rows = list(checks.check_auth({'status': 'ok', 'expires_at': time.time() - 10}))
        self.assertTrue(any(getattr(row, 'state', 0) == 2 for row in rows))

    def test_main_failure_emits_authentication_and_no_piggyback(self):
        api = self.api(Opener(http_error(400), http_error(401)))
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ['agent_morpheus', '--url', URL, '--token', ACCESS, '--refresh-token', REFRESH]
        with patch.object(agent, 'API', return_value=api), patch.object(agent.sys, 'argv', argv), \
                patch('sys.stdout', stdout), patch('sys.stderr', stderr):
            self.assertEqual(agent.main(), 1)
        self.assertIn('<<<morpheus_auth:sep(0)>>>', stdout.getvalue())
        self.assertNotIn('<<<<', stdout.getvalue())
        for secret in (ACCESS, REFRESH):
            self.assertNotIn(secret, stdout.getvalue() + stderr.getvalue())

    def test_main_success_emits_authentication_metadata(self):
        api = self.api(Opener(tokens()))
        def collect(*args):
            api.auth.token()
            return copy.deepcopy(FIXTURE)
        stdout = io.StringIO()
        argv = ['agent_morpheus', '--url', URL, '--token', ACCESS, '--refresh-token', REFRESH]
        with patch.object(agent, 'API', return_value=api), patch.object(agent, 'collect', side_effect=collect), \
                patch.object(agent.sys, 'argv', argv), patch('sys.stdout', stdout):
            self.assertEqual(agent.main(), 0)
        self.assertIn('<<<morpheus_auth:sep(0)>>>', stdout.getvalue())
        for secret in (ACCESS, REFRESH, 'example-access-1', 'example-refresh-1'):
            self.assertNotIn(secret, stdout.getvalue())

    def test_credential_file_and_password_reference(self):
        source = Path(self.temporary.name) / 'credential'
        source.write_text(ACCESS + '\n')
        import types
        args = types.SimpleNamespace(token_file=str(source), token=None)
        self.assertEqual(agent.read_secret(args, 'token'), ACCESS)
        secret_api = types.ModuleType('cmk.password_store.v1_unstable')
        secret_api.dereference_secret = lambda value: types.SimpleNamespace(reveal=lambda: ACCESS)
        with patch.dict(agent.sys.modules, {'cmk.password_store.v1_unstable': secret_api}):
            self.assertEqual(agent.read_secret(types.SimpleNamespace(token_id='reference'), 'token'), ACCESS)


if __name__ == '__main__':
    unittest.main()
