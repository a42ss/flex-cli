# Releasing

Releases are created from version tags. The tag must be `v` followed by the exact canonical
PEP 440 version in `pyproject.toml`; for example, `v0.4.0rc1` requires project version
`0.4.0rc1`. Check a tag locally before pushing it:

```bash
make release-check TAG=v0.4.0rc1
```

The workflow validates the tag before building anything. It then runs `make check`, builds the
wheel and source distribution once, builds and smoke-tests the Docker archives, and records
checksums for all release artifacts.

## Configure Trusted Publishing

Before the first release, configure a Trusted Publisher for the `a42ss/flex-cli` repository on
both PyPI and TestPyPI. Set the GitHub owner to `a42ss`, repository to `flex-cli`, workflow
filename to `release.yml`, and use the matching GitHub environment:

| Registry | GitHub environment | Package |
| --- | --- | --- |
| TestPyPI | `testpypi` | `flex-cli` |
| PyPI | `pypi` | `flex-cli` |

Create both GitHub environments. Restrict deployments to version tags. Protect `pypi` with
required reviewers and any organization-required approval policy; protect `testpypi` according
to the team's rehearsal policy. The workflow requests an OIDC token only in the registry
publishing jobs and has no registry credential fallback.

## Release routing

- Every valid `v*` tag is built, published to TestPyPI, and installed from TestPyPI for smoke
  testing. Python dependencies for that smoke test are resolved only from PyPI.
- PEP 440 prereleases (for example `v0.4.0a1`, `v0.4.0b1`, `v0.4.0rc1`, and development
  versions) are published only to TestPyPI and become GitHub prereleases.
- Final versions are published to TestPyPI first. PyPI publication is gated on successful
  TestPyPI installation and CLI smoke tests, and the same built distributions and checksums are
  used for both registries.
- A GitHub release is created only after the required registry steps pass. It includes the
  Python distributions, both Docker archives, and SHA-256 manifests.

## Failures and recovery

An invalid tag stops at validation, before build or publication. A failed build or TestPyPI
smoke test prevents PyPI publication and GitHub release creation. Diagnose the failure and use a
new version tag for corrected artifacts; registry versions are immutable.

If TestPyPI and its smoke test succeed but the final PyPI publication fails, rerun only the
failed PyPI job from the original workflow run so it uses the original, checksum-verified build
artifacts. If GitHub release creation fails after publication, rerun that job. Do not rebuild or
substitute artifacts for an already-published version.

## Download and load Docker assets

Download the Docker archives and `SHA256SUMS` from the GitHub release, then verify the files:

```bash
shasum -a 256 --check SHA256SUMS
docker load --input flex-cli-0.4.0-linux-amd64.tar
docker run --rm --network none --platform linux/amd64 \
  flex-cli:0.4.0-linux-amd64
```

Use the `linux-arm64` archive and tag for ARM64 runtimes. Loading and running the image does not
require a source checkout or host Python. Cross-architecture execution requires emulation support;
native architecture is recommended.
