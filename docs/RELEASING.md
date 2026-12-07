# Releasing

Releases are published as GitHub releases of
https://github.com/Gulaschcowboy/checkmk-hpe-morpheus. The repository itself does not
contain built packages.

## Version scheme

- Test builds: `X.Y.Z-bN` (e.g. `1.3.0-b13`). They may be published as GitHub
  *pre-releases*; they are never marked as latest.
- Final releases: `X.Y.Z`, tag `vX.Y.Z` on the released `main` commit.
- The version is set in `build.py` and `tests/validate_package.py`; the README
  header and CHANGELOG must name the same version.

## Build and verify

```bash
python3 -m unittest discover -s tests -v
python3 build.py --download-url https://github.com/Gulaschcowboy/checkmk-hpe-morpheus
python3 tests/validate_package.py
(cd dist && sha256sum morpheus-<version>.mkp > SHA256SUMS.txt)
```

Run `python3 tests/validate_public_api.py` on a Checkmk site (2.4/2.5/3.0)
and accept the exact MKP on a test site before publishing.

## Publish

Commit and push the release commit first, then create the release from it:

```bash
gh release create v<version> dist/morpheus-<version>.mkp dist/SHA256SUMS.txt \
  --target main --title "HPE Morpheus Monitoring <version>" \
  --notes-file <notes extracted from CHANGELOG.md>
```

Add `--prerelease` for `-bN` builds. GitHub creates tagged source archives
automatically. Never replace an already published asset with different bytes;
publish a new version instead.

The runtime OAuth state directory is secret material and must never be included
in the repository, a release asset, an Exchange upload or screenshots.
