# Releasing KalebOS

1. Update `VERSION` and move the `CHANGELOG.md` "Unreleased" entries under the new version.
2. Merge to `main` (CI must be green).
3. `git tag vX.Y.Z && git push origin vX.Y.Z`. The tag must equal `VERSION`.

`release.yml` then runs the tests, builds the ISO in a `debian:bookworm` container, boots it in QEMU
(`build/smoke-test.sh` requires `KALEBOS-SELFTEST: PASS` and `KALEBOS-GUI-READY` on the serial console),
builds `kalebos-core_X.Y.Z_all.deb`, writes `SHA256SUMS`, signs it with cosign (keyless, GitHub OIDC),
and publishes everything, plus the package manifest (`.packages`), as a GitHub Release.

## Verify

```sh
sha256sum -c SHA256SUMS --ignore-missing
cosign verify-blob --bundle SHA256SUMS.cosign.bundle \
  --certificate-identity-regexp 'https://github.com/Kalebm749/kalebos/.github/workflows/release.yml@refs/tags/.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS
```

## Reproducibility
`build.sh` honours `DEBIAN_MIRROR` (point it at a snapshot.debian.org URL to freeze packages) and sets
`SOURCE_DATE_EPOCH` from the last commit. The `.packages` manifest records exactly what went in.

## Repository settings (manual, once)
Protect `main` (require the `CI` checks, no force pushes) and enable Pages for docs if wanted.
