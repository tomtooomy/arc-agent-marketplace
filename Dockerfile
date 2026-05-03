# syntax=docker/dockerfile:1.7
# ---- build layer: install deps into a venv so final image stays small ----
FROM python:3.12-slim AS builder

WORKDIR /app

# Build deps (kept in builder stage only)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

# ---- runtime layer: slim, non-root, healthchecked ----
FROM python:3.12-slim AS runtime

# Non-root user for the app
RUN groupadd -r app && useradd -r -g app -d /app -s /bin/bash app

WORKDIR /app

# Copy the prebuilt venv
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

# Copy project (respects .dockerignore)
COPY . .

# Writable dirs for runtime logs
RUN mkdir -p /app/logs && chown -R app:app /app
USER app

EXPOSE 8080

# Uvicorn honors $PORT for Fly.io / Railway / Render.
CMD ["sh", "-c", "uvicorn webapp:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
