# Security reports

Contact **pawel.wladzinski@vayana.pl** privately for suspected vulnerabilities. Do not put credentials or an exploitable issue with sensitive installation details in a public ticket. No response-time or support SLA is promised.

Provide package, Checkmk and Morpheus versions, a minimal sanitized reproduction, expected impact and any suggested mitigation. Never send a live token; revoke credentials if they were exposed.

Use a dedicated read-access API account, TLS verification and appropriately restricted Checkmk access. The package reads monitoring data through HTTPS and does not modify Morpheus objects. Optional token renewal posts to `/oauth/token`. Checkmk 2.5 passes bootstrap secret references; the compatible 2.4 transport passes resolved arguments and needs local process access controls.

Rolling credentials are plaintext site-owned files, mode 0600 inside `$OMD_ROOT/var/check_mk/morpheus_oauth/` (0700). Treat that directory and its backups as secrets. It is excluded from published source and packages. Do not share a rolling pair between independent polling sites, export live state in diagnostics, or overwrite state with the original bootstrap pair. Symlinks, hardlinks, insecure modes and mismatched owners are rejected. See [authentication](docs/AUTHENTICATION.md) for credential recovery and the limits of provider refresh-token lifetime.

Checkmk 2.4 and 2.5 are targeted within the package's documented bounds. Other versions require validation before use.
