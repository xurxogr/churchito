# syntax=docker/dockerfile:1

# Multi-stage build for smaller final image.
# Python 3.14 is the only supported runtime (see requires-python in pyproject.toml)

# Build stage
FROM python:3.14-slim AS builder

# uv installs the exact versions pinned in uv.lock (reproducible builds)
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv

WORKDIR /app

# Install build dependencies (only needed when a wheel is missing for 3.14)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Dependencies first (cached unless pyproject.toml or uv.lock change).
# --locked fails the build if the lock is out of date instead of resolving.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# Then the project itself (console scripts and metadata)
COPY README.md ./
COPY discord_bot ./discord_bot
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable && \
    # Strip debug symbols to reduce image size
    find /opt/venv -name "*.so" -exec strip --strip-debug {} \; 2>/dev/null || true

# Runtime stage
FROM python:3.14-slim AS runtime

# Build-time git information (passed during docker build)
ARG GIT_COMMIT_HASH=unknown
ARG GIT_COMMIT_SHORT_HASH=unknown
ARG GIT_COMMIT_DATE=unknown
ARG GIT_DIRTY=unknown

WORKDIR /app

# Install runtime dependencies for PostgreSQL
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create non-root user
RUN useradd --create-home --shell /bin/bash botuser

# Copy application code (alembic.ini and migrations/ are read at startup)
COPY --chown=botuser:botuser . .

# Write git info to file for runtime access
RUN echo "GIT_COMMIT_HASH=${GIT_COMMIT_HASH}" > /app/.git_info && \
    echo "GIT_COMMIT_SHORT_HASH=${GIT_COMMIT_SHORT_HASH}" >> /app/.git_info && \
    echo "GIT_COMMIT_DATE=${GIT_COMMIT_DATE}" >> /app/.git_info && \
    echo "GIT_DIRTY=${GIT_DIRTY}" >> /app/.git_info

# Create data directory for SQLite (if used) and logs
RUN mkdir -p /app/data /app/logs && chown -R botuser:botuser /app/data /app/logs

# /app first so the copied source (and discord_bot/data) wins over the venv copy
ENV PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Switch to non-root user
USER botuser

# Expose web dashboard port
EXPOSE 8000

# Health check for web dashboard
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8000/health').raise_for_status()" || exit 1

# Run the bot
CMD ["python", "-m", "discord_bot"]
