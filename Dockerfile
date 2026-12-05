# syntax=docker/dockerfile:1
# One image for the API, the worker and rebuild: the command picks which.

FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY README.md LICENSE ./
COPY src ./src
# --reinstall-package: never reuse a cached wheel built from older source.
RUN uv sync --locked --no-dev --no-editable --reinstall-package cqrs-demo

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
# Debian fixes often land before the base image is rebuilt.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# Nothing installs packages at runtime, and pip carries its own copies of
# libraries that then need patching.
RUN python -m pip uninstall -y pip && rm -rf /usr/local/lib/python*/ensurepip/_bundled/*.whl
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=build /app /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
USER app
WORKDIR /app
EXPOSE 8000
ENTRYPOINT ["cqrs-demo"]
CMD ["api", "--host", "0.0.0.0"]
