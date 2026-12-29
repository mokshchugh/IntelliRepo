FROM python:3.12-slim-trixie AS base

RUN apt-get update \
    && apt-get install -y --no-install-recommends git libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 intellirepo \
    && install -d -o intellirepo -g intellirepo /data

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .

FROM base AS offline
RUN --mount=from=wheelhouse,target=/wheelhouse pip install --no-index --find-links=/wheelhouse -r requirements.txt
COPY .streamlit/config.toml .streamlit/config.toml
COPY intellirepo intellirepo
COPY examples examples
RUN chmod 0644 examples/benchmark/*.json
USER intellirepo

FROM base AS online
RUN --mount=type=cache,target=/root/.cache/pip pip install --timeout 60 --retries 5 -r requirements.txt
COPY .streamlit/config.toml .streamlit/config.toml
COPY intellirepo intellirepo
COPY examples examples
RUN chmod 0644 examples/benchmark/*.json
USER intellirepo
