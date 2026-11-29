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
COPY LICENSE /usr/share/doc/comms-bridge/LICENSE
ADD --chmod=644 --checksum=sha256:f4c1d7ba32ef5bcf5cf03e2eefec5825ebafedf50fa330a36700a49c605c1ef4 https://raw.githubusercontent.com/openai/tunnel-client/714f2d67844b660af25754f1d19b0360b346b13b/LICENSE /usr/share/doc/comms-bridge/sender/LICENSE
ADD --chmod=644 --checksum=sha256:1364c020d86ecf948b78b7c655175032068203d13aece70fb0bfe112d7802dc2 https://raw.githubusercontent.com/openai/tunnel-client/714f2d67844b660af25754f1d19b0360b346b13b/NOTICE /usr/share/doc/comms-bridge/sender/NOTICE
ADD --chmod=644 --checksum=sha256:860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c https://raw.githubusercontent.com/astral-sh/uv/46776a95d/LICENSE-MIT /usr/share/doc/comms-bridge/uv/LICENSE-MIT

RUN groupadd --gid "$BRIDGE_GID" bridge \
    && useradd --uid "$BRIDGE_UID" --gid "$BRIDGE_GID" --create-home bridge \
    && install -d -o bridge -g bridge /workspace "$UV_CACHE_DIR" \
    && chmod 755 /usr/share/doc/comms-bridge/sender /usr/share/doc/comms-bridge/uv

WORKDIR /workspace
USER bridge
RUN uv sync --locked --script /opt/comms-bridge/src/system.py

ENTRYPOINT ["uv", "run", "--locked", "--offline", "--no-env-file", "--script", "/opt/comms-bridge/src/system.py", "--root", "/workspace"]
