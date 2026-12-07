# Install or upgrade HPE Morpheus Monitoring

Minimum Checkmk: `2.4.0`. Until Version: `3.1.0` (exclusive).
Install the same package version on the central configuration/graph site and on
the relevant polling sites. Existing static-token rules, VM identities, source
services, metrics, cloud filters and monitoring thresholds are preserved when
upgrading from the original upstream package (1.x) or an earlier release of
this project.

## Install the package

Packages and checksums are published as assets of the GitHub releases:
https://github.com/Gulaschcowboy/checkmk-hpe-morpheus/releases

Run in a fresh login shell as the site user. Set `morpheus_version` to the
release to install (release tag without the leading `v`).

```bash
bash <<'BASH'
set -euo pipefail
cd "$HOME"
morpheus_version='1.4.0'
morpheus_download="https://github.com/Gulaschcowboy/checkmk-hpe-morpheus/releases/download/v$morpheus_version"
curl --fail --show-error --silent --location \
  "$morpheus_download/morpheus-$morpheus_version.mkp" -o "morpheus-$morpheus_version.mkp"
curl --fail --show-error --silent --location \
  "$morpheus_download/SHA256SUMS.txt" -o "morpheus-$morpheus_version-SHA256SUMS.txt"
sha256sum -c "morpheus-$morpheus_version-SHA256SUMS.txt"
mkp inspect "$HOME/morpheus-$morpheus_version.mkp"
mkp add "$HOME/morpheus-$morpheus_version.mkp"
mkp enable morpheus "$morpheus_version"
cmk-validate-plugins
mkp list
BASH
```

The block stops on any failed download, checksum, install or validation. A
same-version reinstall needs the existing package version to be disabled/removed
first. Alternatively, upload and enable the MKP via
**Setup > Maintenance > Extension packages**.

Use **Activate changes** on the central site for centrally managed configuration.
For a standalone CMC site, `cmk -O` generates and reloads its core configuration.
A full `omd restart` is not part of this procedure. If a changed rule form remains
cached in the GUI, reload the web server (`omd restart apache`) as a separate
targeted operation.

After an upgrade, run a service discovery on the Morpheus source host and the VM
hosts and accept new services; [CHANGELOG.md](../CHANGELOG.md) lists services added
per version.

## Configure and verify OAuth renewal (optional)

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
`morpheus` other than the active `morpheus_version`. Run it after verifying the
new package; other extensions and local rolling credentials are not removed.

```bash
bash <<'BASH'
set -euo pipefail
morpheus_version='1.4.0'
mkp list | awk -v v="$morpheus_version" '$1 == "morpheus" && $2 == v && /Enabled \(active on this site\)/ { found=1 } END { exit !found }'
cmk-validate-plugins
morpheus_versions=$(mkp list | awk -v v="$morpheus_version" '$1 == "morpheus" && $2 != v {print $2}' | sort -u)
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
collector cannot consume the rolling pair in the 1.3.x state directory. See the
authentication guide for backup, state migration and recovery limitations.
