FROM --platform=$BUILDPLATFORM ghcr.io/astral-sh/uv:0.11.25@sha256:1e3808aa9023d0980e7c15b1fa7c1ac16ff35925780cf5c459858b2d693f01a9 AS uv-build

FROM ghcr.io/astral-sh/uv:0.11.25@sha256:1e3808aa9023d0980e7c15b1fa7c1ac16ff35925780cf5c459858b2d693f01a9 AS uv-target

FROM --platform=$BUILDPLATFORM python:3.15-slim-bookworm@sha256:498829c717b1e59fc42f0e7865eafe4e04ca0f70a3769d4ae70ba218df54507c AS checks

COPY --from=uv-build /uv /uvx /usr/local/bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/dev-venv \
    UV_PYTHON=3.12

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y bash git make \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --all-groups --no-install-project

COPY . .
RUN uv sync --frozen --all-groups \
    && uv build --wheel --out-dir /dist

RUN make check

FROM python:3.15-slim-bookworm@sha256:498829c717b1e59fc42f0e7865eafe4e04ca0f70a3769d4ae70ba218df54507c AS builder

COPY --from=uv-target /uv /uvx /usr/local/bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --all-extras --no-install-project --no-cache

COPY --from=checks /dist/*.whl /dist/
RUN uv pip install --python /opt/venv/bin/python --no-deps /dist/*.whl

FROM python:3.15-slim-bookworm@sha256:498829c717b1e59fc42f0e7865eafe4e04ca0f70a3769d4ae70ba218df54507c AS runtime

RUN apt-get update \
    && apt-get install --no-install-recommends -y bash ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 flex-cli \
    && useradd --system --uid 10001 --gid flex-cli --home-dir /home/flex-cli \
        --create-home --shell /usr/sbin/nologin flex-cli \
    && install -d -o flex-cli -g flex-cli /workspace

ENV HOME=/home/flex-cli \
    PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /workspace
COPY --from=builder /opt/venv /opt/venv

USER 10001:10001
CMD ["flex-cli", "--help"]
