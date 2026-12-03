# HPE Morpheus Monitoring 1.3.0

Add optional automatic OAuth token renewal for Morpheus monitoring. Configure a
matching access/refresh token pair in Checkmk Password store and enable the new
option in the existing HPE Morpheus special-agent rule. OAuth-client management
and `/api/clients` are not used.

The polling site renews before access expiry and at least daily while checks are
running, saves rotated credentials privately and reuses them across collector
processes. A process lock prevents competing renewals on the same site. A new
**Morpheus Authentication** service reports renewal health, expiry and provider
refresh-token rotation. A transient renewal failure keeps valid access with WARN;
HTTP 401 permits one renewal/retry and HTTP 403 never starts a renewal loop.

Static-token rules remain supported. Existing infrastructure and VM service
names, host identities, metrics, cached sample timestamps and thresholds are
preserved. Checkmk 2.5 uses public password-store references; 2.4 keeps its
documented argument transport.

Minimum Checkmk **2.4.0**; Until Version **2.5.0p99** (exclusive). Morpheus API 9.1.
Monitoring uses GET; optional authentication renewal uses POST `/oauth/token`.

See the [upgrade guide](https://github.com/pwladzinski/checkmk-morpheus/blob/v1.3.0/docs/UPGRADE_1.3.0.md) and [authentication guide](https://github.com/pwladzinski/checkmk-morpheus/blob/v1.3.0/docs/AUTHENTICATION.md).
Use one token pair per independent polling site. Provider refresh-token expiry,
revocation or absolute lifetime can still require a new pair; this feature does
not create a non-expiring credential. Validate actual renewal on your appliance.

Maintainer: Pawel Wladzinski <pawel.wladzinski@vayana.pl>. License: GPL-2.0-only.
