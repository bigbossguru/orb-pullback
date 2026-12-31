FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    YF_CACHE_DIR=/app/data/cache/yfinance \
    HOME=/home/appuser \
    PATH="/app/.venv/bin:$PATH"

# TA-Lib 0.6.x provides manylinux wheels — no system C library build required.
ARG UV_VERSION=0.12.18
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gosu \
    && curl -LsSf "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz" \
        | tar -xz -C /usr/local/bin --strip-components=1 \
    && groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid appuser --create-home appuser \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-install-project \
    && mkdir -p /app/data/cache/yfinance /app/data/candles /app/state /app/reports

COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY tests ./tests
COPY .streamlit ./.streamlit

RUN uv sync --locked \
    && sed -i 's/\r$//' /app/scripts/docker_entrypoint.sh \
    && chmod +x /app/scripts/docker_entrypoint.sh \
    && chown -R appuser:appuser /app /home/appuser

USER root
ENTRYPOINT ["/app/scripts/docker_entrypoint.sh"]
EXPOSE 8501
