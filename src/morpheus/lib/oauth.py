# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
"""Persistent OAuth refresh sessions; no Checkmk dependency and no secret output."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
import socket
import ssl
from pathlib import Path
import stat
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request


class OAuthError(Exception):
    """A sanitized authentication or persistence error."""


def valid_token(value):
    return (isinstance(value, str) and 0 < len(value) <= 8192
            and all(33 <= ord(char) <= 126 for char in value))


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class OAuthSession:
    """One rolling credential chain, shared by collectors on the same site.

    The bootstrap pair stays in the central Checkmk rule. Only the polling site
    owns the rotated pair. Identical bootstrap credentials share a locked state
    regardless of source-host name, preventing concurrent refresh-token reuse.
    """

    MAX_REFRESH_INTERVAL = 86400
    RETRY_INTERVAL = 300
    MAX_STATE_BYTES = 65536
    ERROR_MESSAGES = {
        'refresh_rejected': 'Refresh rejected; replace the matching token pair if expired or revoked',
        'refresh_invalid_grant': 'Refresh token expired, revoked or already consumed; configure a new matching pair',
        'refresh_invalid_client': 'OAuth client rejected; check the client ID and optional client secret',
        'refresh_unsupported_grant': 'The selected Morpheus client does not support the refresh-token grant',
        'refresh_license_denied': 'Morpheus reports that OAuth renewal is not included in the applied license',
        'refresh_unavailable': 'Refresh endpoint unavailable (HTTP/connection/TLS/timeout)',
        'refresh_redirect': 'Refresh endpoint answered with an HTTP redirect; check the Morpheus URL (scheme, host, port)',
        'refresh_not_found': 'Refresh endpoint /oauth/token not found (HTTP 404); check the Morpheus URL',
        'refresh_server_error': 'Refresh endpoint returned an HTTP 5xx server error',
        'refresh_http_error': 'Refresh endpoint returned an unexpected HTTP status',
        'refresh_tls': 'TLS error on the refresh endpoint; check the certificate or the insecure option',
        'refresh_timeout': 'Refresh endpoint timed out',
        'refresh_connection': 'Cannot connect to the refresh endpoint',
        'refresh_invalid_response': 'Refresh endpoint returned an invalid or incomplete OAuth response',
    }

    def __init__(self, url, access_token, refresh_token, opener, *, timeout=20,
                 deadline=None, client_id='morph-api', client_secret=None,
                 state_directory=None):
        if not valid_token(access_token) or not valid_token(refresh_token):
            raise OAuthError('OAuth requires a valid matching access/refresh token pair')
        if not valid_token(client_id) or (client_secret is not None and (
                not isinstance(client_secret, str) or not 0 < len(client_secret) <= 8192
                or any(ord(char) < 32 or ord(char) == 127 for char in client_secret))):
            raise OAuthError('Invalid OAuth client ID or client secret')
        if state_directory is None:
            if not (root := os.environ.get('OMD_ROOT')):
                raise OAuthError('OAuth refresh requires OMD_ROOT or --oauth-state-dir')
            state_directory = Path(root) / 'var/check_mk/morpheus_oauth'
        self.directory = Path(state_directory)
        identity = '\0'.join((url, client_id, access_token, refresh_token, client_secret or ''))
        key = hashlib.sha256(identity.encode()).hexdigest()
        self.path = self.directory / (key + '.json')
        self.pending = self.directory / (key + '.pending')
        self.lock_path = self.directory / (key + '.lock')
        self.url, self.opener = url, opener
        self.client_id, self.client_secret = client_id, client_secret
        self.bootstrap_access, self.bootstrap_refresh = access_token, refresh_token
        self.timeout, self.deadline = timeout, deadline
        self.state = None
        self.failure = None

    def _remaining(self):
        remaining = self.timeout if self.deadline is None else self.deadline - time.monotonic()
        if remaining <= 0:
            raise OAuthError('OAuth refresh exceeded the collection time budget')
        return min(self.timeout, remaining)

    def _prepare_directory(self):
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = self.directory.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) & 0o077):
                raise OAuthError('OAuth state directory must be owned by the site user with mode 0700')
        except OSError:
            raise OAuthError('Cannot create or inspect the private OAuth state directory') from None

    def _open_private(self, path, flags):
        descriptor = None
        try:
            descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o077):
                raise OAuthError('OAuth state files must be private regular files owned by the site user')
            return descriptor
        except FileNotFoundError:
            raise
        except (OSError, OAuthError):
            if descriptor is not None:
                os.close(descriptor)
            raise OAuthError('Cannot safely open OAuth state; check ownership, permissions and symlinks') from None

    @contextmanager
    def _locked(self):
        self._prepare_directory()
        try:
            descriptor = self._open_private(self.lock_path, os.O_CREAT | os.O_RDWR)
        except OSError:
            raise OAuthError('Cannot open the OAuth session lock') from None
        try:
            lock_deadline = time.monotonic() + self._remaining()
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = lock_deadline - time.monotonic()
                    if remaining <= 0:
                        raise OAuthError('Timed out waiting for another OAuth refresh') from None
                    time.sleep(min(0.05, remaining))
            yield
        finally:
            os.close(descriptor)

    def _read(self, path):
        try:
            descriptor = self._open_private(path, os.O_RDONLY)
        except FileNotFoundError:
            return None
        try:
            with os.fdopen(descriptor, 'rb') as source:
                raw = source.read(self.MAX_STATE_BYTES + 1)
            if len(raw) > self.MAX_STATE_BYTES:
                raise ValueError('size')
            state = json.loads(raw)
            if (not isinstance(state, dict) or state.get('schema') != 1
                    or not valid_token(state.get('access_token'))
                    or not valid_token(state.get('refresh_token'))):
                raise ValueError('schema')
            if not {'obtained_at', 'expires_at', 'refresh_at', 'retry_at',
                    'last_attempt', 'error', 'rotation'} <= state.keys():
                raise ValueError('missing fields')
            if not finite(state['refresh_at']) or not finite(state['retry_at']):
                raise ValueError('schedule')
            for field in ('obtained_at', 'expires_at', 'refresh_at', 'retry_at', 'last_attempt'):
                if state.get(field) is not None and (not finite(state[field]) or state[field] < 0):
                    raise ValueError('timestamp')
            if state.get('obtained_at') is not None:
                if not finite(state.get('expires_at')) or not finite(state.get('refresh_at')):
                    raise ValueError('incomplete timestamps')
                if state['expires_at'] <= state['obtained_at']:
                    raise ValueError('expiry')
            # Only locally generated strings are ever reused in monitoring output.
            if state.get('error') is not None and state['error'] not in self.ERROR_MESSAGES:
                raise ValueError('error')
            if state['rotation'] not in ('rotated', 'unchanged', 'not_returned', 'not_observed'):
                raise ValueError('rotation')
            return state
        except (OSError, ValueError, TypeError, UnicodeError):
            raise OAuthError('OAuth state is unreadable or invalid; restore its backup or configure a new token pair') from None

    def _load(self):
        # A complete pending journal survives a failure of the final rename.
        if (state := self._read(self.pending)) is not None:
            try:
                os.replace(self.pending, self.path)
                self._sync_directory()
            except OSError:
                raise OAuthError('A refreshed OAuth session is pending; restore state-directory write access') from None
            return state
        return self._read(self.path)

    def _sync_directory(self):
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _save(self, state):
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix=self.path.stem + '.', dir=self.directory)
            with os.fdopen(descriptor, 'w', encoding='utf-8') as destination:
                json.dump(state, destination, ensure_ascii=True, separators=(',', ':'))
                destination.flush()
                os.fsync(destination.fileno())
            os.replace(temporary, self.pending)
            temporary = None
            self._sync_directory()
            os.replace(self.pending, self.path)
            self._sync_directory()
        except OSError:
            raise OAuthError('Cannot persist OAuth credentials; check free space and write access before retrying') from None
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass

    def _request_refresh(self, refresh_token):
        # Same shape as the Morpheus API documentation: grant type, client and
        # scope in the query string, only the secrets in the form body. A body-only
        # request was observed to fail with HTTP 5xx on a Morpheus 9.1 appliance.
        query = urlencode({'grant_type': 'refresh_token', 'client_id': self.client_id, 'scope': 'write'})
        form = {'refresh_token': refresh_token}
        if self.client_secret is not None:
            form['client_secret'] = self.client_secret
        request = Request(self.url + '/oauth/token?' + query, data=urlencode(form).encode(),
                          headers={'Accept': 'application/json',
                                   'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
        try:
            with self.opener.open(request, timeout=self._remaining()) as response:
                raw = response.read(self.MAX_STATE_BYTES + 1)
            if len(raw) > self.MAX_STATE_BYTES:
                return None, 'refresh_invalid_response'
            payload = json.loads(raw)
            if (not isinstance(payload, dict) or payload.get('success') is False
                    or 'error' in payload or not valid_token(payload.get('access_token'))):
                return None, 'refresh_invalid_response'
            refresh = payload.get('refresh_token')
            if refresh is not None and not valid_token(refresh):
                return None, 'refresh_invalid_response'
            if str(payload.get('token_type', 'Bearer')).lower() != 'bearer':
                return None, 'refresh_invalid_response'
            ttl = payload.get('expires_in')
            if isinstance(ttl, str):
                ttl = float(ttl)
            if not finite(ttl) or ttl <= 0:
                return None, 'refresh_invalid_response'
            now = time.time()
            if not finite(now + ttl):
                return None, 'refresh_invalid_response'
            return {'access_token': payload['access_token'],
                    'refresh_token': refresh or refresh_token,
                    'obtained_at': now, 'expires_at': now + ttl,
                    'refresh_at': now + min(self.MAX_REFRESH_INTERVAL, ttl - min(300, ttl * 0.2)),
                    'rotation': ('not_returned' if refresh is None else
                                 'rotated' if refresh != refresh_token else 'unchanged')}, None
        except HTTPError as exc:
            # Only recognized codes/messages are translated to fixed text.
            # Never include a raw response body or reason in monitoring output.
            error = ('refresh_rejected' if exc.code in (400, 401, 403) else
                     'refresh_redirect' if 300 <= exc.code < 400 else
                     'refresh_not_found' if exc.code == 404 else
                     'refresh_server_error' if 500 <= exc.code < 600 else 'refresh_http_error')
            if exc.code in (400, 401, 403):
                try:
                    raw = exc.read(self.MAX_STATE_BYTES + 1)
                    payload = json.loads(raw) if len(raw) <= self.MAX_STATE_BYTES else {}
                    if isinstance(payload, dict):
                        error = {'invalid_grant': 'refresh_invalid_grant',
                                 'invalid_client': 'refresh_invalid_client',
                                 'unsupported_grant_type': 'refresh_unsupported_grant'}.get(payload.get('error'), error)
                        if payload.get('msg') == 'Feature Not Included for the Applied License':
                            error = 'refresh_license_denied'
                except (ValueError, TypeError, UnicodeError, OSError):
                    pass
            return None, error
        except (TimeoutError, socket.timeout):
            return None, 'refresh_timeout'
        except ssl.SSLError:
            return None, 'refresh_tls'
        except URLError as exc:
            if isinstance(exc.reason, ssl.SSLError):
                return None, 'refresh_tls'
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                return None, 'refresh_timeout'
            return None, 'refresh_connection'
        except OSError:
            return None, 'refresh_connection'
        except (ValueError, TypeError, UnicodeError):
            return None, 'refresh_invalid_response'

    def token(self, *, rejected_token=None):
        """Get the active token, or refresh it once under a process lock.

        A soft failure preserves a still-usable access token and becomes WARN.
        A rejected/known-expired token never silently falls back to the bootstrap.
        """
        with self._locked():
            state = self._load()
            if state is None:
                state = {'schema': 1, 'access_token': self.bootstrap_access,
                         'refresh_token': self.bootstrap_refresh, 'obtained_at': None,
                         'expires_at': None, 'refresh_at': 0, 'retry_at': 0,
                         'last_attempt': None, 'error': None, 'rotation': 'not_observed'}
                # Verify persistence BEFORE attempting any upstream rotation.
                self._save(state)
            self.state = state
            now = time.time()
            expired = state.get('expires_at') is not None and now >= state['expires_at']
            rejected = rejected_token is not None and rejected_token == state['access_token']
            clock_changed = state.get('obtained_at') is not None and state['obtained_at'] > now + 300
            due = rejected or expired or clock_changed or now >= state.get('refresh_at', 0)
            if not due:
                return state['access_token']
            if state.get('retry_at', 0) > now:
                if rejected or expired:
                    raise OAuthError('OAuth access token is unusable and refresh is in retry backoff; check Morpheus Authentication')
                return state['access_token']
            result, error = self._request_refresh(state['refresh_token'])
            state = dict(state, last_attempt=time.time())
            if error is not None:
                state.update(error=error, retry_at=time.time() + self.RETRY_INTERVAL)
                self._save(state)
                self.state = state
                if rejected or expired:
                    raise OAuthError('OAuth refresh failed and the access token is unusable; check Morpheus Authentication')
                return state['access_token']
            state.update(result, error=None, retry_at=0)
            # Save the new refresh token before using the new access token.
            self._save(state)
            self.state = state
            self.failure = None
            return state['access_token']

    def diagnostics(self):
        """Strict allowlist of non-secret authentication metadata."""
        state = self.state or {}
        now = time.time()
        expired = state.get('expires_at') is not None and now >= state['expires_at']
        status = 'critical' if self.failure or expired else 'warning' if state.get('error') else 'ok'
        return {'mode': 'oauth_refresh', 'status': status,
                'message': self.failure or self.ERROR_MESSAGES.get(state.get('error'), 'Automatic token refresh active'),
                'client_id': self.client_id, 'expires_at': state.get('expires_at'),
                'last_refresh': state.get('obtained_at'), 'next_refresh': state.get('refresh_at'),
                'retry_at': state.get('retry_at'), 'rotation': state.get('rotation', 'not_observed')}
