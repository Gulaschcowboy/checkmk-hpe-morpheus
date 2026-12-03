# Validation record: version 1.3.0, build 2026-11-30

## Regression suite

`python3 -m unittest discover -s tests -v`: **219 tests pass**.
The suite includes the 170 tests of the accepted 1.2.0 revision and 49 added
OAuth tests. Function-level monitoring tests use small API result-object shims.

New coverage includes initial and scheduled refresh, short token lifetimes,
persisted rotated credentials across collector instances, optional client
secrets, unchanged/omitted refresh tokens, transient failure fallback, retry
backoff, one-time 401 recovery, no 403 recovery loop, stale-token coalescing,
bounded lock waits and collection budgets, corrupt/unsafe state rejection,
symlink/hardlink rejection, wrong ownership/modes, recovery after failed final
rename, unchanged metric-cache identity, clock rollback, secret redaction and
three competing processes sharing one refresh operation.

Six integration tests run a local HTTPS server with a temporary self-signed
certificate and synthetic rolling OAuth tokens. They exercise real urllib form
POSTs, persistent sessions, GET/401/POST/GET recovery, license-denial handling,
GET/POST redirect rejection and default TLS verification. The synthetic provider
does not establish actual Morpheus refresh-token behavior. OpenSSL is used only
to create temporary test certificates; those files are not distributed.

## Real public Checkmk APIs

The actual official public API source snapshots were exercised in separate
Python 3.12 processes:

| Snapshot | Pinned official commit | Result |
| --- | --- | --- |
| 2.4.0p26 | `4ba58f6610852472b1aa27bbfdd867f991b39728` | PASS |
| 2.5.0p19 | `8efcf83a153b201ce640a6c1da9de9c52d9c3650` | PASS |

`tests/validate_public_api.py` checks real Result/Metric/Service objects, all
existing sample platform/infrastructure/extended services, 13 rule forms,
59 named metrics, 40 primary graphs and 13 Perf-O-Meters. It also checks the new
optional OAuth form, command generation, Secret handling, authentication service
states and static-token compatibility. The 2.5 run resolves an actual encrypted
access/refresh password-store fixture through the collector's reference resolver.

## Exact MKP

`tests/validate_package.py` checks both manifests, package/author/version bounds,
all 11 installed files against the source, executable mode, safe paths and Python
syntax. The collector is 0755 and other installed files are 0644. Two consecutive
builder runs must produce identical bytes. `package/SHA256SUMS.txt` identifies
the exact installable archive.

Minimum version is `2.4.0`; Until Version is exactly `2.5.0p99` and is exclusive.
Source/documentation/configuration text is English and uses public example names.
No real tokens, private state, customer URLs or site configuration are packaged.

## Target-site acceptance

No live Morpheus appliance or running Checkmk site/core/GUI is available in the
build environment. The following remain target-site acceptance checks:

1. Install the exact MKP on the central and relevant polling sites and run
   `cmk-validate-plugins` in the site's login environment.
2. Configure a fresh matching access/refresh pair, enable renewal and activate
   changes centrally.
3. Confirm a successful first renewal, source resource collection and the new
   **Morpheus Authentication** service. Inspect provider rotation details.
4. Run another poll and confirm that the persisted session is reused. Confirm
   normal scheduled renewal and investigate any renewal WARN before expiry.
5. Preserve and protect rolling state in the backup plan; use a separate pair
   for each independent polling site.

This record does not assert that Morpheus refresh tokens live indefinitely or
that a provider has no absolute session lifetime.
