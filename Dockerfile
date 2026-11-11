# One image, two roles: the API and the worker run the same code and differ only in command.
#
# Why one image: a worker that drifts from the API is a class of bug nobody wants to debug
# (different dependency versions, different code, a migration applied in one place only).
# ``docker-compose.yml`` starts two services from this image with different commands.
#
# The previous version of this file had three problems worth naming, because each one is a
# mistake that looks fine until it matters:
#   1. it copied ``./data`` into the image, baking one developer's SQLite database — and every
#      incident in it — into every deployment;
#   2. it ran as root;
#   3. it used SQLite, so the container could only ever be the single-process demo.
# ``.dockerignore`` now excludes ``data/`` and ``.env`` at the build-context level, which is
# the layer where a secret leak is cheapest to stop.

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so app edits do not invalidate this layer.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application code only. No tests, no experiments, no local data.
COPY app ./app
COPY frontend ./frontend
# The gate ledger is shipped because ``/api/health`` reports nothing about it, but
# ``scripts/check_gates.py`` is the kind of thing an operator runs inside the container to
# answer "is this build internally consistent". It needs both the ledger and the script.
COPY GATES.md ./
COPY scripts ./scripts

# A non-root user with a fixed uid, so a bind-mounted volume has predictable ownership.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin signaldsk \
    && mkdir -p /app/data \
    && chown -R signaldsk:signaldsk /app

USER signaldsk

EXPOSE 8000

# The API is the only long-running role that binds a port, so it owns the image's healthcheck.
# Overridden to nothing for the worker, which has no HTTP surface.
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else 1)"

# ``--proxy-headers`` is deliberately absent: it would trust ``X-Forwarded-For`` from anyone
# who can reach the port, and the rate limiter keys on that header only when it is trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
