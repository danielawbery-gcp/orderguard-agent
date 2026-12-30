FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md ./
COPY orderguard ./orderguard
COPY evals ./evals

RUN uv pip install --no-cache .

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/.orderguard_data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

CMD ["adk", "api_server", "--host", "0.0.0.0", "--port", "8080", "."]
