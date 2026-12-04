# Stage 1 (test): the only stage that touches the network (pinned pytest).
FROM python:3.12.8-slim-bookworm AS test
ENV PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY src ./src
COPY tests ./tests
COPY pyproject.toml .
CMD ["python", "-m", "pytest", "-q"]

# Stage 2 (default / runtime): zero third-party dependencies, no network needed.
FROM python:3.12.8-slim-bookworm AS runtime
ENV PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY src ./src
CMD ["python", "-m", "voiceaudit", "demo", "--calls", "20000", "--out-dir", "/tmp/out"]
