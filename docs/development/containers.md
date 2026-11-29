# Container images

The runtime image contains `flex-cli`, `lcli`, `fcli`, the runtime Python dependencies (including
the Ansible extra), Bash, and required OS libraries. It runs as a non-root user. Builds run
`make check` before assembling the runtime image, and smoke tests disable networking.

## Prerequisites

- Docker Engine or Docker Desktop with the Buildx plugin.
- `uv` and Make for packaging the versioned archives.
- QEMU/binfmt support when the host cannot natively build or run one of the target architectures.

macOS and Windows require a Linux-container runtime such as Docker Desktop. Neither the application
workspace nor the Docker socket is included or mounted automatically.

## Build and smoke-test a local image

```bash
make docker-build
make docker-test IMAGE=flex-cli:local
docker run --rm --network none flex-cli:local
```

The final command displays help and exits without prompting. To run against a workspace, mount it
explicitly:

```bash
docker run --rm --network none \
  --mount "type=bind,src=$PWD,dst=/workspace" \
  flex-cli:local flex-cli --help
```

## Package both architectures

`make docker-package` uses Buildx to build and smoke-test `linux/amd64` and `linux/arm64` images.
It writes one Docker-loadable archive per architecture to `dist/`, with a versioned tag and a
SHA-256 manifest:

```text
dist/flex-cli-<version>-linux-amd64.tar
dist/flex-cli-<version>-linux-arm64.tar
dist/flex-cli-<version>-SHA256SUMS
```

Verify the archives, load the one matching the target runtime, and run it without a checkout or
host Python:

```bash
shasum -a 256 --check dist/flex-cli-<version>-SHA256SUMS
docker load --input dist/flex-cli-<version>-linux-amd64.tar
make docker-test IMAGE=flex-cli:<version>-linux-amd64
docker run --rm --network none --platform linux/amd64 \
  flex-cli:<version>-linux-amd64
```

Use the `linux-arm64` archive and tag on an ARM64 runtime. Running an image for a different CPU
architecture requires emulation support; native architecture is recommended for production use.
Archives use Docker image format for compatibility with `docker load`.
