# Publish HPE Morpheus Monitoring 1.3.0

Repository: https://github.com/pwladzinski/checkmk-morpheus  
Existing Exchange listing: https://exchange.checkmk.com/p/morpheus

Keep package identity `morpheus`, maintainer Pawel Wladzinski
<pawel.wladzinski@vayana.pl> and GPL-2.0-only license. Version **1.3.0** adds
optional OAuth renewal; public 1.2.0 archives remain unchanged. Public source,
examples and release text are English and contain no customer defaults.

## Review and verify

Review and merge the prepared pull request into `main`. The source, documentation,
`package/morpheus-1.3.0.mkp` and `package/SHA256SUMS.txt` must correspond to the same
reviewed commit. Historical package files may remain in the repository.

For manual browser upload, place the extracted source contents at repository
root, including dotfiles, rather than uploading a ZIP as the source tree. A ZIP
is not needed when the pull request contains the complete change.

Follow [UPGRADE_1.3.0.md](UPGRADE_1.3.0.md) and
[AUTHENTICATION.md](AUTHENTICATION.md) for exact-package acceptance on the target
sites. The [validation record](VALIDATION_1.3.0.md) distinguishes local synthetic
provider tests/public APIs from real Morpheus and Checkmk core acceptance.

To rebuild:

```bash
python3 -m unittest discover -s tests -v
python3 build.py --download-url https://github.com/pwladzinski/checkmk-morpheus
python3 tests/validate_package.py
```

## GitHub release

After target-site acceptance, open **Releases > Draft a new release**. Create tag
`v1.3.0` on the reviewed `main` commit; title **HPE Morpheus Monitoring 1.3.0**.
Paste [RELEASE_NOTES_1.3.0_EN.md](RELEASE_NOTES_1.3.0_EN.md) and attach the exact
`morpheus-1.3.0.mkp` plus `SHA256SUMS.txt` from `package/`. GitHub creates tagged
source archives automatically. Review the selected commit and assets, then
publish. Do not replace an already published 1.2.0 package with different bytes.

## Checkmk Exchange

Sign in as the owner of the existing Morpheus listing and choose **Add Version**.
Upload **morpheus-1.3.0.mkp**. Confirm title, author and version, minimum **2.4.0**,
Until Version **2.5.0p99** (exclusive), and Website
**https://github.com/pwladzinski/checkmk-morpheus**. Retain the existing icon.
Use [EXCHANGE_DESCRIPTION_EN.md](EXCHANGE_DESCRIPTION_EN.md) for the general
listing and the release-notes file for version notes where the form permits.
Submit for review. The Exchange can moderate the version before publication.

The runtime OAuth state directory is secret material and must never be included
in GitHub, a release archive, Exchange upload or screenshots. Release artifacts
contain source code and license text only.
