# Security reports

Report suspected vulnerabilities privately via GitHub: https://github.com/Gulaschcowboy/checkmk-hpe-morpheus/security/advisories/new. Do not put credentials or an exploitable issue with sensitive installation details in a public issue. This is a privately maintained project; no response-time or support SLA is promised.

Provide package, Checkmk and Morpheus versions, a minimal sanitized reproduction, expected impact and any suggested mitigation. Never send a live token; revoke credentials if they were exposed.

Use a dedicated read-access API account, TLS verification and appropriately restricted Checkmk access. The package reads monitoring data through HTTPS and does not modify Morpheus objects. Optional token renewal posts to `/oauth/token`. Bootstrap secrets are passed to the special agent as password-store references on all supported Checkmk versions, so they do not appear in the process list.

Rolling credentials are plaintext site-owned files, mode 0600 inside `$OMD_ROOT/var/check_mk/morpheus_oauth/` (0700). Treat that directory and its backups as secrets. It is excluded from published source and packages. Do not share a rolling pair between independent polling sites, export live state in diagnostics, or overwrite state with the original bootstrap pair. Symlinks, hardlinks, insecure modes and mismatched owners are rejected. See [authentication](docs/AUTHENTICATION.md) for credential recovery and the limits of provider refresh-token lifetime.

Checkmk 2.4, 2.5 and 3.0 are targeted within the package's documented bounds (minimum 2.4.0, Until Version 3.1.0 exclusive). Other versions require validation before use. Fixes are provided for the latest release only.
