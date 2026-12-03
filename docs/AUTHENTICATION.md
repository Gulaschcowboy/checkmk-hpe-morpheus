# Automatic OAuth token renewal

Version 1.3.0 supports static access tokens and optional rolling OAuth sessions.
Resource monitoring remains GET-only. Renewal sends a form-encoded
`POST /oauth/token` with `grant_type=refresh_token`, `client_id` and the active
refresh token; a client secret is included only when explicitly configured.
The implementation does not call `/api/clients` or require OAuth-client
administration. The appliance must allow the refresh grant for the selected client.

## Configure through Checkmk Setup

1. In the Morpheus account used for monitoring, open **User Settings > API Keys**.
   Create a separate key for this polling site, normally with client `morph-api`.
   Copy its complete **Access Token** and **Refresh Token** while displayed.
   Both values must come from the same key. A new key leaves the old monitoring
   key available while this configuration is prepared.
2. Add two secrets in Checkmk **Setup > General > Password store**, for example
   `morpheus-access` and `morpheus-refresh`.
3. Edit the existing **HPE Morpheus** special-agent rule. Select the access secret
   in **API bearer token**. Enable **Automatically renew API tokens (OAuth refresh
   token)** and select the matching refresh secret in **Initial refresh token**.
4. Set **OAuth client ID** to the key's client ID, normally `morph-api`.
   Leave the optional client-secret field disabled unless this client requires one.
5. Keep the existing cloud filter, host identities, prefix and collection options.
   Save and activate changes through the central site for centrally managed setups.
6. Rescan the source host and accept **Morpheus Authentication**. Its Details show
   the last successful renewal, next renewal and refresh-token rotation result.

An existing static-token rule works unchanged until the new option is enabled.
Use a fresh site login shell for CLI verification, especially on Checkmk 2.5 where
password-store reference resolution needs the site's exported key-file environment.

## Renewal and failure behavior

- The first run renews immediately to learn the actual access-token lifetime.
- Subsequent runs use the persisted access token. The next renewal is scheduled
  before its expiration, or after 24 hours, whichever comes first. Renewal is
  performed during a poll, so the source host must continue to be checked.
- A GET returning HTTP 401 permits one reactive renewal attempt and one GET retry
  per collector run, shared across endpoints.
  HTTP 403, including license-feature denials, does not trigger this retry.
- A newly returned refresh token is saved before using the new access token.
  If the server omits it, the previous refresh token is retained. The service
  distinguishes a rotated, unchanged or omitted refresh token in Details.
- A failed renewal preserves a still-valid access token and produces WARN.
  Failed attempts back off for five minutes. Known-expired or rejected access
  cannot be used as an automatic fallback and produces a collection failure.
- The source API service, existing VM/infrastructure checks and original metric
  timestamps keep their existing behavior. No credentials or raw OAuth error
  bodies are included in agent output.

This feature does not create a non-expiring credential or override Morpheus
security policy. An expired/revoked refresh token, disabled account or fixed
provider session limit can require a new pair. A rotated refresh token does not
by itself prove that a provider has no absolute session lifetime. Unchanged
refresh tokens can keep their original expiry, which this API does not expose.
Validate actual renewal/rotation on the target appliance before relying on
unattended operation; local tests use a synthetic OAuth provider.

## Persistent credentials and distributed monitoring

The collecting site saves the active pair in
`$OMD_ROOT/var/check_mk/morpheus_oauth/`. Directory mode is 0700 and credential,
lock and pending-journal files are 0600, owned by the site user. Credentials are
plaintext protected by those access controls. Files are named using a SHA-256
identity, not the token. Symlinks, hardlinks, insecure modes and foreign ownership
are rejected. Updates use a process lock, a durable pending journal and atomic
replacement; a complete pending journal is recovered on the next poll.

The configured Password-store entries remain the **bootstrap** pair. The active
pair is deliberately not pushed back into central configuration. Activating or
replicating unchanged configuration does not replace the rolling local state.
Bootstrap tokens may appear expired in Morpheus while the local rolling pair is
healthy; use the authentication service to inspect the active session.

**Use a different token pair for each independent polling site.** Identical pairs
share a lock only within one site. Independent servers do not share that lock and
can invalidate each other's refresh chains. When moving collection to another
site, create and configure a new matching pair, or deliberately migrate the
current private state while preserving its ownership and permissions.

Include this directory in protected site backups. Do not place live state in an
MKP, source archive, Git repository or support attachment. Restore a current
backup only when it remains compatible with the provider's active refresh chain;
an older backup may contain an already-consumed refresh token.

## Recovery and rollback

For revoked, expired or lost state, generate a new matching pair in Morpheus and
replace **both** Checkmk bootstrap secrets. A changed pair creates a new local
session identity. Do not delete a working state file as a routine cache cleanup;
the original refresh token may already have been consumed.

If state persistence fails, fix free space/ownership/write access before retrying.
Keep any `.pending` file: it can contain the newly rotated pair. Storage loss or
an interrupted response after provider-side rotation can still require reseeding;
the plugin cannot make an upstream OAuth operation and local disk write one
atomic transaction.

Before downgrading below 1.3.0, configure a newly issued valid static access token
and disable/remove **Automatically renew API tokens** in the rule. Older packages
cannot read the rolling state or their new rule element. Keep a protected copy
of rolling state until the rollback has been verified.

Reference: [Morpheus OAuth token endpoint](https://apidocs.morpheusdata.com/reference/getaccesstoken).
