# Upgrade to HPE Morpheus Monitoring 1.3.0

Minimum Checkmk: `2.4.0`. Until Version: `2.5.0p99` (exclusive).
Install matching code on the central configuration/graph site and the relevant
polling sites. Existing static-token rules, VM identities, source services,
metrics, cloud filters and monitoring thresholds are preserved.

## Install the exact package

Run in a fresh login shell as the site user. Download the MKP and checksum from
the reviewed GitHub branch, or `main` after merging. Replace the branch name below
if the reviewed branch has a different name.

```bash
bash <<'BASH'
set -euo pipefail
cd "$HOME"
morpheus_download='https://raw.githubusercontent.com/pwladzinski/checkmk-morpheus/release/1.3.0/package'
curl --fail --show-error --silent --location \
  "$morpheus_download/morpheus-1.3.0.mkp" -o morpheus-1.3.0.mkp
curl --fail --show-error --silent --location \
  "$morpheus_download/SHA256SUMS.txt" -o morpheus-1.3.0-SHA256SUMS.txt
sha256sum -c morpheus-1.3.0-SHA256SUMS.txt
mkp inspect "$HOME/morpheus-1.3.0.mkp"
mkp add "$HOME/morpheus-1.3.0.mkp"
mkp enable morpheus 1.3.0
cmk-validate-plugins
mkp list
BASH
```

The block stops on any failed download, checksum, install or validation. A
same-version reinstall needs the existing 1.3.0 package to be disabled/removed
first; do not overwrite or silently replace a published release asset.

Use **Activate changes** on the central site for centrally managed configuration.
For a standalone CMC site, `cmk -O` generates and reloads its core configuration.
A full `omd restart` is not part of this procedure. If a changed GUI form remains
cached, reload only the relevant web component as a separate targeted operation.

## Configure and verify renewal

Follow [AUTHENTICATION.md](AUTHENTICATION.md). Create a new Morpheus API key for
this polling site, add its matching access/refresh pair to Checkmk Password store,
then enable **Automatically renew API tokens (OAuth refresh token)** in the
existing HPE Morpheus rule. Client ID is normally `morph-api`.

On the polling site, replace `morpheus-api` with your actual source host:

```bash
cmk -nv --no-cache morpheus-api
```

Verify successful resource collection and that **Morpheus Authentication** reports
a remaining access-token lifetime and a successful refresh. Rescan the source
host, accept the new authentication service and activate changes centrally.
Run another check; it must reuse the saved session rather than re-bootstrap on
every invocation. Inspect Details for the provider's rotation behavior.

A missing Clients screen or `/api/clients` license denial does not block this
implementation; only the standard OAuth refresh grant is used. Actual support
for that grant and any absolute provider lifetime must be verified on Morpheus.

## Remove older stored package versions after acceptance

The following site-user block removes only versions of the package named exactly
`morpheus`, retaining active 1.3.0. Run it after verifying the new package; other
extensions and local rolling credentials are not removed.

```bash
bash <<'BASH'
set -euo pipefail
mkp list | awk '$1 == "morpheus" && $2 == "1.3.0" && /Enabled \(active on this site\)/ { found=1 } END { exit !found }'
cmk-validate-plugins
morpheus_versions=$(mkp list | awk '$1 == "morpheus" && $2 != "1.3.0" {print $2}' | sort -u)
while IFS= read -r morpheus_old_version; do
  if [[ -n "$morpheus_old_version" ]]; then
    mkp disable morpheus "$morpheus_old_version"
    mkp remove morpheus "$morpheus_old_version"
  fi
done <<< "$morpheus_versions"
mkp list
BASH
```

## Rollback

First disable the new OAuth rule option and configure a newly generated static
access token. Then enable the desired older MKP, reinstalling its trusted archive
if it was removed. Revalidate plugins and activate changes centrally. A 1.2.x
collector cannot consume the rolling pair in the 1.3.0 state directory. See the
authentication guide for backup, state migration and recovery limitations.
