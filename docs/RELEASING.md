# Releasing KalebOS

## Versioning

KalebOS uses [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`, e.g. `0.3.0`.

- **PATCH** (`0.3.0` → `0.3.1`): bug fixes only.
- **MINOR** (`0.3.1` → `0.4.0`): new features, apps, intents or language additions that keep existing Kaleb programs and Streams working.
- **MAJOR** (`0.x` → `1.0.0`): changes that break existing Kaleb programs, intents or the Stream format. While the major version is 0, breaking changes may also come in a minor release; the changelog says so.

**`VERSION` is the single source of truth.** It holds the bare number (`0.4.0`, no `v`). Everything reads it:
the ISO file name, `/etc/os-release` in the image, the About screen, `kaleb --version`, the `.deb` package version,
and the `update` command, which compares it with the newest GitHub release. Nothing else in the code holds a version number.

**Release tags are `v` + `VERSION`** (`VERSION` 0.4.0 → tag `v0.4.0`). Pushing a `v*` tag starts the release workflow.
Its first step checks that the tag and `VERSION` agree, and stops if they don't. Otherwise the release would
be named one version while the ISO, the package and the About screen inside it say another, and `update` would keep offering
the same release as new. Pre-releases may use a suffix (`0.4.0-rc.1`, tag `v0.4.0-rc.1`).

Between releases, `main` keeps the last released number. Bump it in the same change that prepares the next release.

## Steps


1. Set `VERSION` to the new number (see above) and move the `CHANGELOG.md` "Unreleased" entries under the new version.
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
