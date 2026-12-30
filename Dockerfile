FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YF_CACHE_DIR=/app/data/cache/yfinance \
    HOME=/home/appuser

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates gosu \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid appuser --create-home appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY tests ./tests
COPY .streamlit ./.streamlit

RUN pip install -e . \
    && mkdir -p /app/data/cache/yfinance /app/data/candles /app/state /app/reports \
    && sed -i 's/\r$//' /app/scripts/docker_entrypoint.sh \
    && chmod +x /app/scripts/docker_entrypoint.sh \
    && chown -R appuser:appuser /app /home/appuser

# Entrypoint runs as root briefly to chown volumes, then gosu → appuser.
USER root
ENTRYPOINT ["/app/scripts/docker_entrypoint.sh"]

EXPOSE 8501
