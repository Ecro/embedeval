FROM ghcr.io/zephyrproject-rtos/ci:v0.27.4

ARG ZEPHYR_SDK_VERSION=0.16.8
ARG ZEPHYR_VERSION=v4.1.0

ENV ZEPHYR_SDK_INSTALL_DIR=/opt/zephyr-sdk-${ZEPHYR_SDK_VERSION}
ENV BSIM_OUT_PATH=/opt/bsim

# Initialize Zephyr workspace (CI image has toolchain but no source).
# A failed update must fail the build: the previous `... && west blobs fetch
# hal_nordic 2>/dev/null || true` swallowed a network EOF on cmsis-dsp, shipped
# an image without that module, and skipped the nordic blob fetch that the
# `&&` chain never reached. Retries absorb transient fetch errors; a step that
# still fails after three attempts fails the build, and the blob list must
# show every hal_nordic blob as available (A).
RUN set -e; \
    mkdir -p /opt/zephyrproject; \
    cd /opt/zephyrproject; \
    west init -m https://github.com/zephyrproject-rtos/zephyr --mr ${ZEPHYR_VERSION}; \
    ok=0; for i in 1 2 3; do \
        if west update --narrow -o=--depth=1; then ok=1; break; fi; \
        echo "west update attempt $i failed, retrying"; sleep 10; \
    done; \
    [ "$ok" = 1 ] || { echo "west update failed 3 times"; exit 1; }; \
    ok=0; for i in 1 2 3; do \
        if west blobs fetch hal_nordic; then ok=1; break; fi; sleep 10; \
    done; \
    [ "$ok" = 1 ] || { echo "west blobs fetch failed 3 times"; exit 1; }; \
    if west blobs list hal_nordic | awk '{print $2}' | grep -qv '^A$'; then \
        echo "hal_nordic blobs missing"; west blobs list hal_nordic; exit 1; \
    fi

ENV ZEPHYR_BASE=/opt/zephyrproject/zephyr
ENV PATH="${ZEPHYR_BASE}/scripts:${PATH}"

# Install Python tooling
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

# Copy dependency files and source for install
COPY pyproject.toml .python-version uv.lock README.md ./
COPY src/ ./src/
ENV PATH="/root/.local/bin:${PATH}"
RUN uv python install 3.12 && \
    uv sync --no-dev --frozen 2>/dev/null || uv sync --no-dev

# Copy remaining project files
COPY . .

ENV EMBEDEVAL_ENABLE_BUILD=1

ENTRYPOINT ["uv", "run", "embedeval"]
