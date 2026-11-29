FROM ghcr.io/openai/tunnel-client:v0.0.21@sha256:983df88cd56d49ae3863ae52b751d106c95aba8a03783c87ac2304b4e0cd154a AS sender
FROM ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff AS uv
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ARG BRIDGE_UID=10001
ARG BRIDGE_GID=10001
ENV UV_CACHE_DIR=/var/cache/comms-bridge \
    UV_PYTHON_DOWNLOADS=never

COPY --from=uv /uv /usr/local/bin/uv
COPY --from=sender /usr/bin/tunnel-client /usr/local/bin/sender
COPY src/system.py src/system.py.lock src/server.py src/tools.py src/config.py /opt/comms-bridge/src/

COPY config.json /opt/comms-bridge/config.json

RUN groupadd --gid "$BRIDGE_GID" bridge \
    && useradd --uid "$BRIDGE_UID" --gid "$BRIDGE_GID" --create-home bridge \
    && install -d -o bridge -g bridge /workspace "$UV_CACHE_DIR"

WORKDIR /workspace
USER bridge
RUN uv sync --locked --script /opt/comms-bridge/src/system.py

ENTRYPOINT ["uv", "run", "--locked", "--offline", "--no-env-file", "--script", "/opt/comms-bridge/src/system.py", "--root", "/workspace"]
