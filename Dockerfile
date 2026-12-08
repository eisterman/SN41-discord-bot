# syntax=docker/dockerfile:1
FROM python:3.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install uv (pinned, so builds don't change without a code change)
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv

WORKDIR /app

# Copy dependency files first so the install layer is cached
COPY pyproject.toml uv.lock ./

# Install runtime dependencies only (all have prebuilt wheels: no compiler needed)
RUN uv sync --frozen --no-dev

# Copy application code
COPY . .

CMD ["uv", "run", "--frozen", "--no-dev", "main.py"]
